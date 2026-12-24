"""Offline tests; never import Hermes or request a real QR login."""

import contextlib
import importlib.util
import io
import os
import stat
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import call, patch

SPEC = importlib.util.spec_from_file_location(
    "weixin_login", Path(__file__).with_name("hermes-weixin-login.py")
)
assert SPEC is not None and SPEC.loader is not None
login = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(login)


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.credentials = {
            "account_id": "test@im.bot",
            "token": "secret-test-token",
            "base_url": "https://ilinkai.weixin.qq.com",
        }

    def test_private_export_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "private/login.env"
            login.write_credentials(output, self.credentials)
            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(output.parent.stat().st_mode), 0o700)
            self.assertIn("WEIXIN_TOKEN=secret-test-token\n", output.read_text())
            before = output.read_bytes()
            with self.assertRaises(FileExistsError):
                login.write_credentials(output, self.credentials)
            self.assertEqual(output.read_bytes(), before)
            self.assertEqual(list(output.parent.iterdir()), [output])

    def test_dangling_symlink_is_not_followed(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "login.env"
            target = Path(directory) / "missing"
            output.symlink_to(target)
            with self.assertRaises(FileExistsError):
                login.write_credentials(output, self.credentials)
            self.assertFalse(target.exists())

    def test_unsafe_values_rejected_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "login.env"
            for value in ["", "bad\nKEY=value", "$EXPAND", "quote'", "bad\x00"]:
                with self.subTest(value=value), self.assertRaises(ValueError):
                    login.write_credentials(output, {**self.credentials, "token": value})
            with self.assertRaises(ValueError):
                login.write_credentials(output, {**self.credentials, "base_url": "http://example.com"})
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_git_checkout_refused_before_import(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            checkout = root / "repo"
            checkout.mkdir()
            (checkout / ".git").touch()
            (root / "link").symlink_to(checkout, target_is_directory=True)
            (root / "cached" / "weixin").mkdir(parents=True)
            (root / "cached" / "weixin/accounts").symlink_to(checkout, target_is_directory=True)
            for home, output in ((checkout / "nested", root / "out"),
                                 (root / "cached", root / "login.env"),
                                 (root / "safe", root / "link" / "new" / "login.env")):
                with patch.dict(os.environ, HERMES_HOME=str(home)), patch.object(
                    login.sys, "argv", ["login", "--output", str(output)]
                ), patch.object(login.os, "umask"), patch.object(
                    login.importlib, "import_module"
                ) as importer, contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(login.main(), 1)
                importer.assert_not_called()
                self.assertFalse(output.exists())

    def test_check_has_no_login_or_file_writes(self):
        def forbidden_login(_home):
            self.fail("--check must never start QR login")

        adapter = types.SimpleNamespace(
            qr_login=forbidden_login, check_weixin_requirements=lambda: True
        )
        import_homes = []

        def import_dependency(_name):
            runtime_home = Path(os.environ["HERMES_HOME"])
            import_homes.append(runtime_home)
            (runtime_home / "import-side-effect").touch()
            return adapter

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "not-created"
            with (
                patch.dict(os.environ),
                patch.object(login.os, "umask", return_value=0o077),
                patch.object(login.sys, "argv", ["login", "--check", "--home", str(home)]),
                patch.object(login.importlib, "import_module", side_effect=import_dependency) as import_module,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(login.main(), 0)
                self.assertEqual(import_module.call_args_list, [call("weixin.adapter"), call("qrcode")])
            self.assertFalse(home.exists())
            self.assertEqual(len(set(import_homes)), 1)
            self.assertFalse(import_homes[0].exists())


if __name__ == "__main__":
    unittest.main()
