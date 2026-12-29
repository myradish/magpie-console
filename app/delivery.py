"""Node-local Feishu journal. Reserve each attempt durably before any webhook POST."""
from datetime import date, datetime, timedelta
import hashlib
import json
import re
import secrets
import time

import gateway as gw
import management as m
import reporting as r

SENT = "已发送"
PENDING = "发送中或结果未知"
FAILED = "发送未确认，请检查飞书群与机器人配置"
STATS = "统计失败"
RETRY = "等待重试"
CANCEL = "重试已取消"
DEFAULTS = dict(sendAt="22:05", keepDays=90, archive=True, retry=True, intervals=[1, 3, 10])
SELECT = """SELECT d.*,r.destination,r.details,r.due,r.retries,r.card,
 (SELECT count(*) FROM daily_attempts a WHERE a.day=d.day) AS attempts
 FROM deliveries d LEFT JOIN daily_reports r ON d.day=r.day"""


def options(c, config):
    row = c.execute("SELECT body,revision FROM daily_options WHERE id=1").fetchone()
    if row and config:
        return dict(json.loads(row["body"]), revision=row["revision"])
    # Upgrades leave the old scheduled time and delivery rows untouched.
    return dict(DEFAULTS, sendAt="22:00" if config else "22:05", revision="legacy")


def configure(c, config, args):
    old = options(c, config)
    if args.get("revision", old["revision"]) != old["revision"]:
        raise gw.Problem("日报配置已更改，请刷新", 409)
    new = {k: args.get(k, old[k]) for k in DEFAULTS}
    if (not isinstance(new["sendAt"], str) or
            not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", new["sendAt"]) or
            type(new["keepDays"]) is not int or not 1 <= new["keepDays"] <= 365 or
            any(type(new[k]) is not bool for k in ("archive", "retry")) or
            not isinstance(new["intervals"], list) or not 1 <= len(new["intervals"]) <= 5 or
            not all(type(v) is int and 1 <= v <= 60 for v in new["intervals"])):
        raise gw.Problem("请检查发送时间、保留天数与重试间隔")
    # A changed recipient, consent or schedule must never inherit a pending job.
    c.execute("UPDATE deliveries SET status=? WHERE day IN (SELECT day FROM daily_reports WHERE due>0)", (CANCEL,))
    c.execute("UPDATE daily_reports SET due=0 WHERE due>0")
    if args.get("remove") is True:
        c.execute("DELETE FROM daily_options")
    else:
        c.execute("INSERT OR REPLACE INTO daily_options VALUES(1,?,?)",
                  (json.dumps(new), secrets.token_hex(12)))
    if args.get("remove") is True or (config and args.get("hook", "").strip() not in ("", config["hook"])):
        c.execute("UPDATE daily_reports SET destination=NULL")
    elif args.get("includeDetails") is False:
        c.execute("UPDATE daily_reports SET destination=NULL WHERE details=1")


def destination(config):
    return hashlib.sha256(config["hook"].encode()).hexdigest() if config else ""


def compatible(row, config, details):
    return bool(config and row["destination"] == destination(config) and
                (not row["details"] or details))


def diagnose(error):
    """Only allowlisted labels and numeric codes can enter the database."""
    bot = getattr(error, "bot_code", None)
    http = getattr(error, "http_status", None)
    failure = getattr(error, "failure", type(error).__name__)
    if bot:
        if bot in (11232, 11233):
            return str(bot), "飞书限流", True
        return str(bot), {19021: "签名或时间戳错误", 19022: "来源 IP 未获准",
                          19024: "未匹配机器人关键词", 9499: "消息格式错误"}.get(bot, "飞书拒绝消息"), False
    if http:
        reason = {429: "飞书限流", 404: "机器人地址无效", 403: "机器人拒绝访问"}
        return "HTTP " + str(http), reason.get(http, "飞书 HTTP 异常"), http == 429
    if failure in ("gaierror", "ConnectionRefusedError"):
        return "DNS" if failure == "gaierror" else "TCP", "未建立连接", True
    if failure in ("TimeoutError", "timeout"):
        return "TIMEOUT", "响应超时，接收情况未知", False
    if failure in ("SSLError", "SSLCertVerificationError"):
        return "TLS", "安全连接失败", False
    return "UNKNOWN", "未取得有效回执", False


