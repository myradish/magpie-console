"""Gateway summaries, dashboard samples and private, node-local Feishu delivery."""
import base64
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import hmac
import json
import math
import re
import threading
import time
from urllib.parse import urlencode

import cards
import gateway as gw
import management as m

BEIJING = timezone(timedelta(hours=8))
HOOK = re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[a-zA-Z0-9_-]{12,128}")
SUMMARY = gw.STATS + " cache_hit_rate timed ttft_ms decode_ms decode_out"
daily_lock = threading.Lock()
history_lock = threading.Lock()
history = {}


def read_period(period, limit=1):
    return gw.api("usage/requests?" + urlencode({"period": period, "limit": limit}))


def lifetime():
    # The all-time ledger can be much larger than the other windows.
    with history_lock:
        if history.get("until", 0) <= time.monotonic():
            try:
                value = gw.fields(read_period("all"), SUMMARY)
            except gw.Problem:
                value = None
            history.update(value=value, until=time.monotonic() + 60)
        return history["value"]


def tokens(row):
    return sum(row.get(k, 0) for k in ("input", "output", "cache_read", "cache_write"))


def percentiles(values):
    if not values:
        return {"n": 0}
    values.sort()
    return dict(n=len(values), avg=round(sum(values)/len(values)), maximum=values[-1],
                **{f"p{q}": values[math.ceil(len(values)*q/100)-1] for q in (50, 90, 95, 99)})


def sample(rows):
    times = [r["ms"] for r in rows if r.get("ms", 0) > 0]
    first = [r["ttft_ms"] for r in rows if r.get("ttft_ms", 0) > 0]
    bounds = (100, 200, 500, 1000, 2000)
    bins = [0] * 6
    for t in times:
        bins[sum(t >= b for b in bounds)] += 1
    codes = Counter(str(r["status"]) for r in rows if (r.get("status") or 0) >= 400)
    return dict(time=percentiles(times), first=percentiles(first), bins=bins,
                codes=codes, size=len(rows))


def by_user(data, users, owners):
    result = {}
    for item in data["by"].get("callerKey") or []:
        uid = m.owner_id(owners, item["id"])
        if uid in users and item.get("calls"):
            entry = result.setdefault(uid, dict(name=users[uid]["name"], tokens=0, cost=0, calls=0))
            entry["calls"] += item["calls"]
            entry["tokens"] += tokens(item)
            entry["cost"] += item.get("cost", 0)
    return result


def dashboard(args):
    period = args.get("period", "last:24h")
    if period not in gw.PERIODS | {"last:1h"}:
        raise gw.Problem("不支持的统计周期")
    data = read_period(period, 100)
    today = data if period == "today" else read_period("today")
    minute = read_period("last:1m")
    users, owners, _ = m.directory()
    keys = gw.keys()
    with m.db() as c:
        # Use the gateway's midnight for both new users and today's totals when available.
        points = today.get("series") or []
        midnight = (datetime.fromisoformat(points[0]["time"].replace("Z", "+00:00")).timestamp()
                    if points else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        added = c.execute("SELECT COUNT(*) FROM user_created WHERE at>=?", (midnight,)).fetchone()[0]
    values = by_user(data, users, owners)
    top = sorted(values, key=lambda uid: -values[uid]["tokens"])[:12]
    series = []
    for point in data.get("series") or []:
        series.append(gw.fields(point, gw.STATS + " time label cache_hit_rate cache_unknown"))
        split = (point.get("by") or {}).get("callerKey") or {}
        parts = {uid: [0, 0] for uid in top}
        for kid, value in split.items():
            uid = m.owner_id(owners, kid)
            if uid in parts:
                parts[uid][0] += value.get("tokens", 0)
                parts[uid][1] += value.get("cost", 0)
        for uid in top:
            values[uid].setdefault("trend", []).append(parts[uid])
    models = [gw.fields(r, "id name " + gw.STATS) for r in data["by"].get("model") or []]
    return dict(today=gw.fields(today, SUMMARY), lifetime=lifetime(),
                selected=gw.fields(data, SUMMARY), bucket=data.get("bucket"), series=series,
                models=sorted(models, key=tokens, reverse=True),
                ranking=[values[uid] for uid in top], active=len(values),
                users=len(users), added=added, keys=len(keys),
                enabled=sum(not k.get("off") for k in keys),
                rpm=minute.get("calls", 0), tpm=tokens(minute),
                sample=sample(data.get("rows") or []))


def safe_label(value):
    return re.sub(r"[<>\r\n]", "", value)[:60]


def report_name(c):
    row = c.execute("SELECT name FROM daily_name WHERE id=1").fetchone()
    return row[0] if row else ""


def display_name(value):
    if not isinstance(value, str) or len(value.strip()) > 32 or not value.isprintable():
        raise gw.Problem("日报显示名最多 32 个可见字符")
    return value.strip()


def label(value, *, allow_email=False):
    value = str(value or "").strip()
    if re.search(r"(?i)https?://|(?:^|\s)(?:sk-|bearer\s)|[A-Za-z0-9_-]{40,}", value):
        return "已隐藏"
    # Only a standalone account address may bypass the usual email masking.
    if allow_email and len(value) <= 254 and re.fullmatch(r"[\w.+%'-]+@[\w-]+(?:\.[\w-]+)+", value):
        return value
    words = value.split()
    return safe_label(" ".join(word[0] + "***" if "@" in word else word for word in words))[:32]


def reset_time(raw):
    try:
        stamp = re.sub(r"\.\d+(?=Z|[+-])", "", raw or "")
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if dt.tzinfo and dt.year > 1970:
            return dt.astimezone(BEIJING).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError):
        pass
    return "未知"


