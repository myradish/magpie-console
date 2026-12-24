"""Admin-only live, reporting, fleet and native routing operations."""

import hashlib
import json
import time
from datetime import datetime

import gateway as gw
import management as m
import operations
import reporting as reports
import scopes


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def live():
    data = gw.ledger({"period": "last:5m", "limit": 50})
    users, owners, _ = m.directory()
    for row in data["rows"]:
        row["user"] = users.get(m.owner_id(owners, row.get("callerKeyId")), {}).get("name")
    active = reports.by_user({"by": data}, users, owners)
    return dict(
        at=int(time.time()),
        concurrency=gw.gateway("concurrency", {}),
        active=len(active),
        rows=data["rows"],
        calls=data.get("calls", 0),
        errors=data.get("errors", 0),
    )


def costs(args):
    period = args.get("period", "today")
    if period not in ("today", "7d", "30d"):
        raise gw.Problem("统计周期无效")
    data = reports.read_period(period)
    users, owners, _ = m.directory()
    people = reports.by_user(data, users, owners)
    by_account = gw.api("usage?period=" + period).get("accounts")
    subs = {(a.get("provider"), a.get("user")): a for a in gw.gateway("subscriptions", {})}

    def row(name, entry):
        return dict(
            name=name,
            calls=entry.get("calls", 0),
            tokens=reports.tokens(entry),
            cost=entry.get("cost", 0),
        )

    def order(rows):
        return sorted(rows, key=lambda r: -r["cost"])

    accounts = []
    for a in by_account or []:
        key = a.get("provider"), a.get("account")
        name = subs.get(key, {}).get("alias") or key[1] or "未识别"
        accounts.append(row((key[0] or "未知") + " · " + name, a))
    return dict(
        users=order(people.values()),
        subscriptions=order(accounts),
        missing=by_account is None,
        models=order(row(v["id"], v) for v in data["by"].get("model") or []),
        series=[row(v.get("label") or v.get("time"), v) for v in data.get("series") or []],
        total=row("全部", data),
        unpriced=data.get("unpriced", 0),
    )


def advice(version):
    if "provider-route" not in operations.capabilities(version):
        raise gw.Problem("此节点未确认支持供应商调度", 409)
    subs = gw.gateway("subscriptions", {})
    result = []
    now = time.time()
    groups = gw.groups("groups", {})
    for provider in gw.providers()["providers"]:
        pid = provider["id"]
        members = [a for a in subs if a.get("provider") == pid]
        if not members:
            continue
        entries = [("", "全部账号", members)]
        for g in groups:
            pins = set(g.get("accounts") or [])
            within = [a for a in members if a.get("pin") in pins]
            if within and len(within) != len(members):
                entries.append((g["id"], g["name"], within))
        for gid, title, members in entries:
            balances, urgent = [], False
            for a in members:
                if a.get("issue") or a.get("on") is False:
                    continue
                windows = [(reports.remaining(w), w.get("resetsAt")) for w in a.get("windows") or []]
                left = [v for v, _ in windows if v is not None]
                if not left or min(left) <= 0:
                    continue
                balances.append(min(left))
                for value, stamp in windows:
                    try:
                        seconds = (
                            datetime.fromisoformat((stamp or "").replace("Z", "+00:00")).timestamp()
                            - now
                        )
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if value and value >= 30 and 0 < seconds <= 7200:
                        urgent = True
            before = provider.get("routing") or ""
            if provider.get("off") or len(balances) < 2:
                after, why = None, "供应商停用或可确认有额度的健康订阅不足两个"
            elif len(balances) < len(members) or min(balances) <= 15:
                after, why = "usage", "存在异常、无快照、停用或低余额账号，优先按用量分配"
            elif urgent:
                after, why = "pace-drain", "两小时内有窗口重置且剩余至少 30%，按消耗速度优先用尽"
            else:
                after, why = "pace", "按消耗速度平衡窗口用量"
            result.append(
                dict(
                    id=pid,
                    groupId=gid,
                    name=(provider.get("name") or pid) + " · " + title,
                    before=before,
                    after=after,
                    reason=why,
                    healthy=len(balances),
                    total=len(members),
                )
            )
    return result


def route(args, version):
    item = next(
        (
            a
            for a in advice(version)
            if a["id"] == args["id"] and a["groupId"] == args["expected"]["groupId"]
        ),
        None,
    )
    if not item or item != args["expected"] or not item["after"]:
        raise gw.Problem("调度建议已变更，请刷新", 409)
    return operations.advanced(
        "provider-route", dict(id=item["id"], routing=item["after"], expected=item["before"]), version
    )


def fleet():
    users = m.user_list()["users"]
    accounts = gw.gateway("subscriptions", {})
    return dict(
        users=[gw.fields(u, "id name enabled budgets keys") for u in users],
        groups=len(gw.groups("groups", {})),
        subscriptions=len(accounts),
        healthy=sum(a.get("on") is not False and not a.get("issue") for a in accounts),
        keys=sum(scopes.plain(k) for k in gw.keys()),
    )


def distribute(args, apply):
    with m.MUTEX:
        name = gw.label(args["name"])
        if name.casefold() == m.BUILTIN_NAME:
            raise gw.Problem("内置用户名不可选")
        current = next((u for u in m.directory()[0].values() if u["name"] == name), None)
        action = args["action"]
        if action == "create":
            if current:
                raise gw.Problem("已有同名用户，不能覆盖", 409)
            after = {"name": name}
        elif action in ("enable", "disable", "limit"):
            if not current:
                raise gw.Problem("此节点没有对应用户", 409)
            if action == "limit":
                if args["window"] not in m.WINDOWS:
                    raise gw.Problem("无效窗口")
                after = dict(window=args["window"], rule=m.budget(args))
            else:
                after = dict(enabled=action == "enable")
        else:
            raise gw.Problem("未知策略")
        before = gw.fields(current, "id name enabled budgets") if current else {}
        expected = digest([args["identity"], action, before, after])
        if not apply:
            return dict(expected=expected, before=before, after=after)
        if args["expected"] != expected:
            raise gw.Problem("节点或用户已变化，请重新预览", 409)
        if action == "create":
            return m.dispatch("create-user", after)
        if action == "limit":
            return m.dispatch(
                "user-limit", dict(id=current["id"], window=after["window"], **after["rule"])
            )
        return m.dispatch(action + "-user", {"id": current["id"]})
