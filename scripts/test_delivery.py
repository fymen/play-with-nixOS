"""Real Git in temporary directories. No network, user Git config or GitHub calls."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import delivery as d


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        parent = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = parent / "test checkout"
        self.root.mkdir()
        self.enterContext(patch.object(d.m, "ROOT", self.root))
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "HOME": str(parent), "TMPDIR": str(parent),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "file",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }, clear=True))
        d.git("init", "-q", "--initial-branch=master")
        self.write("docs/one.org")
        self.save()
        self.base = d.commit("HEAD")
        d.git("update-ref", d.BASE, self.base)

    def write(self, path, text="test\n"):
        target = self.root / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(text)

    def save(self):
        d.git("add", "--all")
        d.git("commit", "-qm", "private message")

    def feature(self):
        d.git("switch", "-qc", "codex/add-tests")
        self.write("scripts/test_example.py")
        self.save()
        return d.review()

    def test_preview_and_isolated_worktree_preserve_staged_and_untracked_files(self):
        self.write("docs/one.org", "staged\n")
        d.git("add", "docs/one.org")
        self.write("untracked")
        status = d.git("status", "--porcelain")
        preview = d.worktree("demo", False)
        path = Path(preview["path"])
        self.assertFalse(path.exists())
        self.assertFalse(d.git("branch", "--list", "codex/demo"))
        self.assertTrue(d.worktree("demo", True)["created"])
        self.assertEqual(d.git("-C", str(path), "branch", "--show-current"), "codex/demo")
        self.assertEqual(d.git("-C", str(path), "rev-parse", "HEAD"), self.base)
        self.assertEqual((path / "docs/one.org").read_text(), "test\n")
        self.assertFalse((path / "untracked").exists())
        self.assertEqual(d.git("status", "--porcelain"), status)
        with self.assertRaises(ValueError):
            d.worktree("demo", True)

    def test_reject_unsafe_names_and_existing_paths(self):
        for task in ("", "-f", "../outside", "nested/task", "a b", "a\nb", "a" * 65):
            with self.subTest(task=task), self.assertRaises(ValueError):
                d.worktree(task, True)
        path = Path(d.worktree("demo", False)["path"])
        path.symlink_to(path.parent / "missing")
        with self.assertRaises(ValueError):
            d.worktree("demo", True)
        d.git("update-ref", "refs/remotes/origin/codex/taken", self.base)
        with self.assertRaises(ValueError):
            d.worktree("taken", True)

    def test_review_tracks_both_names_and_partial_edits_but_not_upstream(self):
        d.git("switch", "-qc", "codex/change")
        self.write("hosts/laptop/media.nix")
        self.save()
        head = d.commit("HEAD")
        d.git("switch", "-q", "master")
        self.write("hosts/desktop/home.nix")
        self.save()
        d.git("update-ref", d.BASE, d.commit("HEAD"))
        d.git("switch", "-q", "codex/change")
        d.git("mv", "docs/one.org", "docs/two.org")
        self.write("scripts/test_x.py", "cached")
        d.git("add", "scripts/test_x.py")
        (self.root / "scripts/test_x.py").unlink()
        self.write("docs/hidden\n## injected.org")
        info = d.review()
        self.assertEqual(info["mergeBase"], self.base)
        self.assertEqual(info["head"], head)
        self.assertEqual(info["committed"], ["hosts/laptop/media.nix"])
        self.assertEqual(info["affected"], ["laptop"])
        self.assertEqual(info["reviewLevel"], "L5")
        self.assertEqual(len(info["pending"]), 4)
        for private in ("injected", "private message", "media.nix", "hidden", str(self.root)):
            self.assertNotIn(private, d.markdown(info))
        self.assertEqual(d.review(info["base"]), info)
        with self.assertRaises(ValueError):
            d.review("--help")

    def test_only_clean_l5_preview_includes_owner_command(self):
        self.feature()
        self.assertNotIn("/agent approve-l5", d.draft(d.review(), "")["body"])
        self.write("scripts/github_broker.py")
        self.assertNotIn("/agent approve-l5", d.draft(d.review(), "")["body"])
        self.save()
        report = d.review()
        self.assertIn(f"/agent approve-l5 {report['head']} {self.base}", d.draft(report, "")["body"])

    def test_levels_and_empty_review(self):
        self.assertEqual(d.review()["reviewLevel"], "L0")
        for path, expected in (("docs/test.org", 1), ("config/git.nix", 2),
                               ("Makefile", 4), ("scripts/rollout.py", 4), ("scripts/rollout-worker.sh", 4),
                               ("inventory/hosts.json", 5),
                               ("hosts/foo/secrets/item.age", 5), (".github/workflows/a.yml", 5)):
            self.assertEqual(d.level(path), expected)

    def test_no_publication_for_master_detached_empty_dirty_or_wrong_sha(self):
        with self.assertRaises(ValueError):
            d.draft(d.review(), "")
        d.git("switch", "-qc", "codex/empty")
        with self.assertRaises(ValueError):
            d.draft(d.review(), "")
        info = self.feature()
        with self.assertRaises(ValueError):
            d.draft(info, self.base)
        self.write("local")
        self.assertIn("1 个未提交路径", d.draft(d.review(), "")["body"])
        with self.assertRaises(ValueError):
            d.draft(d.review(), info["head"])
        self.save()
        d.git("switch", "--detach", "-q")
        with self.assertRaises(ValueError):
            d.draft(d.review(), "")

    def test_preview_offline_and_publish_only_matching_remote_draft(self):
        info = self.feature()
        preview = d.draft(info, "")
        self.assertFalse(preview["published"])
        self.assertNotIn("private message", preview["body"])
        d.git("remote", "add", "origin", "https://github.com/" + d.REPOSITORY)
        real_run = subprocess.run
        remote = []
        sent = []

        def simulate(args, **options):
            if args[0] == "gh":
                sent.append((args, options["input"]))
                return subprocess.CompletedProcess(args, 0, "https://example.invalid/draft\n")
            if "ls-remote" in args:
                return subprocess.CompletedProcess(args, 0, "\n".join(remote).encode())
            self.assertNotIn("push", args)
            return real_run(args, **options)

        with patch.object(subprocess, "run", side_effect=simulate):
            remote.append(self.base + "\trefs/heads/master")
            with self.assertRaises(ValueError):
                d.draft(info, info["head"])
            remote.append(self.base + "\trefs/heads/codex/add-tests")
            with self.assertRaises(ValueError):
                d.draft(info, info["head"])
            self.assertFalse(sent)
            remote[1] = info["head"] + "\trefs/heads/codex/add-tests"
            with patch.object(d, "review", return_value={}), self.assertRaises(ValueError):
                d.draft(info, info["head"])
            self.assertFalse(sent)
            self.assertTrue(d.draft(info, info["head"])["published"])
        self.assertEqual(len(sent), 1)
        args, body = sent[0]
        self.assertEqual(args[:3], ["gh", "pr", "create"])
        self.assertIn("--draft", args)
        self.assertEqual(args[args.index("--head") + 1], "codex/add-tests")
        self.assertEqual(args[args.index("--base") + 1], "master")
        self.assertEqual(body, preview["body"])

    def test_agent_delivery_rechecks_cost_and_stops_before_publication(self):
        info = dict(self.feature(), branch="codex/weekly-2026-w52")
        refs = info["base"] + "\trefs/heads/master\n" + info["head"] + "\trefs/heads/" + info["branch"]
        with patch.object(d, "git", side_effect=["https://github.com/" + d.REPOSITORY, refs]), \
                patch("ci_checks.cost_report", return_value=1) as cost, patch.object(
                    d.maintenance_gate, "allow_publish") as publish, self.assertRaisesRegex(ValueError, "cost"):
            d.draft(info, info["head"])
        cost.assert_called_once_with(False, base=info["base"], gate=True, emit=False)
        publish.assert_not_called()

    def test_make_does_not_inherit_write_parameters(self):
        # Exercise Make's environment handling without calling the Git writer.
        makefile = Path(__file__).resolve().parents[1] / "Makefile"
        (self.root / "scripts").mkdir()
        self.write("scripts/delivery.py",
                   "import os\nprint(os.getenv('DELIVERY_CREATE'), os.getenv('DELIVERY_PUBLISH'))\n")
        for goal in ("worktree", "draft-pr"):
            out = subprocess.run(
                ["make", "--no-print-directory", "-f", makefile, goal], cwd=self.root,
                env={**os.environ, "CREATE": "1", "PUBLISH": self.base,
                     "DELIVERY_CREATE": "1", "DELIVERY_PUBLISH": self.base},
                text=True, capture_output=True, timeout=10, check=True,
            )
            self.assertEqual(out.stdout.strip(), "")

    def test_json_failures_and_conflicting_actions_are_read_only(self):
        for cmd, options in (("review", {"DELIVERY_CREATE": "1"}),
                             ("worktree", {"DELIVERY_TASK": "demo", "DELIVERY_CREATE": "true"}),
                             ("draft-pr", {"DELIVERY_BASE": self.base})):
            output = StringIO()
            with patch.dict(os.environ, MAINT_FORMAT="json", **options), redirect_stdout(output):
                self.assertEqual(d.main(cmd), 1)
            self.assertEqual(json.loads(output.getvalue())["status"], "failed")
        self.assertFalse(d.git("branch", "--list", "codex/*"))