def notify(c, day, at, status, reason):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
        return
    last = c.execute("SELECT active FROM events WHERE kind='日报投递' AND label=? ORDER BY seq DESC LIMIT 1",
                     (day,)).fetchone()
    active = status != SENT
    if active == bool(last and last[0]):
        return
    seq = c.execute("""INSERT INTO events(at,kind,label,detail,active,sent)
                       VALUES(?,'日报投递',?,?,?,'站内')""", (at, day, reason or status, active)).lastrowid
    c.execute("DELETE FROM events WHERE seq<=?", (seq - 1000,))


def attempt(day, now, source, config, opts, details, card=None, retries=0):
    """Called under daily_lock. A crash during POST leaves an uncertain, non-retryable row."""
    at = int(now.timestamp())
    with m.db() as c:
        if source in ("定时", "漏发补查"):
            if not c.execute("INSERT OR IGNORE INTO deliveries VALUES(?,?,?)", (day, at, PENDING)).rowcount:
                return
            c.execute("INSERT INTO daily_reports(day,destination,details) VALUES(?,?,?)",
                      (day, destination(config), details))
        else:
            c.execute("UPDATE deliveries SET status=? WHERE day=?", (PENDING, day))
            c.execute("UPDATE daily_reports SET due=0,retries=? WHERE day=?", (retries, day))
        seq = c.execute("INSERT INTO daily_attempts(day,at,source,status) VALUES(?,?,?,?)",
                        (day, at, source, PENDING)).lastrowid
        name = r.report_name(c)
    began = started = time.monotonic()
    status, code, reason, due = SENT, "0", "", 0
    if card is None:
        try:
            card = r.report(now, name, details=details)["card"]
        except Exception:
            status, code, reason = STATS, "STATS", "无法生成用量统计"
        if card and opts["archive"]:
            with m.db() as c:
                c.execute("UPDATE daily_reports SET card=? WHERE day=?", (json.dumps(card), day))
    if status == SENT:
        started = time.monotonic()
        try:
            r.deliver(config, card)
        except Exception as error:
            code, reason, safe = diagnose(error)
            status = FAILED
            if (safe and opts["retry"] and opts["archive"] and config["enabled"] and
                    source != "手动补发" and retries < len(opts["intervals"])):
                status = RETRY
                due = at + opts["intervals"][retries]*60 + int(time.monotonic()-began)
    elapsed = round((time.monotonic()-started)*1000)
    with m.db() as c:
        c.execute("UPDATE daily_attempts SET status=?,code=?,reason=?,elapsed=? WHERE seq=?",
                  (status, code, reason, elapsed, seq))
        c.execute("UPDATE daily_reports SET due=? WHERE day=?", (due, day))
        c.execute("UPDATE deliveries SET status=? WHERE day=?", (status, day))
        notify(c, day, at, status, reason)
    m.record("daily-delivery", day, 200 if status == SENT else 502)
    return {"status": status, "code": code, "reason": reason}


def tick(now):
    at = int(now.timestamp())
    with m.db() as c:
        config = c.execute("SELECT * FROM daily WHERE id=1").fetchone()
        opts = options(c, config)
        # Midnight must not erase yesterday's reservation while it is still
        # eligible for catch-up, even when retention is only one day.
        cutoff = ((now - timedelta(minutes=30)).date() - timedelta(days=opts["keepDays"]-1)).isoformat()
        if c.execute("SELECT 1 FROM deliveries WHERE day<? LIMIT 1", (cutoff,)).fetchone():
            for table in ("daily_attempts", "daily_reports", "deliveries"):
                c.execute("DELETE FROM " + table + " WHERE day<? AND day NOT IN "
                          "(SELECT day FROM daily_reports WHERE due>0)", (cutoff,))
        if not config or not config["enabled"]:
            return
        details = r.include_details(c)
        hour, minute = map(int, opts["sendAt"].split(":"))
        scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if now < scheduled:
            scheduled -= timedelta(days=1)
        day = scheduled.date().isoformat()
        late = (now-scheduled).total_seconds()
        missing = (late < 60 or (late <= 1800 and config["changed"] <= scheduled.timestamp())) and not (
            c.execute("SELECT 1 FROM deliveries WHERE day=?", (day,)).fetchone())
        retry = c.execute(SELECT + " WHERE r.due>0 AND r.due<=? ORDER BY r.due LIMIT 1", (at,)).fetchone()
        if retry and (not compatible(retry, config, details) or not retry["card"] or
                      not opts["retry"] or at-retry["due"] > 1800):
            c.execute("UPDATE daily_reports SET due=0 WHERE day=?", (retry["day"],))
            c.execute("UPDATE deliveries SET status=? WHERE day=?", (CANCEL, retry["day"]))
            retry = None
    if retry:
        attempt(retry["day"], now, "自动重试", config, opts, details,
                json.loads(retry["card"]), retry["retries"]+1)
    if missing:
        attempt(day, now, "定时" if late < 60 else "漏发补查", config, opts, details)


