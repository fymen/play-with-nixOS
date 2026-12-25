"""Offline fixtures for per-host scope, branch verification and local-only records."""
from copy import deepcopy
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evolution as evo
import evolution_security as security
import evolution_signals as signals
import issue_queue as q
import issue_worker as worker
import maintenance_gate as gate


NOW = datetime(2026, 12, 25, 9, tzinfo=gate.ZONE)
DAY = NOW.date().isoformat()
PIN, FIX, CHANNEL = ("a" * 40, "b" * 40, "c" * 40)
REDIS = "GHSA-abcd-2345-efgh"
BLOG = "GHSA-qrst-2345-wxyz"
LOCAL = {"enabled": {m: [] for m in security.MODULES}}
PR = {"number": 32, "merged": True, "merged_at": NOW.isoformat(), "merge_commit_sha": FIX,
      "base": {"repo": {"full_name": "NixOS/nixpkgs"}, "ref": "release-26.11"}}


def advisory(ident=REDIS):
    blog = ident == BLOG
    return {"ghsa_id": ident, "updated_at": NOW.isoformat(), "severity": "high",
            "description": "services.writefreely private\n- NixOS 26.11: https://github.com/NixOS/nixpkgs/pull/32\r\n",
            "vulnerabilities": [{"package": {"name": "writefreely" if blog else "services.redis",
                                             "ecosystem": "nixos"},
                                 "patched_versions": "unstable" if blog else "26.11 (" + FIX + ")"}]}


def info(hosts=(), **overrides):
    return dict({"severity": "high", "module": "redis", "enabledHosts": list(hosts),
                 "fix": "not-in-pin", "channel": CHANNEL}, **overrides)


def result(item):
    return {"security": {"nixpkgs": {REDIS: item}}, "unavailable": []}


