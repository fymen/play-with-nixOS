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
                    issue={"number": 7, "state": "open", "labels": [{"name": "priority:high"}],
                           "user": {"id": q.OWNER}, "body": "untrusted"},
                    label={"name": "auth:approved"})
        self.assertEqual(worker.event(json.dumps(data)), (7, "refresh"))
        for change in (dict(action="opened"), dict(sender={"id": 3}), dict(repository={"id": 0}),
                       dict(label={"name": "status:working"}), dict(issue=dict(data["issue"], pull_request={}))):
            self.assertIsNone(worker.event(json.dumps({**data, **change})))
        self.assertIsNone(worker.event(b"not-json"))

    def test_invalid_event_and_daily_reconcile_share_verified_feedback(self):
        from test_issue_comments import comment, event
        roles = worker.roles
        bot = dict(type="Bot", login=roles.login("maintainer"), id=roles.ROLES["maintainer"][1])
        for body, reason in (("/agent unknown 私人说明", "invalid"),
                             ("/agent retry 私人说明\n/agent start", "conflict")):
            for daily_first in (False, True):
                with self.subTest(reason=reason, daily_first=daily_first), tempfile.TemporaryDirectory() as d:
                    root = Path(d)
                    live = request(36, "approved")
                    rows = live["_comments"] = [comment(body)]
                    data = event(rows[0])
                    data["issue"].update(number=36, labels=live["labels"]["nodes"])
                    writes = []
                    def remote(role, op, **fields):
                        self.assertEqual((role, op), ("maintainer", "api"))
                        self.assertEqual(fields["path"], q.endpoint(live) + "/comments")
                        self.assertEqual(fields["method"], "POST")
                        message = fields["payload"]["body"]
                        writes.append(message)
                        rows.append(dict(comment(message, len(rows) + 1), user=bot))
                    with (patch.object(roles, "active", return_value=True),
                          patch.object(roles, "call", side_effect=remote),
                          patch.object(worker, "baseline", return_value="base"),
                          patch.object(q, "issues", return_value=[live]),
                          patch.object(gate, "snapshot", return_value=(set(), 0, 0, 0, set())),
                          patch.object(gate, "reserve") as reserve, patch.object(worker, "agent") as run):
                        trigger = worker.event(json.dumps(data))
                        self.assertEqual(trigger, (36, ("notice", 1)))
                        if daily_first:
                            worker.handle(root=root)
                        worker.handle(trigger, root=root)
                        worker.handle(trigger, root=root)
                        worker.handle(root=root)
                        marker = worker.comments.control_marker(36, 1)
                        self.assertEqual(writes, [q.reply_body(worker.comments.DIAGNOSTICS[reason], marker)])
                        self.assertNotIn("私人说明", writes[0])
                        self.assertIsNone(worker.event(json.dumps(dict(data, comment=rows[-1]))))
                        reserve.assert_not_called()
                        self.assertFalse(gate.claims(root, gate.today()))
                        self.assertEqual(run.call_count, 2 if daily_first else 1)
                        self.assertTrue(all("不处理 Issue" in call.args[1] for call in run.call_args_list))

    def test_diagnostic_rechecks_owner_and_cannot_become_a_command(self):
        from test_issue_comments import comment, event
        roles = worker.roles
        row = comment("/agent unknown")
        data = event(row)
        live = request(42, "ready", "priority:high")
        with (tempfile.TemporaryDirectory() as d, patch.object(roles, "active", return_value=True),
              patch.object(worker, "baseline", return_value="base"), patch.object(q, "issues", return_value=[live]),
              patch.object(q, "api") as api, patch.object(gate, "reserve") as reserve,
              patch.object(worker, "agent") as run):
            trigger = worker.event(json.dumps(data))
            self.assertEqual(trigger, (42, ("notice", 1)))
            for role in roles.ROLES:
                bot = dict(type="Bot", login=roles.login(role), id=roles.ROLES[role][1])
                self.assertIsNone(worker.event(json.dumps(dict(data, comment=dict(row, user=bot)))))
            for change in (dict(user={"type": "User", "id": 7}), dict(updated_at="later"),
                           dict(performed_via_github_app={"id": 1}), dict(id=2),
                           dict(body="/agent start"), dict(body="/agent pause")):
                live["_comments"] = [dict(row, **change)]
                worker.handle(trigger, root=Path(d))
            live["_comments"] = [row]
            for change in (dict(author=None), dict(state="CLOSED")):
                with patch.dict(live, change):
                    worker.handle(trigger, root=Path(d))
            api.assert_not_called()
            reserve.assert_not_called()
            run.assert_not_called()

    def test_annotated_retry_reuses_daily_slot_and_lock(self):
        from test_issue_comments import comment, event
        live = request(36, "ready", "priority:high")
        old = q.classify(live)
        row = comment("/agent retry\n保留原有失败门禁。")
        live["_comments"] = [row]
        data = event(row)
        data["issue"]["number"] = 36
        trigger = worker.event(json.dumps(data))
        self.assertEqual(trigger, (36, 1))
        current = q.classify(live)
        self.assertNotEqual(old["task"], current["task"])
        with (tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value="base"),
              patch.object(q, "issues", return_value=[live]), patch.object(q, "move") as move,
              patch.object(gate, "snapshot", return_value=(set(range(1, 10)) | {36}, 0, 0, 0, set())),
              patch.object(worker, "agent") as run):
            root = Path(d)
            day = gate.today()
            (root / (day + ".json")).write_text(json.dumps({"36": old["task"]}))
            worker.handle(trigger, root=root)
            worker.handle(trigger, root=root)
            worker.handle(root=root)
            move.assert_called_once_with(current, "working")
            self.assertEqual(run.call_count, 2)
            self.assertIn(current["task"], run.call_args_list[0].args[1])
            self.assertIn("不处理 Issue", run.call_args_list[1].args[1])
            self.assertEqual(set(gate.claims(root, day)), {"36"})
            self.assertEqual(set(gate.claims(root, day)["36"].split(",")), {old["task"], current["task"]})

    def test_pause_removal_needs_a_new_grant(self):
        issue = request(7, "approved")
        task = q.classify(issue)["task"]
        with patch.object(q, "issues", return_value=[issue]):
            self.assertEqual(q.actionable(task)[0]["mode"], "approved")
        self.assertIsNone(q.classify(request(7, "approved", "control:paused")))
        events = issue["timelineItems"]["nodes"]
        events.append(dict(__typename="UnlabeledEvent", label={"name": "control:paused"}))
        self.assertIsNone(q.classify(issue))
        events.extend([dict(events[0], id="new"), dict(events[1], id="newauth")])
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
        item = q.classify(request(7, "ready", "priority:high"))
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value="base"), \
                patch.object(worker, "agent") as run, patch.object(q, "issues", return_value=[]), patch.object(q, "move"), patch.object(q, "queue", return_value={"queue": [item]}), \
                patch.object(q, "require", return_value=(item, {})), patch.object(gate, "pages", return_value=[]):
            root = Path(d)
            with gate.exclusive(root), (root / "worker.lock").open("a") as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            worker.handle((7, "approved"), root=root)
            run.assert_not_called()
            worker.handle((7, "refresh"), root=root)
            worker.handle((7, "refresh"), root=root)
            run.assert_called_once()
            worker.handle(root=root)
            self.assertEqual(run.call_count, 2)
            self.assertIn("只读", run.call_args.args[1])

    def test_limits_and_fail_closed(self):
        item = q.classify(request(42))
        with tempfile.TemporaryDirectory() as d, patch.object(gate, "snapshot") as snap:
            root = Path(d)
            for stats in ((set(range(10)), 0, 0, 0, set()), (set(), 10, 0, 0, set()),
                          (set(), 0, 5, 0, set()), (set(), 0, 0, 0, {42})):
                snap.return_value = stats
                self.assertFalse(gate.reserve(root, gate.today(), item))
            snap.side_effect = ValueError("missing pages")
            with self.assertRaises(ValueError):
                gate.reserve(root, gate.today(), item)

    def test_tenth_issue_and_draft_allowed_with_four_open(self):
        item = q.classify(request(42))
        with (tempfile.TemporaryDirectory() as d, patch.object(gate, "STATE", Path(d)),
              patch.object(q, "require", return_value=(item, {})), patch.object(gate, "snapshot") as snap):
            snap.return_value = (set(range(1, 10)), 9, 4, 0, set())
            self.assertTrue(gate.reserve(Path(d), gate.today(), item))
            gate.allow_publish(item["task"])
            for created, pending in ((10, 0), (9, 5)):
                snap.return_value = ({42}, created, pending, 0, set())
                with self.assertRaises(ValueError):
                    gate.allow_publish(item["task"])
            snap.return_value = (set(), 9, 4, 1, set())
            with self.assertRaisesRegex(ValueError, "Routine"):
                gate.allow_publish("")

    def test_planning_does_not_require_a_draft_slot(self):
        item = q.classify(request(42, "planning"))
        with (tempfile.TemporaryDirectory() as d, patch.object(q, "require", return_value=(item, {})),
              patch.object(gate, "snapshot", return_value=(set(range(9)), 10, 5, 0, set()))):
            self.assertTrue(gate.reserve(Path(d), gate.today(), item))

    def test_daily_dispatch_reaches_ten_but_not_eleven(self):
        items = [q.classify(request(i)) for i in range(1, 12)]
        tasks = {i["task"]: i for i in items}
        with (tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value="base"),
              patch.object(worker, "agent") as run, patch.object(q, "issues", return_value=[]),
              patch.object(q, "move"), patch.object(q, "queue", return_value={"queue": items}),
              patch.object(q, "require", side_effect=lambda key: (tasks[key], {})),
              patch.object(gate, "pages", return_value=[])):
            worker.handle(root=Path(d))
            self.assertEqual(set(gate.claims(Path(d), gate.today())), set(map(str, range(1, 11))))
            self.assertEqual(run.call_count, 11)  # ten dispatched Issues plus the report-only daily pass
            self.assertIn("只读", run.call_args.args[1])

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


