"""Console identities. Magpie gateway credentials never authenticate a browser."""
from datetime import datetime, timedelta
import admin_password
import hmac
import os
import re
import secrets
import time

import gateway as gw
import management as m
import pools

ROOT = {"id": "", "role": "admin", "name": m.BUILTIN_NAME, "revision": ""}
DENIED = "无权访问此功能"


def digest(password, salt):
    if not isinstance(password, str) or len(password) > 256:
        raise gw.Problem("密码格式不正确")
    return admin_password.derive(password, salt)


def configure(args, *, password_only=False):
    with m.MUTEX:
        result = _configure(args, password_only)
        if not password_only:
            with m.db() as c:
                linked = c.execute("""SELECT 1 FROM group_keys g JOIN ownership o
                                      ON o.key_id=g.kid WHERE o.user_id=?""", (args["id"],)).fetchone()
            if linked:
                m.sync()
                if m.last_error:
                    result["warning"] = "登录权限已保存，组密钥同步异常，请核对网关开关"
        return result


def _configure(args, password_only):
    uid, role = args["id"], args["role"]
    if role not in ("admin", "user", "group_admin", "disabled"):
        raise gw.Problem("请选择有效的角色")
    with m.MUTEX, m.db() as c:
        if not c.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
            raise gw.Problem("用户不存在")
        if not password_only:
            gids = args.get("managedGroups", [])
            if role == "group_admin":
                if not isinstance(gids, list) or not gids or any(
                    not isinstance(gid, str) or not gid.strip() for gid in gids
                ):
                    raise gw.Problem("请至少选择一个有效账号组")
                available = {g["id"] for g in gw.groups("groups", {})}
                if not set(gids) <= available:
                    raise gw.Problem("所选账号组已失效，请刷新", 409)
            elif gids:
                raise gw.Problem("只有组管理员可以指定管理组")
            c.execute("DELETE FROM managed_groups WHERE uid=?", (uid,))
            if role == "group_admin":
                c.executemany("INSERT INTO managed_groups VALUES(?,?)",
                              [(uid, gid) for gid in sorted(set(gids))])
        if role == "disabled":
            c.execute("DELETE FROM logins WHERE uid=?", (uid,))
            return {}
        old = c.execute("SELECT salt,hash FROM logins WHERE uid=?", (uid,)).fetchone()
        password = args.get("password", "")
        if password or not old:
            if not isinstance(password, str) or len(password.strip()) < 12:
                raise gw.Problem("请设置至少 12 位的登录密码")
            salt = secrets.token_bytes(16)
            hashed = digest(password, salt)
        else:
            salt, hashed = old
        c.execute("INSERT OR REPLACE INTO logins(uid,role,salt,hash,revision) VALUES(?,?,?,?,?)",
                  (uid, role, salt, hashed, secrets.token_hex(16)))
    return {}


def verify(name, password):
    if not name:
        return None
    if name.casefold() == m.BUILTIN_NAME:
        if admin_password.matches(password, os.environ["PASSWORD_HASH"]):
            return ROOT
        return None
    with m.db() as c:
        r = c.execute("""SELECT u.id,u.name,l.role,l.salt,l.hash,l.revision FROM users u
                         JOIN logins l ON l.uid=u.id LEFT JOIN oidc_links b ON b.uid=u.id
                         WHERE u.name=? AND u.enabled=1 AND COALESCE(b.password_disabled,0)=0""", (name,)).fetchone()
    candidate = digest(password, r["salt"] if r else bytes(16))
    if r and hmac.compare_digest(candidate, r["hash"]):
        return {k: r[k] for k in ROOT}
    return None


def validate(person):
    if person["id"]:
        with m.db() as c:
            valid = c.execute("""SELECT 1 FROM logins l JOIN users u ON l.uid=u.id
                                 WHERE u.id=? AND u.enabled=1 AND l.revision=? AND l.role=?""",
                              (person["id"], person["revision"], person["role"])).fetchone()
            if "ssoRevision" in person:
                rev = c.execute("SELECT revision FROM oidc_settings").fetchone()
                valid = valid and person["ssoRevision"] == (rev[0] if rev else "env")
        if not valid:
            raise gw.Problem("账号或权限已变更，请重新登录", 401)


