"""No network or credential access. Exercise the full draft-only controller path."""
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import agent_developer as dev
import agent_scope as scope
import github_broker as broker
import github_roles as roles
import issue_implementation as impl
import issue_queue as q
import issue_worker as worker
import maintenance_gate as gate
from test_issue_comments import comment, event
from test_issue_queue import request


BASE = "a"*40
HEAD = "b"*40
FILE = "scripts/issue_comments.py"
SUMMARY = "分析评论授权并补充回归。"
BOT = dict(type="Bot", login=roles.login("maintainer"), id=roles.ROLES["maintainer"][1])
OWNER = dict(type="User", id=roles.OWNER)
REPO = dict(id=roles.REPO_ID, full_name=roles.REPO, owner=OWNER, private=False, visibility="public")


def example():
    ticket = request(37, "planning", "priority:high", "host:desktop")
    ticket.update(title="Issue 交互和授权", body="L5 仅规划，实施另行批准。", _comments=[
        comment("/agent plan"), dict(comment("**建议方案**\n\n已有方案\n\n<!-- daily-issue-37-" +
                                            "b"*24 + " plan -->", 2), user=BOT),
        comment("/agent approve", 3),
        dict(comment("<!-- daily-issue-37-" + "c"*24 + " blocked -->", 4), user=BOT),
        comment("/agent plan", 5)])
    return ticket


def approve(ticket, base=BASE):
    rows = ticket["_comments"]
    current = q.classify(ticket)
    state = impl.snapshot(37, ticket["title"], ticket["body"], q.life.names(ticket), rows)
    proposal = impl.proposal(state, current["task"], base, SUMMARY, [FILE])
    rows.append(dict(comment(proposal, 6), user=BOT))
    command, = re.findall(r"/agent approve-implementation [0-9a-f]{32}", proposal)
    rows.append(comment(command, 7))
    return q.classify(ticket)


