"""No network, credentials, real agents, or changes outside temporary directories."""
import fcntl
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import issue_queue as q
import issue_worker as worker
import maintenance_gate as gate
from test_issue_queue import request


class Webhook(unittest.TestCase):
    def test_event_is_only_a_number_and_mode(self):
        data = dict(action="labeled", repository={"id": q.REPO_ID}, sender={"id": q.OWNER},
                    issue={"number": 7, "user": {"id": q.OWNER}, "body": "untrusted"},
                    label={"name": "agent:approved"})
        self.assertEqual(worker.event(json.dumps(data)), (7, "approved"))
        for change in (dict(action="opened"), dict(sender={"id": 3}), dict(repository={"id": 0}),
                       dict(label={"name": "agent:paused"}), dict(issue=dict(data["issue"], pull_request={}))):
            self.assertIsNone(worker.event(json.dumps({**data, **change})))
        self.assertIsNone(worker.event(b"not-json"))

    def test_pause_removal_needs_a_new_grant(self):
        issue = request(7, "approved")
        task = q.classify(issue)["task"]
        with patch.object(q, "issues", return_value=[issue]):
            self.assertEqual(q.actionable(task)[0]["mode"], "approved")
        self.assertIsNone(q.classify(request(7, "approved", "agent:paused")))
        events = issue["timelineItems"]["nodes"]
        events.append(dict(__typename="UnlabeledEvent", label={"name": "agent:paused"}))
        self.assertIsNone(q.classify(issue))
        events.append(dict(events[0], id="new"))
        self.assertNotEqual(q.classify(issue)["task"], task)

    def test_progress_deduplicates_and_rechecks(self):
        item = q.classify(request(42, "approved"))
        with patch.object(q, "actionable", return_value=(item, {})), patch.object(q, "api") as api:
            api.return_value = [[]]
            q.progress(item["task"])
            self.assertEqual(api.call_args.kwargs["method"], "POST")
            body = api.call_args.kwargs["payload"]["body"]
            self.assertNotIn("private", body)
            api.reset_mock()
            api.return_value = [[{"user": {"id": q.OWNER}, "body": body}]]
            q.progress(item["task"])
            self.assertEqual(api.call_count, 1)

    def test_lock_and_duplicate_delivery(self):
        item = q.classify(request(7))
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value="base"), \
                patch.object(worker, "agent") as run, patch.object(q, "queue", return_value={"queue": [item]}), \
                patch.object(q, "require", return_value=(item, {})), patch.object(gate, "pages", return_value=[]):
            root = Path(d)
            with gate.exclusive(root), (root / "worker.lock").open("a") as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            worker.handle((7, "approved"), root=root)
            run.assert_not_called()
            worker.handle((7, "ready"), root=root)
            worker.handle((7, "ready"), root=root)
            run.assert_called_once()
            worker.handle(root=root)
            self.assertEqual(run.call_count, 2)
            self.assertIn("只读", run.call_args.args[1])

    def test_limits_and_fail_closed(self):
        item = q.classify(request(42))
        with tempfile.TemporaryDirectory() as d, patch.object(gate, "snapshot") as snap:
            root = Path(d)
            for stats in ((set(range(5)), 0, 0, 0, set()), (set(), 5, 0, 0, set()),
                          (set(), 0, 5, 0, set()), (set(), 0, 0, 0, {42})):
                snap.return_value = stats
                self.assertFalse(gate.reserve(root, gate.today(), item))
            snap.side_effect = ValueError("missing pages")
            with self.assertRaises(ValueError):
                gate.reserve(root, gate.today(), item)

    def test_beijing_midnight_closed_and_pending(self):
        pr = dict(head={"ref": "codex/daily-issue-7-" + "a"*24}, number=8, state="closed",
                  created_at="2026-12-24T16:00:00Z", body="")
        other = dict(pr, number=9, state="open", created_at="2026-12-24T15:59:59Z",
                     head={"ref": "codex/weekly-2026-w52"})
        comment = dict(user={"id": q.OWNER}, created_at=pr["created_at"],
                       issue_url=f"https://api.github.com/repos/{q.REPO}/issues/3",
                       body=q.marker(q.classify(request(3)), "plan"))
        with patch.object(gate, "pages", side_effect=[[pr, other], [comment]]):
            self.assertEqual(gate.snapshot("2026-12-25"), ({3, 7}, 1, 1, 0, set()))

    def test_publish_requires_current_reservation(self):
        item = q.classify(request(42, "approved"))
        with tempfile.TemporaryDirectory() as d, patch.object(gate, "STATE", Path(d)), \
                patch.object(gate, "pages", return_value=[]), patch.object(q, "require", return_value=(item, {})):
            with self.assertRaises(ValueError):
                gate.allow_publish(item["task"])
            self.assertTrue(gate.reserve(Path(d), gate.today(), item))
            gate.allow_publish(item["task"])
            with patch.object(gate, "snapshot", return_value=(set(), 0, 5, 0, set())):
                with self.assertRaises(ValueError):
                    gate.allow_publish(item["task"])
