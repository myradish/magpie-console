"""Small, allowlisted adapter to Magpie's own APIs."""
import hashlib
import json
import os
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, Request, HTTPRedirectHandler, ProxyHandler


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, token="", data=None, limit=8 << 20, timeout=12, *, handlers=()):
    headers = {"Accept": "application/json", "User-Agent": "Magpie-Console"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    req = Request(url, data, headers)
    try:
        with build_opener(ProxyHandler({}), Direct(), *handlers).open(req, timeout=timeout) as res:
            raw = res.read(limit + 1)
            if len(raw) > limit:
                raise Problem("数据量超限，请缩短时间范围", 502)
            return json.loads(raw or b"{}")
    except HTTPError as err:
        problem = Problem(f"上游返回 HTTP {err.code}，请检查权限与参数", 502)
        problem.http_status = err.code
        err.close()
        raise problem from None
    except (ValueError, OSError) as err:
        # Only keep the exception type. URLs and response bodies can contain credentials.
        problem = Problem("服务连接失败或响应格式异常", 502)
        problem.failure = type(getattr(err, "reason", err)).__name__
        raise problem from None


def secure_url(value):
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
        raise Problem("请填写完整的 HTTPS 地址")
    return value.rstrip("/")


def fields(item, names):
    return {name: item[name] for name in names.split() if name in item}


def label(value):
    value = value.strip()
    if not value or len(value) > 64 or not value.isprintable():
        raise Problem("名称应为 1 至 64 个可见字符")
    return value


def api(route, data=None):
    return request(os.environ["GATEWAY"] + "/v1/magpie/" + route,
                   os.environ["GATEWAY_KEY"], data)


def subscriptions(refresh, credits=None):
    params = "holds=0" if refresh else "kept=1&holds=0"
    quotas = api("quotas?" + params)["data"] or []
    accounts = api("accounts")["data"] or []
    by_pin = {q["pin"]: q for q in quotas if q.get("pin")}
    result = []
    seen = set()
    for a in accounts:
        if a.get("kind") != "account":
            continue
        q = by_pin.get(a.get("pin"))
        if not q:
            # A different explicit pin can belong to a different managed group.
            q = next((q for q in quotas if not q.get("pin") and a.get("user")
                      and q.get("user") == a.get("user") and q["provider"] == a["provider"]), {})
        seen.add(id(q))
        result.append({**q, **a})
    result.extend(q for q in quotas if id(q) not in seen and q.get("kind") == "subscription")
    rows = []
    for a in result:
        row = fields(a, "user provider providerName pin label alias plan on balance readAt until lastServedAt last")
        row["issue"] = bool(a.get("error") or a.get("readError"))
        row["windows"] = [fields(w, "name used remaining resetsAt") for w in a.get("windows") or []]
        if a.get("resets"):
            row["resets"] = fields(a["resets"], "count until byWindow weekly fiveHour")
            row["stamp"] = hashlib.sha256(json.dumps(a["resets"], sort_keys=True).encode()).hexdigest()
            if credits is not None:
                cards = [c for c in a["resets"].get("each") or [] if c.get("id")]
                if cards:
                    credits[row.get("pin")] = min(cards, key=lambda c: c.get("until") or "9999")["id"]
        rows.append(row)
    return rows


STATS = "calls errors canceled input output cache_read cache_write cost reasoning unpriced"
PERIODS = {"today", "7d", "30d", "last:5h", "last:24h", "last:168h"}
PAGE_SIZE = 25


def ledger(params):
    data = api("usage/requests?" + urlencode(params))
    result = fields(data, STATS + " total offset bucket cache_hit_rate")
    result["series"] = [fields(r, STATS + " time label") for r in data.get("series") or []]
    result["rows"] = []
    for r in data.get("rows") or []:
        row = fields(r, "t model agent provider providerAccount callerKeyId callerKeyName in out "
                        "cache_read cache_write ms ttft_ms status cost priced effort reasoning served")
        row["error"] = bool(r.get("err") or r.get("error"))
        result["rows"].append(row)
    for key in ("model", "callerKey", "agent"):
        result[key] = [fields(r, STATS + " id name callerKeyName") for r in data["by"].get(key) or []]
    # Magpie supplies switchable facets *without* their own filter.
    # Apply the key scope on each stream before combining a user's keys.
    if params.get("callerKey"):
        result["callerKey"] = [r for r in result["callerKey"] if r["id"] == params["callerKey"]]
    return result


def add_stats(target, row):
    for k in STATS.split():
        target[k] = target.get(k, 0) + (row.get(k) or 0)


def usage(args, ids=None, windows=None):
    period = args.get("period", "today")
    if period not in PERIODS:
        raise Problem("不支持的时间范围")
    offset = max(0, int(args.get("offset", 0)))
    params = {"period": period, "limit": PAGE_SIZE, "offset": offset}
    for key in ("q", "account", "model", "callerKey", "failed", "provider", "agent"):
        if args.get(key):
            params[key] = str(args[key])[:160]
    if ids is None:
        return ledger(params)
    if params.get("callerKey"):
        ids = [params["callerKey"]] if params["callerKey"] in ids else []
    def scoped(kid):
        # Apply the binding boundary at the gateway, before totals, facets and pagination.
        return dict(params, callerKey=kid, period=windows[kid] if windows else period)

    if len(ids) == 1:
        return ledger(scoped(ids[0]))

    # Magpie accepts one callerKey per query. Merge newest first, paging each stream on demand.
    result = dict(total=0, offset=offset, rows=[])
    groups = {key: {} for key in ("model", "callerKey", "agent", "series")}
    streams = []
    for kid in ids:
        query = dict(scoped(kid), offset=0, limit=min(offset + PAGE_SIZE, 100))
        part = ledger(query)
        result["total"] += part["total"]
        result["bucket"] = part.get("bucket")
        streams.append([query, part["total"], part["rows"]])
        add_stats(result, part)
        for key, group in groups.items():
            for item in part[key]:
                ref = item.get("time") if key == "series" else item["id"]
                entry = group.setdefault(ref, fields(item, "time label id name callerKeyName"))
                add_stats(entry, item)
    for key, group in groups.items():
        result[key] = list(group.values())
    result["series"].sort(key=lambda r: r["time"])
    for index in range(min(result["total"], offset + PAGE_SIZE)):
        active = [s for s in streams if s[2]]
        if not active:
            break
        stream = max(active, key=lambda s: s[2][0]["t"])
        query, total, rows = stream
        row = rows.pop(0)
        if index >= offset:
            result["rows"].append(row)
        if not rows and query["offset"] + query["limit"] < total and index+1 < offset + PAGE_SIZE:
            query["offset"] += query["limit"]
            stream[2] = ledger(query)["rows"]
    reads = result.get("cache_read", 0)
    result["cache_hit_rate"] = reads / max(1, reads + result.get("input", 0) + result.get("cache_write", 0))
    return result


def keys():
    names = ("id name masked off admin readOnly routing models accounts mcp maxConcurrency noQueue "
             "maxSessions quotas limit moreLimits usedAll spend group")
    return [fields(k, names) for k in api("admin/gateway-keys").get("keys") or []]


def strings(items):
    if not isinstance(items, list) or len(items) > 1000:
        raise Problem("请检查列表")
    if any(not isinstance(x, str) or not x.strip() or len(x)>300 for x in items):
        raise Problem("列表中包含无效项")
    return list(dict.fromkeys(x.strip() for x in items))


def providers():
    state = api("admin/providers")
    result = []
    for p in state.get("providers") or []:
        item = fields(p, "id name preset ready off routing accountCaps accountWindowCaps accountWindowAmounts accountConcurrency accountWeights accountModels")
        item["models"] = [fields(m, "id name on") for m in p.get("models") or []]
        item["subscription"] = bool(p.get("account"))
        item["keyList"] = [fields(k, "id name masked on active weight") for k in p.get("keyList") or []]
        item["keyCount"] = len(item["keyList"])
        result.append(item)
    presets = [fields(p, "name id kind") for p in state.get("presets") or []
               if p.get("kind") in ("vendor", "relay", "partner", "local")
               and any(p.get(k) for k in ("chat", "responses", "anthropic", "gemini"))]
    return {"providers": result, "presets": presets}


def catalog():
    data = api("admin/gateway-keys/models")
    return {k: [fields(r, "id name provider providerName") for r in data.get(k) or []]
            for k in ("models", "accounts", "groups")}


UPSTREAM_KEYS = {"up-on", "up-off", "up-use", "up-rename", "up-weight", "up-remove"}


def provider_action(op, args):
    pid = args.get("id", "")
    state = providers()
    existing = next((p for p in state["providers"] if p["id"] == pid), None)
    body = {"id": pid}
    if op == "add-provider":
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,50}", pid) or existing:
            raise Problem("请使用未占用的英文小写 ID")
        body.update(new=True, name=label(args["name"]), key=args.get("key", "").strip(),
                    models=strings(args.get("models", [])))
        preset = args.get("preset")
        if preset:
            if not any(p["id"] == preset for p in state["presets"]):
                raise Problem("请选择支持的预设")
            body["preset"] = preset
        else:
            protocol = args["protocol"]
            if protocol not in ("chat", "responses", "anthropic", "gemini"):
                raise Problem("不支持此协议")
            body[protocol] = secure_url(args["base"])
            body["baseAPI"] = protocol
        api("admin/provider/save", body)
        return {}
    if not existing:
        raise Problem("供应商不存在")
    if op == "model-name":
        if not any(m["id"] == args["model"] for m in existing["models"]):
            raise Problem("模型不存在")
        api("admin/provider/name", {**body, "model": args["model"],
                                    "modelName": label(args["name"]) if args["name"] else ""})
        return {}
    if op in UPSTREAM_KEYS:
        ref = args["ref"]
        if existing["subscription"] or not any(k["id"] == ref for k in existing["keyList"]):
            raise Problem("上游密钥不存在")
        body["ref"] = ref
        if op == "up-rename":
            body["name"] = label(args["name"])
        if op == "up-weight":
            body["weight"] = int(args["weight"])
            if not 0 <= body["weight"] <= 1000:
                raise Problem("权重须在 0 至 1000 之间")
        api("admin/keys/" + op[3:], body)
        return {}
    if op == "provider-add-key":
        if existing["subscription"] or not args["key"].strip():
            raise Problem("请检查供应商和 API Key")
        api("admin/keys/add", {"id": pid, "key": args["key"].strip(), "name": label(args["name"])})
        return {}
    if op == "provider-route":
        routing = args["routing"]
        if routing not in ("", "order", "rotate", "usage", "pace", "weight", "fast", "drain", "pace-drain"):
            raise Problem("不支持此路由")
        body["routing"] = routing
    action = {"provider-route":"route", "provider-on":"on", "provider-off":"off",
              "provider-models":"models"}[op]
    api("admin/provider/" + action, body)
    return {}


