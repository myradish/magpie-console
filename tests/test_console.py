import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import gateway
import management


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        management.DB = self.root / "management.db"
        management.initialize()
        self.web = load("console", "app/__main__.py")
        self.web.STATE = self.root
        self.worker = load("worker", "deploy/update.py")
        self.worker.ROOT = self.root

    def test_accounts_keep_disabled_and_missing_windows(self):
        data = {"accounts": {"data": [
            dict(kind="account", provider="codex", user="one", pin="p1", on=False),
            dict(kind="account", provider="codex", user="two", pin="p2", on=True)]},
            "quotas?kept=1&holds=0": {"data": [
                dict(provider="codex", user="two", pin="p2", kind="subscription", token="sensitive",
                     windows=[dict(name="Weekly", remaining=0), dict(name="5 hours", remaining=25)])]}}
        with patch.object(gateway, "api", side_effect=data.__getitem__):
            rows = gateway.subscriptions(False)
        self.assertEqual(len(rows), 2)
        self.assertFalse(rows[0]["on"])
        self.assertEqual(rows[0]["windows"], [])
        self.assertEqual(rows[1]["windows"][0]["remaining"], 0)
        self.assertNotIn("token", rows[1])

    def test_shared_budgets_manual_hold_and_recovery(self):
        keys = [dict(id=k, name=k, off=k == "c") for k in "abc"]
        uid = management.dispatch("create-user", {"name":"Alice"})["id"]
        for k in keys:
            management.bind(k, uid)
        calls = [dict(id=k, calls=1, input=10, output=5, cache_read=100, cache_write=3, cost=0.5)
                 for k in "ab"]
        def api(route, data=None):
            if route.startswith("usage/"):
                return {"by":{"callerKey":calls}}
            key = next(k for k in keys if k["id"] == data["key"])
            key["off"] = route.endswith("/off-key")
        with patch.object(gateway, "keys", return_value=keys), patch.object(gateway, "api", side_effect=api):
            for window in management.WINDOWS:
                management.dispatch("user-limit", dict(id=uid,window=window,tokens=37,cost=2,calls=3))
            self.assertFalse(keys[0]["off"])
            self.assertEqual(management.totals[uid]["7d"], dict(tokens=36,cost=1,calls=2))
            management.dispatch("user-limit", dict(id=uid,window="5h",calls=2))
            self.assertTrue(all(k["off"] for k in keys))
            self.assertEqual(set(management.directory()[2]), {"a","b"})
            with self.assertRaises(gateway.Problem):
                management.dispatch("on-key", {"id":"a"})
            calls.clear()
            management.reconcile()
            self.assertEqual([k["off"] for k in keys], [False,False,True])
            with self.assertRaises(gateway.Problem):
                management.dispatch("delete-user", {"id":uid})
            self.assertEqual(management.audit({"action":"auto-resume"})["total"], 2)

    def test_user_usage_paging_and_key_intersection(self):
        def ledger(params):
            k = params["callerKey"]
            ids = list(range(299 if k=="a" else 298, -1, -2))
            start = params["offset"]
            return dict(total=150,calls=150,cost=1.5,series=[dict(time=1,label="1",calls=150)],
                        model=[dict(id="m",calls=150)],callerKey=[dict(id=k,calls=150)],agent=[],
                        rows=[dict(t=t,callerKeyId=k) for t in ids[start:start+params["limit"]]])
        with patch.object(gateway,"ledger",side_effect=ledger):
            d = gateway.usage({"offset":225},["a","b"])
            self.assertEqual(d["total"],300)
            self.assertEqual(d["series"][0]["calls"],300)
            self.assertEqual(d["model"][0]["calls"],300)
            self.assertEqual([r["t"] for r in d["rows"]],list(range(74,49,-1)))
            self.assertEqual(gateway.usage({"callerKey":"c"},["a","b"])["total"],0)
            self.assertEqual(gateway.usage({"callerKey":"a"},["a","b"])["total"],150)

    def test_reset_checks_credit_and_prevents_duplicate(self):
        row = dict(kind="account",provider="codex",user="test",pin="p")
        quota = dict(row,resets=dict(count=1,each=[dict(id="unique-credit",until="2099-01-01")]))
        writes = []
        def api(route, data=None):
            if route=="accounts":
                return {"data":[row]}
            if route.startswith("quotas?"):
                return {"data":[quota]}
            writes.append(route)
            return {"code":"reset","windows":1}
        with patch.object(gateway, "api",side_effect=api):
            view = gateway.subscriptions(False)[0]
            self.assertNotIn("unique-credit", json.dumps(view))
            args = dict(pin="p",confirm="p",stamp=view["stamp"])
            for bad in [dict(args,confirm="other"),dict(args,stamp="stale")]:
                with self.assertRaises(gateway.Problem):
                    gateway.subscription_action("codex-reset", bad)
            self.assertFalse(writes)
            self.assertEqual(management.dispatch("codex-reset",args)["code"],"reset")
            with self.assertRaises(gateway.Problem):
                management.dispatch("codex-reset",args)
            quota["resets"]["count"] = 0
            with self.assertRaises(gateway.Problem):
                gateway.subscription_action("codex-reset",args)
            self.assertEqual(writes,["quotas/codex-reset?user=test&credit=unique-credit"])

    def test_audit_query_and_secrets(self):
        h = self.web.Handler.__new__(self.web.Handler)
        h.headers = {}
        h.client_address = ("127.0.0.1", 0)
        for op in ("add-key","callback","assign-key","provider-add-key","login"):
            h.trace(op,dict(id="key1",userId="usr1",key="private",password="private",
                            token="private",url="private"),"admin","local")
            management.record(**h.event,status=403 if op=="login" else 200)
        self.assertNotIn("private",json.dumps(management.audit({})))
        self.assertEqual(management.audit({"q":"usr1","actor":"admin"})["total"],2)
        self.assertEqual(management.audit({"failed":"1"})["rows"][0]["action"],"login")
        self.assertEqual(management.audit({"to":1})["total"],0)

    def test_key_limits_and_provider_secrets(self):
        with patch.object(gateway, "keys",return_value=[dict(id="k",limit={"tokens":50})]):
            with self.assertRaises(gateway.Problem):
                management.key_action("limit-key",dict(id="k",index=0,expected=[],tokens=9,window="7d"))
            for n in ("nan","inf","-5","0.1"):
                with self.assertRaises(gateway.Problem):
                    management.budget({"calls":n})
        data = {"providers":[{"id":"qa","key":"private","keyList":[dict(id="a",key="private")],
                              "account":{"token":"private"}}]}
        with patch.object(gateway,"api",return_value=data):
            self.assertNotIn("private",json.dumps(gateway.providers()))

    def test_sensitive_actions(self):
        with patch.object(gateway, "api", return_value={"keys": [dict(id="id", admin="any")]}) as api:
            with self.assertRaises(gateway.Problem):
                management.dispatch("remove-key", {"id": "id"})
            api.assert_called_once_with("admin/gateway-keys")
        with self.assertRaises(gateway.Problem):
            self.web.local("upgrade", {"version": "latest"})
        self.web.local("upgrade", {"version": "0.1.2345"})
        with self.assertRaises(gateway.Problem):
            self.web.local("upgrade", {"version": "0.1.2346"})

    @patch.dict(os.environ, NODE_NAME="primary", PEER_TOKEN="local-secret")
    def test_nodes(self):
        web = self.web
        row = dict(name="secondary", url="https://secondary.example/magpie-console/", token="b"*40)
        with patch.object(web, "request", return_value={"identity": "secondary"}) as call:
            web.manage("add-node", row)
            listing = web.manage("nodes", {})
            self.assertEqual(len(listing), 2)
            self.assertNotIn("token", listing[1])
            with self.assertRaises(gateway.Problem):
                web.manage("add-node", row)
            call.return_value = [{"plan": "pro"}]
            data = web.peer(web.nodes()[listing[1]["id"]], "subscriptions", {})
            self.assertEqual(data[0]["plan"], "pro")
            self.assertEqual(call.call_args.args[0], row["url"]+"api/peer")
            web.manage("remove-node", listing[1])
            self.assertEqual(len(web.manage("nodes", {})), 1)

    def test_signed_update_and_tamper(self):
        worker = self.worker
        key = self.root / "signing.pem"
        worker.PUBLIC = self.root / "public.pem"
        worker.run("openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", key)
        worker.run("openssl", "pkey", "-in", key, "-pubout", "-out", worker.PUBLIC)
        signature = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", key], input=b"valid")
        job = dict(payload=base64.b64encode(b"valid").decode(), signature=base64.b64encode(signature).decode())
        self.assertEqual(worker.validate(job), b"valid")
        job["payload"] = base64.b64encode(b"invalid").decode()
        with self.assertRaises(subprocess.CalledProcessError):
            worker.validate(job)

    def test_magpie_pin_and_rollback(self):
        w = self.worker
        w.COMPOSE = self.root / "compose.yaml"
        w.PREVIOUS = self.root / "previous.yaml"
        original = b"services:\n  magpie:\n    image: ghcr.io/yetone/magpie:0.1.1\n"
        w.COMPOSE.write_bytes(original)
        ref = w.IMAGE + "@sha256:" + "a"*64
        with patch.object(w, "installed", return_value="0.1.1"), patch.object(
            w, "run", return_value=json.dumps([ref])), patch.object(w, "activate", side_effect=[RuntimeError, None]) as activate:
            with self.assertRaises(RuntimeError):
                w.update_magpie({"action": "upgrade", "version": "0.1.2"})
        self.assertIn(ref.encode(), activate.call_args_list[0].args[0])
        self.assertEqual(activate.call_args_list[1].args, (original, None))

    def test_failed_self_update_restarts_previous_package(self):
        w = self.worker
        w.APP = self.root / "console.pyz"
        w.OLD = self.root / "previous.pyz"
        w.APP.write_bytes(b"before")
        with patch.object(w, "validate", return_value=b"after"), patch.object(
            w, "version", side_effect=[(0, 2, 0), (0, 1, 0)]), patch.object(
                w, "restart_console", side_effect=[RuntimeError, None]) as restart:
            with self.assertRaises(RuntimeError):
                w.update_console({"action": "install"})
        self.assertEqual(restart.call_args.args, (b"before",))


if __name__ == "__main__":
    unittest.main()
