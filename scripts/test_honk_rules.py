"""Exercise the private-to-managed Honk boundary without network access."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import honk_rules as rules


DNS = """dns {
    upstream { ali: 'https://example.org/dns-query' -> direct }
    routing {
        request {
            qname(@nodeDomains@) -> ali
            fallback: ali
        }
    }
}
"""
TRAFFIC = """routing {
    domain(@nodeDomains@) -> direct(must)
    fallback: direct
}
"""
PRIVATE = "subscription {\n  'https://private.invalid/token'\n}\n"
NODE = "full:a.invalid, full:b.invalid"
ORIGINAL = PRIVATE + (DNS.replace("dns {", "dns {\n" + rules.BIND)
                      + TRAFFIC).replace("@nodeDomains@", NODE)


class RuleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "config.dae"
        self.path.write_text(ORIGINAL)
        mask = os.umask(0o077)
        self.addCleanup(os.umask, mask)
        mock = patch("honk_rules.validate")
        self.validate = mock.start()
        self.addCleanup(mock.stop)

    def install(self, dns=DNS, check=False):
        rules.install(self.root, [dns, TRAFFIC], "honk-core", check)

    def test_check_and_migration(self):
        self.install(check=True)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(self.path.read_text(), ORIGINAL)
        self.install()
        main = self.path.read_text()
        self.assertIn(PRIVATE + rules.LISTENER, main)
        self.assertNotIn("routing {", main)
        directory = self.root / rules.INCLUDE.search(main)[1]
        for name, template in zip(rules.FILES, [DNS, TRAFFIC]):
            file = directory / name
            self.assertEqual(file.read_text(), template.replace("@nodeDomains@", NODE))
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / "config.before-nix-rules.bak").read_text(), ORIGINAL)
        inode = self.path.stat().st_ino
        self.install()
        self.assertEqual(self.path.stat().st_ino, inode)
        self.install(DNS.replace("fallback: ali", "fallback: reject"))
        self.assertNotEqual(self.path.read_text(), main)
        self.install()
        self.assertEqual(self.path.read_text(), main)
        (directory / "dns.dae").write_text("dns {}")
        with self.assertRaises(ValueError):
            self.install()

    def test_existing_private_include_keeps_its_base_and_order(self):
        include = "include {\n    private/groups.dae\n}\n"
        self.path.write_text(include + ORIGINAL)

        def verify(_, candidate):
            self.assertEqual(candidate.parent, self.root)
            text = candidate.read_text()
            self.assertLess(text.index("/routing.dae"), text.index(include))
            self.assertIn(include + PRIVATE, text)
            for line in text.splitlines():
                if line.strip().startswith("nix-"):
                    self.assertTrue((self.root / line.strip()).is_file())

        self.validate.side_effect = verify
        self.install(check=True)
        self.install()
        verify(None, self.path)

    def test_drift_and_rejection_leave_entry_intact(self):
        with self.assertRaises(ValueError):
            self.install(DNS.replace("fallback: ali", "fallback: reject"))
        self.validate.side_effect = ValueError("invalid")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.path.read_text(), ORIGINAL)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_concurrent_edit(self):
        self.validate.side_effect = lambda *_: self.path.write_text("newer")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.path.read_text(), "newer")


class ValidatorTests(unittest.TestCase):
    def test_validator_never_logs_private_input(self):
        with patch("honk_rules.subprocess.run", return_value=subprocess.CompletedProcess(
            [], 1, stderr=b"private-value"
        )), self.assertRaises(ValueError) as err:
            rules.validate("honk-core", Path("config.dae"))
        self.assertNotIn("private-value", str(err.exception))