def valid_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise gw.Problem("日报日期无效")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise gw.Problem("日报日期无效") from None


def summary(row):
    return dict(day=row["day"], at=row["at"], status=row["status"], archived=bool(row["card"]),
                attempts=row["attempts"] or None,
                due=row["due"] or 0)


def history(c, args, now):
    start, end = args.get("from"), args.get("to")
    if start:
        valid_day(start)
    if end:
        valid_day(end)
    if start and end and start > end:
        raise gw.Problem("开始时间不能晚于结束时间")
    status = args.get("status", "")
    offset = m.number(args.get("offset", 0), True)
    if status not in ("", "sent", "issue", "retry", "stats") or offset > 1000000:
        raise gw.Problem("日报筛选条件无效")
    cutoff = (now.date() - timedelta(days=29)).isoformat()
    total, sent = c.execute("SELECT count(*),count(CASE WHEN status=? THEN 1 END) FROM deliveries WHERE day>=?",
                            (SENT, cutoff)).fetchone()
    sql = " WHERE d.day BETWEEN ? AND ?"
    params = [start or "0001-01-01", end or "9999-12-31"]
    if status:
        sql += " AND d.status" + ("!=?" if status == "issue" else "=?")
        params.append({"retry": RETRY, "stats": STATS}.get(status, SENT))
    count = c.execute("SELECT count(*) FROM deliveries d" + sql, params).fetchone()[0]
    rows = c.execute(SELECT + sql + " ORDER BY d.day DESC LIMIT 25 OFFSET ?", [*params, offset])
    return dict(total=count, recent=dict(total=total, sent=sent), rows=[summary(row) for row in rows])


def dispatch(op, args):
    with r.daily_lock:
        now = datetime.now(r.BEIJING)
        with m.db() as c:
            if op == "daily-history":
                return history(c, args, now)
            config = c.execute("SELECT * FROM daily WHERE id=1").fetchone()
            opts = options(c, config)
            details = r.include_details(c)
            if op != "daily-test":
                day = args.get("day")
                valid_day(day)
                row = c.execute(SELECT + " WHERE d.day=?", (day,)).fetchone()
                if not row:
                    raise gw.Problem("找不到日报", 404)
                attempts = [dict(a) for a in c.execute(
                    "SELECT at,source,status,code,reason,elapsed FROM daily_attempts WHERE day=? ORDER BY seq DESC", (day,))]
                same = compatible(row, config, details) and not row["due"]
                resend = bool(same and row["card"])
                regenerate = bool(same and row["status"] == STATS and 0 <= now.timestamp()-row["at"] <= 1800)
                if op == "daily-detail":
                    return dict(summary(row), card=json.loads(row["card"]) if row["card"] else None,
                                log=attempts, canResend=resend, canRegenerate=regenerate, revision=opts["revision"])
        if not config or args.get("revision") != opts["revision"] or args.get("confirm") is not True:
            raise gw.Problem("请确认已保存的机器人和发送范围", 409)
        if op == "daily-test":
            try:
                r.deliver(config, "Magpie · 飞书日报连接测试")
            except Exception as error:
                code, reason, _ = diagnose(error)
                raise gw.Problem(reason + " · " + code, 502) from None
            return {"status": SENT}
        if (type(args.get("attempts")) is not int or args["attempts"] != row["attempts"] or
                not ((op == "daily-resend" and resend) or (op == "daily-regenerate" and regenerate))):
            raise gw.Problem("原文不可用或发送条件已变化，请刷新", 409)
        source = "手动补发" if resend else "重新生成"
        result = attempt(day, now, source, config, opts, bool(row["details"]),
                         json.loads(row["card"]) if resend else None)
        if result["status"] != SENT:
            raise gw.Problem(result["reason"] + " · " + result["code"], 502)
        return result
