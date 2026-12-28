import os
import time
import unittest
from unittest.mock import patch

import test_portal
import test_scopes
import accounts
import gateway as gw
import management as m
import scopes
import security


class PasswordSteps(unittest.TestCase):
    def setUp(self):
        self.t = t = test_portal.PortalTest()
        self.addCleanup(t.doCleanups)
        t.setUp()
        accounts.configure(dict(id=t.uid, role="user", password=t.pw))
        self.seed = "JBSWY3DPEHPK3PXP"
        self.step = int(time.time()) // 30
        with m.db() as c:
            c.execute(
                "INSERT INTO factors VALUES(?,?,?)", (t.uid, self.seed, self.step - 1)
            )
        self.addCleanup(security.pending.clear)

    def begin(self):
        return self.t.api("login-start", self.t.login)["ticket"]

    def test_only_prompt_after_valid_password(self):
        t = self.t
        t.failure(401, "login-start", dict(t.login, password="wrong"))
        t.failure(401, "login-start", dict(t.login, name="unknown"))
        self.assertFalse(t.web.sessions)
        sid = t.api("login-start", dict(name="madmin", password="builtin"))
        self.assertEqual(t.api("me", sid=sid)["role"], "admin")
        ticket = self.begin()
        self.assertEqual(len(t.web.sessions), 1)
        self.assertNotIn(t.pw, str(security.pending[ticket]))
        t.failure(401, "me", sid=ticket)
        t.failure(401, "login-otp", dict(ticket=ticket, otp="abc"))
        proof = dict(ticket=ticket, otp=security.code(self.seed, self.step))
        session = t.api("login-otp", proof)
        self.assertEqual(t.api("me", sid=session)["id"], t.uid)
        t.failure(403, "login-otp", proof)
        t.failure(401, "login-otp", dict(proof, ticket=self.begin()))
        self.assertEqual(t.web.sessions[session][1]["method"], "密码")

    def test_expiry_ip_and_factor_changes(self):
        t = self.t
        args = dict(ticket=self.begin(), otp=security.code(self.seed, self.step))
        with patch.object(security, "client_ip", return_value="192.0.2.1"):
            t.failure(403, "login-otp", args)
        security.pending[args["ticket"]]["expires"] = 0
        t.failure(403, "login-otp", args)
        args["ticket"] = self.begin()
        with m.db() as c:
            c.execute("DELETE FROM factors WHERE uid=?", (t.uid,))
        t.failure(403, "login-otp", args)
        self.assertFalse(t.web.sessions)

    def test_role_revoked_during_login(self):
        t = self.t
        args = dict(ticket=self.begin(), otp=security.code(self.seed, self.step))
        accounts.configure(dict(id=t.uid, role="admin"))
        t.failure(403, "login-otp", args)
        self.assertFalse(t.web.sessions)

    def test_otp_failures_are_rate_limited(self):
        t = self.t
        args = dict(ticket=self.begin(), otp="bad")
        for _ in range(8):
            t.failure(401, "login-otp", args)
        t.failure(429, "login-otp", dict(args, otp=security.code(self.seed, self.step)))
        t.failure(429, "login-start", t.login)
        self.assertFalse(t.web.sessions)