def account_name(row, index):
    return label(row.get("alias")) or f"账号 {index:02d}"


def window_name(window):
    title = label(window.get("name")) or "窗口"
    return {"Weekly": "7D", "7 days": "7D", "5 hours": "5H"}.get(title, title)


def remaining(window):
    left = window.get("remaining")
    if left is None and isinstance(window.get("used"), (float, int)):
        left = 100 - window["used"]
    if type(left) in (float, int) and math.isfinite(left):
        return max(0, min(100, left))


def compact(value, fmt=","):
    """Round display values only. Promote a rounded 10000万 to 1亿."""
    if value is None:
        return "未知"
    if abs(value) < 10_000:
        return format(value, fmt)
    number = Decimal(str(value))
    unit = "亿" if abs(number) >= 100_000_000 else "万"
    scaled = number.scaleb(-8 if unit == "亿" else -4)
    rounded = scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if unit == "万" and abs(rounded) == 10_000:
        return "-1亿" if rounded < 0 else "1亿"
    return format(rounded, "f").rstrip("0").rstrip(".") + unit


def balance_text(raw):
    if raw is None or not str(raw).strip():
        return "—"
    value = re.sub(r"(?i)\s*[.·]?\s*credits?$", "", str(raw).strip()).strip()
    match = re.fullmatch(r"([+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)\s*([KMB]?)", value, re.I)
    if not match or len(value) > 24:
        return label(value) or "—"
    amount = Decimal(match[1].replace(",", "")).scaleb({"":0, "K":3, "M":6, "B":9}[match[2].upper()])
    return compact(amount, "f")


def measure(row, key):
    return compact(row.get(key), ",.4f" if key == "cost" else ",")


def usage_cells(row):
    amount = row["tokens"] if "tokens" in row else tokens(row)
    return [measure(row, "calls"), compact(amount), measure(row, "cost")]


def cost_order(row):
    return (-row.get("cost", 0), -row.get("tokens", tokens(row)), -row.get("calls", 0),
            str(row.get("name") or row.get("id")))


def platform(row):
    return label(row.get("name") or row.get("id")) or "未知平台"


def user_table(active, users, owners, providers):
    headers = ["用户", "调用", "Token", "估算 USD"]
    top = sorted(active, key=lambda k: cost_order(active[k]))[:5]
    rows = [[f"{i:02d}  {label(active[k]['name'])}", *usage_cells(active[k])] for i, k in enumerate(top, 1)]
    # A single provider already accounts for the total. Bound extra lookups by
    # platform count, independently of the number of people and gateway keys.
    if len(providers) > 1:
        for provider in providers[:4]:
            headers += [platform(provider) + " Token", platform(provider) + " USD"]
            try:
                if not provider.get("id"):
                    raise ValueError
                query = urlencode(dict(period="last:24h", limit=1, provider=provider["id"]))
                split = by_user(gw.api("usage/requests?" + query), users, owners)
            except (gw.Problem, OSError, ValueError, TypeError, KeyError):
                split = None
            for k, row in zip(top, rows):
                row.extend(usage_cells(split[k])[1:] if split and k in split else
                           ["未知", "未知"] if split is None else ["—", "—"])
    return cards.table(headers, rows)


