import copy
import io
import json
import os
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import test_portal
import test_scopes
import accounts
import backups
import insights
import pools
import security
from test_console import gateway as gw
from test_console import management as m


class Policy(unittest.TestCase):
    def setUp(self):
        self.t = t = test_scopes.Grants()
        self.addCleanup(t.doCleanups)
        t.setUp()
        env = patch.dict(os.environ, CONTROL_ID="manager")
        env.start()
        self.addCleanup(env.stop)
        self.args = dict(id="dev", window="5h", calls=3, expected={})
        t.ledger = dict(accounts=[dict(provider="p", account="a", calls=3, cost=0.8)])
        pools.snapshot = {}

    def test_pool_aggregates_and_overlapping_keys(self):
        t = self.t
        t.save([t.a], ["@dev", "@test"])
        t.save([t.b], ["@test"])
        m.dispatch("off-key", dict(id="1"))
        m.dispatch("pool-limit", self.args)
        self.assertEqual([bool(k.get("off")) for k in t.keys], [True, True, False, True, False])
        self.assertEqual(pools.view()["groups"][0]["used"]["5h"]["calls"], 3)
        with self.assertRaises(gw.Problem):
            m.dispatch("remove-group", dict(id="dev"))
        with self.assertRaises(gw.Problem):
            m.dispatch("pool-limit", self.args)
        m.dispatch("disable-user", dict(id=t.a))
        t.ledger["accounts"] = []
        m.sync()
        self.assertTrue(t.keys[0]["off"])
        self.assertFalse(t.keys[3]["off"])
        m.dispatch("enable-user", dict(id=t.a))
        self.assertFalse(t.keys[0]["off"])
        self.assertTrue(t.keys[1]["off"])

    def test_partial_failure_preserves_holds_and_enforces_disabled_users(self):
        t = self.t
        t.save([t.a], ["@dev"])
        t.save([t.b], ["@test"])
        m.dispatch("pool-limit", self.args)
        self.assertFalse(t.keys[2].get("off"))
        with patch.object(pools, "monitor", side_effect=gw.Problem("offline", 502)):
            m.dispatch("disable-user", dict(id=t.b))
            self.assertTrue(m.last_error)
            self.assertTrue(t.keys[0]["off"])
            self.assertTrue(t.keys[2]["off"])
        t.ledger["accounts"] = []
        m.sync()
        self.assertFalse(t.keys[0]["off"])
        self.assertTrue(t.keys[2]["off"])

    def test_pool_missing_and_clear(self):
        t = self.t
        t.ledger = {}
        m.dispatch("pool-limit", self.args)
        self.assertTrue(t.keys[0]["off"])
        m.dispatch("pool-limit", dict(self.args, expected={"5h": {"calls": 3}}, calls=0))
        self.assertFalse(t.keys[0]["off"])
        self.assertEqual(pools.limits(), {})

    def test_backup_round_trip(self):
        t = self.t
        t.save([t.a], ["@dev"])
        m.dispatch("pool-limit", dict(self.args, calls=7))
        with m.db() as c:
            c.execute("INSERT INTO daily VALUES(1,'hidden-url','hidden-secret',0,1)")
        package = backups.export()
        self.assertNotIn("hidden", json.dumps(package))
        t.save([t.a], ["@test"])
        m.dispatch("user-limit", dict(id=t.a, window="24h", calls=99))
        m.dispatch("pool-limit", dict(self.args, expected={"5h": {"calls": 7}}, calls=0))
        request = dict(package=package)
        preview = backups.restore(request, False)
        self.assertEqual(preview["keys"], 2)
        self.assertEqual(t.keys[1]["accounts"], ["@test"])
        result = backups.restore(dict(request, expected=preview["expected"]), True)
        self.assertFalse(result["warning"])
        self.assertEqual(t.keys[1]["accounts"], ["@dev"])
        self.assertEqual(m.directory()[0][t.a]["budgets"], {})
        self.assertEqual(pools.limits()["dev"]["5h"]["calls"], 7)
        with m.db() as c:
            self.assertEqual(c.execute("SELECT secret FROM daily").fetchone()[0], "hidden-secret")

    def test_backup_rejects_tampering_drift_and_rebinding(self):
        t = self.t
        pkg = backups.export()
        request = dict(package=pkg)
        p = backups.restore(request, False)
        bad = copy.deepcopy(pkg)
        bad["body"]["tables"]["users"][0][1] = "changed"
        with self.assertRaises(gw.Problem):
            backups.restore(dict(package=bad), False)
        t.keys[0]["off"] = True
        with self.assertRaises(gw.Problem):
            backups.restore(dict(request, expected=p["expected"]), True)
        m.bind(t.keys[3], t.a)
        with self.assertRaises(gw.Problem):
            backups.restore(request, False)

    def test_fleet_node_and_user_revision(self):
        t = self.t
        arg = dict(name="A", identity="qa", action="limit", cost=0.25, window="7d")
        preview = insights.distribute(arg, False)
        self.assertEqual(preview["before"]["id"], t.a)
        arg["expected"] = preview["expected"]
        with self.assertRaises(gw.Problem):
            insights.distribute(dict(arg, identity="other"), True)
        insights.distribute(arg, True)
        self.assertEqual(m.directory()[0][t.a]["budgets"]["7d"], {"cost": 0.25})
        with self.assertRaises(gw.Problem):
            insights.distribute(arg, True)
        arg = dict(name="New", identity="qa", action="create")
        arg["expected"] = insights.distribute(arg, False)["expected"]
        uid = insights.distribute(arg, True)["id"]
        self.assertIn(uid, m.directory()[0])

    def test_health_and_reset_advice(self):
        t = self.t
        version = "0.1.7042"
        reset = datetime.fromtimestamp(time.time() + 300, timezone.utc).isoformat()
        for a in t.subs:
            a["windows"] = [dict(remaining=55, resetsAt=reset)]
        with patch.object(gw, "providers", return_value=dict(providers=[dict(id="p")])):
            suggestion = insights.advice(version)[0]
            self.assertEqual(suggestion["after"], "pace-drain")
            t.subs[0]["issue"] = True
            self.assertIsNone(insights.advice(version)[0]["after"])
            with self.assertRaises(gw.Problem):
                insights.route(dict(id="p", expected=suggestion), version)
            t.subs[0]["issue"] = False
            with patch.object(insights.operations, "advanced", return_value={}) as write:
                insights.route(dict(id="p", expected=suggestion), version)
                self.assertEqual(write.call_args.args[1]["routing"], "pace-drain")

    def test_recovery_estimate(self):
        uid = self.t.a
        now = int(time.time())
        series = [
            dict(by=dict(callerKey={"0": dict(calls=4)})),
            dict(time=datetime.fromtimestamp(now - 3600, timezone.utc).isoformat()),
        ]
        self.assertEqual(
            m.estimate_expiry(series, m.directory()[1], uid, {"calls": 10}, {"calls": 8}, "5h", now),
            now + 14400,
        )
        self.assertEqual(
            m.estimate_expiry([], {}, uid, {"calls": 10}, {"calls": 8}, "5h", now), now + 18000
        )

    def test_group_advice(self):
        self.t.subs.append(dict(pin="p/new", provider="p", issue=True))
        for sub in self.t.subs:
            sub.update(windows=[dict(remaining=70)])
        with patch.object(gw, "providers", return_value=dict(providers=[dict(id="p")])):
            advice = insights.advice("0.1.7042")
            self.assertEqual(
                [(a["groupId"], a["after"]) for a in advice], [("", "usage"), ("dev", "pace")]
            )

    def test_costs_and_live(self):
        data = test_portal.ledger("7d")
        data["by"]["callerKey"][0]["id"] = "0"
        with patch.object(insights.reports, "read_period", return_value=data):
            d = insights.costs({"period": "7d"})
            self.assertEqual(d["subscriptions"][0]["cost"], 0.8)
            self.assertEqual(d["users"][0]["name"], "A")
        with patch.object(
            gw,
            "ledger",
            return_value=dict(callerKey=data["by"]["callerKey"], rows=[dict(callerKeyId="0")]),
        ):
            self.assertEqual(insights.live()["active"], 1)


