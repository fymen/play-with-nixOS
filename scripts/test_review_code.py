"""Exercise the installed review path against disposable Git objects, without running PRs."""
from contextlib import chdir
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pr_review as review
import review_code as code
import review_runner as runner


TEST = "scripts/test_maintenance.py"
TOOL = "tools/offline/normalize.py"
OLD = b"""import unittest
import maintenance as m


class MaintenanceTests(unittest.TestCase):
    def test_source(self):
        self.assertTrue(m.heavy_source('emacs-31'))
"""
EXTRA = b"""
    def test_wrapper(self):
        self.assertFalse(m.heavy_source('emacs-31-headers'))
"""
NORMALIZE = b"""def transform(text):
    return text.strip().lower()


if __name__ == "__main__":
    assert transform(" HeLLo ") == "hello"
    assert transform(" ") == ""
    print(transform(input()))
"""
DAY = "2026-12-25"


def file(path=TEST, status="modified", adds=3, deletes=0):
    return dict(filename=path, status=status, changes=adds + deletes, additions=adds, deletions=deletes)


class CodeRules(unittest.TestCase):
    def test_category_is_not_blanket_permission(self):
        self.assertEqual(review.category([file()]), "tests")
        self.assertEqual(review.category([file(TOOL, "added")]), "tools")
        for files in [[file("scripts/test_pr_review.py")], [file("scripts/test_ci_checks.py")],
                      [file("scripts/test_rollout.py")], [file("scripts/weekly.py")],
                      [file("tools/offline/conftest.py")], [file("tools/offline/test_me.py")],
                      [file("tools/offline/x/other.py")], [file("tools/offline/../x.py")],
                      [file("tools/offline/x.sh")], [file(deletes=1)], [file(status="added")],
                      [file(TOOL, "removed")], [file(TOOL), file()], [file(adds=61)],
                      [dict(file(TOOL), previous_filename="scripts/old.py")]]:
            with self.subTest(files=files):
                self.assertNotIn(review.category(files), code.GROUPS)

    def test_add_methods_or_extra_assertions(self):
        self.assertEqual(len(code.validate(TEST, OLD, OLD + EXTRA)), 3)
        for assertion in (b"self.assertEqual(m.parse_plan('')['fetchCount'], 0)",
                          b"self.assertRaises(ValueError, m.parse_plan, 'bad')"):
            self.assertEqual(len(code.validate(TEST, OLD, OLD + b"        " + assertion + b"\n")), 1)

    def test_no_weakening_side_effects_or_shadowing(self):
        for bad in [OLD, OLD + EXTRA + b"        # pragma: no cover\n", OLD.replace(b"assertTrue", b"assertFalse"), OLD + EXTRA + EXTRA,
                    OLD + EXTRA.replace(b"wrapper", b"source"),
                    OLD + EXTRA.replace(b"def test", b"@unittest.skip('skip')\n    def test"),
                    OLD + EXTRA.replace(b"(self):", b"(self, x=open('f')):"),
                    OLD + EXTRA.replace(b"m.heavy_source", b"m.run"),
                    OLD + EXTRA.replace(b"m.heavy_source", b"open"),
                    OLD + EXTRA.replace(b"'emacs-31-headers'", b"str(secret)"),
                    OLD + EXTRA + b"        self.skipTest('skip')\n", OLD + EXTRA + b"import os\n",
                    b"# coding: latin-1\n" + OLD + EXTRA, b"#\xe2\x80\xae\n" + OLD + EXTRA]:
            with self.subTest(case=bad[-30:]), self.assertRaises(ValueError):
                code.validate(TEST, OLD, bad)

    def test_tool_validates_actual_behavior_without_execution(self):
        self.assertEqual(len(code.validate(TOOL, None, NORMALIZE)), 8)
        replacement = NORMALIZE.replace(b"lower()", b"casefold()")
        self.assertEqual(len(code.validate(TOOL, NORMALIZE, replacement)), 2)
        previous = NORMALIZE.replace(b'    print', b'    assert transform("A") == "a"\n    print')
        with self.assertRaises(ValueError):
            code.validate(TOOL, previous, NORMALIZE)

    def test_tool_has_no_ambient_capabilities(self):
        for bad in [b"import os\n" + NORMALIZE, b"@decorator\n" + NORMALIZE,
                    NORMALIZE.replace(b"text.strip()", b"open(text)"),
                    NORMALIZE.replace(b"text.strip()", b"__import__('socket')"),
                    NORMALIZE.replace(b"text.strip()", b"text.__class__"),
                    NORMALIZE.replace(b"text.strip()", b"text.format()"),
                    NORMALIZE.replace(b"text.strip()", b"text.replace('a','aa')"),
                    NORMALIZE.replace(b"input()", b"eval(input())"),
                    NORMALIZE.replace(b"hello", b"not-hello"),
                    NORMALIZE.replace(b'== ""', b'== "" or True'),
                    NORMALIZE + b"else:\n    launch()\n", NORMALIZE + b"#" * 65536]:
            with self.subTest(case=bad[:50]), self.assertRaises(ValueError):
                code.validate(TOOL, None, bad)


