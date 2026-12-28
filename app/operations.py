"""Restricted administrator operations, with a fresh read before each write."""
import re
import threading

import gateway as gw
import management as m
import scopes

group_lock = threading.Lock()
ROUTES = {"", "rotate", "order", "pace", "drain", "pace-drain", "usage", "fast", "weight", "free"}
KEY_ROUTES = ROUTES | {"smart", "cheap", "expiring", "free-cheap", "fit"}
ADVANCED = {"windowcap", "routing-key", "provider-route"}


def capabilities(version):
    # These handlers exist in the version verified with this console.
    match = re.fullmatch(r"v?0\.1\.(\d+)", version or "")
    return sorted(ADVANCED) if match and int(match[1]) >= 7042 else []


def batch(args):
    # One request per item keeps web/peer timeouts independent. The client
    # keeps one batch id for all entries and retries only failed items.
    op, ref = args["action"], args["id"]
    if not re.fullmatch("[0-9a-f]{16,32}", args["batchId"]) or not ref:
        raise gw.Problem("批次或对象无效")
    if op == "assign-key":
        with m.MUTEX:
            if ref in m.directory()[1]:
                raise gw.Problem("此密钥已有固定归属，已跳过", 409)
            return m.dispatch(op, {"id":ref, "userId":args["userId"]})
    if op in ("enable", "disable"):
        return gw.gateway(op, {"pin":ref})
    if op != "join-group":
        raise gw.Problem("不允许此批量操作")
    with group_lock, m.MUTEX:
        if not any(a.get("pin") == ref for a in gw.gateway("subscriptions", {})):
            raise gw.Problem("订阅已失效")
        group = next((g for g in gw.groups("groups", {}) if g["id"] == args["group"]), None)
        if not group:
            raise gw.Problem("分组已失效")
        members = group.get("accounts") or []
        if ref not in members:
            return m.dispatch("save-group", dict(id=group["id"], name=group["name"], accounts=members+[ref]))
    return {}


def advanced(op, args, version):
    if op not in capabilities(version):
        raise gw.Problem("当前节点未确认支持此设置", 409)
    with m.MUTEX:
        if op == "routing-key":
            kid = args["id"]
            def read():
                key = next((k for k in gw.keys() if k["id"] == kid), None)
                m.check_key(key)
                scopes.require_independent(key)
                return key.get("routing") or ""
            def save(value):
                gw.api("admin/gateway-keys/routing-key", {"key":kid, "routing":value})
        else:
            pid = args.get("id")
            if op == "windowcap":
                row = next((r for r in gw.subscriptions(False) if r.get("pin") and r["pin"]==args["pin"]), None)
                if not row or args["window"] not in [w.get("name") for w in row["windows"]]:
                    raise gw.Problem("额度窗口已变更", 409)
                pid, user, window = row["provider"], row["user"], args["window"]
            def read():
                p = next((p for p in gw.providers()["providers"] if p["id"] == pid), None)
                if not p:
                    raise gw.Problem("供应商已变更", 409)
                if op == "provider-route":
                    return p.get("routing") or ""
                if (p.get("accountWindowAmounts") or {}).get(user, {}).get(window):
                    raise gw.Problem("窗口已使用固定金额限制，请在 Magpie 管理", 409)
                return (p.get("accountWindowCaps") or {}).get(user, {}).get(window, 0)
            def save(value):
                if op == "provider-route":
                    gw.api("admin/provider/route", dict(id=pid, routing=value))
                else:
                    gw.api("admin/provider/windowcap", dict(id=pid,account=user,window=window,cap=value))
        before = read()
        if "expected" in args and args["expected"] != before:
            raise gw.Problem("配置已变更，请刷新后再试", 409)
        if op == "windowcap":
            value = float(args["value"])
            if not 0 <= value <= 100 or round(value, 1) != value:
                raise gw.Problem("请输入 0 至 100 的数值，最多一位小数")
        else:
            value = args["routing"]
            if value not in (KEY_ROUTES if op=="routing-key" else ROUTES):
                raise gw.Problem("无效路由策略")
        save(value)
        if read() != value:
            raise gw.Problem("已提交，网关回读值不同，请刷新核对", 409)
        return {"value":value}