class Sources(unittest.TestCase):
    def test_real_input_shape_and_both_paths(self):
        rows = [advisory(), advisory(BLOG)]
        lock = {"root": "f", "nodes": {"f": {"inputs": {"nixpkgs": "real"}},
                "real": {key: {"owner": "NixOS", "repo": "nixpkgs", "rev": PIN, "ref": "nixos-26.11"}
                         for key in ("locked", "original")}}}
        def get(path):
            if "/security-advisories?" in path:
                return rows
            if path.endswith("/commits/nixos-26.11"):
                return {"sha": CHANNEL}
            if path.endswith("/pulls/32"):
                return PR
            if path.endswith(FIX + "..." + PIN + "?per_page=1"):
                return {"status": "behind", "merge_base_commit": {"sha": PIN}}
            self.assertTrue(path.endswith(FIX + "..." + CHANNEL + "?per_page=1"))
            return {"status": "ahead", "merge_base_commit": {"sha": FIX}}
        with patch.object(q, "api", side_effect=get), patch.object(Path, "read_text", return_value=json.dumps(lock)):
            items = security.advisories("nixpkgs", NOW, LOCAL)
        self.assertEqual(items[REDIS]["fixSource"], "both")
        self.assertEqual(items[BLOG]["fixSource"], "backport")
        self.assertEqual(items[BLOG]["module"], "writefreely")
        for row in items.values():
            self.assertEqual((row["fix"], row["channelFix"]), ("not-in-pin", "included"))
            self.assertEqual(row["moduleEnabledCount"], 0)
            self.assertNotIn("private", str(row))

    def test_ambiguous_forged_or_unmerged_reference(self):
        row = advisory(BLOG)
        for invalid in ({"number": 9}, {"merged": False}, {"merge_commit_sha": "a" * 39},
                        {"base": {**PR["base"], "ref": "master"}},
                        {"base": {**PR["base"], "repo": {"full_name": "other/nixpkgs"}}}):
            self.assertEqual(security.resolve(row, "26.11", lambda p: {**PR, **invalid}), {})
        for text in (row["description"].replace("26.11", "26.05"),
                     row["description"].replace("github.com", "github.com.attacker"),
                     row["description"] + row["description"].replace("/32", "/41"),
                     row["description"].strip() + "?private"):
            self.assertFalse(security.resolve(dict(row, description=text), "26.11", self.fail))
        self.assertFalse(security.resolve(advisory(), "26.11", lambda p: {**PR, "merge_commit_sha": PIN}))
        self.assertEqual(security.resolve(dict(advisory(), description=""), "26.11", self.fail)["fixCommit"], FIX)

    def test_unavailable_compare_or_ambiguous_module_is_unknown(self):
        row = advisory()
        for status in ("diverged", "ahead"):
            self.assertEqual(security.compare(lambda p: {"status": status, "merge_base_commit": {"sha": CHANNEL}},
                                              FIX, PIN), "unknown")
        with patch.object(security, "pin", return_value=("26.11", PIN)), \
                patch.object(q, "api", side_effect=[[row], OSError(), PR, RuntimeError()]):
            item = security.advisories("nixpkgs", NOW, LOCAL)[REDIS]
        self.assertEqual(item["fix"], "unknown")
        for name in ("redis", "unlisted", "services.unknown"):
            row["vulnerabilities"][0]["package"]["name"] = name
            self.assertIsNone(security.module(row))
        self.assertIsNone(security.module(dict(row, vulnerabilities=advisory()["vulnerabilities"]
                                              + advisory(BLOG)["vulnerabilities"])))

    def test_exact_inventory_coverage(self):
        hosts = sorted(security.vps_plan.SYSTEMS)
        for sample in (hosts, hosts[:-1]):
            inputs = dict(LOCAL, hosts=sample, nix="2.3.4", hyprland="0.60.1")
            with patch.object(signals, "command", return_value=json.dumps(inputs)):
                if sample == hosts:
                    self.assertEqual(signals.versions()["enabled"], LOCAL["enabled"])
                else:
                    with self.assertRaises(ValueError):
                        signals.versions()

    def test_tracked_outside_window_and_withdrawal(self):
        row = dict(advisory(), updated_at=(NOW - timedelta(days=45)).isoformat())
        with patch.object(q, "api", side_effect=[[row], [row], [], dict(row, withdrawn_at=DAY)]):
            self.assertFalse(security.advisories("nix", NOW, None))
            self.assertIn(REDIS, security.advisories("nix", NOW, None, [REDIS]))
            self.assertEqual(security.advisories("nix", NOW, None, [REDIS])[REDIS], {"withdrawn": True})