class PriorityDispatch(unittest.TestCase):
    def test_only_unambiguous_high_wakes_webhook_jobs(self):
        from test_issue_comments import comment, event
        for tags in ([], ["priority:normal"], ["priority:low"], ["priority:high", "priority:low"],
                     ["priority:high", "priority:normal"], ["priority:high", "priority:unknown"],
                     ["priority:high"]):
            labels = [{"name": s} for s in tags]
            high = tags == ["priority:high"]
            for body in ("details", "/agent plan", "/agent start", "/agent retry", "/agent resume",
                         "/agent approve", "/agent pause", "/agent cancel", "/agent status"):
                data = event(comment(body))
                data["issue"]["labels"] = labels
                immediate = high or body in ("/agent pause", "/agent cancel", "/agent status")
                with self.subTest(tags=tags, body=body):
                    self.assertEqual(worker.event(json.dumps(data)), (42, 1) if immediate else None)
            for action, name in (("labeled", "task:implement"), ("labeled", "priority:high"),
                                 ("unlabeled", "priority:normal")):
                data.update(action=action, label={"name": name})
                with self.subTest(tags=tags, action=action, name=name):
                    self.assertEqual(worker.event(json.dumps(data)), (42, "refresh") if high else None)

    def test_downgraded_delivery_never_writes_or_reserves(self):
        from test_issue_comments import with_comments
        live = with_comments("/agent start", mode="planning")
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value="sha"), \
                patch.object(q, "issues", return_value=[live]), patch.object(q, "api") as api, \
                patch.object(gate, "reserve") as reserve, patch.object(worker, "agent") as run:
            for trigger in ((42, 1), (42, "refresh")):
                worker.handle(trigger, root=Path(d))
            api.assert_not_called()
            reserve.assert_not_called()
            run.assert_not_called()

    def test_daily_includes_deferred_and_high_in_priority_order(self):
        issues = [request(3, "ready", "priority:low"), request(2, "ready", "priority:normal"),
                  request(4), request(5, "ready", "priority:high", "priority:normal"),
                  request(6, "ready", "priority:high")]
        with patch.object(q, "issues", return_value=issues):
            items = q.queue()["queue"]
        self.assertEqual([i["number"] for i in items if worker.matches(i, None)], [6, 2, 4, 5, 3])
        self.assertEqual([i["number"] for i in items if worker.matches(i, (i["number"], "refresh"))], [6])

    def test_daily_rechecks_deferred_resume(self):
        from test_issue_comments import with_comments
        live = with_comments("/agent resume", mode="paused")
        with patch.object(worker, "project", return_value=True) as project:
            worker.reconcile(live)
            project.assert_called_once_with(live, "resume", 1)

    def test_priority_alone_cannot_authorize(self):
        issue = request(19, "ready")
        issue["labels"]["nodes"][0]["name"] = "priority:high"
        self.assertIsNone(q.classify(issue))

    def test_promotion_dispatches_once_and_daily_does_not_duplicate(self):
        from test_issue_comments import comment, event
        live = request(19, "approved", "priority:normal")
        data = dict(event(comment("details")), action="labeled", label={"name": "priority:high"})
        data["issue"].update(number=19, labels=live["labels"]["nodes"])
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value="base"), \
                patch.object(q, "issues", return_value=[live]), patch.object(q, "move") as move, \
                patch.object(gate, "pages", return_value=[]), patch.object(worker, "agent") as run:
            root = Path(d)
            task = q.classify(live)["task"]
            self.assertIsNone(worker.event(json.dumps(data)))
            live["labels"]["nodes"][-1]["name"] = "priority:high"
            self.assertEqual(q.classify(live)["task"], task)
            trigger = worker.event(json.dumps(data))
            self.assertEqual(trigger, (19, "refresh"))
            worker.handle(trigger, root=root)
            worker.handle(trigger, root=root)
            run.assert_called_once()
            self.assertIn(task, run.call_args.args[1])
            move.assert_called_once_with(q.classify(live), "working")
            worker.handle(root=root)
            self.assertEqual(run.call_count, 2)
            self.assertIn("只读", run.call_args.args[1])
            self.assertEqual(gate.claims(root, gate.today()), {"19": task})

    def test_non_high_only_starts_during_daily(self):
        from test_issue_comments import with_comments
        live = with_comments("additional information")
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "baseline", return_value="base"), \
                patch.object(q, "issues", return_value=[live]), patch.object(q, "move") as move, \
                patch.object(gate, "pages", return_value=[]), patch.object(worker, "agent") as run:
            root = Path(d)
            worker.handle((42, 1), root=root)
            run.assert_not_called()
            self.assertFalse(gate.claims(root, gate.today()))
            worker.handle(root=root)
            move.assert_called_once_with(q.classify(live), "working")
            self.assertIn(q.classify(live)["task"], run.call_args_list[0].args[1])
            self.assertEqual(run.call_count, 2)