def subscription_action(op, args):
    row = next((r for r in subscriptions(False) if r.get("pin") == args["pin"]
                and r.get("user") and r.get("pin")), None)
    if not row:
        raise Problem("账号已变更，请刷新")
    provider, user = row["provider"], row["user"]
    if op == "subscription-stats":
        return {window: fields(api("usage/requests?" + urlencode(dict(period="last:"+duration,
                 limit=1, provider=provider, account=user))), STATS + " total")
                for window, duration in (("5H", "5h"), ("7D", "168h"))}
    if op == "codex-reset":
        if provider != "codex" or args.get("confirm") != row["pin"]:
            raise Problem("请确认 Codex 账号")
        credits = {}
        fresh = next((r for r in subscriptions(True, credits) if r.get("pin")==row["pin"] and r.get("user")==user), {})
        resets = fresh.get("resets", {})
        if fresh.get("issue") or resets.get("count", 0) <= 0 or resets.get("byWindow"):
            raise Problem("该账号暂无可用重置次数", 409)
        if args.get("stamp") != fresh["stamp"]:
            raise Problem("次数已变更，请重新查询", 409)
        params = {"user": user}
        if row["pin"] in credits:
            params["credit"] = credits[row["pin"]]
        data = api("quotas/codex-reset?" + urlencode(params), {})
        if data.get("code") != "reset":
            raise Problem("上游未执行重置，请核对额度和剩余次数", 409)
        return fields(data, "code windows")
    if op in ("enable", "disable"):
        api("admin/login/" + ("on" if op == "enable" else "off"),
            {"agent":provider, "user":user})
        return {}
    body = {"id": provider, "account":user}
    if op == "alias":
        body["alias"] = label(args["name"]) if args["name"] else ""
        op = "accountname"
    elif op == "accountconcurrency" and args["value"] == "":
        body["limit"] = None
    elif op == "accountmodels":
        body["allow"] = strings(args["values"])
    else:
        key = {"accountweight":"weight", "accountcap":"cap", "accountconcurrency":"limit"}[op]
        body[key] = float(args["value"]) if key=="cap" else int(args["value"])
        if not 0 <= body[key] <= (99.9 if key=="cap" else 1000):
            raise Problem("数值超出范围")
    api("admin/provider/" + op, body)
    return {}