def scoped_windows(period, starts):
    if period not in gw.PERIODS:
        raise gw.Problem("不支持的时间范围")
    now = time.time_ns()
    if period.startswith("last:"):
        earliest = now - int(period[5:-1]) * 3600_000_000_000
    else:
        days = {"today": 1, "7d": 7, "30d": 30}[period]
        midnight = datetime.fromtimestamp(now / 1e9).replace(hour=0, minute=0, second=0, microsecond=0)
        earliest = int((midnight - timedelta(days=days - 1)).timestamp()) * 10**9
    # The local Magpie instance and console share a host clock. Round the window down.
    return {kid: f"last:{(now - max(earliest, start)) // 1000000}ms"
            for kid, start in starts.items() if now - max(earliest, start) >= 1000000}


def personal_limit(rule):
    """Expose the holder's caps without upstream identities or free-form metadata."""
    if not isinstance(rule, dict):
        return {}
    safe = {k: v for k, v in gw.fields(rule, "hours days tokens cost usedPct").items()
            if type(v) in (int, float)}
    if rule.get("period") in ("hours", "days", "day", "week", "month", "total", "account"):
        safe["period"] = rule["period"]
    if isinstance(rule.get("cacheReads"), bool):
        safe["cacheReads"] = rule["cacheReads"]
    if rule.get("models"):
        safe["modelScoped"] = True
    return safe


def personal(person, args):
    uid = person["id"]
    if not uid or set(args) - {"period", "callerKey", "offset", "failed", "model"}:
        raise gw.Problem(DENIED, 403)
    starts = m.personal_starts(uid)
    checked, error = m.last_check, m.last_error
    profile = next((u for u in m.user_list()["users"] if u["id"] == uid), None)
    if not profile or not profile["enabled"]:
        raise gw.Problem("请重新登录", 401)
    owned = [k for k in m.key_list() if k.get("userId") == uid and not k.get("admin")
             and k["id"] != os.getenv("CONTROL_ID")]
    keys = [gw.fields(k, "id name masked off readOnly") for k in owned]
    names = {}
    def summary(refs, exclusive=False):
        if any(r.startswith("@") for r in refs) and not names:
            names.update({g["id"]:g["name"] for g in gw.groups("groups",{})})
        return scope_summary(refs, exclusive, names)
    counter_safe = checked and not error and m.private_counter_safe(uid,0)
    for row, key in zip(keys, owned):
        # Keep one entry per native rule so usedAll[i] still refers to the same cap.
        if key.get("limit"):
            row["limit"] = personal_limit(key["limit"])
        if key.get("moreLimits"):
            row["moreLimits"] = [personal_limit(rule) for rule in key["moreLimits"]]
        row["scope"] = summary(key.get("accounts") or [])
        if key.get("fixedGroup"):
            row["scope"] = "固定组 · " + summary(["@" + key["fixedGroup"]])
        if key.get("hold"):
            row["hold"] = "组配额暂停" if key["hold"].startswith("组配额") else "策略暂停"
        if counter_safe:
            row["counters"] = [gw.fields(v,"tokens cost reset") for v in key.get("usedAll") or []]
    ids = [k["id"] for k in keys]
    if args.get("callerKey") and args["callerKey"] not in ids:
        raise gw.Problem(DENIED, 403)
    if not 0 <= int(args.get("offset", 0)) <= 10000:
        raise gw.Problem("请缩小查询时间范围")
    if any(kid not in starts for kid in ids):
        raise gw.Problem("密钥归属已变更，请刷新", 409)
    for key in keys:
        key["since"] = starts[key["id"]] // 1000000
    windows = scoped_windows(args.get("period", "today"), starts)
    data = gw.usage(args, [kid for kid in ids if kid in windows], windows)
    allowed = {args["callerKey"]} if args.get("callerKey") else set(ids)
    # Exclude upstream identities, free-text searches, administrator notes and unrelated facets.
    if any(r.get("callerKeyId") not in allowed for r in data["rows"]):
        raise gw.Problem("网关返回的记录范围不一致", 502)
    for row in data["rows"]:
        # Python 3.10 accepts microseconds but not Go's variable-width nanoseconds.
        stamp = re.sub(r"\.(\d+)", lambda match: "." + match[1][:6].ljust(6, "0"), row["t"])
        stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if stamp.timestamp() < starts[row["callerKeyId"]] / 1e9:
            raise gw.Problem("网关返回的记录早于密钥绑定时间", 502)
    data["rows"] = [gw.fields(r, "t model callerKeyId in out cache_read cache_write ms ttft_ms "
                              "status cost priced error reasoning") for r in data["rows"]]
    data["callerKey"] = [gw.fields(r, "id " + gw.STATS) for r in data["callerKey"] if r["id"] in allowed]
    data.pop("agent", None)
    validate(person)
    if starts != m.personal_starts(uid):
        raise gw.Problem("密钥归属已变更，请刷新", 409)
    # The policy snapshot and native counters can include a previous owner's usage.
    safe = gw.fields(profile, "name budgets")
    rule = profile.get("scope")
    safe["scope"] = summary(rule["refs"],rule["exclusive"]) if rule else "沿用各密钥权限"
    safe["used"] = {}
    safe["remaining"] = {}
    safe["recoverBy"] = {}
    if checked and not error:
        for window in profile["budgets"]:
            cutoff = (checked - m.WINDOWS[window] * 3600) * 10**9
            if m.private_counter_safe(uid, cutoff):
                safe["used"][window] = profile["used"].get(window, {})
                usage = safe["used"][window]
                safe["remaining"][window] = {k:max(0,v-usage.get(k,0)) for k,v in profile["budgets"][window].items()}
                if 0 in safe["remaining"][window].values():
                    safe["recoverBy"][window] = m.recoveries.get((uid,window), checked + m.WINDOWS[window]*3600)
    return {"keys": keys, "profile": safe, "usage": data}