class GitCases(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.git("init", "-q")
        Path("scripts").mkdir()
        Path(TEST).write_bytes(OLD)

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=tests@example.invalid", *args],
                              check=True, text=True, capture_output=True, timeout=15).stdout.strip()

    def commit(self):
        self.git("add", "--", ".")
        self.git("commit", "-qm", "offline fixture")
        return self.git("rev-parse", "HEAD")

    def fixture(self, path, raw, *, executable=False):
        base = self.commit()
        self.git("checkout", "-qb", "candidate")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        if executable:
            target.chmod(0o755)
        head = self.commit()
        f = file() if path == TEST else file(path, "added", 8)
        return dict(number=7, head=head, base=base, run=1, ci="passed", grant={"task":"task"},
                    labels=[], native=False, clear=True, draft=True, branch="candidate", files=[f],
                    **{"class": review.category([f])})

    def check_candidate(self, s):
        cfg = {"mode":"live", "categories":sorted(review.CATEGORIES)}
        data = review.empty()
        with (patch.object(runner, "assess", return_value={"verdict":"PASS", "reason":"clear", "row":0}) as model,
              patch.object(runner, "hosts", return_value={}) as hosts):
            report = runner.evaluate(None, s, DAY)
        self.assertEqual(hosts.call_count, 2)
        model.assert_called_once()
        data["reviews"][review.key(s)] = report
        self.assertEqual(report["validatedCode"], code.VERSION)
        self.assertFalse(review.admit(s, data, cfg, DAY))
        for change in [dict(s, ci="failed"), dict(s, grant=None), dict(s, labels=["hold"]),
                       dict(s, native=True), dict(s, head=s["base"])]:
            self.assertTrue(review.admit(change, data, cfg, DAY))
        self.assertTrue(review.admit(s, data, dict(cfg, categories=["readme"]), DAY))
        self.assertIn("daily-limit", review.admit(s, dict(data, days={DAY: {}}), cfg, DAY))
        self.assertIn("frozen", review.admit(s, dict(data, frozen=[s["class"]]), cfg, DAY))
        report.pop("validatedCode")
        self.assertIn("code-evidence", review.admit(s, data, cfg, DAY))

    def test_no_history_needed_for_verified_tests(self):
        self.check_candidate(self.fixture(TEST, OLD + EXTRA))

    def test_no_history_needed_for_verified_tools(self):
        self.check_candidate(self.fixture(TOOL, NORMALIZE))

    def test_tool_must_stay_standalone(self):
        Path("flake.nix").write_text("./tools/offline/normalize.py\n")
        with self.assertRaises(ValueError):
            runner.changes(self.fixture(TOOL, NORMALIZE))

    def test_no_executable_bit(self):
        with self.assertRaises(ValueError):
            runner.changes(self.fixture(TOOL, NORMALIZE, executable=True))

    def test_risk_stops_before_model_or_nix(self):
        s = self.fixture(TEST, OLD + EXTRA.replace(b"m.heavy_source", b"open"))
        with patch.object(runner, "hosts") as hosts, patch.object(runner, "assess") as model:
            result = runner.evaluate(None, s, DAY)
            self.assertEqual(result["verdict"], "HUMAN_REQUIRED")
            self.assertFalse(result["equal"])
            hosts.assert_not_called()
            model.assert_not_called()

    def test_review_must_pass_and_never_triggers_a_code_repair(self):
        s = self.fixture(TEST, OLD + EXTRA)
        with (patch.object(runner, "hosts", return_value={}),
              patch.object(runner, "assess", return_value=dict(verdict="CHANGES_REQUESTED", row=1, reason="text"))):
            report = runner.evaluate(None, s, DAY)
        report["comment"] = 1
        data = review.empty()
        data["reviews"][review.key(s)] = report
        cfg = {"mode":"live", "categories":["tests", "tools"]}
        with (patch.object(runner, "active", return_value=cfg), patch.object(review, "snapshot", return_value=s),
              patch.object(runner, "repair") as repair, patch.object(runner, "merge") as merge):
            runner.process(None, lambda: s["base"], 7, data)
            repair.assert_not_called()
            merge.assert_not_called()

    def test_changed_six_host_evidence_blocks_merge(self):
        s = self.fixture(TOOL, NORMALIZE)
        with patch.object(runner, "hosts", side_effect=[{}, {"host":"drift"}]), patch.object(runner, "assess") as model:
            self.assertEqual(runner.evaluate(None, s, DAY)["verdict"], "HUMAN_REQUIRED")
            model.assert_not_called()
