import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_console import gateway as gw, management as m
import alerts
import operations
import scopes

A, B, C = "p/a", "p/b", "q/c"


class Grants(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.DB = Path(tmp.name)/"management.db"
        m.initialize()
        alerts.initialize()
        m.last_check, m.last_error, m.totals = 0, "", {}
        self.a,self.b = [m.change_user("create-user",{"name":name})["id"] for name in ("A","B")]
        self.keys = [{"id":str(i),"name":"K"+str(i)} for i in range(4)]
        self.keys.append(dict(id="manager",name="internal",admin=True))
        for i in range(3):
            m.bind(self.keys[i], self.a if i<2 else self.b)
        self.groups=[dict(id="dev",name="Dev",accounts=[A,B]),dict(id="test",name="Test",accounts=[C])]
        self.catalog=dict(accounts=[dict(id=k) for k in (A,B,C)],
                          models=[dict(id="p/model",provider="p"),dict(id="q/model",provider="q")])
        self.subs=[dict(pin=p,provider=p[0],user=p[-1]) for p in (A,B,C)]
        self.ledger={}
        self.fail_op=None
        for obj in (patch.object(gw,"keys",side_effect=lambda:copy.deepcopy(self.keys)),
                    patch.object(gw,"catalog",return_value=self.catalog),
                    patch.object(gw,"groups",side_effect=self.group),
                    patch.object(gw,"gateway",return_value=self.subs),
                    patch.object(gw,"api",side_effect=self.api)):
            obj.start()
            self.addCleanup(obj.stop)

    def group(self,op,args):
        if op=="groups":
            return copy.deepcopy(self.groups)
        if op=="save-group":
            next(g for g in self.groups if g["id"]==args["id"]).update(args)
        return {}

    def api(self,path,args=None):
        if path.startswith("usage?"):
            return self.ledger
        if path.startswith("usage/requests?"):
            return dict(by=dict(callerKey=[dict(id="0",calls=8)]))
        op=path.split("/")[-1]
        if op=="add-key":
            self.keys.append(dict(id=args["name"],name=args["name"],readOnly=args.get("readOnly", False)))
            return {"keys":copy.deepcopy(self.keys),"secret":"mock"}
        row=next(k for k in self.keys if k["id"]==args["key"])
        if self.fail_op==(op,row["id"]):
            raise gw.Problem("failure",502)
        if op in ("on-key","off-key"):
            row["off"]=op=="off-key"
        elif op in ("accounts-key","models-key"):
            row.update({op.split("-")[0]:args[op.split("-")[0]]})
        elif op=="access-key":
            row["readOnly"]=args["readOnly"]
        elif op=="remove-key":
            self.keys.remove(row)
        elif op=="rotate-key":
            return {"secret":"rotated"}
        else:
            raise AssertionError(op)
        return {}

    def save(self, ids, refs, **options):
        args=dict(users=ids, refs=refs, mode="allow" if refs else "all", **options)
        preview=m.dispatch("scope-preview",args)
        return m.dispatch("scope-save",dict(args,expected=preview["expected"]))

    def test_native_key_groups_do_not_propagate_access_across_owners(self):
        self.keys[0]["group"] = self.keys[2]["group"] = "dev"
        for op in ("accounts-key", "models-key", "mcp-key", "concurrency-key", "sessions-key", "quotas-key", "access-key"):
            with self.subTest(op=op), self.assertRaisesRegex(gw.Problem, "原生密钥组"):
                m.dispatch(op, dict(id="0", values=[A], limit=1, enabled=True))
        with self.assertRaisesRegex(gw.Problem, "原生密钥组"):
            operations.advanced("routing-key", dict(id="0", routing="pace"), "v0.1.7913")
        with self.assertRaisesRegex(gw.Problem, "原生密钥组"):
            self.save([self.a], ["@dev"])
        gw.api.assert_not_called()

    def test_native_group_drift_pauses_only_the_affected_key(self):
        self.save([self.a], ["@dev"])
        self.keys[0].update(group="dev", accounts=[C])
        self.keys[2].update(group="dev", accounts=[C])
        gw.api.reset_mock()
        m.sync()
        self.assertTrue(self.keys[0]["off"])
        self.assertIn("原生密钥组", scopes.errors()["0"])
        self.assertFalse(self.keys[2].get("off"))
        self.assertFalse(any(c.args[0].endswith("/accounts-key") for c in gw.api.call_args_list))
        self.keys[0].pop("group")
        m.sync()
        self.assertEqual(self.keys[0]["accounts"], ["@dev"])
        self.assertNotIn("0", scopes.errors())

    def test_lifecycle_and_multi(self):
        self.keys[1]["off"]=True
        self.save([self.a],["@dev","@test",A])
        self.assertEqual(self.keys[0]["accounts"],["@dev","@test",A])
        self.assertTrue(self.keys[1]["off"])
        m.dispatch("add-key",dict(userId=self.a,name="new"))
        self.assertEqual(self.keys[-1]["accounts"],self.keys[0]["accounts"])
        operations.batch(dict(batchId="a"*16,action="assign-key",id="3",userId=self.a))
        self.assertEqual(self.keys[3]["accounts"],self.keys[0]["accounts"])
        m.dispatch("rotate-key",{"id":"3"})
        m.dispatch("accounts-key",dict(id="3",values=[C]))
        m.initialize()
        m.sync()
        self.assertEqual(self.keys[3]["accounts"],[C])
        self.save([self.a],[])
        self.assertEqual(self.keys[0]["accounts"],[])
        self.assertEqual(self.keys[3]["accounts"],[C])
        self.assertNotIn("accounts",self.keys[4])
        self.assertFalse(scopes.state()[1])

    def test_preview_stale_and_conflicts(self):
        args=dict(users=[self.a,self.b],refs=["@dev"],mode="allow")
        p=m.dispatch("scope-preview",args)
        self.assertEqual(len(p["changes"]),3)
        self.assertNotIn("accounts",self.keys[0])
        self.keys[1]["accounts"]=[A]
        with self.assertRaises(gw.Problem):
            m.dispatch("scope-save",dict(args,expected=p["expected"]))
        self.save([self.a,self.b],["@dev"])
        self.assertEqual(self.keys[1]["accounts"],[A])
        for op,data in (("accounts-key",dict(id="0",values=[C])),
                        ("models-key",dict(id="0",values=["q/model"])),
                        ("models-key",dict(id="0",values=["group/team"])),
                        ("remove-group",dict(id="dev")),
                        ("save-group",dict(id="dev",name="Dev",accounts=[B]))):
            with self.assertRaises(gw.Problem):
                m.dispatch(op,data)
        m.dispatch("models-key",dict(id="0",values=["p/model"]))
        m.dispatch("accounts-key",dict(id="0",values=[]))
        self.assertEqual(self.keys[0]["accounts"],["@dev"])
        self.assertEqual(self.keys[2]["accounts"],["@dev"])

    def test_exclusive_protects_all_paths(self):
        with self.assertRaises(gw.Problem):
            self.save([self.a],[A],exclusive=True)
        self.save([self.b],["@test"])
        self.keys[3]["accounts"]=[B]
        self.save([self.a],[A],exclusive=True)
        for fn in [lambda:self.save([self.b],["@dev"]),lambda:self.save([self.b],[]),
                   lambda:m.dispatch("accounts-key",{"id":"3","values":[]}),
                   lambda:m.dispatch("save-group",dict(id="test",name="Test",accounts=[A,C])),
                   lambda:operations.batch(dict(action="join-group",id=A,group="test",batchId="a"*16))]:
            with self.assertRaises(gw.Problem):
                fn()
        self.keys[3]["accounts"]=[]
        m.sync()
        self.assertTrue(self.keys[3]["off"])
        self.assertTrue(scopes.errors())
        m.dispatch("accounts-key",dict(id="3",values=[B]))
        self.assertFalse(self.keys[3]["off"])
        self.assertFalse(scopes.errors())

    def test_pause_recovery_quota_and_alert(self):
        self.fail_op=("accounts-key","0")
        result=self.save([self.a],["@dev"])
        self.assertIn("0",result["errors"])
        self.assertTrue(self.keys[0]["off"])
        self.assertEqual(self.keys[1]["accounts"],["@dev"])
        self.assertFalse(self.keys[1]["off"])
        m.dispatch("user-limit",dict(id=self.a,window="5h",calls=8))
        self.fail_op=None
        m.dispatch("scope-sync",{})
        self.assertTrue(self.keys[0]["off"])
        self.assertFalse(scopes.errors())
        m.dispatch("user-limit",dict(id=self.a,window="5h"))
        self.assertFalse(self.keys[0]["off"])
        self.assertEqual([e["active"] for e in alerts.settings("alerts",{"kind":"授权"})["events"]],[0,1])
        self.assertTrue(m.audit({"action":"scope-change"})["total"])

    def test_missing_members_and_out_of_band_drift(self):
        self.save([self.a],["@dev"])
        self.groups[0]["accounts"]=[]
        m.sync()
        self.assertTrue(self.keys[0]["off"])
        self.assertNotEqual(self.keys[0]["accounts"],[])
        self.groups[0]["accounts"]=[B]
        self.keys[0]["accounts"]=[]
        m.sync()
        self.assertEqual(self.keys[0]["accounts"],["@dev"])
        self.assertFalse(self.keys[0]["off"])
        self.assertFalse(scopes.errors())

    def test_partial_pause_and_issuance_cleanup(self):
        self.fail_op=("off-key","1")
        with self.assertRaises(gw.Problem):
            self.save([self.a],[A])
        self.assertNotIn(self.a,scopes.state()[0])
        m.sync()
        self.assertFalse(self.keys[0]["off"])
        self.fail_op=None
        self.save([self.a],[A])
        self.fail_op=("accounts-key","x")
        with self.assertRaises(gw.Problem):
            m.dispatch("add-key",dict(userId=self.a,name="x"))
        self.assertFalse(any(k["id"]=="x" for k in self.keys))
        self.assertNotIn("x",m.directory()[1])

    def test_resource_usage(self):
        self.groups[0]["accounts"]=[A,B,A,C,"invalid"]
        self.subs=self.subs[:2]
        gw.gateway.return_value=self.subs
        self.ledger=dict(accounts=[dict(provider="p",account="a",calls=2,cost=1)],
                         providerKeys=[dict(provider="q",providerKeyId="c",calls=3,cost=0.5)])
        d=m.dispatch("group-usage",dict(id="dev"))
        self.assertEqual(d["totals"]["calls"],5)
        self.assertEqual(d["totals"]["cost"],1.5)
        self.assertEqual(d["missing"],1)
        self.assertEqual(d["accounts"][B]["calls"],0)


    def test_guarded_issue_and_remove(self):
        self.save([self.a], ["@dev"])
        for pin in (A, B):
            with self.assertRaises(gw.Problem):
                m.dispatch("up-remove", dict(id=pin[0],ref=pin[-1]))
        self.keys[2]["accounts"]=[B]
        self.keys[3]["accounts"]=[C]
        self.save([self.a], [A], exclusive=True)
        gw.api.reset_mock()
        with self.assertRaises(gw.Problem):
            m.dispatch("add-key",dict(name="x",userId=self.b))
        gw.api.assert_not_called()

    def test_confirmed_override_and_batch_audit(self):
        self.keys[1]["accounts"]=[C]
        with self.assertRaises(gw.Problem):
            self.save([self.a],[A])
        view=m.dispatch("scope-view",{})
        self.keys[0]["name"]="updated"
        with self.assertRaises(gw.Problem):
            self.save([self.a],[A],inherit=True,revision=view["revision"])
        result=self.save([self.a,self.b],[A],inherit=True)
        self.assertEqual(self.keys[1]["accounts"],[A])
        self.assertEqual(m.audit({"batchId":result["expected"][:16]})["total"],2)
        self.save([self.a],[])
        self.assertEqual(self.keys[1]["accounts"],[])

    def test_model_edit_rejects_drift_and_retry_preserves_manual_off(self):
        self.save([self.a],[A])
        self.keys[1]["accounts"]=[B]
        with self.assertRaises(gw.Problem):
            m.dispatch("models-key",dict(id="1",values=["p/model"]))
        m.dispatch("off-key",dict(id="1"))
        self.fail_op=("accounts-key","1")
        m.sync()
        self.assertTrue(scopes.errors())
        self.fail_op=None
        m.sync()
        self.assertFalse(scopes.errors())
        self.assertTrue(self.keys[1]["off"])
        self.assertEqual(self.keys[1]["accounts"],[A])

