"""Opt-in threshold events. Unknown samples never resolve a previous alert."""
from datetime import datetime
import hashlib
import json
import os
import re
import time

import cards
import gateway as gw
import management as m
import reporting

DEFAULTS = dict(enabled=False, user=80, key=80, subscription=20, deadlineDays=0, recovery=True, notify=False)


def initialize():
    with m.db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS alert_config(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS alert_state(item TEXT PRIMARY KEY, active INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, at INTEGER, kind TEXT,
          label TEXT, detail TEXT, active INTEGER, sent TEXT);
        """)


def config(c):
    row = c.execute("SELECT body FROM alert_config WHERE id=1").fetchone()
    return {**DEFAULTS, **json.loads(row[0])} if row else DEFAULTS.copy()


def history(c, args):
    limit = m.number(args.get("limit", 100), True)
    offset = m.number(args.get("offset", 0), True)
    if not 1 <= limit <= 100:
        raise gw.Problem("每页可查看 1 至 100 条事件")
    clauses, values = [], []
    for field, allowed in (("kind", ("用户", "密钥", "订阅", "本期截止", "同步", "授权", "日报投递")),
                           ("active", ("0", "1")),
                           ("sent", ("站内", "已通知", "通知未确认"))):
        value = args.get(field)
        if value is None or value == "":
            continue
        if str(value) not in allowed:
            raise gw.Problem("无效的事件筛选条件")
        clauses.append(field + "=?")
        values.append(value)
    if args.get("q"):
        clauses.append("instr(lower(label||' '||detail),lower(?))>0")
        values.append(args["q"].strip())
    start, end = args.get("from"), args.get("to")
    if start not in (None,"") and end not in (None,"") and int(start) > int(end):
        raise gw.Problem("开始时间不能晚于结束时间")
    for stamp, test in ((start, "at>=?"), (end, "at<=?")):
        if stamp not in (None, ""):
            clauses.append(test)
            values.append(m.number(stamp, True))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    c.execute("BEGIN")
    total, raised = c.execute("SELECT count(*),coalesce(sum(active),0) FROM events" + where, values).fetchone()
    rows = c.execute("SELECT * FROM events" + where + " ORDER BY seq DESC LIMIT ? OFFSET ?",
                     [*values, limit, offset])
    return {"dailyEvents":True, "config":config(c), "total":total, "raised":raised, "events":[dict(r) for r in rows]}


def deadline_event(account, label, days):
    try:
        raw = re.sub(r"\.\d+(?=Z|[+-])", "", account["until"])
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if not stamp.tzinfo or stamp.year <= 1970:
            return
        cutoff = int(stamp.timestamp())
        display = stamp.astimezone(reporting.BEIJING).strftime("%Y-%m-%d %H:%M")
    except (KeyError, ValueError, AttributeError, OverflowError, OSError, TypeError):
        return
    # A positive cutoff identifies this period. A renewal inside the warning
    # interval can thus trigger once even without an intervening clear sample.
    state = cutoff if cutoff - time.time() <= days*86400 else 0
    yield ("本期截止", account["pin"], label, f"本期截止 {display}（北京时间） · 提前 {days} 天提醒", state)


def settings(op, args):
    if op == "alerts":
        with m.db() as c:
            return history(c, args)
    with reporting.daily_lock, m.db() as c:
        days = m.number(args.get("deadlineDays", config(c)["deadlineDays"]), True)
        if days > 30:
            raise gw.Problem("本期截止提醒可提前 1 至 30 天，0 关闭")
        values = {k:args.get(k) is True for k in ("enabled","recovery","notify")}
        values["deadlineDays"] = days
        for k in ("user","key","subscription"):
            v = m.number(args[k], True)
            if not 0 <= v <= 100:
                raise gw.Problem("阈值范围为 0 至 100")
            values[k] = v
        if values["notify"] and not c.execute("SELECT 1 FROM daily WHERE id=1 AND hook!=''").fetchone():
            raise gw.Problem("请先在飞书日报配置机器人")
        c.execute("INSERT OR REPLACE INTO alert_config VALUES(1,?)", (json.dumps(values),))
        return {}


def budget_detail(rule, usage, threshold):
    values = []
    for key, title in (("tokens", "Token"), ("cost", "USD"), ("calls", "调用次数")):
        if not rule.get(key):
            continue
        amount = usage.get(key) or 0
        pct = 100 * amount / rule[key]
        fmt = ",.4f" if key == "cost" else ","
        values.append((pct, f"{title} {amount:{fmt}} / {rule[key]:{fmt}}"))
    if values:
        pct, metric = max(values)
        return f"已用 {pct:.1f}% · 阈值 ≥ {threshold}%\n{metric}", pct >= threshold


def key_period(usage):
    unit = usage.get("period")
    if unit == "hours" and usage.get("hours"):
        return f"{usage['hours']}H"
    if unit == "days" and usage.get("days"):
        return f"{usage['days']}D"
    return {"month": "每月", "day": "每天", "week": "每周"}.get(unit, "")


def subscription_name(account, index):
    for field in ("alias", "label", "user"):
        name = reporting.label(account.get(field), allow_email=True)
        if name:
            return name
    return f"账号 {index:02d}"


def samples(cfg):
    users = m.user_list()
    yield "同步", "policy", "共享限额同步", "策略检查", bool(users["error"])
    if not users["error"] and users["checked"] and cfg["user"]:
        for u in users["users"]:
            for window, rule in u["budgets"].items():
                used = u["used"].get(window)
                if used is None:
                    continue
                budget = budget_detail(rule, used, cfg["user"])
                if budget:
                    yield ("用户", u["id"]+"/"+window, u["name"],
                           f"{window.upper()} {budget[0]}", budget[1])
    if cfg["key"]:
        for key in gw.keys():
            if key.get("admin") or key["id"] == os.getenv("CONTROL_ID"):
                continue
            for i, usage in enumerate(key.get("usedAll") or []):
                limits = dict(tokens=usage.get("tokenLimit"), cost=usage.get("costLimit"))
                budget = budget_detail(limits, usage, cfg["key"])
                if budget:
                    reset = reporting.reset_time(usage.get("reset"))
                    yield ("密钥", key["id"]+"/"+str(i), key.get("name","未命名"),
                           f"规则 {i+1} {key_period(usage)} {budget[0]} · 重置 {reset}", budget[1])
    if cfg["subscription"] or cfg.get("deadlineDays"):
        for index, a in enumerate(gw.gateway("subscriptions", {}), 1):
            if a["issue"] or not a.get("pin"):
                continue
            label = subscription_name(a, index)
            if cfg.get("deadlineDays"):
                yield from deadline_event(a, label, cfg["deadlineDays"])
            if not cfg["subscription"]:
                continue
            for w in a["windows"]:
                left = reporting.remaining(w)
                if left is None:
                    continue
                threshold = cfg["subscription"]
                title = reporting.window_name(w)
                title = {"7D":"7 天（7D）", "5H":"5 小时（5H）"}.get(title, title)
                reset = reporting.reset_time(w.get("resetsAt"))
                plan = " · ".join(filter(None, (reporting.label(a.get("providerName") or a.get("provider")),
                                                  reporting.label(a.get("plan")))))
                detail = (f"{plan} · {title} 剩余 {left:.1f}% · 阈值 ≤ {threshold}%"
                          f"\n已用 {100-left:.1f}% · 重置 {reset}")
                count = (a.get("resets") or {}).get("count")
                if isinstance(count, int):
                    detail += f" · 账号重置次数 {count}"
                yield ("订阅", a["pin"]+"/"+w["name"], label, detail, left <= threshold)


REASONS = {
    "订阅": ("订阅额度不足", "订阅额度恢复", "重置前可减少该账号用量或切换其他账号。"),
    "本期截止": ("订阅临近或已到期", "订阅截止提醒解除", "如需继续使用，请核对续订状态。"),
    "用户": ("用户用量达到阈值", "用户用量恢复", "请核对共享限额和近期调用。"),
    "密钥": ("密钥用量达到阈值", "密钥用量恢复", "请核对该密钥的限额和近期调用。"),
    "同步": ("同步异常", "同步恢复", "请检查网关连接和策略同步状态。"),
}


def notification(message, details):
    seq, kind, active, ref, name, detail = message
    warning, recovery, advice = REASONS[kind]
    if kind == "同步":
        detail = detail + ("失败，当前结果可能不完整" if active else "已恢复正常")
    elif kind == "密钥" or not details:
        # Only a short, stable reference leaves the node without detail consent.
        identity = ref.rsplit("/", 1)[0] if kind != "本期截止" else ref
        name = kind + " #" + hashlib.sha256(identity.encode()).hexdigest()[:6]
    title = warning if active else recovery
    display = reporting.label(name, allow_email=details and kind in ("订阅", "本期截止"))
    body = f"{'告警' if active else '恢复'} · {title} · {display}\n{detail}"
    if active:
        body += "\n" + advice
    return seq, active, title, cards.block(body)


def notifications(messages, name, details):
    stamp = datetime.now(reporting.BEIJING).strftime("%Y-%m-%d %H:%M:%S 北京时间")
    batch = []
    room = cards.BUDGET - 1200

    def pack(rows):
        raised = sum(row[1] for row in rows)
        title = rows[0][2] if len(rows) == 1 else f"告警 {raised} · 恢复 {len(rows)-raised}"
        title = "Magpie · " + title + (" · " + name if name else "")
        elements = [cards.block(stamp)]
        for row in rows:
            elements.extend([{"tag": "hr"}, row[3]])
        return [row[0] for row in rows], cards.card(title, "red" if raised else "green", elements)

    for message in messages:
        row = notification(message, details)
        cost = cards.size(row[3]) + 24
        if batch and (cost > room or len(batch) >= 15):
            yield pack(batch)
            batch = []
            room = cards.BUDGET - 1200
        room -= cost
        batch.append(row)
    if batch:
        yield pack(batch)


def update(cfg, values):
    messages = []
    with m.db() as c:
        for kind, ref, label, detail, state in values:
            active = bool(state)
            item = json.dumps([kind, ref, cfg.get({"用户":"user","密钥":"key","订阅":"subscription","本期截止":"deadlineDays"}.get(kind))])
            old = c.execute("SELECT active FROM alert_state WHERE item=?", (item,)).fetchone()
            if (old[0] if old else 0) == state:
                continue
            c.execute("INSERT OR REPLACE INTO alert_state VALUES(?,?)", (item,state))
            if not active and not cfg["recovery"]:
                continue
            seq = c.execute("INSERT INTO events(at,kind,label,detail,active,sent) VALUES(?,?,?,?,?,?)",
                            (int(time.time()),kind,label,detail,active,"站内")).lastrowid
            c.execute("DELETE FROM events WHERE seq<=?", (seq-1000,))
            messages.append((seq, kind, active, ref, label, detail))
    if not messages or not cfg["notify"]:
        return
    with reporting.daily_lock:
        with m.db() as c:
            target = c.execute("SELECT * FROM daily WHERE id=1").fetchone()
            if not target or config(c) != cfg or not cfg["enabled"]:
                return
            name, details = reporting.report_name(c), reporting.include_details(c)
        for index, (seqs, card) in enumerate(notifications(messages, name, details)):
            if index:
                time.sleep(0.25)
            try:
                reporting.deliver(target, card)
                status = "已通知"
            except (gw.Problem, ValueError, OSError):
                status = "通知未确认"
            with m.db() as c:
                c.executemany("UPDATE events SET sent=? WHERE seq=?", [(status, seq) for seq in seqs])


def poll():
    with m.db() as c:
        cfg = config(c)
    if not cfg["enabled"]:
        return
    values = []
    try:
        values.extend(samples(cfg))
    except (gw.Problem, TypeError, ValueError, KeyError, OSError):
        values.append(("同步","samples","告警采样","网关读取",True))
    else:
        values.append(("同步","samples","告警采样","网关读取",False))
    update(cfg, values)


def monitor():
    while True:
        try:
            poll()
        except (OSError, m.sqlite3.Error, ValueError, TypeError, KeyError):
            pass
        time.sleep(60)
