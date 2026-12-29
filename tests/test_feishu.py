from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_console import gateway as gw, management as m
import alerts
import cards
import reporting as r


class FeishuTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.DB = Path(tmp.name) / "management.db"
        m.initialize()
        alerts.initialize()
        self.now = datetime(2026, 12, 23, 22, tzinfo=r.BEIJING)
        self.cfg = dict(alerts.DEFAULTS, enabled=True, notify=True, subscription=10, user=0, key=0)
        r.settings("save-daily", dict(hook="https://open.feishu.cn/open-apis/bot/v2/hook/mock-example",
                                       enabled=False, includeDetails=True, displayName="研发"))
        alerts.settings("save-alerts", self.cfg)
        self.window = dict(name="7 days", used=90, resetsAt="2026-12-25T15:00:00Z")
        self.account = dict(pin="private-pin", user="test@example.org", issue=False,
                            provider="Codex", plan="Plus", windows=[self.window], resets={"count":1})

    def test_subscription_boundary_dedup_and_recovery(self):
        with patch.object(gw, "gateway", return_value=[self.account]), patch.object(r, "deliver") as send:
            alerts.poll()
            alerts.poll()
            send.assert_called_once()
            card = send.call_args.args[1]
            self.assertEqual(card["header"]["template"], "red")
            text = cards.as_text(card)
            for part in ("研发", "test@example.org", "订阅额度不足", "Codex", "Plus", "7D", "剩余 10.0%",
                         "阈值 ≤ 10%", "重置 12-25 23:00", "账号重置次数 1", "北京时间"):
                self.assertIn(part, text)
            for private in ("private-pin", "账号 01", "mock-example"):
                self.assertNotIn(private, text)
            self.window.update(used=None, remaining=float("nan"))
            alerts.poll()
            send.assert_called_once()
            self.window.update(remaining=45, resetsAt=None)
            alerts.poll()
            recovery = send.call_args.args[1]
            self.assertEqual(recovery["header"]["template"], "green")
            self.assertIn("剩余 45.0%", cards.as_text(recovery))
            self.assertIn("重置 未知", cards.as_text(recovery))
            self.assertIn("test@example.org", cards.as_text(recovery))
            self.assertEqual([e["sent"] for e in alerts.settings("alerts", {})["events"]], ["已通知"]*2)

    def test_subscription_alert_matches_list_and_preserves_dedup(self):
        first = dict(self.account, pin="first", alias="团队甲", windows=[])
        email = "project.owner+subscription@example.org"
        self.account.update(label=email, user="internal", until="2026-12-26T12:00:00Z")
        alerts.settings("save-alerts", dict(self.cfg, deadlineDays=3))
        with patch.object(gw, "gateway", return_value=[first, self.account]), \
             patch.object(alerts.time, "time", return_value=self.now.timestamp()), patch.object(r, "deliver") as send:
            alerts.poll()
            text = cards.as_text(send.call_args.args[1])
            self.assertEqual(text.count(email), 2)
            self.assertNotIn("账号 02", text)
            self.assertEqual(alerts.settings("alerts", {"q": email})["total"], 2)
            self.account.update(alias="团队乙")
            alerts.poll()
            send.assert_called_once()
            self.window.update(remaining=50)
            alerts.poll()
            self.assertIn("团队乙", cards.as_text(send.call_args.args[1]))
            self.assertNotIn(email, cards.as_text(send.call_args.args[1]))

    def test_subscription_without_details_is_anonymous(self):
        r.settings("save-daily", dict(enabled=False, includeDetails=False))
        with patch.object(gw, "gateway", return_value=[self.account]), patch.object(r, "deliver") as send:
            alerts.poll()
            text = cards.as_text(send.call_args.args[1])
            self.assertIn("订阅 #", text)
            self.assertNotIn(self.account["user"], text)
            self.assertNotIn(self.account["pin"], text)

    def test_subscription_alert_fallbacks(self):
        with patch.object(gw, "gateway", return_value=[self.account]):
            for value, expected in [(None, "账号 01"), ("   ", "账号 01"), ("sk-secret@example.org", "已隐藏"),
                                    ("https://example.org/token", "已隐藏"), ("小组甲", "小组甲")]:
                self.account.update(user=value)
                row = next(row for row in alerts.samples(self.cfg) if row[0] == "订阅")
                self.assertEqual(row[2], expected)

    def test_hidden_names_and_multi_event_delivery(self):
        r.settings("save-daily", dict(enabled=False, includeDetails=False))
        events = [("用户", f"private{i}/5h", "保密", "5H 已用 92% · 阈值 ≥ 90%", True) for i in range(18)]
        with patch.object(r, "deliver", side_effect=[gw.Problem("timeout"), None]) as send:
            alerts.update(self.cfg, events)
            self.assertEqual(send.call_count, 2)
            for call in send.call_args_list:
                card = call.args[1]
                self.assertLess(cards.size(card), cards.BUDGET)
                self.assertNotIn("保密", str(card))
                self.assertNotIn("private", str(card))
                self.assertIn("92%", str(card))
        rows = alerts.settings("alerts", {})["events"]
        self.assertEqual(sum(e["sent"] == "已通知" for e in rows), 3)
        self.assertEqual(sum(e["sent"] == "通知未确认" for e in rows), 15)

    def test_key_metric_and_deadline(self):
        key = dict(id="secret-id", name="sk-never-share", usedAll=[dict(
            period="hours", hours=5, cost=9, costLimit=10, tokens=20, tokenLimit=100)])
        self.account.update(until="2026-12-26T12:00:00Z", alias="项目一")
        cfg = dict(self.cfg, key=80, deadlineDays=3)
        alerts.settings("save-alerts", cfg)
        with patch.object(gw, "keys", return_value=[key]), patch.object(gw, "gateway", return_value=[self.account]), \
             patch.object(alerts.time, "time", return_value=self.now.timestamp()), patch.object(r, "deliver") as send:
            alerts.poll()
            text = cards.as_text(send.call_args.args[1])
        self.assertIn("5H 已用 90.0% · 阈值 ≥ 80%", text)
        self.assertIn("USD 9.0000 / 10.0000", text)
        self.assertIn("本期截止 2026-12-26 20:00", text)
        self.assertIn("项目一", text)
        self.assertNotIn("sk-never", text)
        self.assertNotIn("secret-id", text)

    def test_daily_platforms_and_cost_rank(self):
        people = {str(i):dict(name="成员"+str(i)) for i in range(6)}
        owners = {i:dict(user_id=i) for i in people}
        owners["extra"] = dict(user_id="5")
        keys = [dict(id=i, calls=1, input=100-int(i), cost=int(i)) for i in people]
        extra = dict(id="extra", calls=2, cache_read=12, cost=3)
        providers = [dict(id="alpha", name="平台甲", calls=6, input=585, cost=15),
                     dict(id="beta", name="平台乙", calls=2, cache_read=12, cost=3)]
        data = dict(calls=8, cost=18, timed=2, ttft_ms=700, accounts=[dict(id=self.account["user"])],
                    rows=[dict(ms=0),dict(ms=2000),dict(ms=1000)],
                    by=dict(provider=providers, callerKey=keys+[extra]))
        def api(path):
            if path.startswith("usage?"):
                return dict(accounts=[dict(provider="Codex", account=self.account["user"], calls=6, cost=15, input=585)])
            return dict(by=dict(callerKey=keys if "provider=alpha" in path else [extra]))
        with patch.object(r,"read_period",return_value=data), patch.object(gw,"api",side_effect=api) as upstream, \
             patch.object(m,"directory",return_value=(people,owners,{})), patch.object(gw,"gateway",return_value=[self.account]):
            public = r.report(self.now)
            upstream.assert_not_called()
            self.assertNotIn("成员", public["text"])
            self.assertNotIn("账号 01", public["text"])
            report = r.report(self.now, details=True)
            self.assertEqual(upstream.call_count, 3)
        text = report["text"]
        for part in ("350 ms（2 条）", "1,500 ms（2 条）", "账号 01\nPlus · Codex · 6 · 585",
                     "平台甲 Token", "平台乙 USD", "01  成员5 · 3 · 107 · 8.0000 · 95 · 5.0000 · 12 · 3.0000"):
            self.assertIn(part, text)
        self.assertNotIn("上游账号", text)
        self.assertEqual(text.count("账号 01"), 1)
        self.assertIn("15.0000 · 10.0% · 12-25 23:00", text)
        self.assertNotIn("成员0", text)
        self.assertNotIn(self.account["user"], str(report))

    def test_subscription_join_and_unavailable_stats(self):
        a = self.account
        b = dict(a, provider="other", pin="p2")
        c = dict(a, user="inactive", pin="p3")
        ledger = {"accounts":[{"id":a["user"]}]}
        groups = [dict(provider=provider, account=a["user"], calls=n, input=n, cost=n)
                  for provider,n in (("Codex",2),("Codex",3),("other",7))]
        with patch.object(gw, "gateway", return_value=[a, b, c, a]):
            with patch.object(gw, "api", return_value=dict(accounts=groups)):
                table,total = r.account_table(ledger)
                self.assertEqual(total,3)
                self.assertEqual([v["c2"] for v in table["rows"]],["7","5","0"])
                self.assertTrue(all(v["c5"] == "10.0%" for v in table["rows"]))
                self.assertEqual([c["display_name"] for c in table["columns"]][5:],["7D 剩余","7D 重置"])
            with patch.object(gw, "api", side_effect=gw.Problem("offline")):
                table,total = r.account_table(ledger)
                self.assertTrue(all(v["c2"] == "未知" for v in table["rows"]))

    def test_dynamic_columns_align_windows_and_balance(self):
        five = dict(name="5 hours", remaining=72, resetsAt="2026-12-23T17:00:00Z")
        accounts = [dict(self.account, windows=[self.window, five]),
                    dict(self.account, user="other", windows=[five], balance=0)]
        with patch.object(gw, "gateway", return_value=accounts):
            table, count = r.account_table({"accounts":[]})
        self.assertEqual(count, 2)
        self.assertEqual([c["display_name"] for c in table["columns"]],
                         ["账号","平台","调用","Token","估算 USD","5H 剩余","5H 重置","7D 剩余","7D 重置","余额(.credits)"])
        self.assertEqual(list(table["rows"][0].values())[5:], ["72.0%","12-24 01:00","10.0%","12-25 23:00","—"])
        self.assertEqual(list(table["rows"][1].values())[5:], ["72.0%","12-24 01:00","—","—","0"])

    def test_cache_hit_rate(self):
        data = dict(input=60, cache_read=60, cache_write=10, cache_unknown=30, output=1000)
        self.assertEqual(r.cache_hit_rate(data), "60.0%")
        self.assertEqual(r.cache_hit_rate(dict(data, cache_hit_rate=0)), "0.0%")
        self.assertEqual(r.cache_hit_rate(dict(data, cache_hit_rate=1)), "100.0%")
        self.assertEqual(r.cache_hit_rate(dict(data, cache_read=0)), "0.0%")
        for item in ({}, dict(input=4, cache_read=0, cache_write=0, cache_unknown=4),
                     dict(input=0, cache_read=0, cache_write=0), dict(cache_hit_rate=float("nan")),
                     dict(cache_hit_rate=110), dict(cache_hit_rate=True)):
            self.assertEqual(r.cache_hit_rate(item), "暂无数据")

    def test_cache_hit_rate_in_preview_and_delivery(self):
        data = dict(by={}, input=100, cache_read=5, cache_write=0, cache_hit_rate=0.8729,
                    errors=2, unpriced=1)
        r.settings("save-daily", dict(enabled=True, sendAt="22:00"))
        with patch.object(r, "read_period", return_value=data) as read, \
             patch.object(gw, "gateway", return_value=[]), patch.object(r, "deliver") as send:
            for details in (False, True):
                preview = r.settings("preview-daily", dict(includeDetails=details))
                self.assertIn("缓存命中率 87.3%", preview["text"])
                self.assertIn("错误 / 未定价 2 次 / 1 次", preview["text"])
            r.run_due(self.now)
            self.assertEqual(read.call_count, 3)
            send.assert_called_once()
            self.assertIn("缓存命中率 87.3%", cards.as_text(send.call_args.args[1]))

    def test_compact_daily_numbers(self):
        for number, expected in ((9999, "9,999"), (10000, "1万"), (15000, "1.5万"),
                                 (12345, "1.23万"), (12350, "1.24万"), (99999999, "1亿"),
                                 (100000000, "1亿"), (345678901, "3.46亿"), (None, "未知")):
            self.assertEqual(r.compact(number), expected)
        self.assertEqual(r.usage_cells(dict(calls=15000, input=100000000, cost=0.0023)),
                         ["1.5万", "1亿", "0.0023"])
        data = dict(calls=15000, input=120000000, output=15000, cache_read=20000,
                    cache_write=50000, cost=12000, timed=15000, ttft_ms=1500000,
                    by=dict(model=[dict(id="demo", calls=15000, input=120000000, cost=12000)]))
        with patch.object(r, "read_period", return_value=data):
            report = r.report(self.now)
        for item in ("调用次数 1.5万 次", "Token 总量 1.2亿", "输入 1.2亿",
                     "输出 1.5万", "缓存读取 2万", "缓存写入 5万", "100 ms（1.5万 条）",
                     "01  demo · 1.5万 · 1.2亿 · 1.2万"):
            self.assertIn(item, report["text"])
        self.assertEqual(data["calls"], 15000)

    def test_credit_suffix_and_account_plan(self):
        for value, expected in ((0, "0"), ("12.30.credits", "12.30"), ("15,000 credits", "1.5万"),
                                ("87.5K credits", "8.75万"), ("100M.CREDITS", "1亿"),
                                ("0.50 · credits", "0.50"), ("12 USD", "12 USD"), (None, "—")):
            self.assertEqual(r.balance_text(value), expected)
        accounts = [dict(self.account, balance="15000.credits"), dict(self.account, user="b", plan="")]
        with patch.object(gw, "gateway", return_value=accounts):
            table, _ = r.account_table({"accounts":[]})
        self.assertEqual(table["columns"][0]["data_type"], "markdown")
        self.assertEqual(table["rows"][0]["c0"], "账号 01\n<text_tag color='neutral'>Plus</text_tag>")
        self.assertEqual(table["rows"][1]["c0"], "账号 02")
        self.assertNotIn("套餐", str(table))
        self.assertEqual(table["columns"][-1]["display_name"], "余额(.credits)")
        self.assertEqual(list(table["rows"][0].values())[-1], "1.5万")
        self.assertNotIn("credits", str(table["rows"]))
        self.assertNotIn("text_tag", cards.as_text(cards.card("日报","blue",[table])))
        accounts[1]["alias"] = "[demo](fake)"
        with patch.object(gw, "gateway", return_value=accounts):
            table, _ = r.account_table({"accounts":[]})
        self.assertEqual(table["columns"][0]["data_type"], "text")
        self.assertEqual(table["rows"][0]["c0"], "账号 01\nPlus")

    def test_oversize_card_and_partial_stats(self):
        name = "示例团队"*8
        users = {str(i):dict(name=name) for i in range(5)}
        owners = {i:dict(user_id=i) for i in users}
        items = [dict(id=str(i), name=name, calls=8, input=1000000000, cost=100) for i in range(50)]
        data = dict(accounts=items, by=dict(model=items, provider=items, callerKey=items))
        accounts = [dict(self.account, user=f"acct-{i}", alias=name, plan=name, windows=[dict(self.window,name=name)]*6) for i in range(50)]
        def query(path):
            if path.startswith("usage?"):
                return dict(accounts=[dict(g,provider=name,account="abc") for g in items])
            raise gw.Problem("offline")
        with patch.object(r,"read_period",return_value=data), patch.object(gw,"api",side_effect=query), \
             patch.object(m,"directory",return_value=(users,owners,{})), patch.object(gw,"gateway",return_value=accounts):
            result = r.report(self.now, name, details=True)
        self.assertLess(cards.size(result["card"]), 19500)
        self.assertIn("另有", result["text"])
        self.assertIn("未知", result["text"])
        self.assertIn("用户用量 Top 5", result["text"])


