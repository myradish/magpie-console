"""Shared upstream budgets. Count each native resource once per group."""

import json
import time

import gateway as gw

snapshot = {}


def limits():
    import management as m

    with m.db() as c:
        return {gid: json.loads(body) for gid, body in c.execute("SELECT * FROM pool_limits")}


def check_delete(gid):
    if gid in limits():
        raise gw.Problem("请先移除此组的共享限额", 409)


def save(args):
    import management as m
    import scopes

    with m.MUTEX:
        gid, window = args["id"], args["window"]
        if window not in m.WINDOWS:
            raise gw.Problem("无效周期")
        rules = limits().get(gid, {})
        if rules != args.get("expected"):
            raise gw.Problem("组配额已变化，请刷新", 409)
        rule = m.budget(args)
        if rule:
            group = next((g for g in gw.groups("groups", {}) if g["id"] == gid), None)
            if not group or not group.get("accounts"):
                raise gw.Problem("账号组不存在或为空")
            rules[window] = rule
        else:
            rules.pop(window, None)
        with m.db() as c:
            if rules:
                c.execute("INSERT OR REPLACE INTO pool_limits VALUES(?,?)", (gid, json.dumps(rules)))
            else:
                c.execute("DELETE FROM pool_limits WHERE gid=?", (gid,))
        return scopes.sync_result()


def monitor(keys):
    import management as m
    import scopes

    global snapshot
    rules = limits()
    if not rules:
        snapshot = {}
        return {}
    groups = {"@" + g["id"]: set(g.get("accounts") or []) for g in gw.groups("groups", {})}
    subs = {a["pin"]: a for a in gw.gateway("subscriptions", {}) if a.get("pin")}
    known = {a["id"] for a in gw.catalog()["accounts"]}
    ledgers, blocked, readings, cache = {}, {}, {}, {}
    for gid, budgets in rules.items():
        ref = "@" + gid
        pins = groups.get(ref, set())
        used = {}
        problem = "" if pins else "组已失效"
        for window in budgets:
            if not pins:
                break
            period = "last:%dh" % m.WINDOWS[window]
            if period not in ledgers:
                ledgers[period] = gw.api("usage?period=" + period)
            result = scopes.member_stats(period, pins, subs, ledgers[period], known, cache)
            if result["missing"]:
                problem = "成员用量不完整"
                continue
            stats = result["totals"]
            used[window] = dict(
                calls=stats["calls"],
                cost=stats["cost"],
                tokens=sum(stats[k] for k in ("input", "output", "cache_write")),
            )
        why = problem or m.reason({"budgets": budgets}, used)
        readings[gid] = dict(used=used, reason=why, at=int(time.time()))
        if not why:
            continue
        for kid, key in keys.items():
            if not scopes.plain(key):
                continue
            refs = key.get("accounts") or []
            # A key with several allowed accounts can spend any of them.
            if not refs or any(
                r == ref or r in pins or r not in known and (r not in groups or bool(groups[r] & pins))
                for r in refs
            ):
                blocked[kid] = "组配额 " + gid + " · " + why
    snapshot = readings
    return blocked


def view():
    import management as m

    rules = limits()
    groups = gw.groups("groups", {})
    ids = {g["id"] for g in groups}
    groups.extend(dict(id=i, name="失效组 " + i) for i in rules if i not in ids)
    return dict(
        groups=[dict(g, budgets=rules.get(g["id"], {}), **snapshot.get(g["id"], {})) for g in groups],
        warning=m.last_error,
    )
