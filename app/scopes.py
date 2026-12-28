"""Node-local user grants. Magpie enforces the resulting account allowlists."""
import hashlib
import json
import os
import sqlite3
import time

import gateway as gw


ERRORS = (gw.Problem, ValueError, TypeError, KeyError, OSError, sqlite3.Error)
READS = {"scope-view", "scope-preview", "group-usage"}
WRITES = {"scope-save", "scope-sync"}
HOLD = "授权同步中"
REVOKED = "组管理权限已撤销"

import management as m  # management also registers the operations above


def initialize(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS scope_users(
            uid TEXT PRIMARY KEY, refs TEXT NOT NULL, exclusive INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS scope_keys(kid TEXT PRIMARY KEY, original TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS group_keys(kid TEXT PRIMARY KEY, gid TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS scope_errors(kid TEXT PRIMARY KEY, reason TEXT NOT NULL);
    """)


def fixed_groups():
    with m.db() as c:
        return dict(c.execute("SELECT kid,gid FROM group_keys"))


def revoked_keys():
    with m.db() as c:
        return {r[0] for r in c.execute("""
            SELECT k.kid FROM group_keys k
            LEFT JOIN ownership o ON o.key_id=k.kid
            LEFT JOIN managed_groups g ON g.uid=o.user_id AND g.gid=k.gid
            LEFT JOIN logins l ON l.uid=o.user_id AND l.role='group_admin'
            WHERE g.uid IS NULL OR l.uid IS NULL""")}


def state():
    with m.db() as c:
        return ({uid:dict(refs=json.loads(refs), exclusive=bool(ex))
                 for uid, refs, ex in c.execute("SELECT * FROM scope_users")},
                {kid:json.loads(refs) for kid, refs in c.execute("SELECT * FROM scope_keys")})


def errors():
    with m.db() as c:
        return dict(c.execute("SELECT * FROM scope_errors"))


def note(kid, reason):
    with m.db() as c:
        old = c.execute("SELECT reason FROM scope_errors WHERE kid=?", (kid,)).fetchone()
        if (old[0] if old else "") == reason:
            return
        if reason:
            c.execute("INSERT OR REPLACE INTO scope_errors VALUES(?,?)", (kid,reason))
        else:
            c.execute("DELETE FROM scope_errors WHERE kid=?", (kid,))
        # Local safety events are recorded even when outbound alerts are off.
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
            seq = c.execute("INSERT INTO events(at,kind,label,detail,active,sent) VALUES(?,?,?,?,?,?)",
                            (int(time.time()), "授权", kid, reason or "授权已恢复", bool(reason), "站内")).lastrowid
            c.execute("DELETE FROM events WHERE seq<=?", (seq-1000,))
    m.record("scope-error" if reason else "scope-recovered", kid, 502 if reason else 200)


def plain(k):
    return not k.get("admin") and k["id"] != os.getenv("CONTROL_ID")


def reject(message):
    raise gw.Problem(message, 409)


def require_independent(key):
    if key.get("group"):
        reject("原生密钥组会联动其他密钥，请在 Magpie 解除密钥分组后重试")


def check_models(models, pins, catalog):
    # Magpie can allow another provider if it is explicitly named by a model.
    providers = {pin.split("/",1)[0] for pin in pins}
    known = {row["id"]: row.get("provider") for row in catalog["models"]}
    for model in models:
        prefix = model.split("/",1)[0]
        if (prefix not in providers or prefix == "group" or
                (model != prefix + "/*" and known.get(model) != prefix)):
            reject("模型范围含其他供应商、路由组或未确认的模型，请先调整模型权限")


class Snapshot:
    def __init__(self):
        self.users, self.owners, _ = m.directory()
        self.rules, self.base = state()
        self.fixed = fixed_groups()
        self.keys = {k["id"]:k for k in gw.keys() if plain(k)}
        self.groups = {"@"+g["id"]:g for g in gw.groups("groups", {})}
        self.catalog = gw.catalog()
        self.pins = {a["id"] for a in self.catalog["accounts"]}

    def resolve(self, refs):
        pins = set()
        for ref in refs:
            if ref.startswith("@"):
                if ref not in self.groups:
                    reject("引用的账号组已失效")
                members = self.groups[ref].get("accounts") or []
                if not members:
                    reject("账号组没有有效成员")
                pins.update(members)
            else:
                pins.add(ref)
        if not pins.issubset(self.pins):
            reject("存在失效账号或排除式规则，请核对原有账号权限")
        return pins

    def reservations(self):
        locked = {}
        for uid, rule in self.rules.items():
            if rule["exclusive"]:
                pin = rule["refs"][0]
                if pin in locked:
                    reject("订阅已有独享用户")
                locked[pin] = uid
        return locked

    def validate_users(self):
        locked = self.reservations()
        for pin in locked:
            if sum(pin in (g.get("accounts") or []) for g in self.groups.values()) > 1:
                reject("独享订阅存在跨组共享，请先移出重复的账号组")
        for uid, rule in self.rules.items():
            pins = self.resolve(rule["refs"])
            if not pins or any(locked.get(p, uid) != uid for p in pins):
                reject("用户授权为空或与其他用户独享的账号冲突")

    def effective(self, k, uid, *, strict=False):
        kid = k["id"]
        original = self.base.get(kid, k.get("accounts") or [])
        rule = self.rules.get(uid)
        reserved = {p for p, owner in self.reservations().items() if owner != uid}
        if kid in self.fixed:
            original = ["@" + self.fixed[kid]]
        elif not rule and not reserved:
            return original
        refs = original or (rule["refs"] if rule else [])
        if not refs:
            reject("存在不限范围的密钥，请先为其指定授权范围")
        pins = self.resolve(refs)
        if reserved & pins:
            reject("密钥可访问其他用户的独享账号")
        if rule:
            if not pins or not pins <= self.resolve(rule["refs"]):
                reject("密钥原有范围超出授权，请先调整或在预览时选择继承")
            if strict and any(ref.startswith("@") and ref not in rule["refs"] for ref in refs):
                reject("密钥只能选已授权的组或组内具体账号")
        check_models(k.get("models") or [], pins, self.catalog)
        return refs

    def validate(self):
        self.validate_users()
        for kid, key in self.keys.items():
            try:
                self.effective(key, m.owner_id(self.owners,kid), strict=True)
            except gw.Problem as exc:
                reject(f"密钥 {key.get('name') or kid} · {exc}")

    def digest(self, change):
        data = [change, self.rules, self.base, self.fixed, self.groups, sorted(self.pins),
                sorted((a["id"], a.get("name", "")) for a in self.catalog["accounts"]),
                {u:v["name"] for u,v in self.users.items()},
                {kid:[m.owner_id(self.owners,kid), k.get("name"), k.get("accounts"), k.get("models"), k.get("off"), k.get("group")]
                 for kid,k in self.keys.items()}]
        return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def pause(key):
    if key.get("off"):
        return
    kid = key["id"]
    with m.db() as c:
        c.execute("INSERT OR IGNORE INTO holds VALUES(?,?)", (kid,HOLD))
    gw.api("admin/gateway-keys/off-key", {"key":kid})
    if not any(k["id"] == kid and k.get("off") for k in gw.keys()):
        reject("暂停密钥未获确认")
    key["off"] = True


def write_accounts(kid, refs):
    # A native key group shares access changes even across Console owners.
    current = next((k for k in gw.keys() if k["id"] == kid), None)
    m.check_key(current)
    require_independent(current)
    gw.api("admin/gateway-keys/accounts-key", {"key":kid,"accounts":refs})
    row = next((k for k in gw.keys() if k["id"] == kid), None)
    if not row or set(row.get("accounts") or []) != set(refs):
        reject("授权写入后回读不一致")
    return row


def plan(args, apply):
    s = Snapshot()
    users = gw.strings(args["users"])
    refs = gw.strings(args["refs"])
    reset = args.get("inherit") is True
    exclusive = args.get("exclusive") is True
    if not users or not set(users) <= s.users.keys():
        reject("请选择本节点有效用户")
    if args.get("mode") not in ("all","allow") or bool(refs) != (args["mode"] == "allow"):
        reject("限制范围时至少选一项，取消授权请明确选择不限制")
    if exclusive and (len(users)!=1 or len(refs)!=1 or refs[0].startswith("@")):
        reject("独享仅限一位用户和一个指定账号")
    if exclusive and not any(a.get("pin")==refs[0] for a in gw.gateway("subscriptions", {})):
        reject("独享仅支持订阅账号")
    if reset and not refs:
        reject("解除授权时保留密钥自身权限")
    if any(k in args and not isinstance(args[k], bool) for k in ("inherit","exclusive")):
        reject("独享和继承选项必须为布尔值")
    change = [users,refs,exclusive,reset]
    token = s.digest(change)
    if apply and token != args.get("expected"):
        reject("预览已过期，请重新预览授权")
    if "revision" in args and args["revision"] != s.digest(None):
        reject("节点授权目录已变化，请重新打开授权窗口")
    before = {u:s.rules.get(u) for u in users}
    for uid in users:
        if refs:
            s.rules[uid] = dict(refs=refs, exclusive=exclusive)
        else:
            s.rules.pop(uid,None)
    changes = []
    for kid,k in s.keys.items():
        uid = m.owner_id(s.owners,kid)
        if uid not in users:
            continue
        current = k.get("accounts") or []
        if kid in s.fixed:
            s.base[kid] = ["@" + s.fixed[kid]]
        elif refs:
            s.base.setdefault(kid, current)
            if reset:
                s.base[kid] = []
        after = s.base.get(kid, current) or refs
        if set(current) != set(after):
            require_independent(k)
        changes.append(dict(id=kid, name=k["name"], userId=uid, before=current,
                            after=after, off=bool(k.get("off"))))
    s.validate()
    result = dict(expected=token, changes=changes, previous=before, users=users,
                  pins=sorted(s.resolve(refs)), exclusive=exclusive)
    if not apply:
        return result
    # Drain active credentials before committing new desired state. A crash
    # leaves either the previous rules or the complete new set, never half.
    for row in changes:
        if set(row["before"]) != set(row["after"]):
            try:
                pause(s.keys[row["id"]])
            except ERRORS:
                note(row["id"], "授权变更前暂停失败，保留原规则，请核对后重新提交")
                raise
    with m.db() as c:
        for uid in users:
            if refs:
                c.execute("INSERT OR REPLACE INTO scope_users VALUES(?,?,?)", (uid,json.dumps(refs),exclusive))
            else:
                c.execute("DELETE FROM scope_users WHERE uid=?", (uid,))
        for row in changes:
            kid = row["id"]
            if kid in s.base:
                c.execute("INSERT OR REPLACE INTO scope_keys VALUES(?,?)",(kid,json.dumps(s.base[kid])))
    for uid in users:
        names = [s.groups[r]["name"] if r.startswith("@") else r.split("/")[0]+"#"+
                 hashlib.sha256(r.encode()).hexdigest()[:8] for r in refs]
        m.record("scope-change", f"{token[:16]} · {uid} · 独享 {int(exclusive)} · 继承 {int(reset)} · " +
                 ("、".join(names) or "沿用密钥"))
    result.update(sync_result())
    return result


def guard():
    """Runs under the policy mutex before any quota-based auto-resume."""
    rules, base = state()
    prior = errors()
    if not (rules or base or fixed_groups()):
        for kid in prior:
            note(kid, "")
        return {}
    revoked = revoked_keys()
    try:
        s = Snapshot()
    except ERRORS:
        note("node", "无法读取网关授权，保留现有规则并暂停自动恢复")
        # A catalog outage must not prevent a locally revoked key from
        # being suspended when the key management endpoint is still up.
        if revoked:
            for key in gw.keys():
                kid = key["id"]
                if kid in revoked and plain(key) and not key.get("off"):
                    try:
                        pause(key)
                        m.record("auto-pause", kid + " · " + REVOKED)
                    except ERRORS:
                        note(kid, "撤权后暂停未确认，请立即核对网关")
        raise
    note("node","")
    blocked = dict.fromkeys(revoked, REVOKED)
    for kid, k in s.keys.items():
        uid = m.owner_id(s.owners,kid)
        try:
            if uid in rules and kid not in base and kid not in s.fixed:
                reject("缺少密钥权限快照，请重新保存用户授权")
            target = s.effective(k,uid,strict=True)
            if set(k.get("accounts") or []) != set(target):
                pause(k)
                write_accounts(kid,target)
                m.record("scope-applied",kid)
            if kid in base and uid not in rules:
                with m.db() as c:
                    c.execute("DELETE FROM scope_keys WHERE kid=?", (kid,))
        except ERRORS as exc:
            reason = str(exc) if isinstance(exc,gw.Problem) else "网关授权同步异常"
            try:
                pause(k)
            except ERRORS:
                reason = "暂停未确认，请立即核对网关 · " + reason
            blocked[kid] = reason
            note(kid,reason)
        else:
            if kid in prior:
                note(kid,"")
    for kid in prior.keys() - s.keys.keys() - {"node"}:
        note(kid,"")
    return blocked


def sync_result():
    m.sync()
    issues = errors()
    return {"errors":issues, "warning":m.last_error or ("部分密钥授权异常，请查看授权详情" if issues else "")}


def check_issue(uid):
    rules, _ = state()
    if uid in rules:
        Snapshot().resolve(rules[uid]["refs"])
    elif any(rule["exclusive"] for rule in rules.values()):
        reject("存在独享订阅，请先限定新密钥所属用户的授权范围")


def check_remove(pin):
    rules, base = state()
    if not (rules or base or fixed_groups()):
        return
    s = Snapshot()
    if (any(pin in rule["refs"] for rule in rules.values())
            or any(pin in refs for refs in base.values())
            or any(pin in (group.get("accounts") or []) for group in s.groups.values())
            or any(pin in (key.get("accounts") or []) for key in s.keys.values())):
        reject("账号仍在组或授权范围中，移除引用后再删除")


def prepare_bind(key, uid, issued):
    rules, _ = state()
    if not rules:
        return None
    s = Snapshot()
    kid = key["id"]
    current = key.get("accounts") or []
    target = s.effective(key, uid, strict=True)
    if uid not in rules:
        return None
    if set(target) != set(current):
        require_independent(key)
    if not issued:
        pause(key)
    if set(target) != set(current):
        write_accounts(kid,target)
    return current


def edit_key(k, uid, op, args):
    """Only a narrower allowlist may replace inherited access."""
    rules, base = state()
    kid = k["id"]
    if kid in fixed_groups():
        if op == "accounts-key":
            reject("该密钥已固定账号组，不能改绑或解除限制")
        if op in ("on-key", "rotate-key") and kid in revoked_keys():
            reject(REVOKED)
    elif not rules and not base:
        return False
    if op not in ("models-key","accounts-key","on-key","rotate-key"):
        return False
    s = Snapshot()
    if op in ("on-key","rotate-key"):
        if kid in errors() or set(s.effective(k,uid,strict=True)) != set(k.get("accounts") or []):
            reject("授权尚未同步，请先重试授权")
        return False
    values = gw.strings(args["values"])
    if op == "models-key":
        target = s.effective({**k, "models":values},uid,strict=True)
        if set(target) != set(k.get("accounts") or []):
            reject("网关权限已变化，请先同步授权")
        return False
    s.base[kid] = values
    target = s.effective(k,uid,strict=True)
    if uid in rules or kid in base:
        pause(k)
        with m.db() as c:
            c.execute("INSERT OR REPLACE INTO scope_keys VALUES(?,?)",(kid,json.dumps(values)))
        return True
    write_accounts(kid,target)
    return True


def group_change(op, args):
    import pools
    with m.MUTEX:
        if op == "remove-group":
            pools.check_delete(args["id"])
            if args["id"] in fixed_groups().values():
                reject("请先删除固定到该组的网关密钥")
            with m.db() as c:
                if c.execute("SELECT 1 FROM managed_groups WHERE gid=?", (args["id"],)).fetchone():
                    reject("请先在用户管理中撤销此组的组管理员权限")
        rules, base = state()
        if not rules and not base and not fixed_groups() and not pools.limits():
            return gw.groups(op,args)
        s = Snapshot()
        ref = "@"+(args.get("id") or "")
        if op == "remove-group":
            if any(ref in r["refs"] for r in rules.values()) or any(ref in b for b in base.values()):
                reject("仍有用户或密钥引用此组")
            s.groups.pop(ref,None)
        else:
            s.groups[ref] = dict(accounts=gw.strings(args["accounts"]))
        s.validate()
        gw.groups(op,args)
        result = sync_result()
        if args.get("id"):
            row = next((g for g in gw.groups("groups",{}) if g["id"] == args["id"]), None)
            if ((op == "remove-group" and row is not None) or
                    (op == "save-group" and (not row or set(row.get("accounts") or []) != set(s.groups[ref]["accounts"])))):
                reject("账号组写入后回读不一致，请刷新后核对")
        return result


def view():
    s = Snapshot()
    return dict(revision=s.digest(None), rules=s.rules, errors=errors(), overrides=s.base, groups=list(s.groups.values()),
                accounts=s.catalog["accounts"], subscriptions=gw.gateway("subscriptions", {}),
                keys=[dict(gw.fields(k,"id name masked accounts models off"), userId=m.owner_id(s.owners,k["id"]))
                      for k in s.keys.values()],
                users=[dict(gw.fields(u,"id name enabled budgets"), used=m.totals.get(u["id"],{})) for u in s.users.values()])


def group_usage(args):
    period = args.get("period","last:24h")
    if period not in gw.PERIODS:
        raise gw.Problem("时间范围无效")
    group = next((g for g in gw.groups("groups",{}) if g["id"] == args["id"]),None)
    if group is None:
        reject("账号组已失效")
    pins = list(dict.fromkeys(group.get("accounts") or []))
    subs = {a["pin"]:a for a in gw.gateway("subscriptions",{}) if a.get("pin")}
    ledger = gw.api("usage?period="+period)
    known = {a["id"] for a in gw.catalog()["accounts"]}
    return member_stats(period, pins, subs, ledger, known)


def member_stats(period, pins, subs, ledger, known, cache=None):
    rows = ledger.get("accounts")
    upstream = ledger.get("providerKeys")
    api_keys = {}
    for row in upstream or []:
        if row.get("provider") and row.get("providerKeyId"):
            pin = row["provider"] + "/" + row["providerKeyId"]
            gw.add_stats(api_keys.setdefault(pin,{}), row)
    providers = []
    if any(p not in subs and p not in api_keys and p in known for p in pins):
        if cache is None:
            cache = {}
        if "providers" not in cache:
            cache["providers"] = gw.providers()["providers"]
        providers = cache["providers"]
    usage, by_identity = {}, {}
    for row in rows or []:
        identity = (row.get("provider"),row.get("account"))
        if all(identity):
            gw.add_stats(by_identity.setdefault(identity,{}),row)
    total = {}
    seen = set()
    for pin in pins:
        sub = subs.get(pin,{})
        identity = (sub.get("provider"),sub.get("user"))
        if not sub and pin in known and (pin in api_keys or
                (upstream is not None and any(p.get("id")==pin.split("/",1)[0] and not p["subscription"]
                                              for p in providers))):
            usage[pin] = api_keys.get(pin, {"calls":0,"cost":0})
            gw.add_stats(total, usage[pin])
            continue
        if not all(identity) or rows is None:
            usage[pin] = None
            continue
        stats = by_identity.get(identity)
        if not stats and any(r.get("provider")==identity[0] and not r.get("account") for r in rows):
            usage[pin] = None
            continue
        usage[pin] = stats or {"calls":0,"cost":0}
        if identity not in seen:
            gw.add_stats(total,usage[pin])
            seen.add(identity)
    return dict(period=period, accounts=usage, totals=total, missing=sum(v is None for v in usage.values()))


def dispatch(op,args):
    if op == "group-usage":
        return group_usage(args)
    with m.MUTEX:
        if op == "scope-view":
            return view()
        if op == "scope-sync":
            return sync_result()
        return plan(args,op=="scope-save")