def scope_summary(refs, exclusive, names):
    if exclusive:
        return "独享单订阅"
    if not refs:
        return "不限账号"
    parts = []
    groups = [r[1:] for r in refs if r.startswith("@")]
    if groups:
        parts.append("账号组 · " + "、".join(names.get(g,"已失效") for g in groups))
    if len(refs)>len(groups):
        parts.append("指定账号 %d 个" % (len(refs)-len(groups)))
    return " + ".join(parts)


def managed_subscription(row, number):
    """Only quota information, never raw gateway identifiers or operator notes."""
    def public_fields(obj, names):
        return {k: v for k, v in gw.fields(obj, names).items()
                if isinstance(v, (str, bool, int, float))}

    out = public_fields(row, "provider providerName plan on issue balance readAt until")
    user = str(row.get("user") or "").split("@")[0]
    masked = user[:2] + "***" + user[-1:] if len(user) > 4 else "***"
    out["name"] = f"订阅 {number:02d} · {masked}"
    out["windows"] = [public_fields(w, "name used remaining resetsAt")
                      for w in row.get("windows") or [] if isinstance(w, dict)]
    if isinstance(row.get("resets"), dict):
        out["resets"] = public_fields(row["resets"], "count until byWindow weekly fiveHour")
    return out


def managed_groups(person):
    if person.get("role") != "group_admin" or not person.get("id"):
        raise gw.Problem(DENIED, 403)
    validate(person)
    with m.db() as c:
        grants = {r[0] for r in c.execute("SELECT gid FROM managed_groups WHERE uid=?", (person["id"],))}
    if not grants:
        raise gw.Problem(DENIED, 403)

    # Fetch cached quotas first. Resolve current membership last, and recheck
    # the login revision so a grant revoked during I/O cannot return old data.
    subs = gw.gateway("subscriptions", {})
    groups = gw.groups("groups", {})
    budgets = pools.limits()
    selected = [g for g in groups if g.get("id") in grants]
    pins = {p for g in selected for p in g.get("accounts") or [] if p}
    members = {}
    for row in subs:
        pin = row.get("pin")
        if pin in pins and pin not in members:
            members[pin] = managed_subscription(row, len(members) + 1)
    result = []
    for group in selected:
        accounts = list(dict.fromkeys(group.get("accounts") or []))
        result.append(dict(id=group["id"], name=group["name"], members=len(accounts), budgets=budgets.get(group["id"], {}),
                           subscriptions=[members[p] for p in accounts if p in members]))
    validate(person)
    return dict(groups=result, missing=len(grants - {g["id"] for g in selected}),
                subscriptions=len(members))