class Implementation(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(roles, "active", return_value=True))
        self.ticket = example()
        self.item = approve(self.ticket)
        self.grant = self.item["implementation"]
        self.rows = self.ticket["_comments"]

    def test_authority_is_separate_from_ordinary_approval_and_merge(self):
        self.assertEqual(self.item["mode"], "implementation")
        self.assertEqual(self.grant["paths"], [FILE])
        self.assertTrue(roles.BRANCH.fullmatch(self.grant["branch"]))
        self.assertFalse(gate.ISSUE.fullmatch(self.grant["branch"]))
        self.assertFalse(broker.consent(self.rows, HEAD, BASE))
        trigger = event(self.rows[-1])
        trigger["issue"]["number"] = 37
        self.assertEqual(worker.event(json.dumps(trigger)), (37, 7))
        self.assertTrue(worker.matches(self.item, (37, 7)))
        self.rows[-1] = comment("/agent approve", 7)
        self.assertEqual(q.classify(self.ticket)["mode"], "planning")
        with patch.object(q, "issues", return_value=[self.ticket]):
            with self.assertRaises(ValueError):
                q.actionable(self.item["task"])

    def test_stale_or_malformed_commands_never_grant_control(self):
        original = self.rows[-1]
        for data in (dict(body="/agent approve-implementation " + "0"*32),
                     dict(body=original["body"] + "\n/agent start"), dict(user=BOT),
                     dict(performed_via_github_app={"id": 9}), dict(user=dict(OWNER, id=1)),
                     dict(updated_at="later"), dict(body="/agent approve")):
            self.rows[-1] = dict(original, **data)
            self.assertNotIn("implementation", q.classify(self.ticket) or {})
        self.rows[-1] = original
        for text in ("变更范围", "/agent retry", "/agent pause", "/agent cancel", original["body"]):
            self.rows.append(comment(text, 8))
            self.assertNotIn("implementation", q.classify(self.ticket) or {})
            self.rows.pop()
        self.rows.append(comment("/agent status", 8))
        self.assertEqual(q.classify(self.ticket), self.item)
        with patch.object(roles, "active", return_value=False):
            self.assertNotIn("implementation", q.classify(self.ticket) or {})

    def test_proposal_replay_rejected(self):
        for field, new in [("body", "变更"), ("number", 38), ("title", "变更"),
                           ("lastEditedAt", "2026-12-24T11:00:06Z")]:
            self.assertNotIn("implementation", q.classify(dict(self.ticket, **{field:new})) or {})
        for field, new in (("user", OWNER), ("updated_at", "later"),
                           ("body", self.rows[-2]["body"].replace(FILE, "scripts/issue_queue.py")),
                           ("body", self.rows[-2]["body"].replace(BASE, HEAD)),
                           ("body", self.rows[-2]["body"].replace(SUMMARY, "扩大范围"))):
            data = deepcopy(self.ticket)
            data["_comments"][-2][field] = new
            self.assertNotIn("implementation", q.classify(data) or {})
        self.ticket["labels"]["nodes"][-1]["name"] = "host:laptop"
        self.assertNotIn("implementation", q.classify(self.ticket) or {})

    def test_projection_limit_and_protected_scopes(self):
        for file in ("scripts/agent_scope.py", "scripts/github_broker.py", "scripts/review_runner.py",
                     "scripts/issue_implementation.py", "scripts/agent_developer.py", ".github/workflows/ci.yml",
                     "config/ssh.nix", "scripts/../scripts/issue_comments.py", "Readme.org"):
            with self.assertRaises(ValueError):
                impl.proposal([roles.REPO_ID, 37], self.item["task"], BASE, SUMMARY, [file])
            with self.assertRaises(ValueError):
                dev.location(file, [file])
        self.assertTrue(all(scope.level(p) == 5 for p in impl.FILES))
        self.assertEqual(scope.level("scripts/issue_implementation.py"), 5)
        with patch.object(q, "require", return_value=(self.item, self.ticket)), \
                patch.object(q, "wait_for_plan") as wait, patch.object(dev, "deliver") as deliver:
            dev.issue(None, HEAD, gate.today(), self.item["task"])
            wait.assert_called_once_with(self.item["task"])
            deliver.assert_not_called()

    def public(self):
        return dict(number=37, state="open", user=OWNER, title=self.ticket["title"], body=self.ticket["body"],
                    comments=len(self.rows), labels=self.ticket["labels"]["nodes"]+[dict(name="status:working")])

    def test_broker_checks_live_owner_approval_on_each_write(self):
        client = Mock()
        branch = self.grant["branch"]
        for change in ("valid", "pause", "command", "event", "duplicate", "stale", "closed", "extra"):
            public, rows, events = self.public(), deepcopy(self.rows), []
            if change == "pause":
                public["labels"].append(dict(name="control:paused"))
            if change == "command":
                rows[-1]["user"] = BOT
            if change == "event":
                events.append(dict(event="reopened", created_at=rows[-1]["created_at"]))
            if change == "closed":
                public["state"] = "closed"
            if change == "extra":
                public["comments"] += 1
            client.api.side_effect = [REPO, [1] if change=="duplicate" else [],
                                      dict(sha=HEAD if change=="stale" else BASE)]
            with patch.object(broker, "request", side_effect=[public, rows, events]) as fetch:
                if change == "valid":
                    self.assertEqual(broker.implementation_grant(client, branch, BASE), self.grant)
                    self.assertTrue(all(c.args[:2] == (None, "GET") for c in fetch.call_args_list))
                else:
                    with self.assertRaises(ValueError):
                        broker.implementation_grant(client, branch, BASE)
        self.assertTrue(all(c.args[0] == "GET" for c in client.api.call_args_list))

    def test_public_read_routes_are_fixed_and_no_credentials_are_attached(self):
        with patch.object(broker.http.client, "HTTPSConnection") as connect:
            conn = connect.return_value
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = b"[]"
            for suffix in ("", "/comments?per_page=100", "/events?per_page=100"):
                broker.request(None, "GET", broker.ROOT+"/issues/37"+suffix)
                self.assertNotIn("Authorization", conn.request.call_args.kwargs["headers"])
            for verb, route in [("GET", "/user"), ("POST", broker.ROOT+"/issues/37"),
                                ("GET", broker.ROOT+"/issues/37/comments?per_page=1")]:
                with self.assertRaises(ValueError):
                    broker.request(None, verb, route)
            self.assertEqual(conn.request.call_count, 3)

    def test_terminal_reply_blocks_new_publication_but_allows_reconciliation(self):
        self.rows.append(dict(comment(q.marker(self.item, "draft"), 8), user=BOT))
        self.assertEqual(q.classify(self.ticket), self.item)
        with self.assertRaises(ValueError):
            impl.approval(37, self.ticket["title"], self.ticket["body"], q.life.names(self.ticket), self.rows)

    def test_only_an_exact_no_deploy_draft(self):
        branch = self.grant["branch"]
        title, body = impl.draft(37, self.grant, HEAD)
        for change in ("valid", "title", "body", "base", "file", "add"):
            client = Mock()
            commit = dict(sha=HEAD, parents=[dict(sha=HEAD if change=="base" else BASE)],
                          files=[dict(filename="scripts/github_roles.py" if change=="file" else FILE,
                                      status="added" if change=="add" else "modified")])
            client.api.side_effect = [dict(sha=BASE), commit, dict(object=dict(sha=HEAD)), dict(draft=True)]
            with patch.object(broker, "implementation_grant", return_value=self.grant) as verify:
                if change == "valid":
                    self.assertTrue(broker.draft(client, branch, HEAD, title, body)["draft"])
                    self.assertTrue(client.api.call_args.args[2]["draft"])
                    self.assertIn("Agent-Deployment: disabled", body)
                else:
                    with self.assertRaises(ValueError):
                        broker.draft(client, branch, HEAD, "other" if change=="title" else title,
                                     "" if change=="body" else body)
                    self.assertTrue(all(c.args[0]=="GET" for c in client.api.call_args_list))
                if change != "body":
                    verify.assert_called_once_with(client, branch, BASE)

    def pull(self):
        title, body = impl.draft(37, self.grant, HEAD)
        user = dict(type="Bot", login=roles.login("developer"), id=roles.ROLES["developer"][1])
        return dict(number=40, user=user, state="open", draft=True, auto_merge=None,
                    title=title, body=body, updated_at="now", base=dict(repo=REPO, ref="master", sha=BASE),
                    head=dict(repo=REPO, ref=self.grant["branch"], sha=HEAD))

    def test_legacy_draft_and_updated_revisions_never_confer_consent(self):
        pr = self.pull()
        legacy = impl.draft_details(37, self.grant)[1]
        self.assertEqual(impl.refreshed_body(dict(pr, body=legacy)), pr["body"])
        self.assertEqual(impl.refreshed_body(pr), pr["body"])
        command = f"/agent approve-l5 {HEAD} {BASE}"
        self.assertEqual(pr["body"].count(command), 1)
        self.assertFalse(broker.consent([comment(pr["body"])], HEAD, BASE))
        self.assertTrue(broker.consent([comment(command)], HEAD, BASE))
        pr["body"] = (pr["body"] + "\n\n保留这段人工备注。").replace("\n", "\r\n")
        for part, sha in (("head", "c"*40), ("base", "d"*40)):
            pr[part]["sha"] = sha
            head, base = pr["head"]["sha"], pr["base"]["sha"]
            expected = f"/agent approve-l5 {head} {base}"
            self.assertFalse(broker.consent([comment(command)], head, base))
            self.assertEqual(impl.refreshed_body(pr), pr["body"].replace(command, expected))
            pr["body"] = impl.refreshed_body(pr)
            self.assertTrue(pr["body"].startswith(legacy.replace("\n", "\r\n")))
            self.assertEqual(impl.refreshed_body(pr), pr["body"])
            command = expected

    def test_reject_unmanaged_or_ambiguous_bodies(self):
        pr = self.pull()
        body = pr["body"]
        for change in (dict(user=OWNER), dict(draft=False), dict(state="closed"), dict(auto_merge={}),
                       dict(head=dict(pr["head"], ref="codex/daily-issue-37-"+"a"*24)),
                       dict(head=dict(pr["head"], repo=dict(id=1))), dict(base=dict(pr["base"], ref="other")),
                       dict(head=dict(pr["head"], sha=HEAD[:7])), dict(title="other"),
                       dict(body=body.replace("disabled", "enabled")), dict(body=body.replace(FILE, "other")),
                       dict(body=body.replace(impl.HINT_CLOSE, "")), dict(body=body.replace("本人审批", "其他")),
                       dict(body=body + impl.approval_hint(HEAD, BASE)), dict(body=body + "\n/agent approve-l5")):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                impl.refreshed_body(dict(pr, **change))

    def test_broker_rereads_and_only_patches_the_hint(self):
        pr = self.pull()
        pr["base"] = dict(pr["base"], sha="e"*40)
        expected = dict(pr, body=impl.refreshed_body(pr))
        call = dict(op="approval-hint", number=40, head=HEAD, base="e"*40)
        client = Mock(role="developer")
        before = [pr, dict(sha="e"*40), dict(object=dict(sha=HEAD))]
        client.api.side_effect = before + [pr, expected, expected, dict(sha="e"*40)]
        self.assertTrue(broker.dispatch(client, call.copy()))
        self.assertEqual([c.args for c in client.api.call_args_list if c.args[0] != "GET"],
                         [("PATCH", broker.ROOT+"/pulls/40", {"body":expected["body"]})])
        client.api.reset_mock()
        client.api.side_effect = [expected, dict(sha="e"*40)]
        self.assertFalse(broker.dispatch(client, call.copy()))
        self.assertTrue(all(c.args[0] == "GET" for c in client.api.call_args_list))
        for changed in (dict(pr, body=pr["body"]+"\n备注"), dict(pr, draft=False), dict(pr, updated_at="later"),
                        dict(pr, head=dict(pr["head"], sha=BASE))):
            client.api.reset_mock()
            client.api.side_effect = before + [changed]
            with self.assertRaises(ValueError):
                broker.dispatch(client, call.copy())
            self.assertTrue(all(c.args[0] == "GET" for c in client.api.call_args_list))
        client.api.side_effect = before + [pr, expected, pr, dict(sha="e"*40)]
        with self.assertRaises(ValueError):
            broker.dispatch(client, call.copy())
        client.api.reset_mock()
        with self.assertRaises(TypeError):
            broker.dispatch(client, dict(call, body="other"))
        for role in ("maintainer", "reviewer"):
            client.role = role
            with self.assertRaises(ValueError):
                broker.dispatch(client, call.copy())
        client.api.assert_not_called()

    def test_webhook_and_daily_hint_refresh_are_metadata_only(self):
        runner = worker.review_runner
        pr = self.pull()
        pr["head"]["sha"] = "c"*40
        on_head = dict(repository=REPO, action="synchronize", pull_request=pr)
        on_base = dict(repository=REPO, action="completed", workflow_run=dict(
            event="push", head_branch="master", path=".github/workflows/vps-cache.yml"))
        merged = dict(repository=REPO, action="closed", pull_request=dict(pr, merged=True))
        self.assertEqual(worker.event(json.dumps(merged)), (None, "l5-hints"))
        for ignored in (dict(on_head, action="edited"), dict(on_head, repository=dict(id=1)),
                        dict(on_base, workflow_run=dict(on_base["workflow_run"], head_branch="other"))):
            self.assertIsNone(worker.event(json.dumps(ignored)))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(runner, "installed"))
        self.enterContext(patch.object(runner, "api", return_value=pr))
        mode = self.enterContext(patch.object(runner.review, "policy", return_value={"mode":"live"}))
        ledger = self.enterContext(patch.object(runner.review, "read_json", return_value={"halt":False}))
        self.enterContext(patch.object(gate, "pages", return_value=[pr]))
        self.enterContext(patch.object(runner, "feedback"))
        owner = self.enterContext(patch.object(runner, "owner_check"))
        base = self.enterContext(patch.object(worker, "baseline"))
        agent = self.enterContext(patch.object(worker, "agent"))
        publish = self.enterContext(patch.object(roles, "call"))
        for data, expected in ((on_head, 40), (on_base, None)):
            trigger = worker.event(json.dumps(data))
            self.assertEqual(trigger, (expected, "l5-hints"))
            worker.handle(trigger, root=root)
            publish.assert_called_once_with("developer", "approval-hint", number=40, head="c"*40, base=BASE)
            publish.reset_mock()
        owner.assert_not_called()
        base.assert_not_called()
        agent.assert_not_called()
        runner.run(root, base)
        publish.assert_called_once_with("developer", "approval-hint", number=40, head="c"*40, base=BASE)
        publish.reset_mock()
        mode.return_value = {"mode":"shadow"}
        worker.handle(trigger, root=root)
        mode.return_value = {"mode":"live"}
        ledger.return_value = {"halt":True}
        with self.assertRaises(ValueError):
            worker.handle(trigger, root=root)
        ledger.return_value = {"halt":False}
        pr["body"] = impl.refreshed_body(pr)
        worker.handle(trigger, root=root)
        publish.assert_not_called()

    def test_dedicated_branch_counts_even_if_pr_body_changes(self):
        pr = dict(number=39, head=dict(ref=self.grant["branch"]), body="", state="open",
                  created_at="2026-12-25T08:00:00Z")
        with patch.object(gate, "pages", side_effect=[[pr], []]):
            used, created, pending, routine, active = gate.snapshot("2026-12-25")
            self.assertEqual((used, created, pending, routine, active), ({37},1,1,0,{37}))

    def test_no_automatic_review_or_merge(self):
        client = Mock()
        pull = dict(state="open", draft=True, head=dict(ref=self.grant["branch"]), user=dict(
            type="Bot", login=roles.login("developer"), id=roles.ROLES["developer"][1]))
        with patch.object(broker, "ticket", return_value=pull):
            with self.assertRaises(ValueError):
                broker.review_check(client, 39, BASE, HEAD, "automatic", "PASS", "clear")
            pull.update(draft=False, labels=[])
            client.api.return_value = dict(sha=BASE)
            with self.assertRaises(ValueError):
                broker.maintain(client, broker.ROOT[1:]+"/pulls/39/merge", "PUT",
                                dict(sha=HEAD, merge_method="merge", commit_title="[agent-no-deploy] PR #39",
                                     commit_message="Agent-Deployment: disabled"), False)
        self.assertTrue(all(c.args[0]=="GET" for c in client.api.call_args_list))

    def test_issue_37_from_plan_to_isolated_draft(self):
        # Use real commits, task versions, permissions, scope checks, quota reservations and feedback.
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp).resolve() / "checkout"
        root.mkdir()
        self.enterContext(dev.project(root))
        git = dev.delivery.git
        git("init", "-q")
        (root/"scripts").mkdir()
        (root/FILE).write_text("old = True\n")
        git("add", FILE)
        git(*roles.author_args(), "commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        git("update-ref", "refs/remotes/origin/master", base)
        issue = example()
        rows = issue["_comments"]
        labels = issue["labels"]["nodes"]
        comment_log, pr = [], {}
        def api(path, *args, method=None, payload=None):
            if path == "repos/"+roles.REPO:
                return REPO
            if path.endswith("/comments?per_page=100"):
                return [rows]
            if path.endswith("/comments"):
                self.assertEqual(method, "POST")
                comment_log.append(payload["body"])
                rows.append(dict(comment(payload["body"], len(rows)+1), user=BOT))
            elif path.endswith("/labels"):
                self.assertEqual(method, "POST")
                labels.append(dict(name=payload["labels"][0]))
            elif method == "DELETE" and "/labels/" in path:
                labels.remove(dict(name=path.split("/")[-1]))
            elif path.endswith("/pulls/39"):
                return pr
            else:
                self.fail("Unplanned API call " + path)
            issue["labels"]["totalCount"] = len(labels)
        self.enterContext(patch.object(q, "issues", return_value=[issue]))
        self.enterContext(patch.object(q, "api", side_effect=api))
        self.enterContext(patch.object(worker, "baseline", return_value=base))
        self.enterContext(patch.object(q, "dispatchable", return_value=True))
        self.enterContext(patch.object(dev.metrics, "advice", return_value=""))
        self.enterContext(patch.object(gate, "STATE", root.parent))
        self.enterContext(patch.object(gate, "snapshot", return_value=(set(), 0, 0, 0, set())))
        self.enterContext(patch.object(gate, "pages", return_value=[]))
        day = gate.today()
        queued, = q.queue()["queue"]
        self.assertTrue(gate.reserve(root.parent, day, queued))
        q.move(queued, "working")
        read = dict(action="read", files=[FILE], edits=[])
        plan = dict(action="plan", summary=SUMMARY, files=[FILE], edits=[])
        with patch.object(dev, "ask", side_effect=[read, dict(plan, files=[]), plan]):
            dev.issue(None, base, day, queued["task"])
        self.assertEqual(q.life.stage(q.life.names(issue)), "waiting")
        self.assertFalse(q.queue()["queue"])
        command, = re.findall(r"/agent approve-implementation [0-9a-f]{32}", rows[-1]["body"])
        rows.append(comment(command, len(rows)+1))
        job, = q.queue()["queue"]
        self.assertTrue(gate.reserve(root.parent, day, job))
        self.assertFalse(gate.reserve(root.parent, day, job))
        self.assertEqual(list(gate.claims(root.parent, day)), ["37"])
        q.move(job, "working")
        # No live model, services, Nix, network or user credentials.
        self.enterContext(patch.object(dev.weekly, "repository", return_value=dict(masterCI="passed", weekUsed=False)))
        self.enterContext(patch.object(dev.ci_checks, "scan", return_value=0))
        self.enterContext(patch.object(dev.ci_checks, "cost_report", return_value=False))
        self.enterContext(patch.object(dev.runner, "command", side_effect=["scanner", "true"]))
        self.enterContext(patch.object(dev.autonomy, "evidence", return_value=dict(equal=True)))
        run = dev.m.run
        def offline(args, **kwargs):
            if args[:2] == ["nix", "build"]:
                self.assertIn("--offline", args)
                return
            self.assertEqual(args[0], "git")
            return run(args, **kwargs)
        self.enterContext(patch.object(dev.m, "run", side_effect=offline))
        operations = []
        def remote(role, op, **fields):
            self.assertEqual(role, "developer")
            self.assertEqual(fields["branch"], job["implementation"]["branch"])
            operations.append(op)
            if op == "push":
                self.assertIsNone(fields["old"])
                self.assertEqual(fields["base"], base)
                self.assertTrue(fields["bundle"])
                wt = root.with_name(root.name+"-"+fields["branch"].replace("/", "-"))
                with self.assertRaises(ValueError):
                    scope.inspect(wt, base, fields["head"])
                with self.assertRaises(ValueError):
                    scope.inspect(wt, base, fields["head"], implementation_paths=["scripts/issue_queue.py"])
                self.assertEqual(scope.inspect(wt, base, fields["head"], implementation_paths=[FILE])[0], [FILE])
                return fields["head"]
            self.assertEqual(op, "draft")
            pr.update(user=dict(type="Bot", login=roles.login("developer"), id=roles.ROLES["developer"][1]),
                      state="open", draft=True, number=39, title=fields["title"], body=fields["body"],
                      base=dict(sha=base, ref="master", repo=REPO), head=dict(sha=fields["head"],
                                                                          ref=fields["branch"], repo=REPO))
            return pr
        self.enterContext(patch.object(roles, "call", side_effect=remote))
        answer = dict(action="patch", edits=[dict(path=FILE, old="old", new="updated")])
        with patch.object(dev, "ask", side_effect=[read, answer]), patch("builtins.print"):
            dev.issue(None, base, day, job["task"])
        self.assertEqual(operations, ["push", "draft"])
        self.assertTrue(pr["draft"] and pr["title"].startswith("[agent-no-deploy] "))
        self.assertIn("Agent-Deployment: disabled", pr["body"])
        self.assertIn(impl.approval_hint(pr["head"]["sha"], base), pr["body"])
        self.assertEqual(q.life.stage(q.life.names(issue)), "review")
        self.assertFalse(q.queue()["queue"])
        self.assertEqual(len(comment_log), 3)
        self.assertIn(q.marker(job, "draft"), comment_log[-1])
        self.assertEqual(git("rev-parse", "HEAD"), base)
