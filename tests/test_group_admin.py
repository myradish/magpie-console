"""Group readers can inspect quota snapshots but cannot spend reset credits."""

import json
import os
import time
import unittest
from unittest.mock import patch

import test_portal
import gateway as gw
import management as m
import security


class GroupAdmin(unittest.TestCase):
    def setUp(self):
        self.t = t = test_portal.PortalTest()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.root = t.api("login", dict(name="madmin", password="builtin"))
        self.groups = [
            dict(id="g1", name="First", accounts=["pin-a", "api/key", "pin-a"]),
            dict(id="g2", name="Second", accounts=["pin-b", "pin-a"]),
        ]
        self.rows = [
            dict(
                pin="pin-a",
                user="alice@example.org",
                alias="secret-alias",
                stamp="secret-stamp",
                provider="codex",
                plan="Pro",
                balance="12 credits",
                on=True,
                windows=[
                    dict(
                        name="5 hours",
                        remaining=0,
                        resetsAt="2027-01-01T00:00:00Z",
                        private="secret-extra",
                    )
                ],
                resets=dict(
                    count=2, until="2027-01-02T00:00:00Z", each=[dict(id="secret-id")]
                ),
            ),
            dict(
                pin="pin-b",
                user="other@example.org",
                plan="Outside",
                resets=dict(count=3, byWindow=True, weekly=2, fiveHour=1),
            ),
            dict(pin="pin-c", plan="NoGroup"),
        ]
        for name, data in [("groups", self.groups), ("gateway", self.rows)]:
            stub = patch.object(gw, name, return_value=data)
            setattr(self, name + "_mock", stub.start())
            self.addCleanup(stub.stop)
        self.cfg = dict(
            id=t.uid, role="group_admin", password=t.pw, managedGroups=["g1"]
        )
        t.api("configure-login", self.cfg, self.root)
        self.sid = t.api("login", t.login)

    def test_personal_limits_do_not_expose_native_identities(self):
        row = dict(id="a", limit=dict(period="days", days=7, tokens=10),
                   moreLimits=[dict(period="account", account="private@example.org",
                                    accountWindow="private", usedPct=80)])
        with patch.object(gw, "keys", return_value=[row]), patch.object(
            gw, "ledger", return_value=dict(rows=[], callerKey=[])
        ):
            data = self.t.api("personal", sid=self.sid)
        self.assertNotIn("private", str(data))
        self.assertEqual(data["keys"][0]["moreLimits"], [dict(period="account", usedPct=80)])

    def test_group_admin_cannot_change_support(self):
        self.t.failure(403, "support-visibility", {"visible": False}, self.sid)

    def view(self):
        return self.t.api("managed-groups", sid=self.sid)

    def test_allowlist_and_no_cross_group_leaks(self):
        with m.db() as c:
            c.execute(
                "INSERT INTO pool_limits VALUES('g1',?)",
                (json.dumps({"5h": {"calls": 2}}),),
            )
            c.execute(
                "INSERT INTO pool_limits VALUES('g2',?)",
                (json.dumps({"5h": {"calls": 999}}),),
            )
        data = self.view()
        self.gateway_mock.assert_called_once_with("subscriptions", {})
        self.assertEqual(data["subscriptions"], 1)
        (g,) = data["groups"]
        self.assertEqual(
            (g["name"], g["members"], g["budgets"]["5h"]["calls"]), ("First", 2, 2)
        )
        (sub,) = g["subscriptions"]
        self.assertEqual(sub["windows"][0]["remaining"], 0)
        self.assertEqual(sub["windows"][0]["resetsAt"], "2027-01-01T00:00:00Z")
        self.assertEqual(sub["resets"], dict(count=2, until="2027-01-02T00:00:00Z"))
        self.assertEqual(sub["plan"], "Pro")
        for label in (
            "secret",
            "pin-",
            "@example",
            "api/key",
            "Second",
            "Outside",
            "NoGroup",
            "999",
        ):
            self.assertNotIn(label, str(data))

    def test_denied_mutations_and_scope_injection(self):
        t = self.t
        for op in (
            "codex-reset",
            "refresh",
            "subscriptions",
            "groups",
            "group-usage",
            "users",
            "keys",
            "configure-login",
            "nodes",
            "scope-view",
            "enable",
            "disable",
            "audit",
            "backup",
            "fleet",
            "pools",
            "pool-limit",
            "routes",
            "save-route",
            "remove-route",
            "save-group",
            "remove-group",
            "install",
        ):
            t.failure(403, op, dict(id="g1", pin="pin-a", role="admin"), self.sid)
        t.failure(403, "managed-groups", dict(id="g2"), self.sid)
        t.failure(403, "managed-groups", sid=self.sid, node="other")
        t.failure(403, "revoke-session", dict(id=t.web.session_id(self.root)), self.sid)
        self.gateway_mock.assert_not_called()
        self.assertEqual(len(t.api("security", sid=self.sid)["sessions"]), 1)
        with patch.object(gw, "keys", return_value=[]):
            self.assertEqual(t.api("personal", sid=self.sid)["keys"], [])
        self.assertEqual(m.owner_id(m.directory()[1], "a"), t.uid)

    def test_membership_and_revoke(self):
        t = self.t
        self.groups[0]["accounts"] = ["pin-b"]
        self.assertNotIn("Pro", str(self.view()))
        self.groups.pop(0)
        self.assertEqual(self.view(), dict(groups=[], missing=1, subscriptions=0))
        t.api("configure-login", dict(id=t.uid, role="user"), self.root)
        t.failure(401, "managed-groups", sid=self.sid)
        t.failure(403, "managed-groups", sid=t.api("login", t.login))
        self.assertEqual(m.user_list()["users"][0]["managedGroups"], [])

    def test_group_change_revokes_inflight_read(self):
        t = self.t

        def revoke(op, args):
            t.api("configure-login", dict(id=t.uid, role="disabled"), self.root)
            return self.rows

        self.gateway_mock.side_effect = revoke
        t.failure(401, "managed-groups", sid=self.sid)
        t.failure(401, "login", t.login)
        with m.db() as c:
            self.assertFalse(c.execute("SELECT * FROM managed_groups").fetchall())

    def test_grants_validation_and_deletion_guard(self):
        t = self.t
        for gids, code in [([], 400), ("g1", 400), (["g1", "gone"], 409), ([{}], 400)]:
            t.failure(
                code, "configure-login", dict(self.cfg, managedGroups=gids), self.root
            )
        t.failure(
            400,
            "configure-login",
            dict(self.cfg, managedGroups=["g2"], password="bad"),
            self.root,
        )
        t.failure(409, "remove-group", dict(id="g1"), self.root)
        self.assertEqual(self.view()["groups"][0]["name"], "First")
        t.api(
            "configure-login",
            dict(self.cfg, password="", managedGroups=["g1", "g2", "g1"]),
            self.root,
        )
        t.failure(401, "me", sid=self.sid)
        self.sid = t.api("login", t.login)
        data = self.view()
        self.assertEqual((len(data["groups"]), data["subscriptions"]), (2, 2))
        self.assertEqual(data["groups"][1]["subscriptions"][0]["resets"]["weekly"], 2)
        t.api(
            "password",
            dict(password=t.pw, newPassword="new-user-password", managedGroups=[]),
            self.sid,
        )
        self.sid = t.api("login", dict(t.login, password="new-user-password"))
        self.assertEqual(self.view(), data)
        with patch.object(gw, "keys", return_value=[]):
            m.change_user("delete-user", dict(id=t.uid))
        with m.db() as c:
            self.assertFalse(c.execute("SELECT * FROM managed_groups").fetchall())

    def test_oidc_factor_and_role(self):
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
                proof="browser",
                state=security.stash(dict(kind="oidc", proof="browser", cfg={"revision": "env"})),
                code="mock",
            )
            pending = t.api("oidc-finish", params)
            self.sid = t.api(
                "oidc-otp",
                dict(
                    ticket=pending["ticket"],
                    proof="browser",
                    otp=security.code(secret, step),
                ),
            )
            self.assertEqual(t.api("me", sid=self.sid)["role"], "group_admin")
            self.assertEqual(self.view()["subscriptions"], 1)

    def test_quota_identity_never_crosses_explicit_pins(self):
        data = {
            "accounts": {
                "data": [
                    dict(kind="account", user="same", provider="codex", pin="pin-a")
                ]
            },
            "quotas?kept=1&holds=0": {
                "data": [
                    dict(
                        kind="subscription",
                        user="same",
                        provider="codex",
                        pin="pin-b",
                        balance="outside",
                    )
                ]
            },
        }
        with patch.object(gw, "api", side_effect=data.__getitem__):
            self.gateway_mock.return_value = gw.subscriptions(False)
        self.assertNotIn("outside", str(self.view()))
