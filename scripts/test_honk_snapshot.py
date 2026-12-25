"""Offline desktop snapshot checks. No real Honk, credentials, SSH, Nix or GitHub."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import delivery
import honk_snapshot as job
from test_honk_rules import DNS, ROUTE, INLINE


HEAD = "b" * 40
PROCESSES = "    pname(browser, editor) -> proxy\n"
ORIGINAL = ROUTE.replace("    fallback:", PROCESSES + "    fallback:")
SAVED = [DNS, ORIGINAL]
CHANGED = [DNS, ORIGINAL.replace("browser, editor", "editor")]
LIVE = INLINE.replace("    fallback: racknerd", "    pname(editor) -> proxy\n    fallback: racknerd")


class Privacy(unittest.TestCase):
    def test_allow_known_arguments_and_targets_but_not_new_identifiers(self):
        job.privacy(SAVED, CHANGED)
        job.privacy(SAVED, [DNS, ORIGINAL.replace("fallback: racknerd", "fallback: proxy")])
        for value in ("unknown", "browser-editor", "browser.example", "127.0.0.1", "10.1.1.1",
                      "192.0.2.4", "editor # notes", "editor // text", "editor /*text*/", "editor\u200b"):
            with self.subTest(value=value), self.assertRaises((ValueError, job.Blocked)):
                job.privacy(SAVED, [DNS, ORIGINAL.replace("browser, editor", value)])

    def test_no_new_comments_urls_private_values_or_repurposed_identifiers(self):
        for pair in ([DNS.replace("example.org", "other.invalid"), ORIGINAL],
                     [DNS, ORIGINAL.replace("pname(browser, editor)", "domain(browser)")],
                     [DNS, ORIGINAL.replace("proxy", "new-outlet")],
                     [DNS, ORIGINAL.replace(PROCESSES, "# private\n")],
                     [DNS, ORIGINAL.replace(PROCESSES, "    domain(full: new.invalid) -> proxy\n")],
                     [DNS, ORIGINAL.replace("dport(123)", "dport(1234)")],
                     [DNS, ORIGINAL.replace("@nodeDomains@", "full:example.invalid")]):
            with self.assertRaises((ValueError, job.Blocked)):
                job.privacy(SAVED, pair)

    def test_preserve_exemptions_and_priority(self):
        for bad in (ORIGINAL.replace("direct(must)", "direct"),
                    ORIGINAL.replace("routing {", "routing {\n    pname(editor) -> proxy")):
            with self.assertRaises(ValueError):
                job.privacy(SAVED, [DNS, bad])

    def test_no_write_commands_and_no_cli_output(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
            for command in ("restore", "migrate", "other"):
                with self.assertRaises(job.Blocked):
                    job.honk(command, Path("."))
            run.assert_not_called()
            self.assertEqual(job.honk("diff", Path(".")), 1)
            self.assertIn("--dir", run.call_args.args[0])
            for stream in ("stdin", "stdout", "stderr"):
                self.assertEqual(run.call_args.kwargs[stream], subprocess.DEVNULL)
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
            for command in ("check", "export"):
                with self.assertRaises(job.Blocked):
                    job.honk(command, Path("."))
            run.return_value.returncode = 2
            with self.assertRaises(job.Blocked):
                job.honk("diff", Path("."))

    def test_scanner_fails_closed_without_building(self):
        path = b"/nix/store/synthetic-scanner"
        with patch.object(job.m, "run", return_value=subprocess.CompletedProcess([], 0, path)) as run, \
                patch.object(Path, "is_file", return_value=False) as available, \
                patch.object(job.ci_checks, "scan", return_value=1) as scan:
            with self.assertRaisesRegex(job.Blocked, "scanner_unavailable"):
                job.scan(Path("private"))
            scan.assert_not_called()
            available.return_value = True
            with self.assertRaisesRegex(job.Blocked, "credential_scan"):
                job.scan(Path("private"))
            self.assertEqual(scan.call_args.kwargs["root"], Path("private"))
            self.assertEqual(run.call_args.args[0][:2], ["nix", "eval"])
            self.assertIn("--offline", run.call_args.args[0])

    def test_private_temp_export_roundtrip_and_cleanup(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(job, "AUDIT_DIR", root))
        self.enterContext(patch.object(job.rules, "live", return_value=({}, LIVE)))
        api = self.enterContext(patch.object(job.rules, "api", return_value={"valid": True, "diagnostics": []}))

        def invoke(action, directory):
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.assertIn(action, ("check", "diff", "export"))
            with redirect_stdout(StringIO()):
                return job.rules.run(action, directory)

        with patch.object(job, "honk", side_effect=invoke), patch.object(job, "scan") as scan:
            self.assertEqual(job.candidate_for(SAVED), CHANGED)
            scan.assert_called_once()
            self.assertFalse(scan.call_args.args[0].exists())
            self.assertIsNone(job.candidate_for(CHANGED))
            scan.assert_called_once()
            self.assertTrue(all(c.args[0] == "config/validate" for c in api.call_args_list))
            scan.side_effect = job.Blocked("credential_scan")
            with self.assertRaises(job.Blocked):
                job.candidate_for(SAVED)
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_racing_live_snapshot_never_passes(self):
        self.enterContext(patch.object(job, "AUDIT_DIR", self.enterContext(tempfile.TemporaryDirectory())))

        def unstable(action, directory):
            if action == "export":
                job.rules.export([directory / f for f in job.rules.FILES], CHANGED)
            return int(action == "diff")

        with patch.object(job, "honk", side_effect=unstable), patch.object(job, "scan"):
            with self.assertRaisesRegex(job.Blocked, "live_changed"):
                job.candidate_for(SAVED)

    def test_errors_never_echo_policy(self):
        with patch.object(job, "run", side_effect=ValueError("private policy")), \
                patch.object(job.sys, "argv", ["tool", "inspect"]), \
                patch.object(os, "umask"), redirect_stdout(StringIO()) as output:
            self.assertEqual(job.main(), 1)
            self.assertEqual(json.loads(output.getvalue()), {"status": "blocked", "reason": "validation_unavailable"})


class GuardedDelivery(unittest.TestCase):
    def setUp(self):
        # Use real local Git objects. No push, fetch, service calls or user git config.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "HOME": str(root), "TMPDIR": str(root),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "file",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }, clear=True))
        main = root / "checkout"
        folder = main / "config/honk"
        folder.mkdir(parents=True)
        self.enterContext(patch.object(job.m, "ROOT", main))
        self.enterContext(patch.object(job.socket, "gethostname", return_value="desktop"))
        for filename, block in zip(job.rules.FILES, SAVED):
            (folder / filename).write_text(block)
        delivery.git("init", "-q", "--initial-branch=master")
        delivery.git("add", "config/honk")
        delivery.git("commit", "-qm", "initial")
        delivery.git("remote", "add", "origin", "https://github.com/" + delivery.REPOSITORY)
        self.base = delivery.commit("HEAD")
        delivery.git("update-ref", delivery.BASE, self.base)
        self.assertRaisesRegex(job.Blocked, "worktree", job.scope, "prepare", self.base, self.base, SAVED)
        work = delivery.worktree(job.task(), True)
        self.main = main
        self.work = Path(work["path"])
        self.enterContext(patch.object(job.m, "ROOT", self.work))
        real = job.git

        def offline(*args):
            if args[0] == "ls-remote":
                return (self.base + "\trefs/heads/master\n").encode()
            return real(*args)
        self.enterContext(patch.object(job, "git", side_effect=offline))
        self.export = self.enterContext(patch.object(job, "candidate_for", return_value=CHANGED))

    def test_fresh_worktree_exact_commit_and_unmodified_main(self):
        self.assertEqual(job.run("inspect")["status"], "eligible")
        self.assertEqual(job.run("prepare", self.base)["changed"], [job.FILES[1]])
        self.assertEqual(job.read(self.main / "config/honk"), SAVED)
        self.assertEqual(job.read(self.work / "config/honk"), CHANGED)
        delivery.git("commit", "-qam", job.MESSAGE)
        head = delivery.commit("HEAD")
        self.assertEqual(job.run("verify", head)["verifiedHead"], head)
        self.export.return_value = SAVED
        self.assertRaisesRegex(job.Blocked, "live_changed", job.run, "verify", head)
        self.export.return_value = None
        self.assertRaisesRegex(job.Blocked, "no_difference", job.run, "verify", head)
        self.assertEqual(job.run("inspect")["status"], "unchanged")

    def test_dirty_tree_extra_files_wrong_revision_and_non_desktop(self):
        self.assertRaises(job.Blocked, job.run, "prepare", HEAD)
        (self.work / "extra").write_text("keep")
        self.assertRaises(job.Blocked, job.run, "prepare", self.base)
        self.export.assert_not_called()
        delivery.git("add", "extra")
        delivery.git("commit", "-qm", job.MESSAGE)
        self.assertRaises(job.Blocked, job.run, "verify", delivery.commit("HEAD"))
        with patch.object(job.socket, "gethostname", return_value="laptop"):
            self.assertRaisesRegex(job.Blocked, "host", job.run, "inspect")

    def test_unreviewed_message_and_preexisting_local_edits(self):
        self.assertEqual(job.run("prepare", self.base)["status"], "prepared")
        self.assertRaisesRegex(job.Blocked, "dirty_or_moved", job.run, "prepare", self.base)
        delivery.git("commit", "-qam", "unexpected details")
        self.assertRaisesRegex(job.Blocked, "commit_message", job.run, "verify", delivery.commit("HEAD"))

    def test_draft_rechecks_before_github_write(self):
        self.assertEqual(job.run("prepare", self.base)["status"], "prepared")
        delivery.git("commit", "-qam", job.MESSAGE)
        report = delivery.review()
        head = report["head"]
        self.assertFalse(delivery.draft(report, "")["published"])
        refs = f"{self.base}\trefs/heads/master\n{head}\trefs/heads/{report['branch']}"
        with patch.object(delivery, "git", side_effect=["https://github.com/" + delivery.REPOSITORY, refs]), \
                patch.object(job, "run", side_effect=job.Blocked("changed")) as check, \
                patch.object(subprocess, "run") as publish:
            with self.assertRaises(ValueError):
                delivery.draft(report, head)
            check.assert_called_once_with("verify", head)
            publish.assert_not_called()
