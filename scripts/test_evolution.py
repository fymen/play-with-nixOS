"""No live network, deployments, real developer process, or user data."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evolution as evo
import evolution_signals as signals
import issue_comments as comments
import issue_queue as q
import issue_worker as worker
import maintenance_gate as gate
from test_issue_comments import comment
from test_issue_queue import request

NOW = datetime(2026, 12, 25, 9, tzinfo=gate.ZONE)
SHA = "a" * 40
REPORT = {"unavailable": [], "security": {}, "releases": {}, "debt": {},
          "workflow": {"passed": True, "run": 100, "seconds": 70, "caches": 4,
                       "maintenanceOnly": True, "selected": 4}}


def row(n, *, body="", labels=(), state="open", when=NOW):
    return dict(number=n, title="sample", body=body, labels=[{"name": l} for l in labels],
                state=state, user={"id": q.OWNER}, created_at=when.isoformat(),
                updated_at=when.isoformat(), closed_at=when.isoformat() if state == "closed" else None)


class Observations(unittest.TestCase):
    def test_security_never_public_and_version_gap_is_not_enough(self):
        data = deepcopy(REPORT)
        data["workflow"]["maintenanceOnly"] = False
        data["security"]["nix"] = {"private": {"severity": "critical", "fix": "unknown"}}
        data["releases"]["hyprland"] = {"newer": True, "topics": ["private"],
                                          "latest": "0.60.1", "locked": "0.59.1"}
        self.assertEqual(evo.findings(data), ["private"])
        self.assertEqual(list(evo.candidates(data)), [])
        data["releases"]["hyprland"]["topics"].append("hdr")
        item, = list(evo.candidates(data))
        self.assertIn("hdr", item["body"])
        self.assertNotIn("private", str(item))
        data["releases"]["hyprland"]["latest"] = "0.60.1\nprivate"
        self.assertFalse(list(evo.candidates(data)))

    def test_advisory_uses_pin_ancestry_and_fixed_fields(self):
        advisory = {"ghsa_id": "GHSA-abcd-2345-efgh", "updated_at": NOW.isoformat(),
                    "severity": "high", "body": "private",
                    "vulnerabilities": [{"package": {"name": "services.redis"},
                                         "patched_versions": "26.11 (" + SHA + ")"}]}
        lock = {"nodes": {"root": {"inputs": {"nixpkgs": "n"}}, "n": {
            "original": {"ref": "nixos-26.11"}, "locked": {"rev": "b"*40}}}}
        with patch.object(q, "api", side_effect=[[advisory], {"status": "behind"}]), \
                patch.object(Path, "read_text", return_value=json.dumps(lock)):
            data = signals.advisories("nixpkgs", NOW, {"enabled": {"redis": 0}})
        self.assertEqual(data[advisory["ghsa_id"]], {"fix": "not-in-pin", "severity": "high",
                                                     "moduleEnabledCount": 0})
        self.assertNotIn("private", str(data))

    def test_no_candidate_from_failed_workflow_or_unrelated_change(self):
        for path in ("system/comin-acceptance.nix", "scripts/doctor.py", "unknown.py", "flake.nix"):
            self.assertFalse(signals.maintenance_only(["docs/a.org", path]))
        self.assertTrue(signals.maintenance_only(["scripts/issue_queue.py", "agents.org"]))
        self.assertFalse(list(evo.candidates({**REPORT, "workflow": {"passed": False}})))
        self.assertFalse(list(evo.candidates({**REPORT, "workflow": None})))

    def test_coarse_debt_leads_do_not_include_paths(self):
        data = {**REPORT, "debt": {"duplicateGroups": 2, "unreferenced": 1, "quietHostDirs": 3,
                                    "filename": "private"}}
        items = list(evo.candidates(data))
        self.assertEqual(len(items), 4)
        self.assertNotIn("private", str(items))
        for proposal in items:
            self.assertEqual(len(proposal["labels"]), 2)
            self.assertFalse(set(proposal["labels"]) & q.life.WAKE)

    def test_private_history_filters_raw_text_and_other_users(self):
        records = [row(3, body="private", labels=["status:blocked", "private"]),
                   dict(row(6), user={"id": 7}), dict(row(8), pull_request={"merged_at": "ok"})]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "2026-12-25.json").write_text('{"3":"one,two"}')
            result = evo.experience(records, NOW, p)
        self.assertEqual(set(result["recent"]), {"3", "8"})
        self.assertEqual(result["recent"]["8"]["state"], "merged")
        self.assertEqual(result["attempts7d"], {"3": 2})
        self.assertNotIn("private", str(result))
        self.assertIn("review-repeated-attempts", result["lessons"])


class Publication(unittest.TestCase):
    def setUp(self):
        self.payload = next(evo.candidates(REPORT))
        self.proposal = row(10, body=self.payload["body"], labels=self.payload["labels"])
        self.proposal["title"] = self.payload["title"]

    def test_proposal_cannot_grant_itself(self):
        ticket = request(10, "ready", *self.payload["labels"])
        ticket.update(body=self.payload["body"], createdAt=ticket["timelineItems"]["nodes"][0]["createdAt"])
        self.assertIsNone(q.classify(ticket))
        ticket["timelineItems"]["nodes"][0]["createdAt"] = "2026-12-25T01:02:03Z"
        self.assertTrue(q.classify(ticket)["proposal"])
        ticket["labels"]["nodes"].pop(0)
        ticket["labels"]["totalCount"] -= 1
        self.assertIsNone(q.classify(ticket))
        self.assertIsNone(comments.kind(comment(self.payload["body"]), q.OWNER))

    def test_quota_closed_and_merged_still_count_beijing_week(self):
        rows = [row(n, state="closed", labels=["source:agent"]) for n in range(1, 4)]
        self.assertEqual(evo.decision(self.payload, rows, [], NOW), "weekly-limit")
        self.assertEqual(evo.decision(self.payload, rows, [], NOW + timedelta(days=7)), "eligible")
        self.assertEqual(evo.week(datetime.fromisoformat("2025-12-29")), "2026-W01")
        self.assertEqual(evo.week(signals.stamp("2026-12-27T16:00:00Z")), "2026-W53")

    def test_open_duplicate_cooldown_and_uncertain_write(self):
        self.assertEqual(evo.decision(self.payload, [self.proposal], [], NOW), "same-evidence")
        existing = row(20, body="检查 VPS 缓存", state="closed")
        self.assertEqual(evo.decision(self.payload, [existing], [], NOW), "cooldown")
        self.assertEqual(evo.decision(self.payload, [existing], [], NOW + timedelta(days=91)), "eligible")
        existing.update(state="open", pull_request={"url": "private"})
        self.assertEqual(evo.decision(self.payload, [existing], [], NOW), "open-conflict")
        self.assertEqual(evo.decision(self.payload, [], [{"number": None}], NOW), "uncertain-write")

    def test_preview_is_read_only(self):
        with tempfile.TemporaryDirectory() as d, patch.object(evo, "identity"), \
                patch.object(evo, "history", return_value=[]), patch.object(signals, "observe", return_value=REPORT), \
                patch.object(q, "api", side_effect=AssertionError):
            result = evo.run(SHA, None, Path(d))
            self.assertEqual(result["candidates"], {"vps-cache": "eligible"})
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_reserve_before_post_then_reconcile_without_retry(self):
        with tempfile.TemporaryDirectory() as d, patch.object(evo, "identity"), \
                patch.object(gate, "pages", return_value=self.proposal["labels"]), \
                patch.object(evo, "history", return_value=[]), \
                patch.object(gate, "today", return_value=NOW.date().isoformat()), \
                patch.object(signals, "workflow", return_value=REPORT["workflow"]), \
                patch.object(q, "api", side_effect=RuntimeError("lost")) as api:
            ledger = []
            def publish(payload):
                return evo.publish(payload, Path(d), ledger, NOW, SHA, lambda: SHA, REPORT)
            with self.assertRaises(ValueError):
                publish(dict(self.payload, labels=["task:implement"]))
            with self.assertRaises(RuntimeError):
                publish(self.payload)
            self.assertEqual(publish(self.payload), "uncertain-write")
            api.assert_called_once()
            self.assertEqual(api.call_args.kwargs["method"], "POST")
            self.assertEqual(json.loads((Path(d) / "proposals.json").read_text()), ledger)
            evo.reconcile([self.proposal], ledger)
            self.assertEqual(ledger[0]["number"], 10)
            self.assertEqual(publish(self.payload), "reserved")

    def test_success_rechecks_live_receipt_and_same_day_limit(self):
        with tempfile.TemporaryDirectory() as d, patch.object(evo, "identity"), \
                patch.object(gate, "pages", return_value=self.proposal["labels"]), \
                patch.object(evo, "history", return_value=[]), \
                patch.object(gate, "today", return_value=NOW.date().isoformat()), \
                patch.object(signals, "workflow", return_value=REPORT["workflow"]), \
                patch.object(q, "api", return_value=self.proposal) as api:
            ledger = []
            args = (self.payload, Path(d), ledger, NOW, SHA)
            self.assertEqual(evo.publish(*args, lambda: "new", REPORT), "stale")
            api.assert_not_called()
            self.assertEqual(evo.publish(*args, lambda: SHA, REPORT), 10)
            self.assertEqual(api.call_count, 2)
            self.assertEqual(ledger[0]["number"], 10)
            other = list(evo.candidates({**REPORT, "debt": {"duplicateGroups": 1}}))[-1]
            self.assertEqual(evo.decision(other, [], ledger, NOW), "daily-limit")

    def test_proposal_pr_budget_counts_prior_closed_prs(self):
        prs = [{"head": {"ref": "codex/daily-issue-10-" + "c"*24}, "created_at": NOW.isoformat(), "body": ""},
               {"head": {"ref": "codex/weekly-2026-w52"}, "created_at": NOW.isoformat(), "body": "Refs #10"}]
        with patch.object(gate, "pages", side_effect=[[self.proposal], prs]):
            self.assertTrue(gate.proposal_limit("2026-12-25"))

    def test_uninstalled_dispatcher_cannot_publish(self):
        with patch.object(worker, "baseline", return_value=SHA), tempfile.TemporaryDirectory() as d, \
                patch.object(gate, "STATE", Path(d)), patch.object(evo, "run") as run:
            with self.assertRaises(ValueError):
                worker.observe(write=True)
            run.assert_not_called()