def groups(op, args):
    values = api("admin/account-groups").get("groups") or []
    if op == "groups":
        return [fields(g, "id name accounts") for g in values]
    body = {"id": args.get("id","")}
    if body["id"] and not any(g["id"] == body["id"] for g in values):
        raise Problem("分组不存在")
    if op == "save-group":
        body.update(name=label(args["name"]), accounts=strings(args["accounts"]))
        if not body["accounts"]:
            raise Problem("分组至少需要一个账号")
    elif not body["id"]:
        raise Problem("请选择分组")
    api("admin/account-groups/" + ("save" if op=="save-group" else "remove"), body)
    return {}


ROUTE_PATH = "admin/routing-groups"
route_lock = threading.Lock()
# Member-specific settings and dynamic membership need Magpie's full editor.
ROUTE_ADVANCED = ("auto hidden disabled match matched placed pick first review classifier "
                  "classifierMore fast ultra standard weights weightTenths caps effortMaps "
                  "groupEfforts accounts keys template decides").split()


def route_view(group, node, supported):
    row = fields(group, "id name ref ready routing disabled")
    valid = True

    def names(obj, key):
        nonlocal valid
        values = obj.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            valid = False
            return []
        return values

    members = names(group, "members")
    off, only = names(group, "off"), names(group, "ruleOnly")
    targets = set()
    rules = group.get("rules", [])
    if not isinstance(rules, list):
        valid = False
        rules = []
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("use"), str):
            valid = False
            continue
        targets.add(rule["use"])
        targets.update(names(rule, "more"))
    protected = targets.union(off, only)
    complex_group = (group.get("routing") == "manual" or any(group.get(k) for k in ROUTE_ADVANCED)
                     or any(m.startswith(("group/", "auto/")) for m in members))
    editable = bool(supported and valid and members and not complex_group
                    and len(set(members)) == len(members) and protected.issubset(members))
    # Hash configuration only. Exclude transient readiness, counters and other live data.
    config = fields(group, "id name ref members routing rules off ruleOnly " + " ".join(ROUTE_ADVANCED))
    revision = hashlib.sha256(json.dumps([node, config], sort_keys=True).encode()).hexdigest()
    row.update(members=members, off=off, ruleOnly=only,
               ruleTargets=[m for m in members if m in targets],
               protectedMembers=[m for m in members if m in protected],
               revision=revision, editable=editable, deletable=editable and not protected)
    return row