class Security(unittest.TestCase):
    def setUp(self):
        self.t = t = test_portal.PortalTest()
        self.addCleanup(t.doCleanups)
        t.setUp()
        accounts.configure(dict(id=t.uid, role="user", password=t.pw))
        self.sid = t.api("login", t.login)
        self.root = dict(name="madmin", password="builtin")

    def test_sessions_and_change_password(self):
        t = self.t
        other = t.api("login", t.login)
        admin = t.api("login", self.root)
        entries = t.api("security", sid=self.sid)["sessions"]
        self.assertEqual(len(entries), 2)
        self.assertNotIn(other, str(entries))
        t.failure(403, "revoke-session", dict(id=t.web.session_id(admin)), self.sid)
        t.api("revoke-session", dict(id=t.web.session_id(other)), self.sid)
        t.failure(401, "me", sid=other)
        t.api("password", dict(password=t.pw, newPassword="updated-personal"), self.sid)
        t.failure(401, "me", sid=self.sid)
        t.failure(401, "login", t.login)
        self.assertTrue(t.api("login", dict(t.login, password="updated-personal")))

    def test_two_factor_replay_and_binding(self):
        t = self.t
        root = t.api("login", self.root)
        start = t.api("factor-start", self.root, root)
        step = int(time.time()) // 30
        otp = security.code(start["secret"], step)
        t.api("factor-enable", dict(self.root, ticket=start["ticket"], otp=otp), root)
        t.failure(401, "login", self.root)
        t.failure(401, "login", dict(self.root, otp=otp))
        signed = t.api("login", dict(self.root, otp=security.code(start["secret"], step + 1)))
        self.assertTrue(t.api("security", sid=signed)["factor"])

    def test_access_controls(self):
        t = self.t
        for op in (
            "fleet",
            "fleet-apply",
            "backup",
            "restore",
            "live",
            "costs",
            "pools",
            "pool-limit",
            "apply-route",
        ):
            t.failure(403, op, sid=self.sid)
        t.failure(403, "security", sid=self.sid, node="remote")
        with patch.dict(os.environ, ALLOWED_NETWORKS="192.0.2.0/24"):
            self.assertEqual(security.client_ip("127.0.0.1", {"X-Real-IP": "192.0.2.2"}), "192.0.2.2")
            with self.assertRaises(gw.Problem):
                security.client_ip("203.0.113.2", {"X-Real-IP": "192.0.2.2"})

    def test_oidc_mapping_and_state(self):
        t = self.t
        with (
            patch.dict(
                os.environ,
                OIDC_ISSUER="https://id.example.org",
                OIDC_CLIENT_ID="mc",
                OIDC_USERS=json.dumps({"stable": t.uid}),
            ),
            patch.object(security, "exchange", return_value={"sub": "stable"}),
        ):
            params = dict(
                proof="browser", state=security.stash(dict(kind="oidc", proof="browser", cfg={"revision": "env"})), code="mock"
            )
            sid = t.api("oidc-finish", params)
            self.assertEqual(t.api("me", sid=sid)["id"], t.uid)
            t.failure(403, "oidc-finish", params)
            params["state"] = security.stash(dict(kind="oidc", proof="browser", cfg={"revision": "env"}))
            t.failure(403, "oidc-finish", dict(params, proof="other"))
            m.change_user("disable-user", dict(id=t.uid))
            params["state"] = security.stash(dict(kind="oidc", proof="browser", cfg={"revision": "env"}))
            t.failure(403, "oidc-finish", params)

    def test_oidc_requires_second_factor(self):
        t = self.t
        secret = "JBSWY3DPEHPK3PXP"
        step = int(time.time()) // 30
        with m.db() as c:
            c.execute("INSERT INTO factors VALUES(?,?,?)", (t.uid, secret, step - 1))
        with (
            patch.dict(
                os.environ,
                OIDC_ISSUER="https://id.example.org",
                OIDC_CLIENT_ID="mc",
                OIDC_USERS=json.dumps({"stable": t.uid}),
            ),
            patch.object(security, "exchange", return_value={"sub": "stable"}),
        ):
            params = dict(
                proof="browser", state=security.stash(dict(kind="oidc", proof="browser", cfg={"revision": "env"})), code="mock"
            )
            result = t.api("oidc-finish", params)
            proof = dict(ticket=result["ticket"], proof="browser", otp=security.code(secret, step))
            sid = t.api("oidc-otp", proof)
            self.assertEqual(t.api("me", sid=sid)["id"], t.uid)
            t.failure(403, "oidc-otp", proof)

    def test_oidc_signed_token(self):
        try:
            import jwt
            from cryptography.hazmat.primitives.asymmetric import rsa
        except ImportError:
            self.skipTest("install requirements-sso.txt")
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = dict(json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())), kid="demo")
        issuer = "https://id.example.org"
        cfg = dict(
            issuer=issuer,
            authorization_endpoint=issuer + "/auth",
            token_endpoint=issuer + "/token",
            jwks_uri=issuer + "/keys",
        )
        with (
            patch.dict(os.environ, OIDC_ISSUER=issuer, OIDC_CLIENT_ID="client", OIDC_USERS="{}"),
            patch.object(gw, "request", side_effect=[cfg, dict(keys=[jwk]), dict(keys=[jwk])]),
            patch.object(security, "build_opener") as opener,
        ):
            start = security.begin()
            params = parse_qs(urlsplit(start["url"]).query)
            self.assertEqual(params["code_challenge_method"], ["S256"])
            with self.assertRaises(gw.Problem):
                security.take(params["state"][0], "oidc", "wrong-browser")
            item = security.take(params["state"][0], "oidc", start["proof"])
            with self.assertRaises(gw.Problem):
                security.take(params["state"][0], "oidc", start["proof"])
            claims = dict(
                iss=issuer,
                aud="client",
                sub="stable",
                exp=int(time.time()) + 300,
                iat=int(time.time()),
                nonce=item["nonce"],
            )
            raw = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "demo"})
            opener.return_value.open.side_effect = lambda *a, **kw: io.BytesIO(
                json.dumps(dict(id_token=raw)).encode()
            )
            self.assertEqual(security.exchange(item, "mock")["sub"], "stable")
            with self.assertRaises(ValueError):
                security.exchange(dict(item, nonce="different"), "mock")
