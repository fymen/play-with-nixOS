"""No live network, user credentials, Nix builds, pushes or deployments."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import weekly as w


BASE = "a" * 40
HEAD = "b" * 40
SOURCE = '''  version = "1.52.0";
    url = "https://github.com/ZhangYukwiver/DouyinDataReview/releases/download/v${version}/DouyinDataReview-${version}-x86_64.AppImage";
    hash = "sha256-PPG3h0mADAxuEpzn4qSZXWeua0ZgoSAu0EyndXYFETk=";
'''


def release():
    name = "DouyinDataReview-1.52.1-x86_64.AppImage"
    asset = {"name": name, "digest": "sha256:" + w.hashlib.sha256(b"data").hexdigest(),
             "size": 4, "browser_download_url": f"https://github.com/{w.UPSTREAM}/releases/download/v1.52.1/{name}"}
    return {"tag_name": "v1.52.1", "prerelease": False, "draft": False, "assets": [asset]}


class PublicStylix(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(w.roles, "active", return_value=True))
        self.app = self.enterContext(patch.object(w.roles, "api"))
        self.https = self.enterContext(patch.object(w.http.client, "HTTPSConnection"))
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = HEAD.encode()

    def test_immutable_id_without_app_or_redirect(self):
        self.assertEqual(w.api("repos/danth/stylix/commits/HEAD"), {"sha": HEAD})
        self.https.assert_called_once_with("api.github.com", timeout=20)
        self.conn.request.assert_called_once_with("GET", "/repositories/323381043/commits/HEAD",
            headers={"User-Agent": "play-with-nixos", "Accept": "application/vnd.github.sha"})
        self.response.read.assert_called_once_with(41)
        self.conn.close.assert_called_once()
        self.app.assert_not_called()
        w.api("repos/NixOS/nixpkgs/commits/nixos-26.11")
        self.app.assert_called_once_with("repos/NixOS/nixpkgs/commits/nixos-26.11")

    def test_redirect_error_and_invalid_revision_fail_closed(self):
        for status, body in [(301, HEAD), (403, HEAD), (200, "short"), (200, HEAD+"x")]:
            self.response.status = status
            self.response.read.return_value = body.encode()
            with self.assertRaises(ValueError):
                w.api("repos/danth/stylix/commits/HEAD")
        self.assertEqual(self.conn.request.call_count, 4)
        self.assertEqual(self.conn.close.call_count, 4)
        self.app.assert_not_called()


class WeeklyReport(unittest.TestCase):
    def setUp(self):
        self.root = {"inputs": {"mysecrets": "unreadable"}}
        nodes = {"root": self.root}
        for name, repo in w.TRACKED.items():
            owner, project = repo.split("/")
            key = name + "_2"
            self.root["inputs"][name] = key
            source = {"type": "github", "owner": owner, "repo": project}
            if name == "nixpkgs":
                source["ref"] = "nixos-26.11"
            nodes[key] = {"original": source, "locked": {**source, "rev": BASE}}
        self.lock = {"root": "root", "nodes": nodes}
        self.enterContext(patch.object(w.delivery, "commit", return_value=BASE))
        self.enterContext(patch.object(w.delivery, "git", side_effect=lambda cmd, name:
                          json.dumps(self.lock) if name.endswith("flake.lock") else SOURCE))
        self.api = self.enterContext(patch.object(w, "api", side_effect=self.github))
        self.run = {"head_sha": BASE, "id": 1, "status": "completed", "conclusion": "success"}
        self.open, self.used, self.files = [], [], []
        self.tip = BASE

    def github(self, path):
        if path.endswith("commits/master"):
            return {"sha": self.tip}
        if "workflow" in path:
            return {"workflow_runs": [self.run]}
        if "state=open" in path:
            return self.open
        if "state=all" in path:
            return self.used
        if "/files?" in path:
            return self.files
        if path.endswith("releases/latest"):
            return release()
        if "/commits/" in path:
            return {"sha": HEAD}
        raise AssertionError("Unexpected API path")

    def test_public_inputs_follow_root_aliases_and_ignore_private_inputs(self):
        report = w.report()
        self.assertTrue(report["eligible"])
        self.assertEqual(set(report["inputs"]), set(w.TRACKED))
        self.assertTrue(all(i["status"] == "different" for i in report["inputs"].values()))
        calls = str(self.api.call_args_list)
        self.assertNotIn("mysecrets", calls)
        self.assertIn("nixpkgs/commits/nixos-26.11", calls)
        self.assertIn("state=all&head=fymen:codex/" + report["task"], calls)

    def test_untrusted_source_is_never_forwarded(self):
        self.lock["nodes"]["stylix_2"]["original"]["owner"] = "sensitive"
        report = w.report()
        self.assertFalse(report["eligible"])
        self.assertEqual(report["unavailable"], ["stylix"])
        self.assertNotIn("sensitive", str(self.api.call_args_list))

    def test_fail_closed_on_unknown_stale_or_unhealthy_ci_and_closed_pr(self):
        self.run["conclusion"] = "failure"
        self.assertFalse(w.report()["eligible"])
        self.run["conclusion"] = "success"
        self.tip = HEAD
        self.assertFalse(w.report()["eligible"])
        self.tip = BASE
        self.used.append({"state": "closed"})
        self.assertFalse(w.report()["eligible"])
        self.api.side_effect = RuntimeError("private")
        with patch.object(w.sys, "argv", ["weekly.py", "weekly"]), redirect_stdout(StringIO()) as output:
            self.assertEqual(w.main(), 1)
        self.assertNotIn("private", output.getvalue())
        self.assertFalse(json.loads(output.getvalue())["eligible"])

    def test_conflicts_include_prior_weeks_renamed_files_and_truncated_results(self):
        self.open.append({"number": 7, "draft": True, "title": "private",
                          "head": {"ref": "codex/weekly-2025-w01", "sha": HEAD}})
        result = w.report()
        self.assertFalse(result["eligible"])
        self.assertNotIn("private", str(result))
        self.open[0]["head"]["ref"] = "other"
        self.assertTrue(w.report()["eligible"])
        self.files.append({"filename": "new", "previous_filename": w.SOURCE})
        self.assertFalse(w.report()["eligible"])
        self.files *= 100
        self.assertIn("github", w.report()["unavailable"])


class WeeklyPatch(unittest.TestCase):
    def test_transport_only_reads_and_uses_a_timeout(self):
        with patch.object(w.m, "run", return_value=subprocess.CompletedProcess([], 0, b"{}")) as run:
            self.assertEqual(w.api("repos/owner/project"), {})
            self.assertEqual(run.call_args.args[0][:-1], ["gh", "api", "--hostname", "github.com", "--method", "GET"])
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
            self.assertTrue(run.call_args.kwargs["quiet"])

    @patch.object(w.time, "sleep")
    def test_api_retries_once_then_propagates_failure(self, sleep):
        success = subprocess.CompletedProcess([], 0, b"{}")
        with patch.object(w.m, "run", side_effect=[RuntimeError(), success]) as run:
            self.assertEqual(w.api("repos/x/y"), {})
            self.assertEqual(run.call_count, 2)
            sleep.assert_called_once_with(1)
        with patch.object(w.m, "run", side_effect=RuntimeError()) as run:
            with self.assertRaises(RuntimeError):
                w.api("repos/x/y")
            self.assertEqual(run.call_count, 2)

    def test_only_new_stable_patches_from_the_expected_release(self):
        for tag in ("v2.0.0", "v1.53.0", "v1.52.0", "v1.51.1"):
            self.assertNotEqual(w.package(SOURCE, dict(release(), tag_name=tag))["status"], "patch")
        for key, value in (("draft", True), ("prerelease", True), ("tag_name", "v1.52.1-rc1")):
            with self.assertRaises(ValueError):
                w.package(SOURCE, dict(release(), **{key: value}))
        for key, value in (("browser_download_url", "https://example.invalid"),
                           ("size", w.MAX_BYTES + 1), ("digest", "invalid"), ("name", "other")):
            data = release()
            data["assets"][0][key] = value
            with self.assertRaises(ValueError):
                w.package(SOURCE, data)

    def test_verify_streamed_asset_and_reject_wrong_size_or_digest(self):
        for data in (b"data", b"bad!", b"short", b"x"):
            stream = BytesIO(data)
            stream.geturl = lambda: "https://example.invalid"
            with patch.object(w, "urlopen", return_value=stream) as download:
                if data == b"data":
                    w.verify_asset(w.package(SOURCE, release()))
                else:
                    with self.assertRaises(ValueError):
                        w.verify_asset(w.package(SOURCE, release()))
                self.assertGreater(download.call_args.kwargs["timeout"], 0)

    def test_cost_rejects_unexpected_builds_and_uncertain_estimates(self):
        info = w.package(SOURCE, release())
        for name in ("douyin-data-review-1.52.1-extracted", "gcc-1", "other"):
            stderr = ("this derivation will be built:\n  /nix/store/" + "a" * 32 + "-" + name + ".drv\n")
            with patch.object(w.m, "run", return_value=subprocess.CompletedProcess([], 0, b"", stderr.encode())) as run:
                if name.startswith("douyin"):
                    self.assertEqual(w.package_cost(info)["build"], 1)
                else:
                    with self.assertRaises(ValueError):
                        w.package_cost(info)
                self.assertIn("--dry-run", run.call_args.args[0])
                self.assertIn("--no-update-lock-file", run.call_args.args[0])

    def test_release_verification_stops_before_network_or_after_a_race(self):
        result = {"repository": {"weekUsed": False}, "package": {}, "unavailable": []}
        self.enterContext(patch.object(w.sys, "argv", ["weekly.py", "weekly-verify"]))
        self.enterContext(patch.object(w, "report", side_effect=lambda: dict(result)))
        scope = self.enterContext(patch.object(w, "verify_scope", side_effect=ValueError))
        asset = self.enterContext(patch.object(w, "verify_asset"))
        self.enterContext(patch.object(w, "package_cost", return_value={}))
        repo = self.enterContext(patch.object(w, "repository", return_value={"weekUsed": True}))
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(w.main(), 1)
        self.assertEqual(json.loads(output.getvalue())["failed"], "scope")
        asset.assert_not_called()
        result["task"] = "weekly-2026-w01"
        scope.side_effect = None
        scope.return_value = HEAD
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(w.main(), 1)
        self.assertEqual(json.loads(output.getvalue())["failed"], "recheck")
        repo.return_value = result["repository"]
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(w.main(), 0)
        self.assertEqual(json.loads(output.getvalue())["verifiedHead"], HEAD)

    def test_exact_content_scope_history_and_recheck(self):
        info = w.package(SOURCE, release())
        expected = w.expected_source(SOURCE, info).encode()
        self.assertIn(info["hash"].encode(), expected)
        task = w.datetime.now(w.BEIJING).strftime("weekly-%G-w%V")
        report = {"base": BASE, "task": task, "eligible": True, "package": info}
        review = {"base": BASE, "head": HEAD, "committed": [w.SOURCE], "mergeBase": BASE,
                  "pending": [], "branch": "codex/" + report["task"]}
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(w.m, "ROOT", root))
        file = root / w.SOURCE
        file.parent.mkdir()
        file.write_bytes(expected)
        self.enterContext(patch.object(w.delivery, "review", return_value=review))
        git = self.enterContext(patch.object(w.delivery, "git", side_effect=lambda cmd, *args:
                                HEAD + " " + BASE if cmd == "rev-list" else ":100644 100644 ..."))
        self.enterContext(patch.object(w.m, "run", side_effect=lambda cmd, **kw:
                          subprocess.CompletedProcess(cmd, 0, expected if cmd[-1].startswith("HEAD:") else SOURCE.encode())))
        self.assertEqual(w.verify_scope(report), HEAD)
        for key, value in (("pending", ["docs/x"]), ("committed", [w.SOURCE, "extra"]),
                           ("branch", "master"), ("mergeBase", HEAD)):
            with patch.dict(review, {key: value}), self.assertRaises(ValueError):
                w.verify_scope(report)
        file.write_bytes(expected + b"# extra")
        with self.assertRaises(ValueError):
            w.verify_scope(report)
        file.write_bytes(expected)
        git.side_effect = lambda *args: HEAD + " " + BASE + " " + HEAD
        with self.assertRaises(ValueError):
            w.verify_scope(report)