class ManagedKeys(unittest.TestCase):
    def setUp(self):
        self.t = t = test_portal.PortalTest()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.g = g = test_scopes.Grants()
        self.addCleanup(g.doCleanups)
        g.setUp()
        env = patch.dict(os.environ, CONTROL_ID="manager")
        env.start()
        self.addCleanup(env.stop)
        self.cfg = dict(
            id=g.a, role="group_admin", managedGroups=["dev"], password=t.pw
        )
        accounts.configure(self.cfg)
        self.login = dict(name="A", password=t.pw)
        self.sid = t.api("login", self.login)
        self.args = dict(name="new", groupId="dev")

    def issue(self, **kwargs):
        return self.t.api("managed-add-key", dict(self.args, **kwargs), self.sid)

    def test_fixed_owner_group_order_and_restore(self):
        g = self.g
        result = self.t.api("managed-add-key", dict(name="new"), self.sid)
        self.assertEqual(
            result, dict(id="new", groupId="dev", secret="mock", off=False)
        )
        self.assertEqual(m.owner_id(m.directory()[1], "new"), g.a)
        self.assertEqual(g.keys[-1]["accounts"], ["@dev"])
        self.assertFalse(g.keys[-1]["readOnly"])
        self.assertEqual(scopes.fixed_groups(), {"new": "dev"})
        writes = [call.args[0].split("/")[-1] for call in gw.api.call_args_list]
        self.assertEqual(
            writes, ["add-key", "off-key", "accounts-key", "access-key", "on-key"]
        )
        self.assertTrue(gw.api.call_args_list[0].args[1]["readOnly"])
        self.assertNotIn("mock", str(m.key_list()))
        with self.assertRaises(gw.Problem):
            m.dispatch("accounts-key", dict(id="new", values=[]))
        with self.assertRaises(gw.Problem):
            m.dispatch("assign-key", dict(id="new", userId=g.b))
        m.initialize()
        g.keys[-1]["accounts"] = []
        m.sync()
        self.assertEqual(g.keys[-1]["accounts"], ["@dev"])
        self.assertFalse(g.keys[-1]["off"])

    def test_reject_spoofed_fields_remote_and_disallowed_roles(self):
        t = self.t
        for override in (
            dict(groupId="test"),
            dict(userId=self.g.b),
            dict(accounts=[]),
            dict(models=["q/*"]),
            dict(admin=True),
            dict(readOnly=True),
            dict(quotas=True),
        ):
            t.failure(403, "managed-add-key", dict(self.args, **override), self.sid)
        t.failure(403, "managed-add-key", self.args, self.sid, "remote")
        t.failure(403, "add-key", dict(self.args, userId=self.g.a), self.sid)
        accounts.configure(dict(self.cfg, role="user", managedGroups=[]))
        t.failure(401, "managed-add-key", self.args, self.sid)
        t.failure(403, "managed-add-key", self.args, t.api("login", self.login))
        gw.api.assert_not_called()

    def test_multiple_groups_and_narrower_user_policy(self):
        g = self.g
        accounts.configure(dict(self.cfg, managedGroups=["dev", "test"]))
        self.sid = self.t.api("login", self.login)
        self.t.failure(403, "managed-add-key", dict(name="ambiguous"), self.sid)
        g.save([g.a], ["@dev"])
        self.t.failure(
            409, "managed-add-key", dict(name="other", groupId="test"), self.sid
        )
        self.issue()
        g.save([g.a], ["@dev", "@test"], inherit=True)
        self.assertEqual(g.keys[-1]["accounts"], ["@dev"])
        g.save([g.a], [])
        self.assertEqual(g.keys[-1]["accounts"], ["@dev"])
        self.issue(name="other", groupId="test")
        self.assertEqual(g.keys[-1]["accounts"], ["@test"])
        accounts.configure(self.cfg)
        self.assertTrue(g.keys[-1]["off"])
        self.assertFalse(g.keys[-2]["off"])

    def test_empty_group_and_exclusive_conflicts(self):
        g = self.g
        g.groups[0]["accounts"] = []
        self.t.failure(409, "managed-add-key", self.args, self.sid)
        g.groups[0]["accounts"] = [test_scopes.A]
        with m.db() as c:
            c.execute("INSERT INTO scope_users VALUES(?,?,1)", (g.b, '["p/a"]'))
        self.t.failure(409, "managed-add-key", self.args, self.sid)
        gw.api.assert_not_called()

    def test_native_group_does_not_override_fixed_group_or_revocation(self):
        self.issue()
        key = self.g.keys[-1]
        key.update(group="dev", accounts=[])
        gw.api.reset_mock()
        m.sync()
        self.assertTrue(key["off"])
        self.assertIn("原生密钥组", scopes.errors()["new"])
        self.assertEqual(scopes.fixed_groups()["new"], "dev")
        self.assertFalse(any(c.args[0].endswith("/accounts-key") for c in gw.api.call_args_list))
        accounts.configure(dict(id=self.g.a, role="disabled"))
        key.pop("group")
        m.sync()
        self.assertTrue(key["off"])
        self.assertEqual(m.directory()[2]["new"], scopes.REVOKED)

    def test_quota_and_revocation(self):
        g = self.g
        m.dispatch("user-limit", dict(id=g.a, window="5h", calls=8))
        self.assertTrue(self.issue()["off"])
        self.assertTrue(g.keys[-1]["off"])
        m.dispatch("user-limit", dict(id=g.a, window="5h", calls=0))
        self.assertFalse(g.keys[-1]["off"])
        g.ledger = dict(accounts=[dict(provider="p", account="a", calls=5)])
        m.dispatch("pool-limit", dict(id="dev", window="5h", calls=3, expected={}))
        self.assertTrue(g.keys[-1]["off"])
        g.ledger["accounts"] = []
        m.sync()
        self.assertFalse(g.keys[-1]["off"])
        accounts.configure(dict(id=g.a, role="disabled"))
        self.assertTrue(g.keys[-1]["off"])
        self.assertEqual(m.directory()[2]["new"], scopes.REVOKED)
        with self.assertRaises(gw.Problem):
            m.dispatch("on-key", dict(id="new"))
        with self.assertRaises(gw.Problem):
            m.dispatch("remove-group", dict(id="dev"))
        accounts.configure(self.cfg)
        self.assertFalse(g.keys[-1]["off"])
        m.dispatch("remove-key", dict(id="new"))
        self.assertNotIn("new", scopes.fixed_groups())
        self.assertEqual(m.owner_id(m.directory()[1], "new"), g.a)

    def test_failed_write_never_returns_secret(self):
        self.g.fail_op = ("accounts-key", "new")
        self.t.failure(502, "managed-add-key", self.args, self.sid)
        self.assertNotIn("new", [r["id"] for r in self.g.keys])
        self.assertNotIn("new", m.directory()[1])

    def test_failed_activation_cleans_up(self):
        self.g.fail_op = ("on-key", "new")
        self.t.failure(502, "managed-add-key", self.args, self.sid)
        self.assertNotIn("new", [r["id"] for r in self.g.keys])
        self.assertNotIn("new", scopes.fixed_groups())
        self.assertNotIn("new", m.directory()[2])

    def test_revocation_with_broken_catalog_and_manual_pause(self):
        self.issue()
        self.issue(name="kept")
        m.dispatch("off-key", {"id": "kept"})
        gw.catalog.side_effect = gw.Problem("unavailable", 502)
        self.assertIn("warning", accounts.configure(dict(id=self.g.a, role="user")))
        self.assertTrue(self.g.keys[-2]["off"])
        gw.catalog.side_effect = None
        accounts.configure(self.cfg)
        self.assertFalse(self.g.keys[-2]["off"])
        self.assertTrue(self.g.keys[-1]["off"])

    def test_backup_checks_fixed_group(self):
        import backups

        self.issue()
        backup = backups.export()
        backups.restore(dict(package=backup), False)
        with m.db() as c:
            c.execute("DELETE FROM group_keys")
        with self.assertRaises(gw.Problem):
            backups.restore(dict(package=backup), False)

    def test_bad_readback_and_cleanup_failure(self):
        def broken(path, args):
            if path.endswith("/accounts-key"):
                return {}
            return self.g.api(path, args)

        gw.api.side_effect = broken
        self.g.fail_op = ("remove-key", "new")
        self.t.failure(502, "managed-add-key", self.args, self.sid)
        self.assertTrue(self.g.keys[-1]["off"])
        self.assertTrue(self.g.keys[-1]["readOnly"])
        self.assertNotIn("new", m.directory()[1])
        self.assertNotIn(
            "access-key", [c.args[0].split("/")[-1] for c in gw.api.call_args_list]
        )

    def test_unconfirmed_removal_keeps_binding(self):
        self.issue()
        gw.api.side_effect = lambda path, args: (
            {} if path.endswith("/remove-key") else self.g.api(path, args)
        )
        with self.assertRaises(gw.Problem):
            m.dispatch("remove-key", dict(id="new"))
        self.assertEqual(scopes.fixed_groups(), {"new": "dev"})
        with self.assertRaises(gw.Problem):
            m.dispatch("accounts-key", dict(id="new", values=[]))