def account_columns(entries):
    names = {window_name(w) for a, _, _ in entries for w in a.get("windows") or []}
    order = {"5H": 0, "24H": 1, "7D": 2}
    windows = sorted(names, key=lambda name: (order.get(name, 3), name))
    headers = ["账号", "平台", "调用", "Token", "估算 USD"]
    for name in windows[:6]:
        headers.extend([name + " 剩余", name + " 重置"])
    if len(windows) > 6:
        headers.append("其他窗口")
    balance = any(a.get("balance") not in (None, "") for a, _, _ in entries)
    if balance:
        headers.append("余额(.credits)")
    if not windows and not balance:
        headers.append("额度")
    return headers, windows, balance


def quota_cells(account, windows, balance):
    by_name = {window_name(w): w for w in account.get("windows") or []}
    cells = []
    for name in windows[:6]:
        if name not in by_name:
            cells.extend(["—", "—"])
            continue
        window = by_name[name]
        left = remaining(window)
        cells.extend([f"{left:.1f}%" if left is not None else "未知", reset_time(window.get("resetsAt"))])
    if len(windows) > 6:
        count = len(by_name.keys() - set(windows[:6]))
        cells.append(f"另有 {count} 个" if count else "—")
    if balance:
        cells.append(balance_text(account.get("balance")))
    return cells or ["暂不可用"]


def account_table(ledger):
    try:
        subscriptions = gw.gateway("subscriptions", {})
    except (gw.Problem, KeyError, TypeError, ValueError, OSError):
        return cards.block("订阅数据暂不可用"), 0
    if not subscriptions:
        return cards.block("暂无订阅账号"), 0
    # Join on the gateway's provider and account identity, never on a display
    # label. Keep zero-usage subscriptions and never expose unmatched raw IDs.
    usage = {}
    available = "accounts" in ledger
    if ledger.get("accounts"):
        try:
            groups = gw.api("usage?period=last:24h")["accounts"] or []
            for group in groups:
                if group.get("account") and group.get("provider"):
                    key = (group["provider"], group["account"])
                    gw.add_stats(usage.setdefault(key, {}), group)
        except (gw.Problem, KeyError, TypeError, ValueError, OSError):
            available = False
    recorded = {a.get("id") for a in ledger.get("accounts") or []}
    entries = {}
    for i, account in enumerate(subscriptions, 1):
        key = (account.get("provider"), account.get("user"))
        if not all(key):
            key = (None, account.get("pin") or i)
        if key in entries:
            continue
        stats = usage.get(key)
        if not stats and available and key[0] and key[1] not in recorded:
            stats = dict(calls=0, cost=0)
        entries[key] = (account, i, stats)
    rows = []
    visible = sorted(entries.values(), key=lambda x: cost_order(x[2] or {}))[:30]
    headers, windows, balance = account_columns(visible)
    for account, i, stats in visible:
        name = account_name(account, i)
        if account.get("on") is False:
            name += "（已停用）"
        if account.get("issue"):
            name += "（读取异常）"
        provider = label(account.get("providerName") or account.get("provider")) or "未知"
        plan = label(account.get("plan"))
        quota = quota_cells(account, windows, balance)
        cells = usage_cells(stats) if stats is not None and available else ["未知"]*3
        rows.append([name + ("\n" + plan if plan else ""), provider, *cells, *quota])
    table = cards.table(headers, rows)
    cards.style_account_column(table)
    for column in table["columns"]:
        if column["display_name"].endswith(" 重置"):
            column["width"] = "120px"
    return table, len(entries)


def cache_hit_rate(data):
    """Magpie Totals.HitRate excludes prompts with unknown cache accounting."""
    rate = data.get("cache_hit_rate")
    if rate is None:
        values = [data.get(k) for k in ("input", "cache_read", "cache_write")]
        values.append(data.get("cache_unknown", 0))
        if not all(type(n) is int and n >= 0 for n in values):
            return "暂无数据"
        inputs, reads, writes, unknown = values
        counted = inputs + reads + writes - unknown
        if counted <= 0:
            return "暂无数据"
        rate = reads / counted
    if type(rate) not in (int, float) or not 0 <= rate <= 1:
        return "暂无数据"
    return f"{rate:.1%}"


