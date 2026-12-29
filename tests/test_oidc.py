"""Authentication policy and local HTTPS provider integration. No external account."""
import base64
import hashlib
import io
import json
import os
import secrets
import ssl
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import test_portal
import accounts
import gateway as gw
import management as m
import oidc
import security

try:
    oidc.dependencies()
    READY = True
except gw.Problem:
    READY = False


class OIDC(unittest.TestCase):
    def setUp(self):
        self.t = t = test_portal.PortalTest()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(security.pending.clear)
        self.admin = t.api("login", dict(name="madmin", password="builtin"))
        self.api = lambda op, args=None: t.api(op, args, self.admin)
        self.api("configure-login", dict(id=t.uid, role="user", password=t.pw))
        self.cfg = dict(oidc.DEFAULTS, issuer="https://id.example.org", client="test",
                        revision="env", password="builtin")

    def save(self, **changes):
        args = dict(self.cfg, **changes)
        with patch.object(oidc, "probe", return_value={}):
            self.api("oidc-save", args)
        self.cfg = dict(oidc.current(), password="builtin")

    def user(self, uid=None):
        return next(u for u in self.api("oidc-settings")["users"] if u["id"] == (uid or self.t.uid))

    def bind(self, uid=None, **changes):
        args = dict(self.user(uid), password="builtin", revision=self.cfg["revision"], passwordDisabled=False)
        return self.api("oidc-bind", dict(args, **changes))

    def sign(self, sub="alice-id", **claims):
        state = security.stash(dict(kind="oidc", proof="test", cfg=self.cfg))
        with patch.object(security, "exchange", return_value=dict(sub=sub, **claims)):
            return self.t.api("oidc-finish", dict(state=state, proof="test", code="test"))

    def test_permissions_and_password_confirmation(self):
        t = self.t
        sid = t.api("login", t.login)
        for op in ("oidc-settings", "oidc-test", "oidc-bind", "oidc-save"):
            t.failure(401, op)
            t.failure(403, op, sid=sid)
            t.failure(403, op, sid=self.admin, node="remote")
        self.assertNotIn("users", t.api("security", sid=sid))
        t.failure(403, "oidc-save", dict(self.cfg, password="wrong"), self.admin)
        self.assertEqual(t.api("auth-options"), {"sso": False})
        self.assertEqual(self.api("oidc-settings")["revision"], "env")

    def test_diagnostics_and_disabled_save_without_dependencies(self):
        with patch.object(oidc, "dependencies", side_effect=gw.Problem(oidc.COMPONENTS, 503)):
            self.assertEqual(self.api("oidc-settings")["diagnostic"], oidc.COMPONENTS)
            self.t.failure(503, "oidc-save", dict(self.cfg, enabled=True), self.admin)
            self.api("oidc-save", self.cfg)
            self.assertFalse(security.options())

    def test_invalid_configuration_and_no_public_draft(self):
        for bad in (dict(scopes="profile"), dict(issuer="https://a.example/?x"),
                    dict(issuer="http://id.example.org"), dict(issuer="https://@id.example.org"),
                    dict(issuer="https://a.example\\evil"), dict(issuer="https://a.example:0"),
                    dict(matchEmail=True, scopes="openid"), dict(enabled=1),
                    dict(createUser=True), dict(domains="*.example.org"),
                    dict(organizations="x", orgClaim="")):
            self.t.failure(400, "oidc-save", dict(self.cfg, **bad), self.admin)
        self.save(label="Internal")
        self.assertEqual(self.t.api("auth-options"), {"sso": False})
        self.t.failure(409, "oidc-save", dict(self.cfg, revision="env"), self.admin)

    @unittest.skipUnless(READY, "install requirements-sso.txt")
    def test_legacy_import_encrypted_storage_and_rotation(self):
        raw = secrets.token_urlsafe()
        with patch.dict(os.environ, OIDC_ISSUER=self.cfg["issuer"], OIDC_CLIENT_ID="test",
                        OIDC_USERS=json.dumps({"alice-id": self.t.uid}), OIDC_CLIENT_SECRET=raw):
            self.assertTrue(security.options())
            self.save()
            self.assertFalse(security.options())
            self.assertEqual(self.user()["subject"], "alice-id")
            self.assertNotIn(raw, str(self.api("oidc-settings")))
            self.assertNotIn(raw.encode(), m.DB.read_bytes())
            key = m.DB.parent / "oidc.key"
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            with m.db() as c:
                self.assertEqual(oidc.secret(c, self.cfg), raw)
            key.chmod(0o644)
            self.assertEqual(self.api("oidc-settings")["diagnostic"], oidc.KEY_ERROR)
            key.chmod(0o600)
            self.t.failure(400, "oidc-save", dict(self.cfg, client="other", confirmReset=True), self.admin)
            self.t.failure(400, "oidc-save", dict(self.cfg, client="other", secretMode="clear"), self.admin)
            self.save(client="other", secretMode="clear", confirmReset=True)
            self.assertIsNone(self.user()["subject"])
            self.assertFalse(self.cfg["hasSecret"])

    def test_manual_binding_password_policy_and_unlink(self):
        t = self.t
        self.save(enabled=True, matchEmail=True, createUser=True, domains="example.org")
        old = t.api("login", t.login)
        self.bind(subject="alice-id", passwordDisabled=True)
        t.failure(401, "me", sid=old)
        t.failure(401, "login", t.login)
        claims = dict(email="alice@example.org", email_verified=True)
        sid = self.sign(**claims)
        self.assertEqual(t.api("me", sid=sid)["id"], t.uid)
        self.assertTrue(t.api("security", sid=sid)["passwordDisabled"])
        self.bind(subject="")
        t.failure(401, "me", sid=sid)
        self.assertTrue(t.api("login", t.login))
        with self.assertRaises(gw.Problem):
            self.sign(**claims)
        self.bind(subject="alice-id")
        self.assertTrue(self.sign(**claims))

    def test_verified_matching_requires_enabled_regular_user(self):
        t = self.t
        self.save(enabled=True, matchEmail=True, domains="example.org", organizations="abc,def")
        self.bind(email="Alice@example.org")
        claims = dict(email="alice@example.org", email_verified=True, org_id="abc")
        for bad in (dict(email_verified=1), dict(org_id="ABC"), dict(email="alice@sub.example.org"),
                    dict(org_id=["abc"]), dict(email_verified="true")):
            with self.assertRaises(gw.Problem):
                self.sign(**dict(claims, **bad))
        t.web.local("configure-login", dict(id=t.uid, role="admin"))
        with self.assertRaises(gw.Problem):
            self.sign(**claims)
        t.web.local("configure-login", dict(id=t.uid, role="user"))
        m.change_user("disable-user", dict(id=t.uid))
        with self.assertRaises(gw.Problem):
            self.sign(**claims)
        self.assertIsNone(self.user()["subject"])
        m.change_user("enable-user", dict(id=t.uid))
        sid = self.sign(**claims)
        self.assertEqual(t.api("me", sid=sid)["id"], t.uid)
        self.assertEqual(self.user()["subject"], "alice-id")
        with self.assertRaises(gw.Problem):
            self.sign("other", **claims)
        with self.assertRaises(gw.Problem):
            self.sign(**dict(claims, org_id="other"))

    def test_registration_low_privilege_and_no_recreation(self):
        t = self.t
        self.save(enabled=True, createUser=True, domains="example.org")
        claims = dict(email="new@example.org", email_verified=True, role="admin")
        with self.assertRaises(gw.Problem):
            self.sign(**dict(claims, email_verified=False))
        sid = self.sign(**claims)
        person = t.api("me", sid=sid)
        self.assertEqual(person["role"], "user")
        uid = person["id"]
        self.assertTrue(self.user(uid)["passwordDisabled"])
        self.assertNotIn("@", person["name"])
        self.assertIsNone(accounts.verify(person["name"], ""))
        self.bind(uid, subject="", email="", passwordDisabled=True)
        with self.assertRaises(gw.Problem):
            self.sign(**claims)
        self.bind(uid, subject="alice-id", email=claims["email"], passwordDisabled=True)
        with self.assertRaises(gw.Problem):
            self.bind(uid)
        m.change_user("disable-user", dict(id=uid))
        with self.assertRaises(gw.Problem):
            self.sign(**claims)
        m.change_user("delete-user", dict(id=uid))
        with self.assertRaises(gw.Problem):
            self.sign(**claims)

    def test_conflicts_and_revision(self):
        t = self.t
        self.api("configure-login", dict(id=t.other, role="user", password=t.pw))
        self.save()
        old = self.user()
        self.bind(subject="an-id", email="alice@example.org")
        for changes in (dict(subject="an-id"), dict(email="ALICE@example.org")):
            with self.assertRaises(gw.Problem) as error:
                self.bind(t.other, **changes)
            self.assertEqual(error.exception.status, 409)
        with self.assertRaises(gw.Problem):
            self.bind(loginRevision=old["loginRevision"], subject="stale")
        self.assertEqual(self.user()["subject"], "an-id")

    def test_session_and_pending_invalidation(self):
        self.save(enabled=True)
        self.bind(subject="alice-id")
        sid = self.sign()
        person = self.t.web.sessions[sid][1]
        state = security.stash(dict(kind="oidc", proof="test", cfg=self.cfg))
        ticket = security.stash(dict(kind="otp", proof="test", person=person))
        self.save(label="Changed")
        self.t.failure(401, "me", sid=sid)
        with patch.object(security, "exchange") as exchange:
            self.t.failure(403, "oidc-finish", dict(proof="test", state=state, code="code"))
            exchange.assert_not_called()
        self.t.failure(401, "oidc-otp", dict(ticket=ticket, proof="test"))
        self.assertTrue(self.api("me")["role"] == "admin")

    def test_audit_excludes_credentials_and_tokens(self):
        h = self.t.web.Handler.__new__(self.t.web.Handler)
        h.client_address = ("127.0.0.1", 0)
        h.path = "/magpie-console/api"
        def post(op, args, peer=False):
            data = json.dumps(dict(op=op, args=args)).encode()
            h.rfile = io.BytesIO(data)
            h.headers = h.MessageClass()
            h.headers["X-MC"] = "1"
            h.headers["Content-Type"] = "application/json"
            h.headers["Cookie"] = "mc_session=" + self.admin
            h.headers["Content-Length"] = str(len(data))
            if peer:
                h.path += "/peer"
                h.headers["Authorization"] = "Bearer mock"
            h.reply = lambda body, status: (body, status)
            h.do_POST()
        private = secrets.token_hex(12)
        post("oidc-save", dict(self.cfg, password=private, secret=private, id=private))
        self.save(enabled=True)
        state = security.stash(dict(kind="oidc", proof="test", cfg=self.cfg))
        with patch.object(security, "exchange", side_effect=ValueError(private)):
            post("oidc-finish", dict(proof="test", state=state, code=private))
        with patch.dict(os.environ, PEER_TOKEN="mock"):
            post("oidc-settings", {}, True)
        with m.db() as c:
            audit = [tuple(r) for r in c.execute("SELECT action,target,status FROM audit")]
        self.assertNotIn(private, str(audit))
        self.assertIn(("sso-login", "token", 403), audit)
        self.assertIn(("denied", "", 403), audit)

    @unittest.skipUnless(READY, "install requirements-sso.txt")
    def test_provider_rejections(self):
        issuer = self.cfg["issuer"]
        metadata = dict(issuer=issuer, authorization_endpoint=issuer + "/authorize",
                        token_endpoint=issuer + "/token", jwks_uri=issuer + "/keys")
        for bad in (dict(issuer=issuer + "/"), dict(token_endpoint="http://id.example.org"),
                    dict(jwks_uri=None), dict(code_challenge_methods_supported=["plain"]),
                    dict(response_types_supported=["token"]), dict(token_endpoint_auth_methods_supported=["client_secret_post"])):
            with patch.object(gw, "request", return_value=dict(metadata, **bad)):
                self.t.failure(400, "oidc-test", self.cfg, self.admin)
        with patch.object(gw, "request", side_effect=[metadata, {"keys": []}]):
            self.t.failure(400, "oidc-test", self.cfg, self.admin)
        self.assertFalse(security.options())

    @unittest.skipUnless(READY, "install requirements-sso.txt")
    def test_https_code_flow(self):
        import jwt
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = dict(json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())), kid="qa")
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(hours=1))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.KeyUsage(True, False, True, False, False, True, True, False, False), critical=True)
                .sign(key, hashes.SHA256()))
        pem = self.t.root / "provider.pem"
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        private = self.t.root / "provider.key"
        private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(pem), str(private))
        requests = []

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, obj):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())

            def do_GET(self):
                requests.append((self.path, self.headers.get("Authorization")))
                if self.path == "/keys":
                    self.send({"keys": [jwk]})
                elif self.path == oidc.DISCOVERY:
                    self.send(dict(issuer=issuer, authorization_endpoint=issuer + "/authorize",
                                   token_endpoint=issuer + "/token", jwks_uri=issuer + "/keys"))
                else:
                    self.send_error(404)

            def do_POST(self):
                data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                requests.append((self.path, self.headers.get("Authorization"), data))
                claims = dict(iss=issuer, aud="test", sub="alice-id", nonce=query["nonce"][0],
                              iat=int(time.time()), exp=int(time.time()) + 60)
                self.send(dict(id_token=jwt.encode(claims, key, algorithm="RS256", headers={"kid": "qa"})))

        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        self.addCleanup(server.server_close)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        issuer = "https://localhost:%d" % server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        password = secrets.token_hex(16)
        args = dict(self.cfg, issuer=issuer, enabled=True, label="Company", secretMode="replace",
                    scopes="openid profile email")
        with patch.dict(os.environ, OIDC_PRIVATE_HOSTS=""):
            self.t.failure(502, "oidc-test", args, self.admin)
            self.assertFalse(requests)
            os.environ["OIDC_PRIVATE_HOSTS"] = "localhost"
            self.t.failure(502, "oidc-test", args, self.admin)
            os.environ["SSL_CERT_FILE"] = str(pem)
            self.assertEqual(self.api("oidc-test", args)["keyCount"], 1)
            self.assertFalse(security.options())
            self.api("oidc-save", dict(args, secret=password))
            self.cfg = oidc.current()
            self.bind(subject="alice-id")
            self.assertEqual(self.t.api("auth-options"), dict(sso=True, label="Company"))
            start = self.t.api("oidc-start")
            query = parse_qs(urlsplit(start["url"]).query)
            self.assertEqual(query["scope"], ["openid profile email"])
            self.assertEqual(query["redirect_uri"], ["https://demo.invalid/magpie-console/"])
            self.assertTrue(all(not req[1] and len(req) == 2 for req in requests))
            params = dict(state=query["state"][0], proof=start["proof"], code="temporary")
            sid = self.t.api("oidc-finish", params)
            self.assertEqual(self.t.api("me", sid=sid)["id"], self.t.uid)
            path, auth, body = requests[-2]
            self.assertEqual(path, "/token")
            self.assertEqual(base64.b64decode(auth.split()[1]).decode(), "test:" + password)
            verifier = body["code_verifier"][0]
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
            self.assertEqual(query["code_challenge"], [challenge.decode()])
            self.t.failure(403, "oidc-finish", params)
