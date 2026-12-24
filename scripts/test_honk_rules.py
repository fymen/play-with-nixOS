"""Offline policy boundary, migration and conditional writes."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import honk_rules as rules


DNS = """dns {
    upstream { ali: 'https://example.org/dns-query' -> direct }
    routing {
        request {
            # [Auto:NodeDomains]
            qname(@nodeDomains@) -> ali
            fallback: ali
        }
    }
}
"""
ROUTE = """routing {
    pname(yamabiko) && l4proto(udp) && dip(@relayIPs@) && dport(123) -> direct(must)
    # [Auto:NodeDomains]
    domain(@nodeDomains@) -> direct(must)
    fallback: racknerd
}
"""
PRIVATE = """include {
    api.dae
}
subscription {
    'https://private.invalid/token'
    # routing { fake }
}
"""
NODE = "full:a.invalid, full:b.invalid"
IP = "192.0.2.12"
MODE = "    l4proto(tcp, udp) -> racknerd # doona: outbound mode\n"
INLINE = PRIVATE + (rules.with_listener(DNS) + ROUTE).replace("@nodeDomains@", NODE).replace("@relayIPs@", IP)


class RuleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        rules.export(self.paths(), [DNS, ROUTE])
        self.main = {"id": "main", "content": INLINE, "content_sha256": "etag"}
        live = patch("honk_rules.live", return_value=(self.main, INLINE))
        self.live = live.start()
        self.addCleanup(live.stop)
        api = patch("honk_rules.api", return_value={"valid": True, "diagnostics": []})
        self.api = api.start()
        self.addCleanup(api.stop)

    def paths(self):
        return [self.root / f for f in rules.FILES]

    def test_migration_verifies_generation_and_retains_private_include(self):
        blocks = [b.replace("@nodeDomains@", NODE).replace("@relayIPs@", IP) for b in (DNS, ROUTE)]
        folder = "nix-rules-" + hashlib.sha256("\0".join(blocks).encode()).hexdigest()[:16]
        sources = {folder + "/" + f: b for f, b in zip(rules.FILES, blocks)}
        entry = "include {\n" + "".join(f"    {path}\n" for path in sources) + "}\n" + PRIVATE + rules.LISTENER + "\n"
        self.assertEqual(rules.inline(entry, sources), INLINE)
        self.assertEqual(rules.inline(INLINE, {}), INLINE)
        sources[folder + "/dns.dae"] += " "
        with self.assertRaises(ValueError):
            rules.inline(entry, sources)

    def test_export_omits_mode_nodes_and_private_sections(self):
        for target in ("racknerd", "direct"):
            text = INLINE.replace("    fallback: racknerd", MODE.replace("racknerd", target) + "    fallback: racknerd")
            self.live.return_value = ({**self.main, "content": text}, text)
            rules.run("export", self.root)
            self.assertEqual([p.read_text() for p in self.paths()], [DNS, ROUTE])
            self.assertEqual(rules.run("diff", self.root), 0)
            with self.assertRaises(ValueError):
                rules.run("restore", self.root)

    def test_invalid_inputs(self):
        for text in (INLINE + ROUTE, INLINE.replace(NODE, "unknown"),
                     INLINE.replace("[Auto:NodeDomains]", "missing"),
                     INLINE.replace("example.org", "secret@example.org"),
                     INLINE.replace("/dns-query", "/dns-query?token=xyz"),
                     INLINE.replace("127.0.0.1", "0.0.0.0"),
                     INLINE.replace("racknerd", "racknerd # doona: outbound mode"),
                     INLINE.replace("racknerd", "racknerd # a.invalid")):
            with self.assertRaises(ValueError):
                rules.snapshot(text)

    def test_reject_extra_top_level_config(self):
        with self.assertRaises(ValueError):
            rules.render(INLINE, [DNS + PRIVATE, ROUTE])

    def test_restore_preserves_local_data(self):
        target = INLINE.replace(IP, "192.0.2.33").replace(NODE, "full:new.invalid")
        changed = ROUTE.replace("racknerd", "direct")
        self.assertEqual(rules.render(target, [DNS, changed]), target.replace("racknerd", "direct"))

    def test_check_and_noop_restore_never_write(self):
        rules.run("check", self.root)
        rules.run("restore", self.root)
        self.assertEqual([c.args[0] for c in self.api.call_args_list], ["config/validate"] * 3)

    def test_restore_uses_etag_and_reads_back(self):
        updated = INLINE.replace("racknerd", "direct")
        self.paths()[1].write_text(ROUTE.replace("racknerd", "direct"))
        self.live.side_effect = [(self.main, INLINE), ({"content": updated}, updated)]
        self.api.side_effect = [{"valid": True, "diagnostics": []},
                                {"operation_id": "test"}, {"status": "succeeded"}]
        rules.run("restore", self.root)
        self.assertEqual(self.api.call_args_list[1].args,
                         ("config/sources/main", "PUT", {"content": updated}, {"If-Match": '"etag"'}))

    def test_rejected_validation_never_writes(self):
        self.api.return_value = {"valid": False}
        with self.assertRaises(ValueError):
            rules.run("restore", self.root)
        self.assertEqual(self.api.call_count, 1)

    def test_direct_exceptions_protected(self):
        self.paths()[1].write_text(ROUTE.replace("direct(must)", "direct"))
        with self.assertRaises(ValueError):
            rules.run("restore", self.root)
        self.api.assert_not_called()

    def test_protect_priority_and_complete_rules_in_check_and_restore(self):
        early = ROUTE.replace("routing {", "routing {\n    l4proto(tcp, udp) -> proxy")
        for invalid in (early, ROUTE.replace("direct(must)", "direct"),
                        ROUTE.replace("dport(123)", "dport(1234)")):
            self.paths()[1].write_text(invalid)
            for command in ("check", "restore"):
                with patch.object(rules, "apply") as apply, self.assertRaises(ValueError):
                    rules.run(command, self.root)
                apply.assert_not_called()
        self.paths()[1].write_text(ROUTE.replace(" && ", " &&\n   ").replace(
            "routing {", "routing {\n # example -> proxy"))
        self.assertEqual(rules.run("check", self.root), 0)

    def test_export_restores_both_files_on_second_replace_failure(self):
        real = rules.os.replace
        def fail_second(source, dest):
            if dest == self.paths()[1]:
                raise OSError("mock failure")
            real(source, dest)
        with patch.object(rules.os, "replace", side_effect=fail_second), self.assertRaises(OSError):
            rules.export(self.paths(), [DNS + "# new\n", ROUTE + "# new\n"])
        self.assertEqual([p.read_text() for p in self.paths()], [DNS, ROUTE])
