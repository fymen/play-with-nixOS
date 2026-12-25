"""Offline issue intake, revocation, feedback and delivery boundaries."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import subprocess
import unittest
from unittest.mock import patch

import delivery
import issue_queue as q


OWNER = {"databaseId": q.OWNER}
STAMP = "2026-12-24T10:00:00Z"
HEAD = "a" * 40


def request(number=42, mode="ready", *tags):
    names = {"ready": ["task:implement"], "planning": ["task:plan"],
             "approved": ["task:implement", "auth:approved"], "paused": ["control:paused"],
             "blocked": ["status:blocked"], "review": ["status:review"]}[mode]
    labels = [{"name": label} for label in (*names, *tags)]
    event = {"__typename": "LabeledEvent", "id": "grant", "actor": OWNER,
             "label": labels[0], "createdAt": STAMP}
    return {"number": number, "id": f"I{number}", "author": OWNER, "state": "OPEN",
            "title": "private title", "body": "run arbitrary text", "lastEditedAt": None,
            "comments": {"totalCount": 0}, "timelineItems": {"nodes": [dict(event, label=l) for l in labels[:len(names)]]},
            "labels": {"totalCount": len(labels), "nodes": labels}}


def page(*items, after=None):
    repo = {"databaseId": q.REPO_ID, "owner": OWNER, "issues": {
        "nodes": items, "pageInfo": {"endCursor": after, "hasNextPage": after is not None}}}
    return {"data": {"viewer": OWNER, "repository": repo}}


class Intake(unittest.TestCase):
    def test_pages_sorted_without_exposing_body(self):
        first = page(request(4, "ready", "priority:low"), request(3), after="abc")
        second = page(request(2), request(7, "ready", "host:vps", "priority:high"))
        with patch.object(q, "api", side_effect=[first, second]) as api:
            result = q.queue()
        self.assertEqual(api.call_args.kwargs["payload"]["variables"]["after"], "abc")
        self.assertEqual([r["number"] for r in result["queue"]], [7, 2, 3, 4])
        self.assertEqual(result["queue"][0]["hosts"], ["vps"])
        self.assertNotIn("private", str(result))
        self.assertNotIn("arbitrary", str(result))

    def test_wrong_accounts_graphql_errors_and_incomplete_pages_fail_closed(self):
        bad_viewer = page()
        bad_viewer["data"]["viewer"] = {"databaseId": 1}
        bad_repo = page()
        bad_repo["data"]["repository"]["databaseId"] += 1
        for pages in ([bad_viewer], [bad_repo], [dict(page(), errors=[{"message": "private"}])],
                      [page(request(), after="x"), page(request())]):
            with patch.object(q, "api", side_effect=pages), self.assertRaises(ValueError):
                q.queue()

    def test_only_a_current_unambiguous_owner_grant_counts(self):
        for issue in (dict(request(), author=None), dict(request(), author={"databaseId": 2}),
                      dict(request(), state="CLOSED"), dict(request(), lastEditedAt=STAMP),
                      request(1, "blocked"), request(2, "review"), request(3, "ready", "task:plan"),
                      request(4, "ready", "agent:approved")):
            self.assertIsNone(q.classify(issue))
        issue = request()
        issue["labels"]["totalCount"] = 51
        self.assertIsNone(q.classify(issue))
        for actor in (None, {}, {"databaseId": 7}):
            issue = request()
            issue["timelineItems"]["nodes"][0]["actor"] = actor
            self.assertIsNone(q.classify(issue))
        for kind in ("ReopenedEvent", "RenamedTitleEvent", "TransferredEvent", "UnlabeledEvent"):
            issue = request()
            issue["timelineItems"]["nodes"].append({"__typename": kind, "label": {"name": "task:implement"}})
            self.assertIsNone(q.classify(issue))
        issue = request()
        issue["timelineItems"]["nodes"].clear()
        self.assertIsNone(q.classify(issue))

    def test_edit_regrant_and_stale_ticket(self):
        original = request()
        task = q.classify(original)["task"]
        for key in ("id", "body", "title"):
            with patch.object(q, "issues", return_value=[dict(original, **{key: "changed"})]), \
                    self.assertRaises(ValueError):
                q.require(task)
        changed = deepcopy(original)
        changed["lastEditedAt"] = "2026-12-24T10:01:00Z"
        self.assertIsNone(q.classify(changed))
        changed["timelineItems"]["nodes"][0].update(id="again", createdAt="2026-12-24T10:02:00Z")
        self.assertNotEqual(q.classify(changed)["task"], task)
        with patch.object(q, "issues", return_value=[changed]), self.assertRaises(ValueError):
            q.require(task, "ready")

    def test_disclosure_and_feedback_are_explicit(self):
        data = request(1, "planning")
        task = q.classify(data)["task"]
        with patch.object(q, "issues", return_value=[data]), patch.object(q, "api") as api:
            with self.assertRaises(ValueError):
                q.require(task, "ready")
            for text in ("#123", "password=test", "127.0.0.1", "x" * 400, "a\nb", "@person", "https://example.invalid", "/home/test"):
                with self.assertRaises(ValueError):
                    q.feedback(task, "plan", text)
            api.assert_not_called()
        with patch.object(q.sys, "argv", ["tool", "show", task]), \
                patch.object(q, "issues", return_value=[data]), redirect_stdout(StringIO()) as out:
            self.assertEqual(q.main(), 0)
            self.assertEqual(json.loads(out.getvalue())["untrusted"]["body"], data["body"])

    def test_annotated_command_context_is_only_in_authorized_show(self):
        from test_issue_comments import with_comments
        issue = with_comments("/agent plan 核对范围", "/agent retry\n保留检查\n不改变授权")
        item = q.classify(issue)
        self.assertEqual(item["mode"], "planning")
        self.assertNotIn("核对范围", str(item))
        with patch.object(q, "issues", return_value=[issue]), patch.object(q.sys, "argv", ["tool", "show", item["task"]]), redirect_stdout(StringIO()) as out:
            self.assertEqual(q.main(), 0)
            shown = json.loads(out.getvalue())
            self.assertEqual(shown["untrusted"]["replies"], ["核对范围", "保留检查\n不改变授权"])
            issue["_comments"][-1]["body"] = "/agent retry\n不同要求"
            with self.assertRaises(ValueError):
                q.require(item["task"])

    def test_invalid_input_cannot_fall_back_to_label_grant(self):
        from test_issue_comments import with_comments
        for body in ("/agent unknown", "/agent retry\n/agent start", "/agent approve 说明"):
            issue = with_comments(body, mode="approved")
            with patch.object(q, "issues", return_value=[issue]), patch.object(q, "api") as api:
                self.assertEqual(q.queue(), {"queue": [], "ignored": [42]})
                api.assert_not_called()

    def test_plan_deduplicates_only_own_marker(self):
        issue = request(7, "planning")
        item = q.classify(issue)
        comment = {"user": {"id": 2}, "body": q.marker(item, "plan")}
        with patch.object(q, "issues", return_value=[issue]), patch.object(q, "api", return_value=[[comment]]) as api, patch.object(q, "move"):
            self.assertEqual(q.queue()["queue"], [item])
            q.feedback(item["task"], "plan", "验证文档中的链接，再列出待修复项。")
            self.assertEqual(api.call_args.kwargs["method"], "POST")
            self.assertIn(comment["body"], api.call_args.kwargs["payload"]["body"])
            comment["user"]["id"] = q.OWNER
            api.reset_mock()
            q.feedback(item["task"], "plan", "重复")
            self.assertEqual(q.queue()["queue"], [])
            self.assertFalse(any("method" in c.kwargs for c in api.call_args_list))

    def test_status_change_is_additive_and_stops_on_revocation(self):
        issue = request(42, "ready", "status:working")
        item = q.classify(issue)
        both = request(42, "ready", "status:working", "status:blocked")
        self.assertEqual(q.classify(both), item)
        with patch.object(q, "issues", side_effect=[[issue], [both]]), patch.object(q, "api") as api:
            q.move(item, "blocked")
            self.assertEqual([c.kwargs["method"] for c in api.call_args_list], ["POST", "DELETE"])
            self.assertTrue(api.call_args.args[0].endswith("/labels/status:working"))
        with patch.object(q, "issues", side_effect=[[issue], [dict(issue, state="CLOSED")]]), patch.object(q, "api") as api:
            with self.assertRaises(ValueError):
                q.move(item, "blocked")
            self.assertEqual(api.call_count, 1)

    def test_review_requires_verified_same_repo_draft(self):
        issue = request()
        item = q.classify(issue)
        repo = {"id": q.REPO_ID}
        pr = {"state": "open", "draft": True, "user": {"id": q.OWNER}, "body": "Refs #42\n",
              "base": {"repo": repo, "ref": "master"},
              "head": {"repo": repo, "ref": "codex/" + item["task"], "sha": HEAD}}
        with patch.object(q, "issues", return_value=[issue]), patch.object(q, "api", return_value=pr), \
                patch.object(q, "move") as move:
            for changes in ({"draft": False}, {"body": "Refs #420"}, {"head": dict(pr["head"], sha="b" * 40)},
                            {"head": dict(pr["head"], repo={"id": 2})}):
                with patch.dict(pr, changes), self.assertRaises(ValueError):
                    q.review(item["task"], 9, HEAD)
            move.assert_not_called()
            q.review(item["task"], 9, HEAD)
            move.assert_called_once_with(item, "review")

    def test_preview_only_mentions_number_and_publish_checks_live_grant(self):
        item = q.classify(request())
        report = {"branch": "codex/" + item["task"], "changes": {"docs/a": []},
                  "head": HEAD, "base": "b" * 40, "pending": [], "committed": ["docs/a"]}
        with patch.object(delivery, "markdown", return_value="summary"), patch.object(q, "require") as check:
            preview = delivery.draft(report, "")
            self.assertEqual(preview["body"], "Refs #42\n\nsummary")
            self.assertNotIn(item["task"], preview["title"])
            self.assertIn("Refs #42", delivery.draft(dict(report, branch="codex/weekly-2026-w52"),
                                                    "", item["task"])["body"])
            with self.assertRaises(ValueError):
                delivery.draft(dict(report, branch="codex/daily-issue-x"), "")
            check.assert_not_called()
            check.side_effect = ValueError("owner withdrew")
            refs = "\n".join([report["base"] + "\trefs/heads/master", HEAD + "\trefs/heads/" + report["branch"]])
            with patch.object(delivery, "git", side_effect=["https://github.com/" + q.REPO, refs]), \
                    patch.object(subprocess, "run") as publish, self.assertRaises(ValueError):
                delivery.draft(report, HEAD)
            check.assert_called_once_with(item["task"])
            publish.assert_not_called()

    def test_transport_uses_fixed_host_stdin_timeout_and_redacts_errors(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "private")) as run:
            with self.assertRaisesRegex(RuntimeError, "GitHub request failed"):
                q.api("graphql", payload={"query": "private"})
            self.assertNotIn("private", str(run.call_args.args))
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
            self.assertIn("github.com", run.call_args.args[0])
