import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import zipfile
import sys
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import accounts
import admin_password
import backups
import insights
import gateway
import security
import oidc
import alerts
import operations
import management
import reporting
from gateway import Problem, label, request, secure_url

STATE = Path(os.getenv("STATE_DIRECTORY", "."))
PREFIX = "/magpie-console/"
lock = threading.Lock()
sessions = {}
failures = {}
assets = {"": ("index.html", "text/html"), "app.js": ("app.js", "text/javascript"),
          "en.js": ("en.js", "text/javascript"), "i18n.js": ("i18n.js", "text/javascript"),
          "management.js": ("management.js", "text/javascript"),
          "scopes.js": ("scopes.js", "text/javascript"),
          "oidc.js": ("oidc.js", "text/javascript"),
          "workspace.js": ("workspace.js", "text/javascript"),
          "controls.js": ("controls.js", "text/javascript"),
          "portal.js": ("portal.js", "text/javascript"),
          "app.css": ("app.css", "text/css")}


def asset(name):
    if sys.argv[0].endswith(".pyz"):
        with zipfile.ZipFile(sys.argv[0]) as archive:
            return archive.read(name)
    return Path(__file__).with_name(name).read_bytes()


VERSION = asset("VERSION").decode().strip()


def read(name, default):
    path = STATE / name
    return json.loads(path.read_bytes()) if path.exists() else default