class Risk(unittest.TestCase):
    def test_levels_and_attention(self):
        checked = {"desktop": {"day": DAY, "result": "absent"}}
        for current, expected in ((info(), "P2"), (info(["desktop"]), "P1"),
                                  (info(["desktop"], severity="low"), "P2"),
                                  (info(fix="in-pin"), "P3"), (info(fix="unknown"), "Unknown"),
                                  ({"severity": "high", "fix": "unknown"}, "Unknown")):
            assessed = security.assess(current, checked, {}, DAY)
            self.assertEqual(assessed["risk"], expected)
            self.assertEqual(len(assessed["unchecked"]), 5)
            self.assertEqual(bool(evo.findings(result(assessed))), expected in ("Unknown", "P1"))
        checked["desktop"]["result"] = "exposed"
        self.assertEqual(security.assess(info(fix="in-pin"), checked, {}, DAY)["risk"], "P0")

    def test_password_review_survives_a_patch_and_disabling(self):
        opened = security.assess(info(["desktop"], module="writefreely"), {}, {}, DAY)
        fixed = info(module="writefreely", fix="in-pin")
        self.assertEqual(security.assess(fixed, {}, opened, DAY)["risk"], "P1")
        proof = {"desktop": {"day": "2026-12-24", "result": "cleared"}}
        self.assertEqual(security.assess(fixed, proof, opened, DAY)["risk"], "P1")
        proof["desktop"]["day"] = DAY
        self.assertEqual(security.assess(fixed, proof, opened, DAY)["risk"], "P3")

    def test_repeated_reports_are_idempotent_and_failure_is_not_resolution(self):
        history = {}
        for current, delta in [(info(), 1), (info(channel=FIX), 0), (info(["desktop"]), 1)]:
            summary = security.update(result(current), history, {}, DAY, PIN)
            self.assertEqual(summary["changes"], delta)
        saved = deepcopy(history)
        stats = security.update({"security": {"nixpkgs": None}}, history, {}, DAY, CHANNEL)
        self.assertEqual(stats["notRefreshed"], 1)
        self.assertEqual(history, saved)
        entry = history["nixpkgs"][REDIS]
        self.assertEqual(len(entry["changes"]), 2)
        security.update(result(info(["desktop"])), history, {}, "2026-12-26", CHANNEL)
        self.assertEqual((entry["firstSeen"], entry["lastSeen"]), (DAY, "2026-12-26"))
        self.assertEqual(len(entry["changes"]), 2)

    def test_security_only_uses_private_history_and_skips_public_delivery(self):
        with tempfile.TemporaryDirectory() as d, patch.object(signals, "observe", return_value=result(info())), \
                patch.object(evo, "identity", side_effect=AssertionError), patch.object(q, "api", side_effect=AssertionError):
            folder = Path(d) / "evolution"
            history = folder / "security-history.json"
            with self.assertRaises(ValueError):
                evo.run(PIN, lambda: CHANNEL, Path(d), write=True, security_only=True)
            self.assertFalse(history.exists())
            observed = evo.run(PIN, lambda: PIN, Path(d), write=True, security_only=True)
            self.assertEqual(observed["securitySummary"]["counts"]["P2"], 1)
            self.assertEqual(history.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(folder.iterdir()), [history])
            self.assertIn(REDIS, security.load(folder, datetime.now(gate.ZONE).date())[0]["nixpkgs"])
            proof = folder / "security-evidence.json"
            proof.symlink_to(history)
            with self.assertRaises(ValueError):
                security.load(folder, NOW.date())

    def test_new_urgent_notifies_locally_once_and_failure_preserves_history(self):
        with tempfile.TemporaryDirectory() as d, patch.object(signals, "observe", side_effect=lambda *a, **kw: result(info())), \
                patch.object(evo.subprocess, "run", side_effect=OSError) as notify:
            folder = Path(d) / "evolution"
            folder.mkdir(mode=0o700)
            today = gate.today()
            evo.save(folder / "security-evidence.json",
                     {"nixpkgs": {REDIS: {"desktop": {"day": today, "result": "exposed"}}}})
            first = evo.run(PIN, lambda: PIN, Path(d), write=True, security_only=True)
            self.assertEqual(first["securitySummary"]["newUrgent"], 1)
            self.assertIn("local-notification", first["signals"]["unavailable"])
            second = evo.run(PIN, lambda: PIN, Path(d), write=True, security_only=True)
            self.assertEqual(second["securitySummary"]["newUrgent"], 0)
            notify.assert_called_once()
            self.assertNotIn(REDIS, str(notify.call_args))
            self.assertNotIn("desktop", str(notify.call_args))

    def test_evidence_refuses_unknown_hosts_fields_and_future_dates(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "security-evidence.json"
            for fact in ({"private": {}}, {"desktop": {"day": DAY, "result": "absent", "notes": "private"}},
                         {"desktop": {"day": "2026-12-26", "result": "absent"}}):
                evo.save(path, {"nixpkgs": {REDIS: fact}})
                with self.assertRaises(ValueError):
                    security.load(Path(d), NOW.date())

    def test_summary_contains_only_counts(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value=PIN), \
                patch.object(gate, "STATE", Path(d)), patch.object(signals, "observe",
                    return_value=result(info(["desktop"]))), patch("sys.stdout", new_callable=io.StringIO) as out:
            worker.observe(write=False, security_only=True)
            data = json.loads(out.getvalue())
            self.assertEqual(data["security"]["counts"]["P1"], 1)
            self.assertEqual(data["attentionCount"], 1)
            for secret in (REDIS, "desktop", "redis", CHANNEL):
                self.assertNotIn(secret, out.getvalue())
            self.assertFalse(list(Path(d).iterdir()))