class JournalTest(unittest.TestCase):
    def setUp(self):
        import delivery
        from datetime import timedelta
        self.delivery = delivery
        self.delta = timedelta
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.DB = Path(tmp.name) / "management.db"
        m.initialize()
        alerts.initialize()
        self.now = datetime.now(r.BEIJING).replace(hour=22, minute=5, second=0, microsecond=0)
        self.day = self.now.date().isoformat()
        self.hook = "https://open.feishu.cn/open-apis/bot/v2/hook/mock-example"
        self.save(hook=self.hook, secret="sample", includeDetails=True)
        self.card = cards.card("demo", "blue", [cards.block("mock")])
        generate = patch.object(r, "report", return_value={"card": self.card})
        self.generate = generate.start()
        self.addCleanup(generate.stop)
        self.raw_request = gw.request
        post = patch.object(gw, "request", return_value={"code": 0})
        self.post = post.start()
        self.addCleanup(post.stop)

    def save(self, **kwargs):
        return r.settings("save-daily", dict(enabled=True, **kwargs))

    def detail(self):
        return self.delivery.dispatch("daily-detail", {"day": self.day})

    def send(self, detail, op="daily-resend"):
        return self.delivery.dispatch(op, dict(day=self.day, attempts=detail["attempts"],
            revision=detail["revision"], confirm=True))

    def test_scheduled_retry_survives_restart(self):
        self.post.side_effect = [{"code": 11232, "msg": self.hook}, {"code": 0}]
        r.run_due(self.now)
        self.assertFalse(self.detail()["canResend"])
        self.assertEqual(self.detail()["log"][0]["code"], "11232")
        self.assertNotIn(self.hook, str(self.detail()))
        m.initialize()
        r.run_due(self.now + self.delta(seconds=45))
        self.post.assert_called_once()
        r.run_due(self.now + self.delta(minutes=1))
        self.assertEqual(self.detail()["status"], "已发送")
        self.assertEqual(self.detail()["attempts"], 2)
        self.generate.assert_called_once()
        events = alerts.settings("alerts", {"kind": "日报投递"})["events"]
        self.assertEqual([a["active"] for a in events], [0, 1])
        self.assertEqual(self.delivery.dispatch("daily-history", {})["recent"], dict(sent=1, total=1))

    def test_timeout_is_not_retried_and_resend_uses_same_snapshot(self):
        self.post.side_effect = TimeoutError(self.hook)
        r.run_due(self.now)
        r.run_due(self.now + self.delta(minutes=3))
        self.post.assert_called_once()
        d = self.detail()
        self.assertEqual(d["log"][0]["code"], "TIMEOUT")
        self.assertNotIn(self.hook, str(d))
        self.assertEqual(d["card"], self.card)
        self.post.side_effect = None
        self.send(d)
        self.assertEqual(self.post.call_args.kwargs["data"]["card"], self.card)
        self.generate.assert_called_once()
        with self.assertRaises(gw.Problem):
            self.send(d)
        self.assertEqual(self.post.call_count, 2)

    def test_resend_consent_destination_and_stale_revision(self):
        r.run_due(self.now)
        d = self.detail()
        self.save(includeDetails=False)
        self.assertFalse(self.detail()["canResend"])
        with self.assertRaises(gw.Problem):
            self.send(d)
        self.save(includeDetails=True)
        self.assertFalse(self.detail()["canResend"])
        self.save(hook=self.hook+"-new")
        self.save(hook=self.hook)
        self.save(includeDetails=True)
        self.assertFalse(self.detail()["canResend"])
        with self.assertRaises(gw.Problem):
            self.send(self.detail())
        self.post.assert_called_once()

    def test_retry_limits_and_cancellation(self):
        self.post.side_effect = ConnectionRefusedError()
        for minute in [0, 1, 4, 14, 25]:
            r.run_due(self.now + self.delta(minutes=minute))
        self.assertEqual(self.post.call_count, 4)
        self.assertEqual(self.detail()["due"], 0)
        r.run_due(self.now+self.delta(days=1))
        self.save(includeDetails=False)
        r.run_due(self.now+self.delta(days=1,minutes=1))
        self.assertEqual(self.post.call_count, 5)

    def test_legacy_paging_filter_and_retention(self):
        with m.db() as db:
            db.executemany("INSERT INTO deliveries VALUES(?,?,?)",
                [((self.now-self.delta(days=i)).date().isoformat(), 1,
                  "已发送" if i else "发送未确认，请检查飞书群与机器人配置") for i in range(35)])
        get = lambda **kw: self.delivery.dispatch("daily-history", kw)
        self.assertEqual(len(get(offset=25)["rows"]), 10)
        self.assertEqual(get(status="issue")["total"], 1)
        self.assertEqual(get(**{"from":self.day, "to":self.day})["total"], 1)
        self.assertEqual(get()["recent"], dict(total=30,sent=29))
        self.assertIsNone(self.detail()["card"])
        self.assertFalse(self.detail()["canResend"])
        for bad in ({"from":"invalid"}, {"status":"bad"}, {"to":"2024-02-31"}, {"offset":-1}):
            with self.assertRaises(gw.Problem):
                get(**bad)
        self.save(keepDays=7)
        r.run_due(self.now)
        self.assertEqual(get()["total"], 7)
        self.post.assert_not_called()

    def test_options_and_test_message(self):
        for bad in (dict(sendAt="25:00"),dict(intervals=[]),dict(intervals=[True]),dict(retry=1),
                    dict(keepDays=0),dict(revision="stale"),dict(archive="false")):
            with self.assertRaises(gw.Problem):
                self.save(**bad)
        opts = r.settings("daily", {})["options"]
        self.assertEqual(opts["sendAt"], "22:05")
        with self.assertRaises(gw.Problem):
            self.delivery.dispatch("daily-test", opts)
        self.delivery.dispatch("daily-test", dict(opts, confirm=True))
        self.assertEqual(self.post.call_args.kwargs["data"]["msg_type"], "text")
        self.assertIsNone(r.settings("daily", {})["last"])
        self.generate.assert_not_called()

    def test_no_snapshot_and_no_duplicate(self):
        self.save(archive=False)
        self.post.return_value={"code":11232}
        r.run_due(self.now)
        r.run_due(self.now+self.delta(minutes=2))
        self.assertFalse(self.detail()["canResend"])
        self.assertIsNone(self.detail()["card"])
        self.post.assert_called_once()

    def test_catchup_and_crash_reservation(self):
        with m.db() as db:
            db.execute("UPDATE daily SET changed=1")
        r.run_due(self.now + self.delta(minutes=31))
        self.post.assert_not_called()
        self.post.side_effect=SystemExit
        with self.assertRaises(SystemExit):
            r.run_due(self.now + self.delta(minutes=10))
        self.assertEqual(self.detail()["log"][0]["source"], "漏发补查")
        r.run_due(self.now+self.delta(minutes=11))
        self.post.assert_called_once()
        self.assertEqual(self.detail()["due"],0)

    def test_regenerate_failed_statistics(self):
        self.generate.side_effect = ValueError(self.hook)
        r.run_due(self.now)
        self.generate.side_effect = None
        with patch.object(self.delivery,"datetime") as clock:
            clock.now.return_value=self.now+self.delta(minutes=31)
            self.assertFalse(self.detail()["canRegenerate"])
            clock.now.return_value=self.now+self.delta(minutes=2)
            self.send(self.detail(), "daily-regenerate")
        self.post.assert_called_once()
        self.assertEqual(self.detail()["card"],self.card)

    def test_midnight_cleanup_keeps_catchup_reservation(self):
        self.save(keepDays=1, sendAt="23:58")
        with m.db() as db:
            db.execute("UPDATE daily SET changed=1")
        due = self.now.replace(hour=23, minute=58)
        r.run_due(due)
        r.run_due(due + self.delta(minutes=5))
        r.run_due(due + self.delta(minutes=6))
        self.post.assert_called_once()
        r.run_due(due + self.delta(minutes=40))
        self.assertEqual(self.delivery.dispatch("daily-history", {})["total"], 0)

    def test_http_and_transport_diagnostics(self):
        from urllib.error import URLError, HTTPError
        from socket import gaierror
        for error, code, retry in ((URLError(gaierror()), "DNS", True),
                                   (URLError(TimeoutError()), "TIMEOUT", False),
                                   (HTTPError(self.hook, 429, "busy", {}, None), "HTTP 429", True),
                                   (HTTPError(self.hook, 503, "down", {}, None), "HTTP 503", False)):
            with patch.object(gw, "build_opener") as opener, self.assertRaises(gw.Problem) as caught:
                opener.return_value.open.side_effect = error
                self.raw_request(self.hook)
            result = self.delivery.diagnose(caught.exception)
            self.assertEqual((result[0],result[2]), (code,retry))
            self.assertNotIn(self.hook, str(result))
