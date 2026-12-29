"""Node-local ownership, audit trail and shared rolling budgets."""
from contextlib import contextmanager
from pathlib import Path
from decimal import Decimal, InvalidOperation
import json
import math
import os
import re
import secrets
import sqlite3
import threading
import time

import gateway as gw
import scopes
import pools

BUILTIN_NAME = "madmin"
WINDOWS = {"5h": 5, "24h": 24, "7d": 168}
MUTEX = threading.RLock()
DB = Path(os.getenv("STATE_DIRECTORY", ".")) / "management.db"
last_check = 0
last_error = ""
totals = {}
recoveries = {}


@contextmanager
def db():
    connection = sqlite3.connect(DB, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS pool_limits(gid TEXT PRIMARY KEY, budgets TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS oidc_settings(
          id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL, secret BLOB, revision TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS oidc_links(
          uid TEXT PRIMARY KEY, subject TEXT UNIQUE, email TEXT UNIQUE, password_disabled INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS oidc_blocked(identity TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS factors(uid TEXT PRIMARY KEY, secret TEXT NOT NULL, last INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS users(
          id TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, note TEXT,
          enabled INTEGER NOT NULL, budgets TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS logins(
          uid TEXT PRIMARY KEY, role TEXT NOT NULL, salt BLOB NOT NULL,
          hash BLOB NOT NULL, revision TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS managed_groups(
          uid TEXT NOT NULL, gid TEXT NOT NULL, PRIMARY KEY(uid, gid));
        CREATE INDEX IF NOT EXISTS managed_groups_gid ON managed_groups(gid);
        CREATE TABLE IF NOT EXISTS user_created(uid TEXT PRIMARY KEY, at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS daily(
          id INTEGER PRIMARY KEY CHECK(id=1), hook TEXT, secret TEXT, enabled INTEGER, changed INTEGER);
        CREATE TABLE IF NOT EXISTS daily_name(
          id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS daily_details(id INTEGER PRIMARY KEY CHECK(id=1));
        CREATE TABLE IF NOT EXISTS deliveries(day TEXT PRIMARY KEY, at INTEGER, status TEXT);
        CREATE TABLE IF NOT EXISTS daily_options(
          id INTEGER PRIMARY KEY CHECK(id=1), body TEXT, revision TEXT);
        CREATE TABLE IF NOT EXISTS daily_reports(
          day TEXT PRIMARY KEY, destination TEXT, details INTEGER, card TEXT,
          due INTEGER DEFAULT 0, retries INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS daily_attempts(
          seq INTEGER PRIMARY KEY, day TEXT, at INTEGER, source TEXT, status TEXT,
          code TEXT, reason TEXT, elapsed INTEGER);
        CREATE INDEX IF NOT EXISTS attempts_day ON daily_attempts(day,seq);
        CREATE TABLE IF NOT EXISTS ownership(
          key_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, key_name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS personal_since(
          key_id TEXT PRIMARY KEY, uid TEXT NOT NULL, since_ns INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS issued_keys(key_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS retired_keys(key_id TEXT PRIMARY KEY);
        CREATE TRIGGER IF NOT EXISTS owner_fixed BEFORE UPDATE OF user_id,key_id ON ownership
        BEGIN SELECT RAISE(ABORT, 'fixed key owner'); END;
        CREATE TRIGGER IF NOT EXISTS owner_no_replace BEFORE INSERT ON ownership
        WHEN EXISTS(SELECT 1 FROM ownership WHERE key_id=NEW.key_id)
        BEGIN SELECT RAISE(ABORT, 'fixed key owner'); END;
        CREATE TRIGGER IF NOT EXISTS owner_no_delete BEFORE DELETE ON ownership
        BEGIN SELECT RAISE(ABORT, 'fixed key owner'); END;
        CREATE TABLE IF NOT EXISTS holds(key_id TEXT PRIMARY KEY, reason TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS resets(pin TEXT PRIMARY KEY, stamp TEXT, at INTEGER);
        CREATE TABLE IF NOT EXISTS audit(
          seq INTEGER PRIMARY KEY, at INTEGER, actor TEXT, ip TEXT, node TEXT,
          action TEXT, target TEXT, status INTEGER);
        CREATE INDEX IF NOT EXISTS audit_time ON audit(at);
        """)
        scopes.initialize(c)
        # A pre-upgrade binding has no reliable start date.
        c.execute("""INSERT OR IGNORE INTO personal_since(key_id,uid,since_ns)
                     SELECT key_id,user_id,? FROM ownership""", (time.time_ns(),))


READS = scopes.READS | {"alerts", "me", "personal", "dashboard", "daily", "daily-history", "daily-detail", "preview-daily", "nodes", "keys", "users", "info", "usage", "history", "subscriptions",
         "concurrency", "latest", "audit", "providers", "groups", "routes", "catalog",
         "check-signin", "subscription-stats"}


def record(op, target="", status=200, actor="system", ip="", node="local"):
    with db() as c:
        cur = c.execute("INSERT INTO audit(at,actor,ip,node,action,target,status) VALUES(?,?,?,?,?,?,?)",
                        (int(time.time()), actor, ip[:64], node[:64], op[:64], str(target)[:160], status))
        if cur.lastrowid % 100 == 0:
            c.execute("DELETE FROM audit WHERE seq<=?", (cur.lastrowid - 20000,))


def audit(args):
    conditions, params = [], []
    if args.get("batchId"):
        if not re.fullmatch("[0-9a-f]{16,32}", args["batchId"]):
            raise gw.Problem("批次 ID 无效")
        conditions.append("action IN ('batch','scope-change','scope-save') AND instr(target,?)=1")
        params.append(args["batchId"] + " ")
    for field in ("action", "actor", "ip", "status"):
        if args.get(field):
            conditions.append(field + "=?")
            params.append(args[field])
    for field, clause in (("from", "at>=?"), ("to", "at<=?")):
        if args.get(field):
            conditions.append(clause)
            params.append(int(args[field]))
    if args.get("q"):
        conditions.append("instr(lower(actor||' '||action||' '||target||' '||ip||' '||node),lower(?))>0")
        params.append(args["q"])
    if args.get("failed") == "1":
        conditions.append("status>=400")
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    with db() as c:
        total = c.execute("SELECT count(*) FROM audit" + where, params).fetchone()[0]
        rows = c.execute("SELECT * FROM audit" + where + " ORDER BY seq DESC LIMIT 25 OFFSET ?",
                         [*params, max(0, int(args.get("offset", 0)))])
        return {"total": total, "batchFilter": True, "rows": [dict(row) for row in rows]}


def directory():
    with db() as c:
        users = {row["id"]: {**dict(row), "budgets": json.loads(row["budgets"])}
                 for row in c.execute("SELECT * FROM users ORDER BY name")}
        owners = {row["key_id"]: dict(row) for row in c.execute("SELECT * FROM ownership")}
        holds = dict(c.execute("SELECT key_id, reason FROM holds"))
    return users, owners, holds


def owner_id(owners, key):
    return owners.get(key, {}).get("user_id", "")


def key_list():
    users, owners, holds = directory()
    rows = gw.keys()
    rules, overrides = scopes.state()
    issues = scopes.errors()
    fixed = scopes.fixed_groups()
    for k in rows:
        if k["id"] in fixed:
            k["fixedGroup"] = fixed[k["id"]]
        if k["id"] == os.getenv("CONTROL_ID"):
            k["admin"] = True
        uid = owner_id(owners, k["id"])
        if uid in rules:
            k.update(scope=rules[uid], ownAccounts=overrides.get(k["id"], []))
        if k["id"] in issues:
            k["scopeError"] = issues[k["id"]]
        k.update(userId=uid, userName=users.get(uid, {}).get("name"), hold=holds.get(k["id"]))
    return rows


def user_list():
    users, owners, holds = directory()
    with db() as c:
        retired = {r[0] for r in c.execute("SELECT key_id FROM retired_keys")}
        roles = dict(c.execute("SELECT uid,role FROM logins"))
        managed = {}
        for uid, gid in c.execute("SELECT uid,gid FROM managed_groups ORDER BY uid,gid"):
            managed.setdefault(uid, []).append(gid)
    snapshot = totals
    rules, _ = scopes.state()
    for uid, user in users.items():
        ids = [k for k in owners if owner_id(owners, k) == uid and k not in retired]
        user["managedGroups"] = managed.get(uid, [])
        user.update(scope=rules.get(uid),role=roles.get(uid, "disabled"), keys=ids, used=snapshot.get(uid, {}), holds=[k for k in ids if k in holds])
    return {"users": list(users.values()), "scopeErrors":scopes.errors(), "scopeSupport":True, "groupAdminSupport":True, "checked": last_check, "error": last_error}


def number(value, integer=False):
    n = float(value or 0)
    if not math.isfinite(n) or not 0 <= n <= 10**15 or (integer and not n.is_integer()):
        raise gw.Problem("请输入有效的非负限额，次数和 Token 须为整数")
    return int(n) if integer else n


def budget(args):
    limits = {key: number(args.get(key), key != "cost") for key in ("tokens", "cost", "calls")}
    return {k: v for k, v in limits.items() if v}


def change_user(op, args):
    uid = args.get("id", "")
    users, owners, _ = directory()
    if op != "create-user" and uid not in users:
        raise gw.Problem("用户不存在")
    with db() as c:
        if op in ("create-user", "edit-user"):
            name = gw.label(args["name"])
            if name.casefold() == BUILTIN_NAME:
                raise gw.Problem("madmin 为内置管理员保留名，请使用其他用户名", 409)
            note = args.get("note", "").strip()[:200]
            try:
                if op == "create-user":
                    uid = secrets.token_hex(8)
                    c.execute("INSERT INTO user_created VALUES(?,?)", (uid, int(time.time())))
                    c.execute("INSERT INTO users(id,name,note,enabled) VALUES(?,?,?,1)", (uid, name, note))
                else:
                    c.execute("UPDATE users SET name=?,note=? WHERE id=?", (name, note, uid))
            except sqlite3.IntegrityError:
                raise gw.Problem("用户名已存在") from None
        elif op == "delete-user":
            owned = {k for k in owners if owner_id(owners, k) == uid}
            if owned and any(k["id"] in owned for k in gw.keys()):
                raise gw.Problem("此用户仍有网关密钥，请停用用户或先删除其密钥", 409)
            if c.execute("SELECT 1 FROM scope_users WHERE uid=?", (uid,)).fetchone():
                raise gw.Problem("请先解除此用户的订阅授权",409)
            c.execute("DELETE FROM managed_groups WHERE uid=?", (uid,))
            import oidc
            oidc.remove_user(c, uid)
            c.execute("DELETE FROM factors WHERE uid=?", (uid,))
            c.execute("DELETE FROM users WHERE id=?", (uid,))
            c.execute("DELETE FROM logins WHERE uid=?", (uid,))
            c.execute("DELETE FROM user_created WHERE uid=?", (uid,))
        elif op in ("enable-user", "disable-user"):
            c.execute("UPDATE users SET enabled=? WHERE id=?", (op == "enable-user", uid))
        elif op == "user-limit":
            window = args["window"]
            if window not in WINDOWS:
                raise gw.Problem("不支持的限额周期")
            limits = users[uid]["budgets"]
            rule = budget(args)
            if rule:
                limits[window] = rule
            else:
                limits.pop(window, None)
            c.execute("UPDATE users SET budgets=? WHERE id=?", (json.dumps(limits), uid))
        if op in ("edit-user", "disable-user", "enable-user"):
            c.execute("UPDATE logins SET revision=? WHERE uid=?", (secrets.token_hex(16), uid))
    return {"id": uid}


def bind(k, uid, *, issued=False, original=None, fixed_group=None):
    """Claim once. Keep the original identity for metering after revocation."""
    check_key(k)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not uid or not c.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
            raise gw.Problem("请选择所属用户，密钥不能解绑")
        kid = k["id"]
        previous = c.execute("SELECT user_id FROM ownership WHERE key_id=?", (kid,)).fetchone()
        if previous:
            if previous[0] == uid and not issued:
                return
            raise gw.Problem("此密钥已固定归属，不能改绑。请为其他用户新建密钥", 409)
        c.execute("INSERT INTO ownership VALUES(?,?,?)", (kid, uid, k["name"]))
        c.execute("INSERT INTO personal_since VALUES(?,?,?)", (kid, uid, time.time_ns()))
        if original is not None:
            c.execute("INSERT INTO scope_keys VALUES(?,?)", (kid,json.dumps(original)))
        if issued:
            c.execute("INSERT INTO issued_keys VALUES(?)", (kid,))
        if fixed_group is not None:
            c.execute("INSERT INTO group_keys VALUES(?,?)", (kid, fixed_group))
            c.execute("INSERT INTO holds VALUES(?,?)", (kid, scopes.HOLD))


def private_counter_safe(uid, cutoff):
    with db() as c:
        return not c.execute("""SELECT 1 FROM ownership o
            LEFT JOIN personal_since s ON o.key_id=s.key_id AND o.user_id=s.uid
            LEFT JOIN issued_keys i ON i.key_id=o.key_id
            WHERE o.user_id=? AND i.key_id IS NULL AND (s.since_ns IS NULL OR s.since_ns>?) LIMIT 1""",
            (uid, cutoff)).fetchone()


def personal_starts(uid):
    with db() as c:
        return dict(c.execute("""SELECT o.key_id, s.since_ns FROM ownership o
                                 JOIN personal_since s ON s.key_id=o.key_id AND s.uid=o.user_id
                                 WHERE o.user_id=?""", (uid,)))


def check_key(k):
    if not k or k.get("admin") or k.get("id") == os.getenv("CONTROL_ID"):
        raise gw.Problem("无法修改管理密钥或失效密钥")


def key_limits(key):
    return ([key["limit"]] if key.get("limit") else []) + (key.get("moreLimits") or [])


def simple_limit(rule):
    # Unknown fields can narrow the rule. Never replace them with a whole-key cap.
    known = {"period", "hours", "days", "cost", "tokens", "cacheReads", "since"}
    return (rule.keys() <= known and
            ((rule.get("period") == "hours" and rule.get("hours") in (5, 24))
             or (rule.get("period") == "days" and rule.get("days") == 7)))


def key_cost(value):
    if value is None or value == "":
        return 0
    try:
        cost = Decimal(str(value))
        if (cost.is_finite() and 0 <= cost <= 10**15 and
                cost == cost.quantize(Decimal("0.0001")) and Decimal(str(float(cost))) == cost):
            return float(cost)
    except InvalidOperation:
        pass
    raise gw.Problem("密钥费用须为非负数，最小正数为 0.0001 美元，最多四位小数")


def confirm_limit(kid, index, wanted):
    message = "已提交，未能确认密钥限额，请刷新核对后再操作"
    try:
        key = next(k for k in gw.keys() if k["id"] == kid)
        actual = key_limits(key)[index]
        if (simple_limit(actual) and actual["period"] == wanted["period"] and
                all(actual.get(k, 0) == wanted.get(k, 0)
                    for k in ("hours", "days", "tokens", "cost", "cacheReads"))):
            return
    except (gw.Problem, StopIteration, IndexError, KeyError, TypeError, AttributeError):
        raise gw.Problem(message, 502) from None
    raise gw.Problem(message, 409)


def key_action(op, args):
    uid = args.get("userId", "")
    users, owners, holds = directory()
    if op in ("assign-key", "add-key") and (not uid or uid not in users):
        raise gw.Problem("请选择所属用户，密钥不能解绑")
    if op not in ("assign-key", "add-key") and "userId" in args:
        raise gw.Problem("密钥归属不可修改", 409)
    if op == "add-key":
        scopes.check_issue(uid)
        res = gw.api("admin/gateway-keys/add-key", {"name": gw.label(args["name"]),
                                                   "readOnly": args.get("readOnly") is True})
        key = res["keys"][-1]
        try:
            bind(key, uid, issued=True, original=scopes.prepare_bind(key,uid,True))
        except Exception:
            gw.api("admin/gateway-keys/remove-key", {"key": key["id"]})
            raise
        return {"secret": res["secret"], "id": key["id"]}
    kid = args["id"]
    k = next((row for row in gw.keys() if row["id"] == kid), None)
    check_key(k)
    if op == "assign-key":
        bind(k, uid, original=None if kid in owners else scopes.prepare_bind(k,uid,False))
        return {}
    owner = owner_id(owners, kid)
    if op == "on-key" and (kid in holds or reason(users.get(owner, {}), totals.get(owner, {}))):
        raise gw.Problem("该密钥处于用户管控中，请调整用户状态或限额")
    if op in {"models-key", "accounts-key", "mcp-key", "concurrency-key", "sessions-key", "quotas-key", "access-key"}:
        scopes.require_independent(k)
    if scopes.edit_key(k,owner,op,args):
        return {}
    body = {"key": kid}
    if op == "rename-key":
        body["name"] = gw.label(args["name"])
    if op in ("limit-key", "reset-limit-key"):
        body["index"] = int(args["index"])
        limits = key_limits(k)
        if not 0 <= body["index"] < len(limits) + int(op == "limit-key" and not args.get("remove")):
            raise gw.Problem("限额索引无效")
        if limits != args.get("expected"):
            raise gw.Problem("限额已变更，请刷新后重试", 409)
        if op == "limit-key" and k.get("group"):
            raise gw.Problem("原生密钥组共享限额设置，请在 Magpie 管理", 409)
        if op == "limit-key" and not args.get("remove"):
            if body["index"] < len(limits) and not simple_limit(limits[body["index"]]):
                raise gw.Problem("高级限额请在 Magpie 编辑", 409)
            window = args["window"]
            rule = budget({"tokens": args.get("tokens"), "cost": key_cost(args.get("cost"))})
            if window not in WINDOWS or not rule:
                raise gw.Problem("请选择周期，至少填写一项正数限额")
            body["limit"] = {**rule, "cacheReads": args.get("cacheReads") is True,
                             **({"period": "days", "days": 7} if window == "7d" else
                                {"period": "hours", "hours": WINDOWS[window]})}
    if op in ("models-key", "accounts-key", "mcp-key"):
        body[op.split("-")[0]] = gw.strings(args["values"])
    if op in ("access-key", "quotas-key"):
        body["readOnly" if op == "access-key" else "quotas"] = args["enabled"] is True
    if op in ("concurrency-key", "sessions-key"):
        body["maxConcurrency" if op == "concurrency-key" else "maxSessions"] = number(args["limit"], True)
        if op == "concurrency-key":
            body["noQueue"] = args.get("noQueue") is True
    result = gw.api("admin/gateway-keys/" + op, body)
    if op == "limit-key" and "limit" in body:
        confirm_limit(kid, body["index"], body["limit"])
    if op == "remove-key" and kid in scopes.fixed_groups() and any(row["id"] == kid for row in gw.keys()):
        raise gw.Problem("网关未确认删除，已保留固定组限制，请刷新后核对", 502)
    if op in ("off-key", "remove-key"):
        with db() as c:
            c.execute("DELETE FROM holds WHERE key_id=?", (kid,))
            if op == "remove-key" and kid in owners:
                c.execute("DELETE FROM scope_keys WHERE kid=?", (kid,))
                c.execute("DELETE FROM group_keys WHERE kid=?", (kid,))
                c.execute("INSERT OR IGNORE INTO retired_keys VALUES(?)", (kid,))
    return gw.fields(result, "secret")


def estimate_expiry(series, owners, uid, usage, rule, window, now):
    # Bucket end gives a conservative estimate. Unknown counters use a full window.
    from datetime import datetime
    seconds = WINDOWS[window] * 3600
    needed = {k:usage.get(k,0)-limit for k,limit in rule.items() if usage.get(k,0)>=limit}
    if not needed:
        return None
    for point, after in zip(series,series[1:]):
        split = (point.get("by") or {}).get("callerKey") or {}
        if not isinstance(split,dict):
            break
        for kid, value in split.items():
            if owner_id(owners,kid) != uid or not isinstance(value,dict):
                continue
            for k in needed:
                amount = value.get(k)
                if k=="tokens" and "input" in value:
                    amount = sum(value.get(f,0) for f in ("input","output","cache_write"))
                if isinstance(amount,(int,float)) and amount>0:
                    needed[k] -= amount
        if all(v<0 for v in needed.values()):
            try:
                end = datetime.fromisoformat(after["time"].replace("Z","+00:00"))
                if end.tzinfo and now-seconds < end.timestamp() <= now:
                    return int(end.timestamp())+seconds
            except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
                pass
            break
    return now+seconds


def measure(users, owners, estimates=None):
    snapshot = {}
    for window, hours in WINDOWS.items():
        if not any(window in user["budgets"] for user in users.values()):
            continue
        data = gw.api(f"usage/requests?period=last:{hours}h&limit=1")
        for uid, user in users.items():
            if window in user["budgets"]:
                snapshot.setdefault(uid, {})[window] = {"calls":0, "tokens":0, "cost":0}
        for row in data["by"].get("callerKey") or []:
            uid = owner_id(owners, row["id"])
            if uid not in users or window not in users[uid]["budgets"]:
                continue
            used = snapshot[uid][window]
            used["tokens"] += sum(row.get(k, 0) for k in ("input", "output", "cache_write"))
            used["cost"] += row.get("cost", 0)
            used["calls"] += row.get("calls", 0)
        if estimates is not None:
            now = int(time.time())
            for uid, counters in snapshot.items():
                if window in counters:
                    estimate = estimate_expiry(data.get("series") or [],owners,uid,counters[window],
                                               users[uid]["budgets"][window],window,now)
                    if estimate:
                        estimates[(uid,window)] = estimate
    return snapshot


def reason(user, used):
    if not user.get("enabled", True):
        return "用户已停用"
    for window, rule in user.get("budgets", {}).items():
        if any(used.get(window, {}).get(metric, 0) >= limit for metric, limit in rule.items()):
            return window.upper() + " 已达限额"
    return ""


def reconcile():
    global totals, last_check, last_error, recoveries
    blocked = scopes.guard()
    users, owners, holds = directory()
    if not holds and not blocked and not pools.limits() and not any(not u["enabled"] or u["budgets"] for u in users.values()):
        totals, last_error, recoveries = {}, "", {}
        return
    estimates = {}
    incomplete = False
    try:
        snapshot = measure(users, owners, estimates)
    except (gw.Problem, OSError, ValueError, KeyError, TypeError, AttributeError):
        incomplete, snapshot, estimates = True, {}, {}
    keys = {k["id"]: k for k in gw.keys()}
    try:
        group_holds = pools.monitor(keys)
    except (gw.Problem, OSError, ValueError, KeyError, TypeError, AttributeError):
        incomplete, group_holds = True, {}
    for kid in holds.keys() - keys.keys():
        with db() as c:
            c.execute("DELETE FROM holds WHERE key_id=?", (kid,))
    failed = False
    for kid, key in keys.items():
        if key.get("admin") or kid == os.getenv("CONTROL_ID"):
            continue
        uid = owner_id(owners, kid)
        why = group_holds.get(kid) or reason(users.get(uid, {}), snapshot.get(uid, {}))
        if kid in blocked:
            why = scopes.REVOKED if blocked[kid] == scopes.REVOKED else "授权异常"
        # Apply known restrictions immediately, but never release a hold on incomplete data.
        if incomplete and not why:
            why = holds.get(kid)
        if why and not key.get("off"):
            with db() as c:
                c.execute("INSERT OR REPLACE INTO holds VALUES(?,?)", (kid, why))
            try:
                gw.api("admin/gateway-keys/off-key", {"key": kid})
            except gw.Problem:
                failed = True
                continue
            record("auto-pause", kid + " · " + why)
        elif why and kid in holds and holds[kid] != why:
            with db() as c:
                c.execute("UPDATE holds SET reason=? WHERE key_id=?", (why, kid))
        elif not why and kid in holds:
            if key.get("off"):
                try:
                    gw.api("admin/gateway-keys/on-key", {"key": kid})
                except gw.Problem:
                    failed = True
                    continue
                record("auto-resume", kid)
            with db() as c:
                c.execute("DELETE FROM holds WHERE key_id=?", (kid,))
    if failed:
        raise gw.Problem("部分密钥同步失败", 502)
    if incomplete:
        raise gw.Problem("配额统计暂不可用，保留现有管控", 502)
    totals, last_check, last_error, recoveries = snapshot, int(time.time()), "", estimates


def sync():
    global last_error
    try:
        reconcile()
    except (gw.Problem, OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        if not last_error:
            try:
                record("policy-error", type(exc).__name__, 502)
            except sqlite3.Error:
                pass
        last_error = "策略同步失败，15 秒后重试"


def monitor():
    while True:
        with MUTEX:
            sync()
        time.sleep(15)


USER_OPS = {"create-user", "edit-user", "delete-user", "enable-user", "disable-user", "user-limit"}
KEY_OPS = {"add-key", "assign-key", "on-key", "off-key", "rename-key", "remove-key", "rotate-key",
           "limit-key", "reset-limit-key", "models-key", "accounts-key", "concurrency-key",
           "sessions-key", "access-key", "mcp-key", "quotas-key"}


def dispatch(op, args):
    if op == "pool-limit":
        return pools.save(args)
    if op == "pools":
        return pools.view()
    if op in scopes.READS | scopes.WRITES:
        return scopes.dispatch(op,args)
    if op in ("save-group","remove-group"):
        return scopes.group_change(op,args)
    if op == "up-remove":
        with MUTEX:
            scopes.check_remove(args["id"] + "/" + args["ref"])
            return gw.gateway(op, args)
    if op == "users":
        return user_list()
    if op == "audit":
        return audit(args)
    if op == "keys":
        return key_list()
    if op == "usage":
        users, owners, _ = directory()
        uid = args.get("userId")
        if uid and uid not in users:
            raise gw.Problem("用户不存在")
        ids = [k for k in owners if owner_id(owners, k) == uid] if uid else None
        data = gw.usage(args, ids)
        for row in data["rows"]:
            row["userName"] = users.get(owner_id(owners, row.get("callerKeyId")), {}).get("name")
        return data
    if op in USER_OPS | KEY_OPS:
        with MUTEX:
            result = change_user(op, args) if op in USER_OPS else key_action(op, args)
            if op in USER_OPS or op in ("assign-key", "add-key", "remove-key", "on-key","models-key","accounts-key","rotate-key"):
                sync()
                if last_error:
                    result["warning"] = last_error
                elif scopes.errors():
                    result["warning"] = "存在授权异常，请核对密钥状态"
            return result
    if op == "codex-reset":
        # Claim before POST. A timeout can mean Magpie has already spent a credit.
        pin, stamp, now = args["pin"], args["stamp"], int(time.time())
        if args.get("confirm") != pin or not pin or not stamp:
            raise gw.Problem("请确认重置的账号")
        with MUTEX, db() as c:
            if c.execute("SELECT 1 FROM resets WHERE pin=? AND at>?",
                         (pin, now - 60)).fetchone():
                raise gw.Problem("已提交过重置，请刷新额度并稍后再试", 409)
            c.execute("INSERT OR REPLACE INTO resets VALUES(?,?,?)", (pin, stamp, now))
    return gw.gateway(op, args)


def managed_add_key(person, args):
    """Only a group administrator's local browser session may enter here."""
    import accounts

    if person.get("role") != "group_admin" or not person.get("id") or set(args) - {"name", "groupId"}:
        raise gw.Problem(accounts.DENIED, 403)
    uid = person["id"]
    if not isinstance(args.get("name"), str):
        raise gw.Problem("请输入密钥名称")
    name = gw.label(args["name"])
    with MUTEX:
        accounts.validate(person)
        with db() as c:
            grants = [r[0] for r in c.execute("SELECT gid FROM managed_groups WHERE uid=?", (uid,))]
        gid = args.get("groupId", grants[0] if len(grants) == 1 else None)
        if not gid or gid not in grants:
            raise gw.Problem("请选择本人管理的一个账号组", 403)
        refs = ["@" + gid]
        s = scopes.Snapshot()
        s.resolve(refs)
        # Validate the same model, exclusivity and personal scope constraints as
        # an administrator, without inheriting a potentially broader user scope.
        s.effective({"id": "", "accounts": refs}, uid, strict=True)
        base = refs if uid in s.rules else None
        response = gw.api("admin/gateway-keys/add-key", {"name": name, "readOnly": True})
        created = [k for k in response.get("keys", []) if k.get("id") and scopes.plain(k)
                   and k["id"] not in s.keys and k["id"] not in s.owners]
        if len(created) != 1 or created[0].get("name") != name:
            record("managed-key-cleanup", "无法辨认新密钥 · @" + gid, 502)
            raise gw.Problem("无法确认新密钥，请管理员核对网关后再试", 502)
        key = created[0]
        kid = key["id"]
        bound = False
        try:
            if not key.get("readOnly") or not response.get("secret"):
                raise gw.Problem("网关未确认只读创建", 502)
            gw.api("admin/gateway-keys/off-key", {"key": kid})
            row = scopes.write_accounts(kid, refs)
            check_key(row)
            if not row.get("off") or row.get("accounts") != refs:
                raise gw.Problem("网关未确认密钥暂停和组限制", 502)
            gw.api("admin/gateway-keys/access-key", {"key": kid, "readOnly": False})
            bind(key, uid, issued=True, original=base, fixed_group=gid)
            bound = True
            # Only normal reconciliation can activate it, after all quotas pass.
            sync()
            actual = next((k for k in gw.keys() if k["id"] == kid), None)
            check_key(actual)
            _, owners, holds = directory()
            if (last_error or kid in scopes.errors() or actual.get("accounts") != refs
                    or actual.get("readOnly") or actual.get("quotas") or actual.get("models")
                    or owner_id(owners, kid) != uid or bool(actual.get("off")) != (kid in holds)):
                raise gw.Problem("密钥或配额同步未确认", 502)
            accounts.validate(person)
            return dict(id=kid, secret=response["secret"], groupId=gid, off=bool(actual.get("off")))
        except Exception as exc:
            # Never deliver a secret on partial writes. Keep an immutable owner
            # record if the binding already committed, even after cleanup.
            try:
                gw.api("admin/gateway-keys/remove-key", {"key": kid})
                if any(k["id"] == kid for k in gw.keys()):
                    raise gw.Problem("删除未确认")
                if bound:
                    with db() as c:
                        c.execute("DELETE FROM holds WHERE key_id=?", (kid,))
                        c.execute("DELETE FROM scope_keys WHERE kid=?", (kid,))
                        c.execute("DELETE FROM group_keys WHERE kid=?", (kid,))
                        c.execute("INSERT OR IGNORE INTO retired_keys VALUES(?)", (kid,))
            except Exception:
                try:
                    gw.api("admin/gateway-keys/off-key", {"key": kid})
                except Exception:
                    pass
                record("managed-key-cleanup", kid, 502)
                raise gw.Problem("创建未完成，清理未确认，请管理员核对网关密钥", 502) from None
            raise gw.Problem("创建未完成，已清理新密钥，请检查权限和策略同步", 502) from exc
