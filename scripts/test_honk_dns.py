"""Offline tests for the same pre-start helper used by honk-core."""

from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import honk_dns


ADDRESS = "tcp+udp://127.0.0.1:53"
BIND = f"bind: '{ADDRESS}'"


class HonkDNSTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.dae"

    def test_nested_fields_and_quoted_braces_are_ignored(self):
        text = r"""
# dns { bind: '}'
global { dns { bind: 'other' } }
dns { # }
    upstream { bind: 'nested' name: "escaped \" } # {" }
    routing { request { fallback: 'bind: other }' } }
    # bind: ignored
}
api { bind: 'unrelated' }
"""
        expected = text.replace("dns { # }\n", f"dns {{ # }}\n    {BIND}\n")
        self.assertEqual(honk_dns.with_listener(text), expected)

    def test_bind_after_nested_blocks_is_already_valid(self):
        for quote in ("'", '"', "`", ""):
            with self.subTest(quote=quote):
                text = ("dns { upstream { x: 'a' } routing { request {} }\n"
                        f"    bind:{quote}{ADDRESS}{quote} # comment\n}}")
                self.assertEqual(honk_dns.with_listener(text), text)

    def test_missing_bind_is_added_only_once_with_private_permissions(self):
        for original in ("dns {}", "dns { upstream {} }", "dns {\r\n    # 中文\r\n}\r\n"):
            with self.subTest(original=original):
                self.path.write_bytes(original.encode())
                honk_dns.ensure_listener(self.path)
                written = self.path.read_bytes()
                self.assertEqual(written.count(BIND.encode()), 1)
                if "\r\n" in original:
                    self.assertEqual(written, original.replace("\r\n", f"\r\n    {BIND}\r\n", 1).encode())
                info = self.path.stat()
                self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
                honk_dns.ensure_listener(self.path)
                self.assertEqual(self.path.read_bytes(), written)
                self.assertEqual(self.path.stat().st_ino, info.st_ino)

    def test_errors_leave_private_file_untouched(self):
        for text in (
            "global { dns {} }", "dns {} dns {}", "dns { upstream {}", "dns {} }",
            "dns { bind: }", "dns { bind: 'unclosed }", "dns { /* missing end }",
            f"dns {{ {BIND} {BIND} }}",
            f"dns {{ {BIND} upstream {{}} bind: 'private-value' }}",
            "dns { upstream {} bind: 'private-value' }",
        ):
            with self.subTest(text=text):
                self.path.write_text(text)
                info = self.path.stat()
                with self.assertRaises(ValueError) as error:
                    honk_dns.ensure_listener(self.path)
                self.assertNotIn("private-value", str(error.exception))
                self.assertEqual(self.path.read_text(), text)
                self.assertEqual(self.path.stat().st_ino, info.st_ino)
                self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_replace_failure_cleans_up_and_does_not_truncate(self):
        self.path.write_text("dns {}")
        with patch("honk_dns.os.replace", side_effect=OSError), self.assertRaises(OSError):
            honk_dns.ensure_listener(self.path)
        self.assertEqual(self.path.read_text(), "dns {}")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_concurrent_save_preserved(self):
        self.path.write_text("dns {}")
        with_listener = honk_dns.with_listener

        def concurrent_edit(text):
            self.path.write_text("dns { # newer\n}\n")
            return with_listener(text)

        with patch("honk_dns.with_listener", concurrent_edit), self.assertRaises(ValueError):
            honk_dns.ensure_listener(self.path)
        self.assertEqual(self.path.read_text(), "dns { # newer\n}\n")

    def test_symlink_target_is_untouched(self):
        target = self.path.with_name("other")
        target.write_text("dns {}")
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            honk_dns.ensure_listener(self.path)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_text(), "dns {}")


if __name__ == "__main__":
    unittest.main()
