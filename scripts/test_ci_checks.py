"""Offline coverage for redaction, fail-closed scanning and dry-run summaries."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import ci_checks as ci


class GuardTests(unittest.TestCase):
    def test_invalid_base_never_becomes_a_git_argument(self):
        for bad in ("-p", "f" * 39, "x" * 40, "0" * 40 + "\n"):
            with patch.dict(os.environ, CI_BASE=bad), self.assertRaises(ValueError):
                ci.baseline()
        with patch.dict(os.environ, CI_BASE="0" * 40):
            self.assertEqual(ci.baseline(), "")

    def test_scan_checks_snapshot_and_range_and_suppresses_output(self):
        for code in (0, 1, 23):
            with self.subTest(code=code), redirect_stdout(StringIO()) as output, patch.object(
                ci.subprocess, "run", side_effect=[subprocess.CompletedProcess([], 0),
                    subprocess.CompletedProcess([], code, "private", "private")]
            ) as run:
                self.assertEqual(ci.scan("f" * 40), int(code != 0))
                first, second = run.call_args_list
                self.assertEqual(first.args[0][1], "dir")
                self.assertIn("--log-opts=" + "f" * 40 + "..HEAD", second.args[0])
                for call in run.call_args_list:
                    self.assertIn("--redact=100", call.args[0])
                    self.assertIn("--ignore-gitleaks-allow", call.args[0])
                    self.assertEqual(call.kwargs["stderr"], subprocess.DEVNULL)
                    self.assertEqual(call.kwargs["stdout"], subprocess.DEVNULL)
                    self.assertGreater(call.kwargs["timeout"], 0)
                self.assertNotIn("private", output.getvalue())

    def test_advisories_and_summary_are_sanitized(self):
        plan = {"buildCount": 19, "fetchCount": 1, "download": "1023 MiB", "heavyCandidates": []}
        self.assertEqual(ci.estimate(plan)[1], [])
        plan.update(buildCount=20, download="1.0 GiB", heavyCandidates=["private"])
        self.assertEqual(len(ci.estimate(plan)[1]), 3)
        self.assertEqual(ci.estimate(dict(plan, download="private"))[0], "unknown")
        with tempfile.TemporaryDirectory() as root, redirect_stdout(StringIO()) as output, \
                patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(Path(root) / "report")), \
                patch.object(ci.maintenance, "cost", return_value=plan) as cost:
            self.assertEqual(ci.cost_report(True), 0)
            self.assertEqual({c.args[0] for c in cost.call_args_list},
                             set(ci.vps_plan.SYSTEMS) - {"desktop"})
            self.assertIn("::warning", output.getvalue())
            text = (Path(root) / "report").read_text()
            self.assertNotIn("private", text)
            self.assertIn("desktop", text)
            self.assertIn("heavy candidates", text)

    def test_local_preview_includes_all_hosts_and_reports_unavailable(self):
        with redirect_stdout(StringIO()) as output, patch.object(
            ci.maintenance, "cost", side_effect=RuntimeError("private")
        ) as cost:
            self.assertEqual(ci.cost_report(False), 0)
            self.assertEqual(cost.call_count, 6)
            self.assertTrue(all(c.kwargs["cache"] for c in cost.call_args_list))
            self.assertIn("estimate unavailable", output.getvalue())
            self.assertNotIn("private", output.getvalue())
