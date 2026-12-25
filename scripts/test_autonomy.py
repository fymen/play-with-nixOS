"""Offline delegation, independent evidence, release manifests and circuit breaker."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agent_release as release
import agent_scope as scope
import autonomy
import issue_queue as q
import issue_worker
import maintenance_gate as gate
import pr_review as review
import review_runner as runner
from test_issue_queue import request, STAMP
from test_pr_review import sample, DAY, BASE, HEAD

CFG = dict(mode="live", categories=sorted(scope.TIERS), release="comin", proposals=True)
REFS = {release.ref(h): BASE for h in release.MANAGED}
MERGED = "3"*40
SYSTEMS = release.CACHE | {"desktop", "laptop"}


def change(path):
    return dict(filename=path, status="modified")


def ticket(path="scripts/vps_plan.py"):
    s = sample()
    s["files"] = [change(path)]
    s["class"] = scope.classify(s["files"])
    return s


def systems(rev):
    return {h: dict(drv=h + (rev if h == "104-vps" else BASE), path=h + rev,
                    checks=["ok"], trust="same") for h in SYSTEMS}


def decide(risk="L4"):
    return dict(verdict="PASS", reason="clear", row=0, replacement="", risk=risk)


class Delegation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        state = patch.object(gate, "STATE", self.root)
        state.start()
        self.addCleanup(state.stop)
        self.private("review-policy.json", CFG)
        runner.save(self.root, review.empty())
        issue = self.issue = request()
        tags = ["source:agent", "evolution:performance"]
        issue.update(createdAt=STAMP, labels=dict(nodes=[dict(name=t) for t in tags], totalCount=2),
                     timelineItems=dict(nodes=[]))
        self.record = dict(number=issue["number"], created=STAMP, node=issue["id"],
                           proof=scope.binding(issue["title"], issue["body"], tags))
        self.private("evolution/proposals.json", [self.record])

    def private(self, name, content):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(content))
        path.chmod(0o600)

    def test_owner_implementation_vs_plan_and_pause(self):
        self.assertEqual(q.classify(request())["mode"], "ready")
        self.assertEqual(q.classify(request(1, "planning"))["mode"], "planning")
        self.assertIsNone(q.classify(request(1, "ready", "control:paused")))
        self.assertIsNone(q.classify(dict(request(), author={"databaseId": 999})))
        self.assertIsNone(q.classify(request(1, "ready", "host:other")))

    def test_proposal_requires_receipt_and_exact_original(self):
        self.assertEqual(q.classify(self.issue)["mode"], "ready")
        for attrs in (dict(body="changed"), dict(title="other"), dict(lastEditedAt=STAMP),
                      dict(createdAt="other"), dict(id="other"), dict(author={"databaseId": 999}),
                      dict(timelineItems={"nodes": [{"__typename": "ReopenedEvent"}]})):
            self.assertIsNone(q.classify(dict(self.issue, **attrs)))
        for records in ([], [dict(number=42)], [self.record]*2):
            self.private("evolution/proposals.json", records)
            self.assertIsNone(q.classify(self.issue))

    def test_delivery_receipt_rechecked_on_review(self):
        item = q.classify(self.issue)
        issue = deepcopy(self.issue)
        issue["labels"]["nodes"].append(dict(name="status:review"))
        issue["labels"]["totalCount"] += 1
        issue["_comments"] = [dict(user=dict(id=q.OWNER), created_at=STAMP, updated_at=STAMP,
                                   body="PR #38\n" + q.marker(item, "draft"))]
        pr = dict(number=38, head=dict(ref="codex/" + item["task"]), body="Refs #42\n")
        with patch.object(q, "issues", return_value=[issue]):
            self.assertTrue(review.original_grant(pr)["proposal"])
            issue["body"] += "edited"
            self.assertIsNone(review.original_grant(pr))

    def test_paused_plan_or_removed_intent_never_reactivates_proposal(self):
        for label in ("task:plan", "control:paused", "auth:approved"):
            issue = deepcopy(self.issue)
            issue["labels"]["nodes"].append(dict(name=label))
            issue["labels"]["totalCount"] += 1
            self.assertIsNone(q.classify(issue))
        self.issue["timelineItems"]["nodes"].append(dict(__typename="UnlabeledEvent",
                                                        label=dict(name="task:plan"), createdAt=STAMP))
        self.assertIsNone(q.classify(self.issue))

    def test_halt_blocks_dispatch_but_controls_still_work(self):
        for ledger in (dict(halt=True), dict(halt=False, pending={})):
            runner.save(self.root, ledger)
            self.assertFalse(q.dispatchable(self.root))
            self.assertIsNone(q.classify(self.issue))
        runner.save(self.root, review.empty())
        (self.root / "review-paused").touch()
        with (patch.object(issue_worker, "baseline", return_value=BASE), patch.object(q, "issues") as queue,
              patch.object(issue_worker, "control", return_value=True) as control):
            issue_worker.handle((42, "refresh"), root=self.root)
            issue_worker.handle((42, 7), root=self.root)
            queue.assert_not_called()
            control.assert_called_once_with(42, 7)

    def test_partial_enable_is_rejected(self):
        for cfg in (dict(CFG, release="ssh"), dict(CFG, categories=["L1", "L4"]), dict(CFG, proposals=1)):
            self.private("review-policy.json", cfg)
            with self.assertRaises(ValueError):
                review.policy(self.root)


class Changes(unittest.TestCase):
    def test_protected_paths_and_renames(self):
        for path in ("AGENTS.md", "docs/decisions/test.org", "scripts/issue_worker.py",
                     ".github/workflows/ci.yml", "scripts/autonomy.py", "inventory/hosts.json",
                     "keys/main.pem", ".env", "secrets/test", "../file"):
            self.assertEqual(scope.classify([change(path)]), "protected")
            self.assertEqual(scope.classify([dict(filename="plain", status="renamed",
                                                  previous_filename=path)]), "protected")
        self.assertEqual(scope.classify([change("scripts/test_vps_plan.py"), change("Makefile")]), "L4")

    def test_raw_git_both_sides_and_mode(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*args):
                return subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=test@example.org",
                                       "-c", "commit.gpgsign=false", *args], cwd=d, check=True, capture_output=True,
                                      text=True).stdout.strip()
            def commit(line):
                path.write_text(line + "\n")
                git("add", "sample.nix")
                git("commit", "-q", "-m", "fixture")
                return git("rev-parse", "HEAD")
            git("init", "-q")
            path = Path(d, "sample.nix")
            before = commit("old")
            head = commit("new")
            self.assertEqual(scope.inspect(Path(d), before, head), (["sample.nix"],
                             [["sample.nix", 1, "-old"], ["sample.nix", 1, "+new"]]))
            sensitive = commit("security.sudo.enable = true;")
            clean = commit("ordinary")
            path.chmod(0o755)
            mode = commit("changed")
            for a, b in ((head, sensitive), (sensitive, clean), (clean, mode)):
                with self.assertRaises(ValueError):
                    scope.inspect(Path(d), a, b)

    def test_lock_keeps_upstream_and_private_source(self):
        def identity(rev="a", org="upstream", private="fixed"):
            return scope.source_identity([json.dumps(dict(nodes=dict(
                dep=dict(locked=dict(rev=rev, owner=org)), mysecrets=dict(locked=dict(rev=private)))))])
        self.assertEqual(identity(), identity(rev="b"))
        self.assertNotEqual(identity(), identity(org="unverified"))
        self.assertNotEqual(identity(), identity(private="other"))

    def test_tier_replay_and_day_limit(self):
        for path, tier in (("Readme.org", "L1"), ("system/foo.nix", "L2"), ("scripts/vps_plan.py", "L4")):
            s = ticket(path)
            self.assertEqual(s["class"], tier)
            with (patch.object(runner, "git", return_value=HEAD), patch.object(autonomy, "check", return_value=[]),
                  patch.object(runner, "assess", return_value=decide(tier)),
                  patch.object(runner, "hosts", side_effect=systems), patch.object(autonomy, "view", side_effect=systems),
                  patch.object(autonomy.ci_checks, "preview", return_value=("", [], True))):
                report = runner.evaluate(None, s, DAY)
            self.assertEqual(report["changed"], ["104-vps"])
            data = review.empty()
            data["reviews"][review.key(s)] = report
            self.assertFalse(review.admit(s, data, CFG, DAY))
            for key in ("scope", "costOK", "trustOK", "hostsChecked", "task", "risk"):
                bad = deepcopy(data)
                del bad["reviews"][review.key(s)][key]
                self.assertIn("scope-or-system-evidence", review.admit(s, bad, CFG, DAY))
            self.assertIn("no-exceptions", review.admit(s, data, CFG, DAY, exception=True))
            data["days"][DAY] = [dict(key=review.key(dict(s, number=i)), sha=f"{i:040x}", verified=i)
                                 for i in range(1, 5)]
            self.assertFalse(review.admit(s, data, CFG, DAY))
            data["days"][DAY].append(dict(key=review.key(dict(s, number=5)), sha=HEAD, verified=5))
            self.assertIn("daily-limit", review.admit(s, data, CFG, DAY))

    def test_failed_scan_is_not_a_fixable_test_failure(self):
        steps = [{"name": "Run script tests and lint", "conclusion": "failure"},
                 {"name": "Scan checkout and incoming commits for credentials", "conclusion": "failure"}]
        jobs = dict(total_count=1, jobs=[dict(name="checks", conclusion="failure", steps=steps)])
        with patch.object(runner, "api", return_value=jobs):
            self.assertFalse(runner.safe_failure(ticket()))
            steps[1]["conclusion"] = "success"
            self.assertTrue(runner.safe_failure(ticket()))

    def test_semantics_authority_cost_and_host_limits(self):
        with patch.object(autonomy, "check", return_value=[]):
            for risk in ("UNKNOWN", "L5"):
                report = autonomy.report(ticket(), systems, lambda _: decide(risk))
                self.assertEqual(report["verdict"], "HUMAN_REQUIRED")
        for field in ("trust", "checks", "drv"):
            updated = systems(HEAD)
            updated["desktop"][field] = "different"
            with patch.object(autonomy, "view", side_effect=[systems(BASE), updated]), self.assertRaises(ValueError):
                autonomy.evidence(ticket(), systems if field != "checks" else
                                  lambda sha: systems(BASE) if sha == BASE else updated)
        for warnings, ok, allowed in (([], False, []), (["large download"], True, []), ([], True, ["laptop"])):
            with (patch.object(autonomy, "view", side_effect=systems),
                  patch.object(autonomy.ci_checks, "preview", return_value=("", warnings, ok)),
                  self.assertRaises(ValueError)):
                autonomy.evidence(dict(ticket(), grant=dict(task="task", hosts=allowed)), systems)


class Publish(unittest.TestCase):
    def test_target_manifest(self):
        for targets, expected in ((["104-vps"], (["104-vps"], ["104-vps"], False)),
                                  (["vps"], (["vps"], [], False)), (["laptop"], ([], [], True)),
                                  (["laptop", "oracle-vps"], (["oracle-vps"], ["oracle-vps"], True))):
            message = release.manifest(BASE, HEAD, targets, REFS)
            self.assertEqual(release.plan("[agent-reviewed] PR #1", message, BASE, [BASE, HEAD], REFS), expected)
        self.assertEqual(autonomy.targets(ticket(), {"changed": ["desktop"]}, REFS, systems), [])
        with self.assertRaises(ValueError):
            release.manifest(BASE, HEAD, ["desktop"], REFS)

    def test_wrong_parents_drift_or_extra_target(self):
        body = release.manifest(BASE, HEAD, ["104-vps"], REFS)
        other = {**REFS, release.ref("104-vps"): MERGED}
        for before, parents, refs, extra in ((HEAD, [BASE, HEAD], REFS, ""), (BASE, [BASE, MERGED], REFS, ""),
                                             (BASE, [BASE, HEAD], other, ""), (BASE, [BASE, HEAD], REFS, "junk")):
            with self.assertRaises(ValueError):
                release.plan("[agent-reviewed] PR #1", body + extra, before, parents, refs)
        with self.assertRaises(ValueError):
            autonomy.targets(ticket(), {"changed": ["104-vps"]}, other, systems)

    def test_merge_reserves_before_write_and_records_only_selected_target(self):
        for hosts in ([], ["desktop"], ["104-vps"], ["laptop"]):
            s = dict(ticket(), draft=False)
            data = review.empty()
            data["reviews"][review.key(s)] = dict(changed=hosts)
            latest = dict(mergeable_state="clean", base=dict(sha=BASE), head=dict(sha=HEAD), draft=False)
            targets = [h for h in hosts if h != "desktop"]
            message = (release.manifest(BASE, HEAD, targets, REFS) if targets else "Agent-Deployment: disabled")
            def api(path, **kwargs):
                if path == "pulls/7":
                    return latest
                self.assertEqual(path, "pulls/7/merge")
                self.assertTrue(data["halt"])
                self.assertIn(DAY, data["days"])
                self.assertEqual(kwargs["payload"]["sha"], HEAD)
                self.assertEqual(kwargs["payload"]["commit_message"], message)
                self.assertEqual(kwargs["payload"]["commit_title"],
                                 (release.TITLE if targets else runner.TITLE) + "PR #7")
                return dict(sha=MERGED, merged=True)
            with (patch.object(runner, "api", side_effect=api), patch.object(runner, "recheck") as check,
                  patch.object(runner, "save"), patch.object(runner, "deployments", return_value=REFS),
                  patch.object(runner.delivery, "prepare", return_value={}),
                  patch.object(runner, "settle", return_value=True), patch.object(runner, "active", return_value=CFG),
                  patch.object(autonomy, "evidence", return_value=dict(changed=hosts)),
                  patch.object(gate, "today", return_value=DAY), patch.object(runner, "git",
                      side_effect=["", "master", "", BASE, MERGED, message,
                                   (release.TITLE if targets else runner.TITLE) + "PR #7",
                                   BASE + " " + HEAD, "tree", "tree", ""])):
                runner.merge(None, lambda: MERGED, s, data, DAY, False)
                check.assert_called_once()
                self.assertEqual(data["pending"]["targets"], targets)

    def test_settle_exact_jobs_and_refs(self):
        jobs = [dict(name=n, conclusion="success") for n in ("checks / checks", "plan", "cache (104-vps)", "promote")]
        jobs.append(dict(name="laptop", conclusion="skipped"))
        entry = dict(targets=["104-vps"], sha=MERGED, day=DAY, refs=REFS)
        current = {**REFS, release.ref("104-vps"): MERGED}
        run = dict(status="completed", head_sha=MERGED, conclusion="success", id=33,
                   head_commit=dict(message="[agent-reviewed] PR #1"))
        for jobset, refs, ok in ((jobs[:-1], current, False), (jobs, REFS, False),
                                 (jobs, {**current, release.ref("laptop"): MERGED}, False), (jobs, current, True)):
            responses = [dict(workflow_runs=[run]), dict(total_count=len(jobset), jobs=jobset), dict(sha=MERGED)]
            data = dict(halt=True, pending=entry, days={DAY: dict(key=review.key(ticket()), sha=MERGED)})
            with (patch.object(runner, "api", side_effect=responses),
                  patch.object(runner, "deployments", return_value=refs), patch.object(runner, "save"),
                  patch.object(runner.delivery, "verify", return_value={"104-vps":"healthy"})):
                if ok:
                    self.assertTrue(runner.settle(None, data))
                    self.assertEqual(data["days"][DAY]["verified"], 33)
                else:
                    with self.assertRaises(ValueError):
                        runner.settle(None, data)
                self.assertEqual(data["halt"], not ok)
