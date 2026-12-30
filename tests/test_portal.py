import base64
from datetime import datetime, timezone
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_console import load
import accounts
import admin_password
import gateway as gw
import management as m
import reporting as reports


def ledger(period, limit=1):
    key = dict(id="a", calls=2, input=5, output=4, cache_read=1, cost=0.5)
    return dict(calls=2, errors=1, input=5, output=4, cache_read=1, cost=0.5,
                by=dict(callerKey=[key], model=[dict(key, id="demo")]),
                rows=[dict(ms=100, ttft_ms=25, status=200),dict(ms=3000,status=502)],
                series=[dict(time="2026-12-22T00:00:00Z",label="00",by=dict(
                    callerKey={"a":dict(tokens=10,cost=0.5)}))])


class PortalTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        m.DB = self.root / "management.db"
        m.initialize()
        reports.history.clear()
        self.web = load("server", "app/__main__.py")
        self.web.STATE = self.root
        env = patch.dict(os.environ, ORIGIN="https://demo.invalid", NODE_NAME="QA",
                         PASSWORD_HASH=hashlib.sha256(b"builtin").hexdigest())
        env.start()
        self.addCleanup(env.stop)
        self.uid = m.change_user("create-user", dict(name="alice"))["id"]
        self.other = m.change_user("create-user", dict(name="bob"))["id"]
        m.bind(dict(id="a", name="test"), self.uid)
        m.bind(dict(id="b", name="other"), self.other)
        self.pw = "personal-password"
        self.login = dict(name="alice", password=self.pw)
        self.hook = "https://open.feishu.cn/open-apis/bot/v2/hook/test-placeholder"
        self.now = datetime(2026, 12, 22, 14, 0, tzinfo=timezone.utc)

    def api(self, op, args=None, sid="", node="local"):
        h = self.web.Handler.__new__(self.web.Handler)
        payload = json.dumps(dict(op=op, args=args or {}, node=node)).encode()
        h.rfile = io.BytesIO(payload)
        h.path = "/magpie-console/api"
        h.client_address = ("127.0.0.1", 0)
        h.headers = self.web.Handler.MessageClass()
        for k,v in {"Cookie":"mc_session="+sid,"Content-Length":str(len(payload)),
                    "X-MC":"1","Content-Type":"application/json"}.items():
            h.headers[k] = v
        result = h.handle_api()
        return h.cookie if op in ("login","login-start","login-otp","oidc-finish","oidc-otp") and not result else result

    def failure(self, code, *args, **kwargs):
        with self.assertRaises(gw.Problem) as exc:
            self.api(*args, **kwargs)
        self.assertEqual(exc.exception.status, code)

    def test_builtin_pbkdf2_and_invalid_records(self):
        pw = "sample-admin-测试-password"
        record = admin_password.encode(pw)
        with patch.dict(os.environ, PASSWORD_HASH=record):
            self.failure(401, "login-start", dict(name="madmin", password="wrong"))
            self.assertTrue(self.api("login-start", dict(name="madmin", password=pw)))
        for bad in ("", record + "x", record.replace("600000", "999999999"),
                    record.replace("600000", "1"), record[:-1], "x"*64):
            with patch.object(admin_password, "derive") as derive:
                self.assertFalse(admin_password.matches(pw, bad))
                derive.assert_not_called()
        for bad in (None, "", 7, "a"*257, "\udfff"):
            self.assertFalse(admin_password.matches(bad, record))

    def test_local_support_preference(self):
        root = self.api("login", {"name": "madmin", "password": "builtin"})
        self.api("configure-login", dict(id=self.uid, role="user", password=self.pw), root)
        user = self.api("login", self.login)
        op, hide = "support-visibility", {"visible": False}
        self.assertIs(self.api("me", sid=user)["supportVisible"], True)
        self.failure(401, op, hide)
        self.failure(403, op, hide, user)
        self.failure(403, op, hide, root, "other")
        for args in ({}, {"visible": 1}, {"visible": "false"}, dict(hide, extra=1)):
            self.failure(400, op, args, root)
        self.assertEqual(self.api(op, hide, root), {"supportVisible": False})
        self.assertFalse(self.api("me", sid=user)["supportVisible"])
        server = load("restart", "app/__main__.py")
        server.STATE = self.root
        self.assertFalse(server.support_visible())
        (self.root / "support-visible.json").write_text("broken")
        self.assertFalse(self.api("me", sid=root)["supportVisible"])
        self.api(op, {"visible": True}, root)
        self.assertTrue(server.support_visible())

    def test_local_support_images(self):
        handler = self.web.Handler.__new__(self.web.Handler)
        with patch.object(handler, "reply") as reply:
            for name in ("wxpay.png", "alipay.png"):
                handler.path = self.web.PREFIX + name
                handler.do_GET()
                reply.assert_called_with(self.web.asset(name), mime="image/png")
                self.assertTrue(self.web.asset(name).startswith(b"\x89PNG"))
            self.web.write("support-visible.json", False)
            for name in ("wxpay.png", "alipay.png", "wxpay.jpg", "alipay.jpg"):
                handler.path = self.web.PREFIX + name
                handler.do_GET()
                reply.assert_called_with({}, 404)

    def test_builtin_admin_name_and_reservation(self):
        for name in (None, "", "   ", "admin", "alice"):
            args = {"password": "builtin"}
            if name is not None:
                args["name"] = name
            self.failure(401, "login", args)
        self.failure(401, "login", {"name": "madmin", "password": "wrong"})
        root = self.api("login", {"name": "madmin", "password": "builtin"})
        me = self.api("me", sid=root)
        self.assertEqual((me["name"], me["role"], me["id"]), ("madmin", "admin", ""))
        self.assertEqual(len(self.api("users", sid=root)["users"]), 2)
        self.failure(409, "create-user", {"name": " MADMIN "}, root)
        self.failure(409, "edit-user", {"id": self.uid, "name": "madmin"}, root)
        self.assertEqual(m.directory()[0][self.uid]["name"], "alice")
        self.api("logout", sid=root)
        self.failure(401, "me", sid=root)

    def test_roles_revocation_and_migration(self):
        m.initialize()
        self.failure(401, "login", self.login)
        root = self.api("login", {"name":"madmin", "password":"builtin"})
        cfg = dict(id=self.uid, role="user", password=self.pw)
        self.api("configure-login", cfg, root)
        sid = self.api("login", self.login)
        self.assertEqual(self.api("me", sid=sid)["role"],"user")
        for op in ("users","keys","dashboard","configure-login","audit","save-daily","daily-detail","daily-history","daily-test","daily-resend","daily-regenerate","usage","nodes","install",
                   "routes","save-route","remove-route","scope-view","scope-preview","scope-save","scope-sync","group-usage"):
            self.failure(403, op, dict(id=self.uid, role="admin"),sid)
        self.failure(403,"personal",sid=sid,node="remote")
        self.failure(403,"personal",dict(userId=self.other),sid)
        self.api("configure-login",dict(id=self.uid,role="admin"),root)
        self.failure(401,"me",sid=sid)
        admin = self.api("login", self.login)
        self.assertEqual(len(self.api("users",sid=admin)["users"]),2)
        self.assertNotIn(self.pw,str(self.api("users",sid=root)))
        self.api("configure-login",dict(id=self.uid,role="user"),root)
        self.failure(401,"users",sid=admin)
        sid = self.api("login",self.login)
        m.change_user("disable-user", dict(id=self.uid))
        self.failure(401,"personal",sid=sid)
        m.change_user("enable-user", dict(id=self.uid))
        self.failure(401,"me",sid=sid)
        self.api("configure-login",dict(id=self.uid,role="disabled"),root)
        self.failure(401,"login",self.login)

    def test_personal_scope_and_empty_bindings(self):
        accounts.configure(dict(id=self.uid,role="user",password=self.pw))
        sid = self.api("login",self.login)
        with patch.object(gw,"keys",return_value=[dict(id="a",name="demo",masked="a***"),
                                                  dict(id="b",name="private")]):
            self.failure(403,"personal",dict(callerKey="b"),sid)
            with patch.object(gw,"ledger",return_value=dict(
                    rows=[dict(callerKeyId="a",providerAccount="private",t=datetime.now(timezone.utc).isoformat())],
                    agent=[dict(name="private")],callerKey=[dict(id="a"),dict(id="b", name="private")])) as read:
                result=self.api("personal",sid=sid)
                self.assertEqual(read.call_args.args[0]["callerKey"],"a")
                self.assertNotIn("private",str(result))
                self.assertEqual(result["usage"]["callerKey"],[{"id":"a"}])
                with self.assertRaises(gw.Problem):
                    m.bind(dict(id="a",name="demo"),self.other)
                gw.keys.return_value = []
                self.assertEqual(self.api("personal",sid=sid)["usage"]["total"],0)
                self.assertEqual(read.call_count,1)

    def test_personal_limit_fields_are_scoped_and_keep_counter_order(self):
        accounts.configure(dict(id=self.uid, role="user", password=self.pw))
        sid = self.api("login", self.login)
        root = self.api("login", {"name": "madmin", "password": "builtin"})
        first = dict(period="account", account="vendor/private@example.org", usedPct=85,
                     accountWindow="private window", models=["private/*"], tokens=120)
        more = [dict(period="hours", hours=5, cost=2.5, cacheReads=True, note="private"),
                dict(period="month", monthly={"zone": "private"}), {"period": "private"}]
        key = dict(id="a", limit=first, moreLimits=more,
                   usedAll=[dict(tokens=i) for i in range(4)])
        with patch.object(gw, "keys", return_value=[key]), patch.object(
            gw, "ledger", return_value=dict(rows=[], callerKey=[])
        ), patch.object(m, "last_check", 1), patch.object(m, "last_error", ""), patch.object(
            m, "private_counter_safe", return_value=True
        ):
            response = self.api("personal", sid=sid)
            self.assertNotIn("private", str(response))
            row, = response["keys"]
            self.assertEqual(row["limit"], dict(period="account", usedPct=85, tokens=120, modelScoped=True))
            self.assertEqual(row["moreLimits"], [
                dict(period="hours", hours=5, cost=2.5, cacheReads=True), dict(period="month"), {}
            ])
            self.assertEqual(row["counters"], key["usedAll"])
            admin, = self.api("keys", sid=root)
            self.assertEqual(admin["limit"], first)
            self.assertEqual(admin["moreLimits"], more)

    def test_personal_binding_boundary_and_migration(self):
        with m.db() as c:
            c.execute("DROP TABLE personal_since")
        now = int(self.now.timestamp()) * 10**9
        with patch.object(m.time, "time_ns", return_value=now - 120 * 10**9):
            m.initialize()
        m.initialize()
        self.assertEqual(m.personal_starts(self.uid)["a"], now - 120 * 10**9)
        accounts.configure(dict(id=self.other, role="user", password=self.pw))
        person = accounts.verify("bob", self.pw)
        key = dict(id="c", name="shared", usedAll=[dict(tokens=999)])
        m.change_user("user-limit", dict(id=self.other, window="5h", calls=10))
        with patch.object(m.time, "time_ns", return_value=now - 60 * 10**9):
            m.bind(key, self.other)
        m.bind(key, self.other)
        def read(params):
            self.assertEqual(params["callerKey"], "c")
            self.assertEqual(params["period"], "last:60000ms")
            return dict(total=1, calls=1, rows=[dict(t="2026-12-22T13:59:12.345678900Z",
                        callerKeyId="c", model="new")], callerKey=[dict(id="c", calls=1)])
        args = dict(period="7d", callerKey="c")
        with patch.object(gw, "keys", return_value=[key]), patch.object(m.time, "time_ns", return_value=now):
            with patch.object(gw, "ledger", side_effect=read):
                result = accounts.personal(person, args)
                self.assertEqual(result["usage"]["calls"], 1)
                self.assertEqual(result["profile"]["used"], {})
                self.assertNotIn("usedAll", result["keys"][0])
            with patch.object(gw, "ledger", return_value=dict(rows=[
                    dict(t="2026-12-22T13:58:59Z", callerKeyId="c")])):
                with self.assertRaises(gw.Problem) as exc:
                    accounts.personal(person, args)
                self.assertEqual(exc.exception.status, 502)
            def transfer(params):
                m.bind(dict(id="d",name="new"), self.other)
                return read(params)
            with patch.object(gw, "ledger", side_effect=transfer):
                with self.assertRaises(gw.Problem) as exc:
                    accounts.personal(person, args)
                self.assertEqual(exc.exception.status, 409)

    def test_dashboard_without_samples_and_history(self):
        def read(period, limit=1):
            if period == "all":
                raise gw.Problem("offline", 502)
            return dict(by={}, rows=[], series=[])
        with patch.object(reports, "read_period", side_effect=read), patch.object(gw,"keys",return_value=[]):
            d = reports.dashboard({})
            self.assertIsNone(d["lifetime"])
            self.assertEqual(d["sample"]["first"], {"n": 0})
            self.assertEqual(d["rpm"], 0)
            self.assertEqual(d["ranking"], [])

    def test_per_key_facets_are_scoped_before_merge(self):
        rows = [dict(id=k,calls=i+1) for i,k in enumerate(("a","b","c"))]
        with patch.object(gw,"api",return_value=dict(total=0,by=dict(callerKey=rows))):
            combined = gw.usage({},["a","b"])
        self.assertEqual([(r["id"],r["calls"]) for r in combined["callerKey"]],[("a",1),("b",2)])

    def test_dashboard(self):
        with patch.object(reports,"read_period",side_effect=ledger), patch.object(gw,"keys",return_value=[]):
            d=reports.dashboard({})
        self.assertEqual(d["sample"]["time"]["p99"],3000)
        self.assertEqual(d["sample"]["first"]["n"],1)
        self.assertEqual(d["sample"]["codes"],{"502":1})
        self.assertEqual(d["ranking"][0]["trend"],[[10,0.5]])
        self.assertEqual(d["tpm"],10)
        self.assertEqual(d["active"],1)

    def test_card_alias_quota_and_preview(self):
        reports.settings("save-daily", dict(enabled=True, hook=self.hook, displayName="团队 A", includeDetails=True))
        reports.settings("save-daily", dict(enabled=False))
        m.initialize()
        self.assertEqual(reports.settings("daily", {})["displayName"], "团队 A")
        with self.assertRaises(gw.Problem):
            reports.settings("save-daily", dict(enabled=True, displayName="x"*33))
        quota = [dict(provider="Demo", user="sensitive@example.org", pin="private-pin",
                      alias="生产池", plan="Plus", windows=[
                          dict(name="5 hours", used=40.5, resetsAt="2026-12-22T16:01:00.123456789Z"),
                          dict(name="Weekly", remaining=0), dict(name="Other")])]
        with patch.object(reports,"read_period",side_effect=ledger), patch.object(
                gw,"gateway",return_value=quota), patch.object(gw,"request") as send:
            preview = reports.settings("preview-daily", {"displayName":"临时"})
            self.assertEqual(preview["card"]["header"]["title"]["content"], "Magpie 用量日报 · 临时")
            text = reports.settings("preview-daily", {})["text"]
            self.assertIn("团队 A", text)
            self.assertIn("5H 剩余 · 5H 重置 · 7D 剩余 · 7D 重置 · Other 剩余 · Other 重置", text)
            self.assertIn("59.5% · 12-23 00:01 · 0.0% · 未知 · 未知 · 未知", text)
            self.assertIn("用户用量 Top 1", text)
            self.assertIn("生产池", text)
            self.assertNotIn("sensitive", str(preview))
            self.assertNotIn("private-pin", str(preview))
            send.assert_not_called()
        reports.settings("save-daily", {"remove":True})
        self.assertEqual(reports.settings("daily", {})["displayName"], "")

    def test_upgraded_daily_needs_detail_opt_in(self):
        with m.db() as db:
            db.execute("INSERT INTO daily VALUES(1,?,'',1,1)", (self.hook,))
        m.initialize()
        with patch.object(reports,"read_period",side_effect=ledger), patch.object(
                gw,"gateway",return_value=[]) as upstream, patch.object(gw,"request",return_value={"code":0}) as send:
            self.assertFalse(reports.settings("daily",{})["includeDetails"])
            text = reports.settings("preview-daily",{})["text"]
            self.assertIn("demo",text)
            self.assertNotIn("alice",text)
            reports.run_due(self.now)
            upstream.assert_not_called()
            self.assertNotIn("alice",str(send.call_args))
            self.assertIn("alice", reports.settings("preview-daily",{"includeDetails":True})["text"])
            self.assertFalse(reports.settings("daily",{})["includeDetails"])
            reports.settings("save-daily",dict(enabled=True,includeDetails=True))
            self.assertTrue(reports.settings("daily",{})["includeDetails"])
            other = self.hook+"2"
            with self.assertRaises(gw.Problem):
                reports.settings("save-daily",dict(enabled=True,hook=other,includeDetails=True))
            reports.settings("save-daily",dict(enabled=True,hook=other))
            self.assertFalse(reports.settings("daily",{})["includeDetails"])
            send.assert_called_once()

    def test_card_limits_rank_and_size(self):
        users = {str(i): {"name":f"member-{i:02d}"} for i in range(13)}
        owners = {uid: {"user_id":uid} for uid in users}
        owners["extra"] = {"user_id":"0"}
        keys = [dict(id=uid, calls=1, input=int(uid)) for uid in users]
        models = [dict(id=f"model-{i}", calls=1, input=i) for i in range(8)]
        data = dict(by=dict(callerKey=keys+[dict(id="extra",calls=2,cache_write=1000)],model=models))
        quota = [dict(provider="demo", windows=[dict(name="5 hours", remaining=70)])]*500
        with patch.object(m, "directory",return_value=(users,owners,{})), patch.object(
                reports, "read_period",return_value=data),patch.object(gw, "gateway",return_value=quota):
            result = reports.report(self.now, details=True)
        text = result["text"]
        labels = ["调用次数", "订阅账号", "用户用量 Top 5", "模型用量 Top 5"]
        self.assertEqual([text.index(k) for k in labels], sorted(text.index(k) for k in labels))
        self.assertIn("01  member-00 · 3 · 1,000", text)
        self.assertIn("02  member-12", text)
        self.assertNotIn("member-01", text)
        self.assertIn("01  model-7", text)
        self.assertNotIn("model-2", text)
        self.assertIn("另有",text)
        with patch.object(gw, "request",return_value={"code":0}) as send:
            config = {"hook":self.hook, "secret":"mock"}
            reports.deliver(config,result["card"])
            self.assertLess(len(json.dumps(send.call_args.kwargs["data"])),20000)
            reports.deliver(config, "告警")
            self.assertEqual(send.call_args.kwargs["data"]["msg_type"],"text")

    def test_card_empty_and_quota_failure(self):
        with patch.object(reports,"read_period",return_value={"by":{}}), patch.object(
                gw,"gateway",side_effect=gw.Problem("offline", 502)):
            result = reports.report(self.now, details=True)
            self.assertIn("订阅数据暂不可用",result["text"])
            self.assertIn("暂无已绑定用户调用",result["text"])
            self.assertIn("暂无模型调用",result["text"])

    def test_daily_signature_and_deduplication(self):
        with patch.object(gw, "gateway", return_value=[]), patch.object(reports,"read_period",side_effect=ledger) as read, patch.object(
                gw,"request",return_value={"code":0}) as send:
            reports.run_due(self.now)
            send.assert_not_called()
            reports.settings("save-daily",dict(hook=self.hook,sendAt="22:00",secret="secret",enabled=True,includeDetails=True))
            reports.run_due(self.now.replace(hour=21, minute=59))
            reports.settings("preview-daily",{})
            send.assert_not_called()
            reports.run_due(self.now)
            m.initialize()
            reports.run_due(self.now)
            send.assert_called_once()
            read.assert_called_with("last:24h", 100)
            data=send.call_args.kwargs["data"]
            key=(data["timestamp"]+"\nsecret").encode()
            self.assertEqual(base64.b64decode(data["sign"]),hmac.digest(key,b"","sha256"))
            self.assertEqual(data["msg_type"], "interactive")
            self.assertEqual(data["card"]["header"]["title"]["content"], "Magpie 用量日报")
            self.assertIn("2026-12-21 22:00",str(data["card"]))
            content = str(data["card"])
            self.assertIn("alice", content)
            self.assertNotIn("bob", content)
            self.assertNotIn("QA", content)
            status=reports.settings("daily",{})
            self.assertEqual(status["last"]["status"],"已发送")
            self.assertNotIn(self.hook,str(status))

    def test_daily_pause_remove_and_failed_stats(self):
        reports.settings("save-daily", dict(hook=self.hook,sendAt="22:00", secret="mock-secret", enabled=True))
        reports.settings("save-daily", dict(enabled=False))
        self.assertTrue(reports.settings("daily", {})["signed"])
        with patch.object(reports, "read_period", side_effect=gw.Problem("offline", 502)) as read, \
                patch.object(gw, "request") as send:
            reports.run_due(self.now)
            read.assert_not_called()
            reports.settings("save-daily", dict(enabled=True, clearSecret=True))
            self.assertFalse(reports.settings("daily", {})["signed"])
            reports.run_due(self.now)
            reports.run_due(self.now)
            read.assert_called_once()
            send.assert_not_called()
            reports.settings("save-daily", dict(remove=True))
            status = reports.settings("daily", {})
            self.assertFalse(status["configured"])
            self.assertEqual(status["last"]["status"], "统计失败")

    def test_rejected_response_and_destination(self):
        with self.assertRaises(gw.Problem):
            reports.settings("save-daily",dict(hook=self.hook.replace("cn/","cn.other/"),enabled=True))
        reports.settings("save-daily",dict(hook=self.hook,sendAt="22:00",enabled=True))
        with patch.object(gw,"gateway",return_value=[]), patch.object(
                reports,"read_period",side_effect=ledger),patch.object(gw,"request",return_value={"code":19001}):
            reports.run_due(self.now)
        self.assertIn("未确认",reports.settings("daily",{})["last"]["status"])
        self.assertEqual(m.audit({"failed":"1"})["total"],1)