def write(name, data):
    tmp = STATE / (name + ".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(STATE / name)


def support_visible():
    try:
        return read("support-visible.json", True) is True
    except (ValueError, OSError):
        # A damaged preference must not prevent login or expose hidden links.
        return False


def session_id(sid):
    return hashlib.sha256(sid.encode()).hexdigest()[:24]


def login(ip, password, name, otp="", federated=None, *, staged=False, ticket=None):
    now = time.monotonic()
    with management.MUTEX, lock:
        for key, (until, _) in list(sessions.items()):
            if until <= now:
                del sessions[key]
        for key, (_, until) in list(failures.items()):
            if until <= now:
                del failures[key]
        count, until = failures.get(ip, (0, now + 300))
        if count >= 8:
            raise Problem("登录失败次数过多，请稍后重试", 429)
        try:
            if ticket is not None:
                challenge = security.take(ticket, "password-otp", ip, consume=False)
                person = challenge["person"]
                try:
                    accounts.validate(person)
                except Problem:
                    security.take(ticket, "password-otp", ip)
                    raise Problem("账号或权限已变更，请重新登录", 403) from None
            else:
                person = federated or accounts.verify(name, password)
            if not person:
                raise Problem("用户名或密码有误，或账号已停用", 401)
            if ticket is None:
                accounts.validate(person)
            if staged or ticket is not None:
                factor = security.factor(person["id"])
                if staged and factor:
                    challenge = dict(kind="password-otp", proof=ip, person=person, factor=hashlib.sha256(factor[0].encode()).digest())
                    return {"ticket": security.stash(challenge, 120)}
                if ticket is not None and (not factor or hashlib.sha256(factor[0].encode()).digest() != challenge["factor"]):
                    security.take(ticket, "password-otp", ip)
                    raise Problem("双因素设置已变化，请重新登录", 403)
            security.check(person["id"],otp)
            if ticket is not None:
                security.take(ticket, "password-otp", ip)
        except Problem:
            failures[ip] = count + 1, until
            raise
        failures.pop(ip, None)
        sid = secrets.token_urlsafe(32)
        sessions[sid] = (now + 28800, dict(person,ip=ip,at=int(time.time()),method="SSO" if federated else "密码"))
        return sid


def account_action(op, args, person, sid):
    uid = person["id"]
    admin = person["role"] == "admin"
    with management.MUTEX, lock:
        if sid not in sessions:
            raise Problem("会话失效",401)
        accounts.validate(person)
        visible = {k:p for k,(until,p) in sessions.items() if (admin or p["id"] == uid)
                   and until > time.monotonic()}
        if op == "security":
            return dict(factor=bool(security.factor(uid)), sso=security.options(),
                        passwordDisabled=security.password_disabled(uid),
                        networks=[str(n) for n in security.networks("ALLOWED_NETWORKS")] if admin else None,
                        sessions=[dict(id=session_id(k),current=k==sid,**{f:p[f] for f in ("ip","name","at","method")})
                                  for k,p in visible.items()])
        if op == "revoke-session":
            target = next((k for k in visible if session_id(k)==args["id"] and k!=sid),None)
            if not target:
                raise Problem("请选择有效的其他会话",403)
            del sessions[target]
            return {}
        confirm_password(person, sid, args["password"])
        if op == "factor-start":
            if security.factor(uid):
                raise Problem("已开启动态口令",409)
            secret = security.base64.b32encode(secrets.token_bytes(20)).decode()
            ticket = security.stash(dict(kind="factor",proof=sid,secret=secret))
            person["failedChecks"] = 0
            return dict(ticket=ticket,secret=secret)
        if op == "factor-enable":
            secret = security.take(args["ticket"],"factor",sid)["secret"]
            security.check(uid,args["otp"],new=secret)
        elif op == "factor-disable":
            security.check(uid,args["otp"])
            with management.db() as c:
                c.execute("DELETE FROM factors WHERE uid=?",(uid,))
        elif op == "password":
            if not uid:
                raise Problem("内置管理员密码由部署配置管理",403)
            security.check(uid,args.get("otp",""))
            if not args["newPassword"]:
                raise Problem("新密码不能为空")
            accounts.configure(dict(id=uid,role=person["role"],password=args["newPassword"]),
                               password_only=True)
        else:
            raise Problem("无效操作")
        person["failedChecks"] = 0
        for key,(_,other) in list(sessions.items()):
            if other["id"]==uid and (key!=sid or op=="password"):
                sessions.pop(key,None)
        return {}


def confirm_password(person, sid, password):
    if person.get("failedChecks", 0) >= 5:
        sessions.pop(sid, None)
        raise Problem("确认失败次数过多，请重新登录", 401)
    person["failedChecks"] = person.get("failedChecks", 0) + 1
    security.reauth(person, password)


def oidc_action(op, args, person, sid, event):
    def validate():
        if sid not in sessions or sessions[sid][0] <= time.monotonic():
            raise Problem("会话失效", 401)
        accounts.validate(person)

    with management.MUTEX, lock:
        validate()
        if op == "oidc-settings":
            return oidc.inspect()
        if op != "oidc-test":
            confirm_password(person, sid, args.get("password", ""))
            person["failedChecks"] = 0
    # Network I/O must never hold the login or gateway policy locks.
    if op != "oidc-bind":
        prepared = oidc.prepare(args)
        cfg = prepared[0]
        if op == "oidc-test" or cfg["enabled"]:
            event["target"] = "discovery"
            result = oidc.probe(cfg)
            if op == "oidc-test":
                return result
    with management.MUTEX, lock:
        validate()
        with management.db() as c:
            if op == "oidc-save":
                oidc.save(c, args, prepared)
                event["target"] = "enabled" if cfg["enabled"] else "disabled"
            else:
                action = oidc.bind(c, args)
                event["target"] = action + " " + args["id"]
        for key, (_, other) in list(sessions.items()):
            if (op == "oidc-save" and other.get("method") == "SSO" or
                    op == "oidc-bind" and other["id"] == args["id"]):
                sessions.pop(key, None)
        return {} if sid in sessions else {"relogin": True}


def nodes():
    return read("nodes.json", {})


def peer(row, op, args):
    if op in ("save-route", "remove-route") and peer(row, "info", {}).get("routeGuard") is not True:
        raise Problem("请先核对目标节点的网关与控制台版本", 409)
    if op in {"assign-key", "add-key", "batch", "remove-key", "user-limit"}:
        if not peer(row, "info", {}).get("fixedOwners"):
            raise Problem("请先升级目标节点的控制台，以确保密钥固定归属", 409)
    return request(row["url"] + "/api/peer", row["token"],
                   {"op": op, "args": args}, timeout=20)


def manage(op, args):
    if op == "nodes":
        return [{"id": "local", "name": os.environ["NODE_NAME"], "url": ""}] + [
            {"id": k, "name": r["name"], "url": r["url"]} for k, r in nodes().items()]
    if op == "add-node":
        row = {"url": secure_url(args["url"]), "name": label(args["name"]),
               "token": args["token"].strip()}
        if not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", row["token"]):
            raise Problem("节点令牌格式有误")
        remote = peer(row, "info", {})
        if not remote.get("identity") or remote["identity"] == identity():
            raise Problem("请检查目标节点，无法添加本机")
        row["identity"] = remote["identity"]
    with lock:
        data = nodes()
        if op == "add-node":
            if any(r["identity"] == row["identity"] or r["name"] == row["name"] for r in data.values()):
                raise Problem("节点或名称重复")
            data[secrets.token_hex(8)] = row
        elif op == "remove-node":
            del data[args["id"]]
        write("nodes.json", data)
    return {}


def identity():
    return hashlib.sha256(os.environ["PEER_TOKEN"].encode()).hexdigest()[:24]


def route_guard(version):
    match = re.fullmatch(r"v?0\.1\.([1-9][0-9]{0,7})", version if isinstance(version, str) else "")
    return bool(match and int(match[1]) >= 7819 and not (STATE / "job").exists())


def local(op, args):
    if op in ("routes", "save-route", "remove-route"):
        version = read("status.json", {}).get("magpie", os.getenv("MAGPIE_VERSION"))
        return gateway.routes(op, args, identity(), route_guard(version))
    if op == "live":
        return insights.live()
    if op == "costs":
        return insights.costs(args)
    if op == "fleet":
        return insights.fleet()
    if op in ("fleet-preview","fleet-apply"):
        return insights.distribute(dict(args,identity=identity()),op=="fleet-apply")
    if op in ("advice","apply-route"):
        version = read("status.json",{}).get("magpie") or os.getenv("MAGPIE_VERSION")
        return insights.advice(version) if op=="advice" else insights.route(args,version)
    if op == "backup":
        return backups.export()
    if op in ("restore-preview","restore"):
        return backups.restore(args,op=="restore")
    if op == "info":
        result = read("status.json", {})
        if os.getenv("MAGPIE_VERSION"):
            result.setdefault("magpie", os.environ["MAGPIE_VERSION"])
        result["routeGuard"] = route_guard(result.get("magpie"))
        result["externalUpdates"] = os.getenv("DISABLE_UPDATES")=="1"
        result.update(features=operations.capabilities(result.get("magpie")), fixedOwners=True, identity=identity(), version=VERSION, pending=(STATE / "job").exists())
        return result
    if op == "latest":
        repo = "https://api.github.com/repos/yetone/magpie-releases/releases/latest"
        return {"version": request(repo, timeout=8)["tag_name"].lstrip("v")}
    if op in ("upgrade", "rollback", "install"):
        if os.getenv("DISABLE_UPDATES")=="1":
            raise Problem("当前部署由运维人员在外部升级",409)
        if op == "upgrade":
            version = args["version"].removeprefix("v")
            if not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,8}", version):
                raise Problem("版本号应为 x.y.z")
            job = {"action": op, "version": version}
        elif op == "rollback":
            if args["target"] not in ("console", "magpie"):
                raise Problem("未知组件")
            job = {"action": op, "target": args["target"]}
        else:
            package = args.get("package") or request(secure_url(args["url"]), limit=2 << 20)
            if not isinstance(package, dict) or not package.get("signature") or not package.get("payload"):
                raise Problem("请提供签名更新包")
            job = {"action": op, "payload": package["payload"], "signature": package["signature"]}
        with lock:
            if (STATE / "job").exists():
                raise Problem("已有升级任务运行中", 409)
            write("job", job)
        return {"pending": True}
    if op in ("alerts", "save-alerts"):
        return alerts.settings(op, args)
    if op == "batch":
        return operations.batch(args)
    if op in operations.ADVANCED:
        return operations.advanced(op, args, read("status.json", {}).get("magpie") or os.getenv("MAGPIE_VERSION"))
    if op == "configure-login":
        return accounts.configure(args)
    if op == "dashboard":
        return reporting.dashboard(args)
    if op in ("daily-history", "daily-detail", "daily-resend", "daily-test", "daily-regenerate"):
        import delivery
        return delivery.dispatch(op, args)
    if op in ("daily", "save-daily", "preview-daily"):
        return reporting.settings(op, args)
    return management.dispatch(op, args)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(25)
        self.cookie = None

    def reply(self, data, status=200, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime if mime == "image/png" else mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.cookie is not None:
            self.send_header("Set-Cookie", f"mc_session={self.cookie}; Path={PREFIX}; HttpOnly; "
                             f"SameSite=Strict; Secure; Max-Age={28800 if self.cookie else 0}")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == PREFIX + "health":
            return self.reply({"version": VERSION})
        route = self.path.partition("?")[0].removeprefix(PREFIX)
        if route in ("wxpay.png", "alipay.png"):
            if not support_visible():
                return self.reply({}, 404)
            return self.reply(asset(route), mime="image/png")
        if route not in assets:
            return self.reply({}, 404)
        name, mime = assets[route]
        self.reply(asset(name), mime=mime)

    def handle_api(self):
        self.ip = security.client_ip(self.client_address[0],self.headers)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 2 << 20 or self.headers.get_content_type() != "application/json":
            raise Problem("请求格式无效")
        data = json.loads(self.rfile.read(size))
        op, args = data["op"], data.get("args", {})
        if not isinstance(args, dict) or not isinstance(op, str):
            raise Problem("参数格式无效")
        if self.path == PREFIX + "api/peer":
            if not os.getenv("PEER_TOKEN"):
                raise Problem("未启用节点访问",403)
            expected = "Bearer " + os.environ["PEER_TOKEN"]
            if self.headers.get("Origin") or not hmac.compare_digest(self.headers.get("Authorization", ""), expected):
                raise Problem("节点令牌无效", 403)
            if op.startswith("oidc-"):
                self.trace("denied", {}, "peer", "local")
                raise Problem("登录安全只允许本机操作", 403)
            self.trace(op, args, "peer", "local")
            return local(op, args)
        if (self.path != PREFIX + "api" or self.headers.get("X-MC") != "1" or
                self.headers.get("Origin", os.environ["ORIGIN"]) != os.environ["ORIGIN"]):
            raise Problem("来源无效", 403)
        if op == "auth-options":
            cfg = oidc.current()
            return dict(sso=True, label=cfg["label"]) if cfg["enabled"] else {"sso": False}
        if op == "oidc-start":
            try:
                return security.begin()
            except Problem:
                self.trace("sso-login", {}, "sso", "local")
                self.event["target"] = "discovery"
                raise
        if op in ("oidc-finish","oidc-otp"):
            self.trace("sso-login",{},"sso","local")
            if op=="oidc-finish":
                try:
                    person = security.finish(args)
                except Problem as exc:
                    self.event["target"] = getattr(exc, "reason", "state")
                    raise
                if security.factor(person["id"]):
                    self.event["target"] = "otp-required"
                    return {"ticket":security.stash(dict(kind="otp",proof=args["proof"],person=person),120)}
            else:
                self.event["target"] = "otp"
                person = security.take(args["ticket"],"otp",args["proof"])["person"]
            self.trace("sso-login",{},"user:"+person["name"],"local")
            self.event["target"] = "otp" if op == "oidc-otp" else "session"
            self.cookie = login(self.ip,None,None,args.get("otp",""),person)
            return {}
        if op == "login-otp":
            self.trace(op, {}, "password-otp", "local")
            ticket = args.get("ticket")
            if not isinstance(ticket, str) or not ticket:
                raise Problem("登录确认已过期或无效", 403)
            challenge = security.take(ticket, "password-otp", self.ip, consume=False)
            person = challenge["person"]
            self.trace(op, {}, "user:" + person["name"] if person["id"] else "admin", "local")
            self.cookie = login(self.ip, None, None, args.get("otp", ""), ticket=ticket)
            return {}
        if op in ("login", "login-start"):
            name = args.get("name", "").strip()
            actor = "admin" if name.casefold() == management.BUILTIN_NAME else "user:" + name[:64]
            self.trace(op, {}, actor, "local")
            result = login(self.ip, args["password"], name, args.get("otp",""), staged=op=="login-start")
            if isinstance(result, dict):
                return result
            self.trace("login", {}, actor, "local")
            self.cookie = result
            return {}
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        sid = cookie["mc_session"].value if "mc_session" in cookie else ""
        with lock:
            expiry, person = sessions.get(sid, (0, None))
            if expiry <= time.monotonic():
                raise Problem("请登录", 401)
            actor = "user:" + person["name"] if person["id"] else "admin"
            if op == "logout":
                self.trace(op, {}, actor, "local")
                del sessions[sid]
                self.cookie = ""
                return {}
        accounts.validate(person)
        if op == "me":
            return dict(name=person["name"], role=person["role"], id=person["id"],
                        version=VERSION, supportVisible=support_visible())
        if op in ("security","revoke-session","password","factor-start","factor-enable","factor-disable"):
            if data.get("node","local") != "local":
                raise Problem("登录安全只允许本机操作",403)
            self.trace(op, args if op=="revoke-session" else {}, actor, "local")
            return account_action(op,args,person,sid)
        if op == "personal" and data.get("node", "local") == "local":
            return accounts.personal(person, args)
        if op == "managed-add-key" and person["role"] == "group_admin":
            if data.get("node", "local") != "local":
                self.trace("denied", {}, actor, "local")
                raise Problem(accounts.DENIED, 403)
            self.trace(op, {}, actor, "local")
            with management.MUTEX:
                with lock:
                    if sid not in sessions or sessions[sid][0] <= time.monotonic():
                        raise Problem("请重新登录", 401)
                result = management.managed_add_key(person, args)
            self.event["target"] = f'{result["id"]} → {person["id"]} · @{result["groupId"]}'
            return result
        if op == "managed-groups" and person["role"] == "group_admin":
            if data.get("node", "local") != "local" or args:
                self.trace("denied", {}, actor, "local")
                raise Problem(accounts.DENIED, 403)
            return accounts.managed_groups(person)
        if person["role"] != "admin":
            self.trace("denied", {}, actor, "local")
            raise Problem(accounts.DENIED, 403)
        if op in ("oidc-settings", "oidc-test", "oidc-save", "oidc-bind"):
            if data.get("node", "local") != "local":
                self.trace("denied", {}, actor, "local")
                raise Problem("登录安全只允许本机操作", 403)
            if op != "oidc-settings":
                self.trace(op, {}, actor, "local")
            return oidc_action(op, args, person, sid, self.event if op != "oidc-settings" else None)
        self.trace(op, args, actor, data.get("node", "local"))
        if op == "support-visibility":
            if data.get("node", "local") != "local":
                raise Problem("只能更改本机的赞助设置", 403)
            if set(args) != {"visible"} or type(args["visible"]) is not bool:
                raise Problem("赞助设置无效")
            with lock:
                write("support-visible.json", args["visible"])
            self.event["target"] = "on" if args["visible"] else "off"
            return {"supportVisible": args["visible"]}
        if op in ("nodes", "add-node", "remove-node"):
            return manage(op, args)
        node = data.get("node", "local")
        if node == "local":
            return local(op, args)
        return peer(nodes()[node], op, args)

    def trace(self, op, args, actor, node):
        if op in management.READS | {"security","live","costs","pools","fleet","fleet-preview","advice"}:
            return
        target = args.get("pin") or args.get("id") or args.get("agent") or args.get("version") or ""
        if op in ("create-user", "add-node", "add-key", "add-provider", "save-group"):
            target = args.get("name", "")
        if op in ("assign-key", "add-key"):
            target = str(target) + " → " + str(args.get("userId") or "未绑定")
        if op in ("user-limit", "pool-limit", "limit-key", "reset-limit-key"):
            target = str(target) + " · " + str(args.get("window") or args.get("index", ""))
        if op == "configure-login":
            target = str(target) + " → " + str(args.get("role", ""))
            if args.get("role") == "group_admin" and isinstance(args.get("managedGroups"), list):
                target += " · " + ", ".join(str(g) for g in args["managedGroups"][:20])
        if op == "scope-save":
            target = str(args.get("expected",""))[:16] + " · " + str(len(args.get("users") or [])) + " 位用户"
        if op == "batch":
            target = " ".join(str(args.get(f, ""))[:40] for f in ("batchId","action","id","userId","group"))
        if op == "fleet-apply":
            target = str(args.get("action",""))+" · "+str(args.get("name",""))
        if op in ("callback", "cancel", "save-daily","restore","restore-preview","backup"):
            target = ""
        if op in ("daily-test", "daily-resend", "daily-regenerate"):
            target = args.get("day", "") if re.fullmatch(r"[0-9-]{10}", str(args.get("day", ""))) else ""
        self.event = dict(op=op, target=str(target), actor=actor, node=str(node),
                          ip=getattr(self,'ip',self.client_address[0]))

    def do_POST(self):
        self.event = None
        status = 200
        try:
            result = self.handle_api()
        except Problem as error:
            status, result = error.status, {"error": str(error)}
        except (ValueError, KeyError, TypeError, AttributeError):
            status, result = 400, {"error": "参数或网关数据格式有误"}
        except (OSError, management.sqlite3.Error):
            status, result = 503, {"error": "服务读写失败"}
        if self.event:
            try:
                management.record(**self.event, status=status)
            except management.sqlite3.Error:
                print("audit write failed", file=sys.stderr)
        self.reply(result, status)


if __name__ == "__main__":
    os.umask(0o077)
    required = ("GATEWAY_KEY","GATEWAY","NODE_NAME","ORIGIN","PASSWORD_HASH","CONTROL_ID","PEER_TOKEN")
    if not all(os.getenv(k,"").strip() for k in required):
        raise SystemExit("节点缺少必要环境变量，请检查 console.env")
    if not re.fullmatch(admin_password.FORMAT, os.environ["PASSWORD_HASH"]):
        raise SystemExit("PASSWORD_HASH 格式无效，请检查 console.env")
    security.networks("ALLOWED_NETWORKS")
    management.initialize()
    alerts.initialize()
    threading.Thread(target=alerts.monitor, daemon=True).start()
    threading.Thread(target=reporting.scheduler, daemon=True).start()
    threading.Thread(target=management.monitor, daemon=True).start()
    ThreadingHTTPServer((os.getenv("LISTEN","127.0.0.1"), int(os.getenv("PORT", "18425"))), Handler).serve_forever()
