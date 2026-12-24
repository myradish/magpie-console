from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_console import load
import alerts
import gateway as gw
import management as m
import operations


class PolicyTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        m.DB = Path(temp.name)/"management.db"
        m.initialize()
        alerts.initialize()
        m.totals, m.last_error, m.last_check = {}, "", 0
        self.a, self.b = [m.change_user("create-user",dict(name=s))["id"] for s in ("A","B")]
        self.keys = [dict(id=id, name=id) for id in ("one","two","other","manual")]
        self.stats = []
        for mock in (patch.object(gw,"keys",side_effect=lambda:self.keys),
                     patch.object(gw,"api",side_effect=self.api)):
            mock.start()
            self.addCleanup(mock.stop)

    def api(self, path, data=None):
        if path.startswith("usage/"):
            return {"by":{"callerKey":self.stats}}
        op = path.split("/")[-1]
        if op == "add-key":
            self.keys.append(dict(id=data["name"],name=data["name"]))
            return dict(keys=self.keys,secret="test")
        key = next(k for k in self.keys if k["id"]==data["key"])
        if op=="remove-key":
            self.keys.remove(key)
        elif op in ("on-key","off-key"):
            key["off"] = op=="off-key"
        elif op=="routing-key":
            key["routing"] = data["routing"]
        elif op=="rename-key":
            key["name"] = data["name"]
        elif op!="rotate-key":
            self.fail(path)
        return {}

    def test_fixed_for_all_writes_and_peers(self):
        with self.assertRaises(gw.Problem):
            m.dispatch("add-key",dict(name="bad"))
        gw.api.assert_not_called()
        m.dispatch("assign-key",dict(userId=self.a,id="one"))
        before = m.personal_starts(self.a)
        for op in ("rename-key","rotate-key","off-key","on-key"):
            m.dispatch(op,dict(id="one", name="changed"))
        for uid in ("",self.b):
            with self.assertRaises(gw.Problem):
                m.dispatch("assign-key",dict(userId=uid,id="one"))
        with self.assertRaises(gw.Problem):
            operations.batch(dict(batchId="f"*16,id="one",action="assign-key",userId=self.b))
        with self.assertRaises(m.sqlite3.IntegrityError), m.db() as c:
            c.execute("INSERT OR REPLACE INTO ownership VALUES(?,?,?)",("one",self.b,"new"))
        m.initialize()
        m.dispatch("assign-key",dict(userId=self.a,id="one"))
        self.assertEqual(m.personal_starts(self.a),before)
        web = load("web","app/__main__.py")
        with patch.object(web,"request",return_value={"version":"0.3.0"}) as remote:
            with self.assertRaises(gw.Problem):
                web.peer(dict(url="https://qa.invalid",token="test"),"assign-key",dict(id="one",userId=self.b))
            self.assertEqual(remote.call_count,1)

    def test_simultaneous_claim(self):
        def claim(uid):
            try:
                m.bind(self.keys[0],uid)
                return uid
            except gw.Problem as exc:
                self.assertEqual(exc.status,409)
        with ThreadPoolExecutor(2) as pool:
            wins = list(filter(None,pool.map(claim,[self.a,self.b])))
        self.assertEqual(wins,[m.directory()[1]["one"]["user_id"]])

    def test_all_keys_all_windows_retire_and_reissue(self):
        for k in self.keys:
            m.bind(k, self.b if k["id"]=="other" else self.a)
        self.keys[-1]["off"]=True
        self.stats = [dict(id=k, calls=n, input=n, output=n, cache_write=n, cache_read=3000,cost=n/100)
                      for k,n in (("one",60),("two",40),("other",200))]
        for w,limit in (("5h",dict(calls=100)),("24h",dict(tokens=300)),("7d",dict(cost=1))):
            m.dispatch("user-limit",dict(id=self.a,window=w,**limit))
            self.assertEqual(m.totals[self.a][w],dict(tokens=300,cost=1,calls=100))
            self.assertEqual(set(m.directory()[2]),{"one","two"})
            self.assertFalse(self.keys[2].get("off"))
        m.dispatch("remove-key",dict(id="one"))
        m.dispatch("add-key",dict(name="new",userId=self.a))
        self.assertEqual(m.totals[self.a]["5h"]["calls"],100)
        self.assertEqual(set(m.directory()[2]),{"two","new"})
        self.assertNotIn("one",m.user_list()["users"][0]["keys"])
        with self.assertRaises(gw.Problem):
            m.dispatch("on-key",dict(id="manual"))
        self.stats=[]
        m.reconcile()
        self.assertEqual([k["id"] for k in self.keys if k.get("off")],["manual"])

    def test_alert_transitions_survive_restart(self):
        cfg = alerts.DEFAULTS.copy()
        for p in (79,81,85,75,83):
            alerts.update(cfg,[("用户","a/5h","User",str(p),p>=80)])
            alerts.initialize()
        events = alerts.settings("alerts",{})["events"]
        self.assertEqual([e["detail"] for e in events],["83","75","81"])
        with patch.object(alerts.reporting,"deliver") as send:
            alerts.poll()
            send.assert_not_called()

    def test_native_controls_and_batch_allowlist(self):
        args=dict(id="one",routing="rotate",expected="")
        for v in ("", "0.1.1234"):
            with self.assertRaises(gw.Problem):
                operations.advanced("routing-key",args,v)
        operations.advanced("routing-key",args,"0.1.7042")
        self.assertEqual(self.keys[0]["routing"],"rotate")
        with self.assertRaises(gw.Problem):
            operations.advanced("routing-key",args,"0.1.7042")
        for action in ("remove-key","codex-reset","add-key"):
            with self.assertRaises(gw.Problem):
                operations.batch(dict(batchId="f"*16,action=action,id="one"))

    def test_legacy_snapshot_and_hook_change(self):
        m.bind(self.keys[0], self.a)
        m.change_user("user-limit",dict(id=self.a,window="5h",calls=100))
        self.stats=[dict(id="one",calls=80)]
        m.reconcile()
        self.assertFalse(m.private_counter_safe(self.a,0))
        c = dict(alerts.DEFAULTS,enabled=True,notify=True,key=0,subscription=0)
        alerts.reporting.settings("save-daily",dict(enabled=False,hook="https://open.feishu.cn/open-apis/bot/v2/hook/test-placeholder"))
        alerts.settings("save-alerts",c)
        with patch.object(alerts.reporting,"deliver") as deliver:
            alerts.poll()
            m.initialize()
            alerts.poll()
            deliver.assert_called_once()
            self.assertNotIn("one",deliver.call_args.args[1])
            alerts.reporting.settings("save-daily",dict(remove=True))
            self.assertFalse(alerts.settings("alerts",{})["config"]["notify"])
            self.stats.clear()
            m.reconcile()
            alerts.poll()
            self.assertEqual(alerts.settings("alerts",{})["events"][0]["active"],0)
            deliver.assert_called_once()

    def test_batch_group_and_window_cap(self):
        a = dict(pin="p", user="qa", provider="native", windows=[dict(name="Weekly")])
        group = dict(id="g", name="group", accounts=["existing"])
        with patch.object(gw,"gateway",return_value=[a]), patch.object(gw,"groups",return_value=[group]) as save:
            operations.batch(dict(action="join-group",id="p",group="g",batchId="b"*16))
            self.assertEqual(save.call_args.args[1]["accounts"],["existing","p"])
        provider = dict(id="native",accountWindowCaps={"qa":{"Weekly":30}})
        def apply(path,data):
            self.assertEqual(path,"admin/provider/windowcap")
            provider["accountWindowCaps"]["qa"]["Weekly"]=data["cap"]
        with patch.object(gw,"providers",return_value=dict(providers=[provider])), patch.object(
                gw,"subscriptions",return_value=[a]), patch.object(gw,"api",side_effect=apply):
            for old,new in [(30,50),(50,0)]:
                self.assertEqual(operations.advanced("windowcap",dict(pin="p",window="Weekly",
                                 expected=old,value=new),"0.1.7042"),dict(value=new))

    def test_failed_pause_does_not_starve_other_keys(self):
        for k in self.keys[:2]:
            m.bind(k,self.a)
        def flaky(path, data=None):
            if data and data.get("key")=="one":
                raise gw.Problem("transient",502)
            return self.api(path,data)
        with patch.object(gw,"api",side_effect=flaky):
            result=m.dispatch("disable-user",dict(id=self.a))
        self.assertIn("warning",result)
        self.assertTrue(self.keys[1]["off"])
        m.reconcile()
        self.assertTrue(self.keys[0]["off"])