def report(now, name="", *, details=False):
    now = now.astimezone(BEIJING)
    data = read_period("last:24h", 100)
    users, owners, _ = m.directory()
    active = by_user(data, users, owners)
    providers = sorted(data["by"].get("provider") or [], key=cost_order)
    models = sorted(data["by"].get("model") or [],
                    key=lambda r: (-tokens(r), -r.get("calls", 0), r.get("id", "")))[:5]
    accounts = {a["id"] for a in data.get("accounts") or [] if a.get("id")}
    count = f"{compact(len(accounts))} 个" if "accounts" in data else "未知"
    times = [r["ms"] for r in data.get("rows") or [] if (r.get("ms") or 0) > 0]
    duration = f"{compact(sum(times)/len(times), ',.0f')} ms（{len(times)} 条）" if times else "未知"
    first = (f"{compact(data['ttft_ms']/data['timed'], ',.0f')} ms（{compact(data['timed'])} 条）"
             if data.get("timed") and data.get("ttft_ms") is not None else "未知")
    title = "Magpie 用量日报" + (" · " + name if name else "")
    period = f"{now - timedelta(days=1):%Y-%m-%d %H:%M} 至 {now:%Y-%m-%d %H:%M}（北京时间）"
    summary = [
        f"调用次数\n{measure(data, 'calls')} 次", f"Token 总量\n{compact(tokens(data))}",
        f"估算费用\nUSD {measure(data, 'cost')}", f"活跃用户 / 订阅账号\n{compact(len(active))} 人 / {count}",
        f"平均首 Token\n{first}", f"平均耗时 · 最近样本\n{duration}",
        f"输入\n{measure(data, 'input')}", f"输出\n{measure(data, 'output')}",
        f"缓存读取\n{measure(data, 'cache_read')}", f"缓存写入\n{measure(data, 'cache_write')}",
        f"缓存命中率\n{cache_hit_rate(data)}",
        f"错误 / 未定价\n{measure(data, 'errors')} 次 / {measure(data, 'unpriced')} 次",
    ]
    elements = [cards.block(period), cards.fields(summary[:6]), cards.fields(summary[6:])]
    card = cards.card(title, "blue", elements)
    limited = []

    def add_table(heading, table, total):
        cards.section(elements, heading, table)
        if table["tag"] == "table":
            notice = cards.block("")
            limited.append((table["rows"], total, notice))
            elements.append(notice)

    if providers:
        rows = [[platform(r), *usage_cells(r)] for r in providers[:10]]
        add_table("平台用量", cards.table(["平台", "调用", "Token", "估算 USD"], rows), len(providers))
    if details:
        add_table("订阅账号 · 近 24 小时用量与当前额度", *account_table(data))
        if active:
            cards.section(elements, f"用户用量 Top {min(5,len(active))} · 按估算费用",
                          user_table(active, users, owners, providers))
            if len(providers) > 4:
                elements.append(cards.block("平台分项仅列费用最高的 4 个平台，总额含全部平台。"))
        else:
            cards.section(elements, "用户用量", cards.block("暂无已绑定用户调用"))
    if models:
        rows = [[f"{i:02d}  {label(r.get('id'))}", *usage_cells(r)] for i,r in enumerate(models, 1)]
        cards.section(elements, f"模型用量 Top {len(rows)} · 按 Token",
                      cards.table(["模型", "调用", "Token", "估算 USD"], rows))
    else:
        cards.section(elements, "模型用量", cards.block("暂无模型调用"))

    # Preserve both rankings and at least one quota snapshot before filling long lists.
    for rows, total, notice in reversed(limited):
        while len(rows) > 1 and cards.size(card) > cards.BUDGET - 400:
            rows.pop()
        if total > len(rows):
            notice["text"]["content"] = f"另有 {compact(total-len(rows))} 项未展示"
        else:
            elements.remove(notice)
    # Long non-BMP names expand significantly under ASCII JSON escaping.
    # Fall back to totals in the user table, retaining the five ranked users.
    if cards.size(card) > cards.BUDGET:
        for element in elements:
            if len(element.get("columns", [])) > 5 and element["columns"][0]["display_name"] == "用户":
                del element["columns"][4:]
                element["rows"] = [{k: row[k] for k in ("c0", "c1", "c2", "c3")} for row in element["rows"]]
                elements.append(cards.block("因卡片空间有限，用户榜仅列总额。"))
    return {"card": card, "text": cards.as_text(card)}


def include_details(c):
    return bool(c.execute("SELECT 1 FROM daily_details WHERE id=1").fetchone())


