"""Local-only installer checks. No daemon, real gateway or privileged writes."""
import contextlib
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("setup_console", ROOT / "deploy/configure.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        for name, value in (("ROOT", self.directory), ("CONFIG", self.directory / "console.env"),
                            ("OVERRIDE", self.directory / "compose.override.yaml"), ("zh", False)):
            change = patch.object(setup, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.before = Path.cwd()
        self.addCleanup(os.chdir, self.before)
        self.addCleanup(os.umask, os.umask(0o077))

    def configure(self):
        with patch("builtins.input", side_effect=["", "", "", "control"]), patch.object(
            setup.getpass, "getpass", side_effect=["mock-management-value", "synthetic-password", "synthetic-password"]
        ):
            return setup.configure("http://magpie:3425", True)

    def test_defaults_mode_and_no_overwrite(self):
        values = self.configure()
        self.assertEqual(values["ORIGIN"], setup.LOCAL)
        record = values["PASSWORD_HASH"]
        self.assertTrue(record.startswith("pbkdf2_sha256:600000:"))
        self.assertTrue(setup.admin_password.matches("synthetic-password", record))
        self.assertNotEqual(record, self.configure()["PASSWORD_HASH"])
        self.assertNotEqual(values["PEER_TOKEN"], self.configure()["PEER_TOKEN"])
        setup.write_new(setup.CONFIG, "".join(f"{k}={v}\n" for k, v in values.items()))
        self.assertEqual(setup.read_config(), values)
        self.assertEqual(setup.CONFIG.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            setup.write_new(setup.CONFIG, "replaced")
        self.assertNotIn("synthetic-password", setup.CONFIG.read_text())
        setup.CONFIG.chmod(0o644)
        with self.assertRaises(SystemExit):
            setup.read_config()

    def test_legacy_config_and_reset(self):
        values = self.configure()
        values["PASSWORD_HASH"] = hashlib.sha256(b"legacy").hexdigest()
        setup.write_new(setup.CONFIG, "".join(f"{k}={v}\n" for k, v in values.items()))
        self.assertEqual(setup.read_config(), values)
        password = "new-synthetic-password"
        output = io.StringIO()
        with patch.object(sys, "argv", ["setup", "--reset-admin", str(setup.CONFIG)]), \
             patch.object(setup.getpass, "getpass", side_effect=[password, password]), \
             contextlib.redirect_stdout(output):
            setup.main()
        new = setup.read_config()
        record = new["PASSWORD_HASH"]
        self.assertTrue(setup.admin_password.matches(password, record))
        self.assertFalse(setup.admin_password.matches("legacy", record))
        self.assertEqual(new, dict(values, PASSWORD_HASH=record))
        self.assertEqual(setup.CONFIG.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(password, setup.CONFIG.read_text() + output.getvalue())
        self.assertNotIn(record, output.getvalue())

    def test_reset_protects_custom_config_and_interrupted_writes(self):
        path = setup.CONFIG
        original = "# keep\nPASSWORD_HASH=\nDISABLE_UPDATES=1\n"
        setup.write_new(path, original)
        with patch.object(setup, "new_admin_hash", return_value="a"*64), \
             patch.object(os, "replace", side_effect=OSError), self.assertRaises(OSError):
            setup.reset_admin(path)
        self.assertEqual(path.read_text(), original)
        self.assertEqual(list(self.directory.iterdir()), [path])
        with patch.object(setup, "new_admin_hash", return_value="a"*64):
            setup.reset_admin(path)
        self.assertEqual(path.read_text(), original.replace("HASH=", "HASH=" + "a"*64))
        for bad in ("", "PASSWORD_HASH=unknown\n", original + "PASSWORD_HASH=\n"):
            path.write_text(bad)
            with self.assertRaises(SystemExit), patch.object(setup, "new_admin_hash") as prompt:
                setup.reset_admin(path)
            prompt.assert_not_called()
            self.assertEqual(path.read_text(), bad)

    def test_reset_refuses_changed_file(self):
        path = setup.CONFIG
        setup.write_new(path, "PASSWORD_HASH=\n")
        def change():
            path.write_text("# other edit\n")
            return "b"*64
        with patch.object(setup, "new_admin_hash", side_effect=change), self.assertRaises(SystemExit):
            setup.reset_admin(path)
        self.assertEqual(path.read_text(), "# other edit\n")

    def test_read_refuses_links_and_untrusted_overrides(self):
        setup.CONFIG.symlink_to(self.directory / "missing")
        with self.assertRaises(SystemExit):
            setup.read_safe(setup.CONFIG)
        with self.assertRaises(FileExistsError):
            setup.write_new(setup.CONFIG, "data")
        setup.write_new(setup.OVERRIDE, setup.override("magpie_default"))
        self.assertEqual(setup.select_network(), "magpie_default")
        setup.OVERRIDE.write_text(setup.override("other") + "extra: true\n")
        with self.assertRaises(SystemExit):
            setup.select_network()

    def test_custom_settings_preserved(self):
        setup.write_new(setup.CONFIG, "LISTEN=0.0.0.0\n")
        with self.assertRaises(SystemExit):
            setup.read_config()
        self.assertEqual(setup.CONFIG.read_text(), "LISTEN=0.0.0.0\n")

    def test_origin_and_gateway_boundary(self):
        for bad in ("http://public.example", "https://user@example.org", "https://test:99999",
                    "https://test:443", "https://example.org/", "http://localhost:18426", "https://x\ny"):
            self.assertFalse(setup.valid_url(bad, True))
        self.assertTrue(setup.valid_url("https://console.example.org:8443", True))
        setup.check_gateway(setup.LOOPBACK, False, "-")
        setup.check_gateway("https://gateway.example.org", True, "-")
        setup.check_gateway("http://magpie:3425", True, "test")
        for url in (setup.LOOPBACK, "http://gateway.example.org", "http://localhost:3425"):
            with self.assertRaises(SystemExit):
                setup.check_gateway(url, True, "test")

    def test_install_reuses_config_no_secret_in_command_or_output(self):
        values = self.configure()
        setup.write_new(setup.CONFIG, "".join(f"{k}={v}\n" for k, v in values.items()))
        setup.write_new(setup.OVERRIDE, setup.override("demo"))
        original = setup.CONFIG.read_bytes()
        for language, expected in [("en", "access verified"), ("zh", "检查通过")]:
            output = io.StringIO()
            with patch.object(sys, "argv", ["setup", "--install", "--lang", language]), \
                 patch.object(setup.shutil, "which", return_value="/bin/docker"), \
                 patch.object(setup, "health") as health, \
                 patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run, \
                 contextlib.redirect_stdout(output):
                setup.main()
            health.assert_called_once()
            self.assertIn(expected, output.getvalue())
            self.assertIn("--no-recreate", str(run.call_args_list))
            self.assertNotIn(values["GATEWAY_KEY"], output.getvalue() + str(run.call_args_list))
            self.assertEqual(original, setup.CONFIG.read_bytes())

    def test_health_fails_closed(self):
        with patch.object(setup, "ROOT", ROOT), patch.object(setup.time, "sleep"), \
             patch.object(setup, "build_opener") as opener:
            opener.return_value.open.side_effect = OSError()
            with self.assertRaises(SystemExit):
                setup.health()
            self.assertFalse(setup.NoRedirect().redirect_request(None))

    def test_signed_service_is_never_replaced(self):
        with patch.object(sys, "argv", ["setup", "--install", "--systemd"]), \
             patch.object(sys, "platform", "linux"), patch.object(os, "geteuid", return_value=0), \
             patch.object(Path, "is_dir", return_value=True), patch.object(os.path, "lexists", return_value=True), \
             patch.object(subprocess, "run") as run, self.assertRaises(SystemExit):
            setup.main()
        run.assert_not_called()

    def test_partial_install_stops_before_credentials(self):
        with patch.object(sys, "argv", ["setup", "--install", "--systemd"]), \
             patch.object(sys, "platform", "linux"), patch.object(os, "geteuid", return_value=0), \
             patch.object(Path, "is_dir", return_value=True), patch.object(os.path, "lexists", return_value=False), \
             patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "check")) as run, \
             self.assertRaises(subprocess.CalledProcessError):
            setup.main()
        run.assert_called_once_with(["bash", "deploy/standalone.sh", "--check"], check=True)
        self.assertFalse(setup.CONFIG.exists())

    def test_docs_local_links_and_language_entry_points(self):
        import re
        for p in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]:
            for target in re.findall(r"\]\(([^)]+)\)", p.read_text()):
                if target.startswith(("https://", "http://", "#")):
                    continue
                self.assertTrue((p.parent / target.split("#")[0]).is_file(), (p.name, target))
        for p in ["README", "docs/user-guide", "docs/deployment"]:
            en = (ROOT / (p + ".md")).read_text()
            zh = (ROOT / (p + ".zh-CN.md")).read_text()
            self.assertIn(Path(p).name + ".zh-CN.md", en)
            self.assertIn(Path(p).name + ".md", zh)