def route_groups():
    result = api(ROUTE_PATH)
    if not isinstance(result, dict) or "groups" not in result:
        raise Problem("无法核对路由组，请刷新后重试", 502)
    groups = result["groups"]
    if groups is None:
        return []
    if not isinstance(groups, list) or any(not isinstance(g, dict) or not isinstance(g.get("id"), str)
                                           or not g["id"] for g in groups):
        raise Problem("无法核对路由组，请刷新后重试", 502)
    return groups


def routes(op, args, node, supported):
    if op == "routes":
        return [route_view(g, node, supported) for g in route_groups()]
    if not supported:
        raise Problem("请先核对目标节点的网关与控制台版本", 409)
    gid = label(args["id"])
    create = op == "save-route" and args.get("create") is True
    body = {"id": gid}
    action = "create" if create else "delete" if op == "remove-route" else "update"
    if action != "delete":
        body["name"] = label(args["name"])
        body["members"] = strings(args["members"])
        if not body["members"]:
            raise Problem("请至少选择一个模型")
    if create and not re.fullmatch("[a-z][a-z0-9_-]{0,63}", gid):
        raise Problem("请使用未占用的英文小写 ID")

    with route_lock:
        matches = [g for g in route_groups() if g["id"] == gid]
        if len(matches) != (0 if create else 1):
            raise Problem("路由组已变化，请刷新后重试", 409)
        before = matches[0] if matches else {}
        if not create:
            row = route_view(before, node, supported)
            if args.get("expected") != row["revision"]:
                raise Problem("路由组已变化，请刷新后重试", 409)
            if not row["deletable" if action == "delete" else "editable"]:
                raise Problem("请在 Magpie 中管理此路由组", 409)
        if action != "delete":
            members = body["members"]
            original = before.get("members", [])
            if not create:
                selected = set(members)
                kept = [m for m in original if m in selected]
                if (not selected.issuperset(row["protectedMembers"])
                        or not selected.difference(row["off"], row["ruleOnly"])
                        or members[:len(kept)] != kept):
                    raise Problem("请保留受保护成员、原顺序及至少一个常规成员", 409)
            added = set(members).difference(original)
            if added:
                available = {m["id"] for m in catalog()["models"]
                             if not m["id"].startswith(("group/", "auto/"))}
                if not added.issubset(available):
                    raise Problem("模型目录已变化，请刷新后重试", 409)
                if not create:
                    # The catalog read can take seconds. Check again just before the POST.
                    current = [g for g in route_groups() if g["id"] == gid]
                    if len(current) != 1 or route_view(current[0], node, supported)["revision"] != row["revision"]:
                        raise Problem("路由组已变化，请刷新后重试", 409)
            if not create and members == original:
                del body["members"]  # A rename must not recalculate membership.
        api(ROUTE_PATH + "/" + action, body)
        try:
            saved = [g for g in route_groups() if g["id"] == gid]
        except Problem:
            saved = None
        if action == "delete":
            verified = saved == []
        else:
            expected = dict(before, **body)
            verify = ("name", "members", "rules", "off", "ruleOnly", "keys", "accounts")
            verified = bool(saved and len(saved) == 1 and all(
                saved[0].get(k) == expected.get(k) for k in verify))
        if not verified:
            raise Problem("路由组变更已提交，请刷新核对后再操作", 409)
    return {}


