"""Offline regressions for review, repair, one-shot admission and release isolation."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import issue_worker
import pr_review as r
import review_runner as runner


DAY = "2026-12-25"
BASE = "1"*40
HEAD = "2"*40
CFG = {"mode": "live", "categories": ["readme", "guide"]}


def sample(kind="readme"):
    return dict(number=7, head=HEAD, base=BASE, run=77, ci="passed", grant={"task": "task"},
                labels=[], native=False, clear=True, draft=True, branch="codex/example",
                files=[{"filename": "Readme.org", "changes": 2}], **{"class": kind})


def approved(s):
    data = r.empty()
    data["reviews"][r.key(s)] = dict(number=s["number"], verdict="PASS", equal=True, once=False,
                                     day=DAY, wouldMerge=True, **{"class": s["class"]})
    return data


class Gates(unittest.TestCase):
    def test_event_does_not_grant_authority(self):
        data = dict(repository={"id": r.q.REPO_ID}, action="completed", workflow_run=dict(
            workflow_id=r.WORKFLOW, event="pull_request", pull_requests=[{"number": 7}]))
        self.assertEqual(issue_worker.event(json.dumps(data)), (7, "review"))
        data["workflow_run"]["workflow_id"] = 1
        self.assertIsNone(issue_worker.event(json.dumps(data)))
        ref = {"sha": HEAD, "ref": "master", "repo": {"id": r.q.REPO_ID}}
        pr = dict(state="open", number=7, head=ref, base=ref, user={"id": r.q.OWNER})
        event = dict(repository=data["repository"], action="synchronize", pull_request=pr)
        self.assertEqual(r.event(event), (7, "review"))
        for change in [{"user":{"id":1}}, {"head":dict(ref, repo={"id":2})}, {"state":"closed"}]:
            self.assertIsNone(r.event(dict(event, pull_request=dict(pr, **change))))

    def test_exact_path_allowlist(self):
        def file(name):
            return {"filename": name, "changes": 1, "status": "modified"}
        doc = file("Readme.org")
        self.assertEqual(r.category([doc]), "readme")
        for change in [dict(doc, changes=61), dict(doc, previous_filename="secret"),
                       dict(doc, status="added"), file("docs/security.org"), file("agents.org"),
                       file("docs/../Readme.org"), file("AGENTS.md"), file("scripts/review_runner.py")]:
            self.assertNotIn(r.category([change]), runner.DOCS)
        self.assertEqual(r.category([doc, file("scripts/vps_plan.py")]), "release")

    def test_ci_exact_base_and_app(self):
        run = dict(workflow_id=r.WORKFLOW, path=".github/workflows/ci.yml", event="pull_request",
                   head_repository={"id":r.q.REPO_ID}, head_sha=HEAD, head_branch="x", status="completed",
                   conclusion="success", id=77, check_suite_id=12,
                   pull_requests=[dict(number=7, head={"sha":HEAD}, base={"sha":BASE})])
        checks = dict(total_count=1, check_runs=[dict(name="checks", status="completed", conclusion="success",
                      head_sha=HEAD, app={"id":r.CHECK_APP}, check_suite={"id":12})])
        def ci(base):
            with patch.object(r, "api", side_effect=[{"workflow_runs":[run]}, checks]):
                return r.workflow(7, HEAD, base, "x")
        self.assertEqual(ci(BASE), (77, "passed"))
        self.assertEqual(ci(HEAD), (77, "stale"))
        checks["check_runs"][0]["app"]["id"] = 1
        self.assertEqual(ci(BASE), (77, "failed"))

    def test_all_must_hold(self):
        s = sample()
        data = approved(s)
        self.assertFalse(r.admit(s, data, CFG, DAY))
        for item in [dict(s, head=BASE), dict(s, base=HEAD), dict(s, run=78),
                     dict(s, grant=None), dict(s, labels=["pause"]), dict(s, clear=False),
                     dict(s, native=True), dict(s, ci="waiting"), dict(s, ci="stale")]:
            self.assertTrue(r.admit(item, data, CFG, DAY))
        for state in [dict(data, days={DAY:{}}), dict(data, halt=True),
                      dict(data, pending={}), dict(data, frozen=["readme"])]:
            self.assertTrue(r.admit(s, state, CFG, DAY))
        for mode in ("off", "shadow"):
            self.assertTrue(r.admit(s, data, dict(CFG, mode=mode), DAY))
        data["reviews"][r.key(s)]["equal"] = False
        self.assertTrue(r.admit(s, data, CFG, DAY))

    def test_release_is_never_an_automatic_category(self):
        for group in ("release", "tests", "manual", "protected", "guide"):
            s = sample(group)
            self.assertTrue(r.admit(s, approved(s), CFG, DAY))
        with self.assertRaises(ValueError):
            runner.evaluate(None, sample("release"), DAY, once=("forged",))
        s = sample("release")
        self.assertTrue(r.admit(dict(s, grant=None), approved(s), CFG, DAY, exception=True))

    def test_history_needs_15_distinct_decisions_and_14_days_and_no_false_pass(self):
        s = sample("guide")
        data = approved(s)
        rows = data["reviews"]
        for i in range(15):
            rows[str(i)] = dict(rows[r.key(s)], human="merge", number=i+10, day="2026-12-11")
        self.assertFalse(r.admit(s, data, CFG, DAY))
        self.assertTrue(r.admit(s, data, CFG, "2026-12-24"))
        self.assertTrue(r.admit(s, data, dict(CFG, categories=["readme"]), DAY))
        rows["0"]["human"] = "reject"
        self.assertTrue(r.admit(s, data, CFG, DAY))
        rows["0"] = rows["1"]
        self.assertTrue(r.admit(s, data, CFG, DAY))

    def test_reserve_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            s = sample()
            runner.reserve(root, approved(s), DAY, s)
            ledger = r.read_json(root / "reviews.json", None)
            self.assertTrue(ledger["halt"])
            with self.assertRaises(ValueError):
                runner.reserve(root, ledger, DAY, s)
            with self.assertRaises(ValueError):
                runner.reserve(root, ledger, "2026-12-26", s)
            self.assertEqual(r.policy(root)["mode"], "off")

    def test_five_serial_merges_preserve_old_receipt_and_survive_restart(self):
        first = dict(key=r.key(sample()), sha=HEAD, verified=12)
        data = dict(r.empty(), days={DAY: dict(first)})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(r.merge_available(data, DAY, 7))
            for n in range(8, 12):
                s = dict(sample(), number=n)
                self.assertTrue(r.merge_available(data, DAY, n))
                receipt = runner.reserve(root, data, DAY, s)
                self.assertEqual(len(r.merge_records(data, DAY)), n - 6)
                self.assertEqual(data["days"][DAY][0], first)
                with self.assertRaises(ValueError):
                    runner.reserve(root, data, DAY, dict(s, number=88))
                receipt["sha"] = f"{n:040x}"
                data["pending"] = dict(day=DAY, sha=receipt["sha"], refs={}, targets=[])
                run = dict(status="completed", head_sha=receipt["sha"], conclusion="success", id=100+n,
                           head_commit=dict(message=runner.TITLE + f"PR #{n}"))
                with (patch.object(runner, "api", side_effect=[dict(workflow_runs=[run]),
                      dict(total_count=0, jobs=[]), dict(sha=receipt["sha"])]),
                      patch.object(runner, "validate_jobs", return_value=True),
                      patch.object(runner, "deployments", return_value={})):
                    self.assertTrue(runner.settle(root, data))
                data = r.read_json(root / "reviews.json", None)
                self.assertFalse(data["halt"])
                self.assertNotIn("pending", data)
            self.assertEqual([row["verified"] for row in data["days"][DAY]], [12, 108, 109, 110, 111])
            self.assertFalse(r.merge_available(data, DAY, 12))
            with self.assertRaises(ValueError):
                runner.reserve(root, data, DAY, dict(sample(), number=12))
            self.assertTrue(r.merge_available(data, "2026-12-26", 12))
            data["reviews"] = {row["key"]: dict(number=7+i, **{"class": "L2"})
                               for i, row in enumerate(data["days"][DAY])}
            with patch.object(runner, "api") as api:
                runner.feedback(root, data)
                api.assert_not_called()

    def test_incomplete_or_duplicate_day_never_unlocks_another_slot(self):
        prior = dict(key=r.key(sample()), sha=HEAD, verified=12)
        for rows in ([prior, prior], [prior, dict(key="9", sha=BASE)], dict(key="9", verified=12)):
            self.assertFalse(r.merge_available(dict(days={DAY: rows}), DAY, 42))
        for rows in (None, [], "invalid", [None]):
            with self.assertRaises(ValueError):
                r.merge_records(dict(days={DAY: rows}), DAY)

    def test_private_comments_and_unresolved_threads_block(self):
        with patch.object(runner, "api", return_value=[{"id":3}]):
            self.assertFalse(runner.clear(sample(), r.empty()))
        with patch.object(runner, "api", side_effect=[[], [], [{"id":3}]]):
            self.assertFalse(runner.clear(sample(), r.empty()))

    def test_plain_text_only(self):
        patch_text = "--- a/Readme.org\n+++ b/Readme.org\n@@ -2 +2 @@\n-a\n+说明。。"
        rows = runner.prose(patch_text)
        self.assertEqual(rows[-1], ["Readme.org", 2, "+说明。。"])
        for line in ["#+begin_src sh", "a\u202eb", "password", "[[file:foo]]", "sudo", "https://invalid"]:
            with self.assertRaises(ValueError):
                runner.prose(patch_text.replace("说明。。", line))
        with patch.object(runner, "git", return_value="#+begin_src bash\ncommand\n#+end_src"):
            with self.assertRaises(ValueError):
                runner.outside_blocks(sample(), rows)
        self.assertEqual(runner.correct("文本。。 and  spaces"), "文本。 and spaces")

    def test_repair_limit_and_redaction(self):
        s = sample()
        report = dict(reason="text", row=1, verdict="CHANGES_REQUESTED", once=False, equal=True)
        s["grant"]["body"] = "private value"
        self.assertNotIn("private value", runner.body(s, report))
        with patch.object(runner, "git") as git:
            runner.repair(None, None, s, report, {"repairs":{"7":2}}, DAY)
            git.assert_not_called()

    def test_merge_uses_exact_head_and_reserves_before_writing(self):
        s = dict(sample(), draft=False)
        data = approved(s)
        def github(path, **kw):
            if path == "pulls/7":
                return {"mergeable_state":"clean", "base":{"sha":BASE}, "head":{"sha":HEAD}, "draft":False}
            self.assertTrue(data["halt"])
            self.assertIn(DAY, data["days"])
            self.assertEqual(path, "pulls/7/merge")
            self.assertEqual(kw["payload"], {"sha":HEAD, "merge_method":"merge",
                                             "commit_title":"[agent-no-deploy] PR #7",
                                             "commit_message":"Agent-Deployment: disabled"})
            raise TimeoutError()
        with (tempfile.TemporaryDirectory() as d, patch.object(runner, "api", side_effect=github),
              patch.object(runner, "deployments"), patch.object(runner, "recheck"),
              patch.object(runner.gate, "today", return_value=DAY), patch.object(runner, "active", return_value=CFG)):
            with self.assertRaises(TimeoutError):
                runner.merge(Path(d), None, s, data, DAY, False)
            self.assertTrue(r.read_json(Path(d)/"reviews.json", None)["halt"])

    def test_post_merge_must_show_no_publish(self):
        jobs = [dict(name=name, conclusion="skipped") for name in ["cache", "laptop", "promote"]]
        jobs.extend([dict(name="checks / checks", conclusion="success",
                          steps=[dict(name="Push checks to the fymen cache", conclusion="skipped")]),
                     dict(name="plan", conclusion="success")])
        self.assertTrue(runner.validate_jobs(jobs))
        self.assertFalse(runner.validate_jobs(jobs[1:]))
        for j in jobs[:3]+jobs[3]["steps"]:
            j["conclusion"] = "success"
            self.assertFalse(runner.validate_jobs(jobs))
            j["conclusion"] = "skipped"

    def test_mock_model_never_controls_public_text(self):
        s = sample()
        s["grant"].update(title="typo", body="untrusted")
        def fake(*args, cwd, **kwargs):
            self.assertIn("--ignore-user-config", args[0])
            self.assertIn("read-only", args[0])
            self.assertNotIn("GH_TOKEN", kwargs["env"])
            (Path(cwd) / "reply").write_text(json.dumps(
                {"verdict": "PASS", "reason": "clear", "row": 0}))
        with tempfile.TemporaryDirectory() as d, patch.object(runner.subprocess, "run", side_effect=fake):
            self.assertEqual(runner.assess(Path(d), s, [])["verdict"], "PASS")
        def bad(*args, cwd, **kwargs):
            (Path(cwd) / "reply").write_text(json.dumps(
                {"verdict": "PASS", "reason": "untrusted", "row": 0}))
        with tempfile.TemporaryDirectory() as d, patch.object(runner.subprocess, "run", side_effect=bad):
            with self.assertRaises(ValueError):
                runner.assess(Path(d), s, [])

    def test_model_pass_after_authorization_change_never_posts(self):
        s = sample()
        with (patch.object(r, "snapshot", side_effect=[s, dict(s, grant=None)]),
              patch.object(runner, "api") as api, patch.object(runner, "active", return_value=CFG),
              patch.object(runner, "merge") as merge):
            with self.assertRaises(ValueError):
                runner.process(None, lambda: BASE, 7, approved(s))
            api.assert_not_called()
            merge.assert_not_called()

    def test_process_publish_once_and_reuse_only_audited_evidence(self):
        s = sample()
        data = approved(s)
        report = data["reviews"][r.key(s)]
        report.update(reason="clear", row=0)
        with (tempfile.TemporaryDirectory() as d, patch.object(r, "snapshot", return_value=s),
              patch.object(runner, "api", return_value=dict(id=52, user={"id":r.q.OWNER},
                           body=runner.body(s, report))) as api, patch.object(runner, "clear", return_value=True),
              patch.object(runner, "active", return_value=CFG), patch.object(runner, "merge") as merge):
            runner.process(Path(d), lambda: BASE, 7, data)
            self.assertTrue(merge.called)
            data["halt"] = True
            runner.process(Path(d), lambda: BASE, 7, data)
            api.assert_called_once()
            merge.assert_called_once()

    def test_rules_must_include_github_actions_and_strict_branch(self):
        rules = [{"type":"deletion"}, {"type":"non_fast_forward"},
                 {"type":"pull_request", "parameters":{"required_review_thread_resolution":True}},
                 {"type":"required_status_checks", "parameters":{"strict_required_status_checks_policy":True,
                  "required_status_checks":[{"context":"checks", "integration_id":r.CHECK_APP}]}}]
        self.assertTrue(r.protected(rules))
        self.assertFalse(r.protected(rules[1:]))
        rules[-1]["parameters"]["strict_required_status_checks_policy"] = False
        self.assertFalse(r.protected(rules))
