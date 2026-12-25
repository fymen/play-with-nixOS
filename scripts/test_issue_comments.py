"""Owner comment commands, state transitions and same-day retries, entirely offline."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import issue_comments as comments
import issue_queue as q
import issue_worker as worker
import maintenance_gate as gate
from test_issue_queue import request


def comment(body, ident=1):
    stamp = f"2026-12-24T11:00:{ident:02}Z"
    return {"id": ident, "user": {"id": q.OWNER, "type": "User"}, "body": body,
            "created_at": stamp, "updated_at": stamp}


def with_comments(*bodies, mode="ready"):
    issue = request(42, mode)
    issue["_comments"] = [comment(b, i+1) for i, b in enumerate(bodies)]
    return issue


def event(row):
    return {"action": "created", "repository": {"id": q.REPO_ID},
            "sender": {"id": q.OWNER}, "issue": {"number": 42, "state": "open",
            "labels": [{"name": "priority:high"}], "user": {"id": q.OWNER}}, "comment": row}


class Comments(unittest.TestCase):
    def test_event_carries_identifiers_only(self):
        obj = event(comment("untrusted text"))
        self.assertEqual(worker.event(json.dumps(obj)), (42, 1))
        for change in (dict(action="edited"), dict(sender={"id": 5}),
                       dict(issue=dict(obj["issue"], pull_request={})),
                       dict(issue=dict(obj["issue"], state="closed"))):
            self.assertIsNone(worker.event(json.dumps({**obj, **change})))

    def test_untrusted_sources_and_marked_feedback(self):
        c = comment("/agent approve")
        for change in [dict(user={"type": "User", "id": 7}),
                       dict(user={"type": "Bot", "id": q.OWNER}),
                       dict(performed_via_github_app={"id": 1}), dict(updated_at="later"),
                       dict(body="/agent approve extra"), dict(body="/agent retry\n/agent start"),
                       dict(body="> /agent start"), dict(body="reply " + comments.control_marker(42, 9)),
                       dict(body="reply " + q.marker(q.classify(request()), "blocked"))]:
            self.assertIsNone(worker.event(json.dumps(event({**c, **change}))))

    def test_notes_are_versioned_without_changing_authority(self):
        for verb, expected in (("plan", "planning"), ("start", "ready"), ("retry", "ready")):
            for separator in (" ", "\n", "\r\n"):
                with self.subTest(verb=verb, separator=separator):
                    prefix = "/agent " + verb + separator
                    note = "保留失败门禁。\n核对原有范围。"
                    issue = with_comments(prefix + note)
                    item = q.classify(issue)
                    self.assertEqual(item["mode"], expected)
                    self.assertEqual(comments.resolve(issue, q.life.names(issue), q.OWNER,
                                                      q.label_grant(issue))[3], [(1, note)])
                    self.assertNotIn(note, str(item))
                    self.assertNotEqual(item["task"], q.classify(with_comments(prefix + "改变要求"))["task"])
                    self.assertEqual(q.classify(with_comments(prefix + note, mode="approved"))["mode"], "planning")
        self.assertIsNone(q.classify(with_comments("/agent retry 说明", mode="blocked")))
        self.assertIsNone(q.classify(with_comments("/agent start 说明", mode="paused")))

    def test_strict_commands_and_conflicts_never_execute(self):
        for verb in ("approve", "pause", "cancel", "resume", "status",
                     "approve-implementation " + "a" * 32):
            for extra in (" 说明", "\n说明"):
                row = comment("/agent " + verb + extra)
                self.assertIsNone(comments.kind(row, q.OWNER))
                self.assertEqual(comments.parse(row, q.OWNER), ("invalid", None))
        for body in ("/agent retry\n/agent start", "/agent plan 说明 /agent pause",
                     "/agent start\r\n  /agent cancel", "/agent approve\n/agent retry"):
            self.assertEqual(comments.parse(comment(body), q.OWNER), ("conflict", None))
            self.assertIsNone(q.classify(with_comments(body, mode="approved")))
        for body in ("/agent unknown", "/agent", "/agent approve extra"):
            self.assertIsNone(q.classify(with_comments(body)))
            self.assertIsNone(q.classify(with_comments(body, "/agent status")))
            self.assertEqual(q.classify(with_comments(body, "/agent plan"))["mode"], "planning")

    def test_notes_invalidate_previous_plan_and_approval(self):
        plan = "**建议方案**\n\n原方案\n\n" + q.marker(q.classify(request()), "plan")
        for body in ("/agent retry 新要求", "/agent retry\n保留检查", "/agent plan 新要求"):
            for sequence in ((plan, body, "/agent approve"), (plan, "/agent approve", body)):
                self.assertEqual(q.classify(with_comments(*sequence, mode="planning"))["mode"], "planning")
        from test_issue_implementation import example, approve
        with patch.object(q.roles, "active", return_value=True):
            for body in ("/agent retry 新要求", "/agent start\n变更要求", "/agent plan 新要求"):
                ticket = example()
                old = approve(ticket)
                self.assertEqual(old["mode"], "implementation")
                ticket["_comments"].append(comment(body, 8))
                current = q.classify(ticket)
                self.assertEqual(current["mode"], "planning")
                self.assertNotIn("implementation", current)
                with patch.object(q, "issues", return_value=[ticket]), self.assertRaises(ValueError):
                    q.actionable(old["task"])

    def test_commands_and_revision(self):
        for verb, mode in (("plan", "planning"), ("start", "ready"), ("retry", "ready")):
            obj = with_comments("/agent " + verb)
            item = q.classify(obj)
            self.assertEqual(item["mode"], mode)
            self.assertTrue(worker.matches(item, None))
            self.assertFalse(worker.matches(item, (42, 1)))
            item = dict(item, priority="high")
            self.assertTrue(worker.matches(item, (42, 1)))
            self.assertFalse(worker.matches(item, (42, 2)))
            obj["_comments"].clear()
            self.assertNotEqual(item["task"], q.classify(obj)["task"])
        self.assertEqual(q.classify(with_comments("/agent start", mode="blocked"))["mode"], "ready")
        self.assertIsNone(q.classify(with_comments("clarification", mode="blocked")))

    def test_followup_cannot_expand_grant(self):
        item = q.classify(with_comments("please deploy now"))
        self.assertEqual(item["mode"], "ready")
        self.assertNotIn("deploy", str(item))
        self.assertEqual(q.classify(with_comments("more", mode="approved"))["mode"], "planning")
        self.assertIsNone(q.classify(with_comments("/agent retry", mode="paused")))
        self.assertIsNone(q.classify(with_comments("/agent start", mode="review")))
        self.assertIsNone(q.classify(with_comments("/agent pause", "more", "/agent retry")))
        obj = with_comments("/agent start", mode="blocked")
        obj["lastEditedAt"] = "2026-12-25T00:00:00Z"
        self.assertIsNone(q.classify(obj))

    def test_feedback_identifies_agent_without_breaking_plan_approval(self):
        issue = request(42, "planning")
        item = q.classify(issue)
        for stage, heading in (("plan", "建议方案"), ("blocked", "需要确认")):
            with self.subTest(stage=stage), patch.object(q, "issues", return_value=[issue]), \
                    patch.object(q, "api", return_value=[[]]) as api, patch.object(q, "move"):
                q.feedback(item["task"], stage, "示例说明")
                body = api.call_args.kwargs["payload"]["body"]
                self.assertEqual(body.splitlines()[0], f"**{heading}** · **Agent 自动回复**")
                self.assertTrue(body.endswith("示例说明\n\n" + q.marker(item, stage)))
                self.assertIsNone(comments.kind(comment(body), q.OWNER))
                if stage == "plan":
                    approved = with_comments(body, "/agent approve", mode="planning")
                    self.assertEqual(q.classify(approved)["mode"], "approved")

    def test_progress_identifies_agent_and_keeps_stage_marker(self):
        item = q.classify(request())
        for stage, args in (("started", ()), ("draft", (9, "a" * 40))):
            with self.subTest(stage=stage), patch.object(q, "actionable", return_value=(item, {})), \
                    patch.object(q, "validate_draft", return_value=item), patch.object(q, "api", return_value=[[]]) as api:
                q.progress(item["task"], *args)
                body = api.call_args.kwargs["payload"]["body"]
                self.assertEqual(body.splitlines()[0], "**Agent 自动回复**")
                self.assertTrue(body.endswith(q.marker(item, stage)))
                self.assertIsNone(comments.kind(comment(body), q.OWNER))

    def test_status_reply_and_pause_never_run_agent(self):
        for verb in ("status", "pause"):
            issue = with_comments("/agent " + verb)
            with patch.object(worker, "baseline", return_value="sha"), patch.object(worker, "agent") as run, patch.object(gate, "snapshot", return_value=(set(), 0, 0, 0, set())), \
                    patch.object(q, "issues", return_value=[issue]), patch.object(q, "api", return_value=[[]]) as api, \
                    tempfile.TemporaryDirectory() as d:
                worker.handle((42, 1), root=Path(d))
                reply = api.call_args.kwargs["payload"]["body"]
                self.assertEqual(reply.splitlines()[0], "**Agent 自动回复**")
                self.assertTrue(reply.endswith(comments.control_marker(42, 1)))
                issue["_comments"].append(comment(reply, 2))
                self.assertIsNone(worker.event(json.dumps(event(issue["_comments"][-1]))))
                worker.handle((42, 1), root=Path(d))
                self.assertEqual(sum(c.kwargs.get("method") == "POST" and c.args[0].endswith("comments") for c in api.call_args_list), 1)
                run.assert_not_called()
                self.assertFalse(gate.claims(Path(d), gate.today()))

    def test_retry_at_full_issue_quota_counts_once(self):
        old = q.classify(request())
        new = q.classify(with_comments("/agent retry"))
        day = gate.today()
        with tempfile.TemporaryDirectory() as d, patch.object(gate, "STATE", Path(d)), \
                patch.object(gate, "snapshot", return_value=(set(range(1, 10)) | {42}, 1, 1, 0, set())), \
                patch.object(q, "require", return_value=(new, {})):
            root = Path(d)
            (root / (day + ".json")).write_text(json.dumps({"42": old["task"]}))
            self.assertTrue(gate.reserve(root, day, new))
            self.assertFalse(gate.reserve(root, day, old))
            self.assertFalse(gate.reserve(root, day, new))
            self.assertEqual(list(gate.claims(root, day)), ["42"])
            gate.allow_publish(new["task"])
            with patch.object(gate, "snapshot", return_value=({42}, 10, 0, 0, set())):
                self.assertFalse(gate.reserve(root, day, q.classify(with_comments("another reply", "/agent retry"))))

    def test_blocked_transition_uses_actual_label(self):
        before = with_comments("/agent start", mode="blocked")
        item = q.classify(before)
        after = with_comments("/agent start", mode="blocked")
        after["labels"]["nodes"].append({"name": "status:review"})
        after["labels"]["totalCount"] += 1
        with patch.object(q, "issues", side_effect=[[before], [after]]), patch.object(q, "api") as api:
            q.move(item, "review")
            self.assertTrue(api.call_args.args[0].endswith("/labels/status:blocked"))

    def test_approval_is_bound_to_a_specific_plan(self):
        plan = "**建议方案**\n\n测试方案\n\n" + q.marker(q.classify(request()), "plan")
        issue = with_comments(plan, "/agent approve", mode="planning")
        item = q.classify(issue)
        self.assertEqual(item["mode"], "approved")
        issue["_comments"][0]["updated_at"] = "2026-12-24T13:00:00Z"
        self.assertEqual(q.classify(issue)["mode"], "planning")
        self.assertEqual(q.classify(with_comments(plan, "changed scope", "/agent approve"))["mode"], "planning")
