"""Offline lifecycle regressions. Never contact GitHub or start Codex."""
import json
import unittest
from unittest.mock import patch

import issue_queue as q
import issue_worker as worker
import issue_comments as comments
from test_issue_comments import comment, event, with_comments
from test_issue_queue import request, STAMP


class Lifecycle(unittest.TestCase):
    def test_issue_19_independent_approval_and_review(self):
        issue = request(19, "approved", "priority:normal", "status:working")
        self.assertEqual(q.classify(issue)["mode"], "approved")
        issue["timelineItems"]["nodes"][1]["actor"] = {"databaseId": 999}
        self.assertIsNone(q.classify(issue))
        self.assertIsNone(q.classify(request(19, "approved", "status:review")))
        self.assertIsNone(q.classify(request(19, "approved", "control:paused")))
        self.assertIsNone(q.classify(request(19, "planning", "auth:approved")))
        self.assertIsNone(q.classify(dict(request(19, "approved"), lastEditedAt=STAMP)))

    def test_status_and_priority_never_grant_or_change_revision(self):
        initial = q.classify(request(19, "approved"))
        other = q.classify(request(19, "approved", "status:working", "priority:high", "priority:low"))
        self.assertEqual(initial, other)
        self.assertNotEqual(initial["task"], q.classify(request(19, "approved", "host:vps"))["task"])
        self.assertIsNone(q.classify(request(19, "blocked")))
        self.assertIsNone(q.classify(request(19, "ready", "agent:approved")))

    def test_unlabel_wakes_only_for_owner_not_progress(self):
        data = dict(event(comment("ok")), action="unlabeled", label={"name": "task:plan"})
        self.assertEqual(worker.event(json.dumps(data)), (42, "refresh"))
        data["label"]["name"] = "status:working"
        self.assertIsNone(worker.event(json.dumps(data)))

    def test_conflict_notice_is_inert_and_idempotent(self):
        issue = request(19, "ready", "task:plan")
        self.assertIsNone(q.classify(issue))
        with patch.object(q, "set_stage"), patch.object(q, "api") as api:
            worker.reconcile(issue)
            body = api.call_args.kwargs["payload"]["body"]
            self.assertIn("task:implement", body)
            issue["_comments"] = [comment(body)]
            self.assertIsNone(comments.kind(comment(body), q.OWNER))
            worker.reconcile(issue)
            api.assert_called_once()

    def test_cancel_and_resume_do_not_restore_approval(self):
        self.assertIsNone(q.classify(with_comments("/agent cancel", "/agent retry", mode="approved")))
        self.assertIsNone(q.classify(with_comments("/agent pause", "/agent start", mode="approved")))
        resumed = with_comments("/agent pause", "/agent resume", mode="approved")
        self.assertEqual(q.classify(resumed)["mode"], "planning")

    def test_terminal_feedback_not_replayed_next_day(self):
        issue = request(19, "approved", "status:blocked")
        item = q.classify(issue)
        issue["_comments"] = [comment(q.reply_body("等待", q.marker(item, "blocked")))]
        with patch.object(q, "issues", return_value=[issue]):
            self.assertEqual(q.queue()["queue"], [])
            issue["_comments"].append(comment("new scope", 2))
            with patch.object(q, "posted", return_value=False):
                self.assertEqual(q.queue()["queue"][0]["mode"], "planning")

    def test_owner_cancellation_removes_intent_before_approval(self):
        issue = with_comments("/agent cancel", mode="approved")
        with patch.object(q, "api") as api:
            self.assertTrue(worker.project(issue, "cancel", 1))
            self.assertEqual([c.args[0].split("/")[-1] for c in api.call_args_list],
                             ["task:implement", "auth:approved"])
            self.assertTrue(all(c.kwargs["method"] == "DELETE" for c in api.call_args_list))

    def test_resume_only_projects_plan(self):
        issue = with_comments("/agent resume", mode="paused")
        live = with_comments("/agent resume", mode="paused")
        live["labels"] = {"nodes": [], "totalCount": 0}
        with patch.object(q, "issues", return_value=[live]), patch.object(q, "api") as api:
            self.assertTrue(worker.project(issue, "resume", 1))
            self.assertEqual(api.call_args.kwargs["payload"], {"labels": ["task:plan"]})

    def test_stale_command_cannot_project_over_new_owner_decision(self):
        issue = with_comments("/agent start", "/agent pause", mode="planning")
        with patch.object(q, "api") as api:
            self.assertFalse(worker.project(issue, "start", 1))
            api.assert_not_called()

    def test_old_specific_grant_cannot_attach_to_new_scope(self):
        issue = request(19, "approved")
        issue["timelineItems"]["nodes"][0]["createdAt"] = "2026-12-24T10:05:00Z"
        self.assertIsNone(q.classify(issue))
        changed = request(19, "approved")
        changed["timelineItems"]["nodes"].append({"__typename": "LabeledEvent",
            "label": {"name": "host:desktop"}, "createdAt": "2026-12-24T11:00:00Z"})
        self.assertIsNone(q.classify(changed))

    def test_physical_pause_survives_cancel_and_new_commands(self):
        for verb in ("plan", "start", "resume", "approve"):
            issue = with_comments("/agent cancel", "/agent " + verb, mode="paused")
            self.assertIsNone(q.classify(issue))

    def test_cancel_removes_conflicting_intents_without_picking_one(self):
        issue = request(19, "approved", "task:plan")
        issue["_comments"] = [comment("/agent cancel")]
        with patch.object(q, "api") as api:
            self.assertTrue(worker.project(issue, "cancel", 1))
            self.assertEqual([c.args[0].split("/")[-1] for c in api.call_args_list],
                             ["task:implement", "task:plan", "auth:approved"])
            self.assertTrue(all(c.kwargs["method"] == "DELETE" for c in api.call_args_list))

    def test_retry_after_block_requires_planning_even_after_status_change(self):
        issue = request(19, "approved", "status:blocked")
        item = q.classify(issue)
        issue["_comments"] = [comment(q.reply_body("等待", q.marker(item, "blocked"))),
                              comment("/agent retry", 2)]
        retry = q.classify(issue)
        self.assertEqual(retry["mode"], "planning")
        issue["labels"]["nodes"][-1]["name"] = "status:working"
        self.assertEqual(q.classify(issue), retry)
