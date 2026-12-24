import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_console import gateway as gw, management as m
import alerts


class EventHistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.DB = Path(tmp.name) / "management.db"
        m.initialize()
        alerts.initialize()

    def test_search_and_page_history(self):
        with m.db() as db:
            db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?)",
                [(i, 1000+i, "用户", "组 Alpha", "5H 90%", i%2, "站内") for i in range(1, 151)])
            db.execute("INSERT INTO events VALUES(151,1200,'密钥','A','24H',1,'通知未确认')")
        def query(**args):
            return alerts.settings("alerts", args)
        self.assertEqual(len(query()["events"]),100)
        results = query(q="alpha",kind="用户",active="0",sent="站内",limit=25,offset=25,
                        **{"from":1020,"to":1120})
        self.assertEqual(results["total"],51)
        self.assertEqual(results["events"][0]["seq"],70)
        self.assertEqual(results["raised"],0)
        self.assertEqual(query(sent="通知未确认")["raised"],1)
        self.assertEqual(query(q="' OR 1=1 --")["total"],0)
        self.assertEqual(query(q="%")["total"],150)
        for bad in ({"limit":101},{"offset":-1},{"from":9,"to":1},{"active":2}):
            with self.assertRaises(gw.Problem):
                query(**bad)

    def test_deadline_opt_in_and_older_clients(self):
        old = dict(enabled=True,user=80,key=80,subscription=0,notify=False,recovery=True)
        with m.db() as db:
            db.execute("INSERT INTO alert_config VALUES(1,?)",(json.dumps(old),))
        self.assertEqual(alerts.settings("alerts",{})["config"]["deadlineDays"],0)
        with patch.object(gw,"gateway") as source:
            alerts.poll()
            source.assert_not_called()
        for value in (-1,31,1.5):
            with self.assertRaises(gw.Problem):
                alerts.settings("save-alerts",dict(old,deadlineDays=value))
        alerts.settings("save-alerts",dict(old,deadlineDays=3))
        alerts.settings("save-alerts",old)
        self.assertEqual(alerts.settings("alerts",{})["config"]["deadlineDays"],3)

    def test_deadline_transition(self):
        cfg=dict(alerts.DEFAULTS,enabled=True,subscription=0,key=0,user=0,deadlineDays=3)
        alerts.settings("save-alerts",cfg)
        account=dict(issue=False,pin="internal-ref",provider="p",windows=[],alias="团队")
        def sample(value):
            account["until"]=value
            alerts.poll()
            return alerts.settings("alerts",{})["events"]
        with patch.object(gw, "gateway", return_value=[account]), patch.object(alerts.time,"time",return_value=1767225600):
            for bad in (None,"","0001-01-01T00:00:00Z","2026-01-02","bad","2026-01-04T00:00:01Z"):
                self.assertFalse(sample(bad))
            self.assertEqual(len(sample("2026-01-04T08:00:00.000000000+08:00")),1)
            alerts.initialize()
            self.assertEqual(len(sample("2026-01-04T00:00:00Z")),1)
            self.assertEqual(len(sample(None)),1)
            self.assertEqual(len(sample("2026-01-03T00:00:00Z")),2)
            rows = sample("2026-02-01T00:00:00Z")
            self.assertEqual([r["active"] for r in rows],[0,1,1])
            self.assertNotIn("internal-ref",str(rows))
            self.assertEqual(len(sample("2026-02-01T00:00:00Z")),3)

    def test_audit_actor_and_batch(self):
        batch="a"*16
        for actor,target in [("user:甲",batch),("user:乙",batch+"b"),("user:甲",batch+"b")]:
            m.record("batch",target+" enable id",actor=actor,ip="::1")
        self.assertEqual(m.audit(dict(actor="user:甲",action="batch",ip="::1"))["total"],2)
        self.assertEqual(m.audit(dict(batchId=batch))["total"],1)
        with self.assertRaises(gw.Problem):
            m.audit(dict(batchId="bad"))