def sign_in(op, args):
    path = "admin/signin"
    body = None
    if op == "signin":
        agent = args.get("agent", "codex")
        if agent not in ("codex", "claude", "copilot", "gemini", "antigravity"):
            raise Problem("不支持此登录方式")
        body = {"agent": agent, "linkOnly": True}
    else:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", args["id"]):
            raise Problem("授权会话无效")
        path += "/" + args["id"]
        if op == "callback":
            path += "/callback"
            body = {"url": args["url"].strip()}
        elif op == "cancel":
            path += "/cancel"
            body = {}
    return fields(api(path, body), "id agent state url code pasteCallback pasteCode")


def fetch(op, args):
    if op in ("subscriptions", "refresh"):
        return subscriptions(op == "refresh")
    if op == "history":
        for row in api("quotas/history").get("data") or []:
            if row.get("user") == args["user"] and row["provider"] == args["provider"]:
                return [{"name": line["name"], "points": [fields(p, "at left") for p in
                         (line.get("points") or [])[-240:]]} for line in row.get("lines") or []]
        return []
    if op == "concurrency":
        return fields(api("concurrency"), "requests waiting tools")
    if op in ("signin", "check-signin", "callback", "cancel"):
        return sign_in(op, args)
    if op == "providers":
        return providers()
    if op == "catalog":
        return catalog()
    if op in UPSTREAM_KEYS or op in ("model-name", "add-provider", "provider-add-key", "provider-on", "provider-off", "provider-route", "provider-models"):
        return provider_action(op, args)
    if op in ("groups", "save-group", "remove-group"):
        return groups(op, args)
    if op in ("enable", "disable", "alias", "accountweight", "accountcap", "accountmodels",
              "accountconcurrency", "codex-reset", "subscription-stats"):
        return subscription_action(op, args)
    raise Problem("操作不存在", 404)


lock = threading.Lock()
cache = {}


def gateway(op, args):
    if op == "subscriptions":
        with lock:
            if cache.get("until", 0) > time.monotonic():
                return cache["rows"]
            cache.update(rows=fetch(op, args), until=time.monotonic() + 20)
            return cache["rows"]
    if op in ("refresh", "enable", "disable", "alias", "callback", "codex-reset"):
        with lock:
            cache.clear()
            return fetch(op, args)
    return fetch(op, args)