def settings(op, args):
    if "includeDetails" in args and type(args["includeDetails"]) is not bool:
        raise gw.Problem("请选择日报是否包含订阅详情和用户榜")
    if op == "preview-daily":
        with m.db() as c:
            name = display_name(args.get("displayName", report_name(c)))
            details = args.get("includeDetails", include_details(c))
        return report(datetime.now(BEIJING), name, details=details)
    with daily_lock, m.db() as c:
        config = c.execute("SELECT * FROM daily WHERE id=1").fetchone()
        if op == "save-daily":
            if config and (args.get("remove") is True or args.get("hook","").strip() not in ("", config["hook"])):
                c.execute("DELETE FROM daily_details")
                # A new destination needs an independent opt-in for threshold alerts.
                if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_config'").fetchone():
                    row = c.execute("SELECT body FROM alert_config WHERE id=1").fetchone()
                    if row:
                        old = json.loads(row[0])
                        old["notify"] = False
                        c.execute("UPDATE alert_config SET body=? WHERE id=1", (json.dumps(old),))
            if args.get("remove") is True:
                c.execute("DELETE FROM daily")
                c.execute("DELETE FROM daily_name")
                c.execute("DELETE FROM daily_details")
                return {}
            hook = args.get("hook", "").strip() or (config["hook"] if config else "")
            if not HOOK.fullmatch(hook):
                raise gw.Problem("请填写完整的飞书群自定义机器人 Webhook 地址")
            secret = args.get("secret", "").strip()
            if not secret and config and hook == config["hook"] and not args.get("clearSecret"):
                secret = config["secret"]
            if len(secret) > 256 or "\n" in secret:
                raise gw.Problem("请检查签名密钥")
            if "includeDetails" in args:
                if args["includeDetails"] and config and hook != config["hook"]:
                    raise gw.Problem("请先保存新机器人地址，再单独启用日报明细")
                if args["includeDetails"]:
                    c.execute("INSERT OR IGNORE INTO daily_details VALUES(1)")
                else:
                    c.execute("DELETE FROM daily_details")
            if "displayName" in args:
                c.execute("INSERT OR REPLACE INTO daily_name VALUES(1,?)", (display_name(args["displayName"]),))
            c.execute("INSERT OR REPLACE INTO daily VALUES(1,?,?,?,?)",
                      (hook, secret, args["enabled"] is True, int(time.time())))
            return {}
        last = c.execute("SELECT * FROM deliveries ORDER BY day DESC LIMIT 1").fetchone()
        return dict(userTop=5, displayName=report_name(c), includeDetails=include_details(c), configured=bool(config), enabled=bool(config and config["enabled"]),
                    signed=bool(config and config["secret"]), last=dict(last) if last else None)


def deliver(config, message):
    payload = ({"msg_type": "interactive", "card": message} if isinstance(message, dict)
               else {"msg_type": "text", "content": {"text": message}})
    if config["secret"]:
        stamp = str(int(time.time()))
        key = (stamp + "\n" + config["secret"]).encode()
        signature = base64.b64encode(hmac.digest(key, b"", "sha256")).decode()
        payload.update(timestamp=stamp, sign=signature)
    result = gw.request(config["hook"], data=payload, limit=65536, timeout=10)
    if not isinstance(result, dict) or result.get("code", result.get("StatusCode")) != 0:
        raise gw.Problem("飞书未确认接收", 502)


def run_due(now):
    now = now.astimezone(BEIJING)
    if (now.hour, now.minute) != (22, 0):
        return
    day = now.date().isoformat()
    with daily_lock:
        with m.db() as c:
            config = c.execute("SELECT * FROM daily WHERE id=1 AND enabled=1").fetchone()
            if not config:
                return
            name = report_name(c)
            details = include_details(c)
            # Reserve before the POST. An ambiguous timeout must not cause a duplicate.
            if not c.execute("INSERT OR IGNORE INTO deliveries VALUES(?,?,?)",
                             (day, int(now.timestamp()), "发送中或结果未知")).rowcount:
                return
        status, code = "已发送", 200
        try:
            card = report(now, name, details=details)["card"]
        except Exception:
            status, code = "统计失败", 502
        else:
            try:
                deliver(config, card)
            except Exception:
                status, code = "发送未确认，请检查飞书群与机器人配置", 502
        with m.db() as c:
            c.execute("UPDATE deliveries SET status=? WHERE day=?", (status, day))
        m.record("daily-delivery", day, code)


def scheduler():
    while True:
        try:
            run_due(datetime.now(BEIJING))
        except (OSError, m.sqlite3.Error):
            # Keep the worker alive through transient local storage errors.
            pass
        time.sleep(15)
