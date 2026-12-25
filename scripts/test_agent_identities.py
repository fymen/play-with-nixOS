"""Offline role separation, replay and failure cases. No live credentials or GitHub calls."""
import base64
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import agent_developer as dev
import agent_scope
import github_broker as broker
import github_roles as roles
import issue_worker
import pr_review


BASE, HEAD = "a"*40, "b"*40
N = 42
USER = dict(type="User", id=roles.OWNER)
DEVELOPER = dict(type="Bot", id=roles.ROLES["developer"][1], login=roles.login("developer"))
BRANCH = "codex/daily-issue-17-" + "c"*24


def receipt(kind="automatic"):
    return dict(name=roles.CHECK, head_sha=HEAD, app=dict(id=roles.ROLES["reviewer"][0]),
                external_id=roles.proof(N, BASE, HEAD, kind), status="completed", conclusion="success")


def pull():
    repo = dict(id=roles.REPO_ID)
    return dict(user=DEVELOPER, number=N, state="open", draft=True, auto_merge=None, labels=[],
                head=dict(sha=HEAD, ref=BRANCH, repo=repo), base=dict(sha=BASE, ref="master", repo=repo))


class RoleTests(unittest.TestCase):
    def test_no_token_route_or_cross_role_dispatch(self):
        for role, operation in [("developer", "check"), ("reviewer", "push"), ("maintainer", "draft"),
                                ("maintainer", "token"), ("developer", "api"), ("reviewer", "api")]:
            client = Mock(role=role)
            with self.assertRaises(ValueError):
                broker.dispatch(client, dict(op=operation))
            client.api.assert_not_called()

    def test_no_login_fallback(self):
        with patch.object(roles, "active", return_value=True), patch.object(roles, "call", side_effect=OSError), \
                patch("subprocess.run") as run:
            with self.assertRaises(OSError):
                issue_worker.q.api("repos/"+roles.REPO)
            run.assert_not_called()
            self.assertTrue(pr_review.identity(pull(), N))
            for fake in (USER, dict(DEVELOPER, id=roles.OWNER), dict(DEVELOPER, type="User")):
                self.assertFalse(pr_review.identity(dict(pull(), user=fake), N))

    def test_owner_wakeup_never_accepts_bot_or_ordinary_comment(self):
        event = dict(issue={"pull_request": {}, "number": N}, repository={"id": roles.REPO_ID},
                     action="created", sender=USER,
                     comment=dict(user=USER, body=f"/agent approve-l5 {HEAD} {BASE}"))
        with patch.object(roles, "active", return_value=True):
            self.assertEqual(issue_worker.event(json.dumps(event)), (N, "owner-review"))
            for row in (dict(event, sender=DEVELOPER), dict(event, action="edited"),
                        dict(event, comment=dict(user=USER,body="/agent approve"))):
                self.assertIsNone(issue_worker.event(json.dumps(row)))

    def test_ruleset_needs_both_sources(self):
        def rule(name, app):
            return dict(type="required_status_checks",
                        parameters=dict(strict_required_status_checks_policy=True,
                                        required_status_checks=[dict(context=name, integration_id=app)]))
        base = [dict(type="deletion"), dict(type="non_fast_forward"),
                dict(type="pull_request", parameters=dict(required_review_thread_resolution=True)),
                rule("checks", roles.CHECK_APP)]
        extra = [rule(roles.CHECK, roles.ROLES["reviewer"][0])]
        with patch.object(roles, "active", return_value=True):
            self.assertFalse(pr_review.protected(base))
            self.assertFalse(pr_review.protected(base+[rule(roles.CHECK, roles.ROLES["developer"][0])]))
            self.assertFalse(pr_review.protected(base[:-1]+extra))
            self.assertTrue(pr_review.protected(base+extra))

    def test_scope_and_credentials(self):
        role = "reviewer"
        app, uid, key = roles.ROLES[role]
        info = dict(id=key, app_id=app, account=USER, app_slug="fymen-reviewer",
                    repository_selection="selected", suspended_at=None,
                    permissions=dict(roles.PERMISSIONS[role], metadata="read"))
        repos = dict(total_count=1, repositories=[dict(id=roles.REPO_ID, full_name=roles.REPO, owner=USER)])
        self.assertEqual(broker.validate(role, info, repos), [app, uid, key, roles.REPO_ID])
        for modified in (dict(info, suspended_at="now"), dict(info, repository_selection="all"),
                         dict(info, permissions=dict(info["permissions"], contents="write"))):
            with self.assertRaises(ValueError):
                broker.validate(role, modified, repos)
        with self.assertRaises(ValueError):
            broker.validate(role, info, dict(repos, total_count=2))
        client = broker.Client(role, Path("missing"))
        client.token = "expired"
        with patch.object(broker, "jwt", side_effect=OSError), patch.object(broker, "request") as request:
            with self.assertRaises(OSError):
                client.api("GET", broker.ROOT)
            request.assert_not_called()

    def test_proof_is_bound_to_source_actor_kind_and_revisions(self):
        good = receipt()
        self.assertTrue(roles.passed(good, N, BASE, HEAD, "automatic"))
        for change in (dict(app=dict(id=roles.CHECK_APP)), dict(conclusion="neutral"), dict(status="queued"),
                       dict(head_sha=BASE), dict(external_id=roles.proof(N+1, BASE, HEAD, "automatic")),
                       dict(external_id=roles.proof(N, HEAD, HEAD, "automatic")), receipt("owner"), receipt("probe")):
            self.assertFalse(roles.passed(dict(good, **change), N, BASE, HEAD, "automatic"))
        for rows in ([], [good,good], [receipt("owner")]):
            client = Mock()
            client.api.return_value = dict(total_count=len(rows), check_runs=rows)
            with self.assertRaises(ValueError):
                broker.approved(client, N, HEAD, BASE)

    def test_human_decision_cannot_be_replayed(self):
        ok = dict(user=USER, body=f"/agent approve-l5 {HEAD} {BASE}", created_at=1, updated_at=1)
        self.assertTrue(broker.consent([ok], HEAD, BASE))
        for row in (dict(ok, user=DEVELOPER), dict(ok, updated_at=2), dict(ok, performed_via_github_app={"id":1})):
            self.assertFalse(broker.consent([row], HEAD, BASE))
        self.assertFalse(broker.consent([ok], BASE, HEAD))

    def test_no_check_can_be_issued_by_probe_for_approval_or_l5(self):
        for kind in ("probe", "automatic", "owner"):
            client = Mock()
            client.api.side_effect = [[dict(filename="AGENTS.md", status="modified")]] if kind != "owner" else [[]]
            with patch.object(broker, "ticket", return_value=dict(pull(), changed_files=1)):
                with self.assertRaises(ValueError):
                    broker.review_check(client, N, BASE, HEAD, kind, "PASS", "clear")
            self.assertTrue(all(c.args[0] == "GET" for c in client.api.call_args_list))

    def test_no_direct_main_write_or_admin_actions(self):
        for ref in ("master", "deploy/laptop", "codex/daily-../master", "codex/daily-issue:master"):
            with self.assertRaises(ValueError):
                broker.publish(Mock(), ref, None, BASE, HEAD, "")
        for path in ("/git/refs", "/rulesets", "/check-runs", "/issues/1/comments", "/../contents"):
            client = Mock()
            with self.assertRaises(ValueError):
                broker.maintain(client, broker.ROOT[1:]+path, "POST", {"body":"/agent approve-l5 <!-- -->"}, False)
            client.api.assert_not_called()

    def test_merge_requires_developer_and_live_automatic_pass(self):
        route = broker.ROOT[1:]+f"/pulls/{N}/merge"
        data = dict(sha=HEAD, merge_method="merge", commit_title=f"[agent-no-deploy] PR #{N}",
                    commit_message="Agent-Deployment: disabled")
        for pr, kind in ((pull(), "automatic"), (dict(pull(), draft=False, user=USER), "automatic"),
                         (dict(pull(), draft=False), "owner"), (dict(pull(), draft=False), "automatic")):
            client = Mock()
            client.api.side_effect = [dict(sha=BASE), pr, dict(sha=BASE),
                                      dict(total_count=1, check_runs=[receipt(kind)]), dict(merged=True)]
            if not pr["draft"] and pr["user"] == DEVELOPER and kind == "automatic":
                self.assertTrue(broker.maintain(client, route, "PUT", data, False)["merged"])
            else:
                with self.assertRaises(ValueError):
                    broker.maintain(client, route, "PUT", data, False)
                self.assertTrue(all(c.args[0] == "GET" for c in client.api.call_args_list))

    def test_untrusted_edits_have_bounded_paths_and_exact_context(self):
        with tempfile.TemporaryDirectory() as directory, dev.project(Path(directory).resolve()):
            Path(directory, "test").write_text("old")
            Path(directory, "link").symlink_to("test")
            for path in ("../read", "a/../../b", "/etc/passwd", "AGENTS.md", ".git/config", "link",
                         "scripts/github_roles.py", "config/honk/dns.dae", "system/agent-identities.nix"):
                with self.assertRaises(ValueError):
                    dev.location(path)
            edit = [dict(path="test", old="old", new="new")]
            self.assertEqual(dev.changes(edit, {"test":"old"}), {"test":"new"})
            for source in ({}, {"test":"oldold"}, {"test":"other"}):
                with self.assertRaises(ValueError):
                    dev.changes(edit, source)

    def test_real_bundle_without_network_or_signing_key(self):
        run = subprocess.run
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            def git(*args):
                return run(["git", *args], cwd=repo, check=True, capture_output=True).stdout.strip().decode()
            git("init", "-q")
            path = repo / "Readme.org"
            path.write_text("one\n")
            git("add", "--", "Readme.org")
            git(*roles.author_args(), "commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            path.write_text("two\n")
            git(*roles.author_args(), "commit", "-qam", "update")
            head = git("rev-parse", "HEAD")
            bundle = run(["git", "bundle", "create", "-", "HEAD", "^"+base],
                         cwd=repo, check=True, capture_output=True).stdout
            ref = "refs/heads/"+BRANCH
            pushed = []
            def local(args, **options):
                if args[1] == "ls-remote":
                    return Mock(stdout=(head+"\t"+ref if pushed else ""))
                if args[1] == "fetch":
                    args = args[:-2]+[repo.as_uri(), base]
                if args[1] == "push":
                    pushed.append(args[-1])
                    return Mock(stdout="")
                if any("https:" in a for a in args):
                    raise AssertionError("unexpected network command")
                return run(args, **options)
            client = Mock(token="offline")
            client.api.return_value = dict(sha=base)
            with patch.object(subprocess, "run", side_effect=local):
                self.assertEqual(broker.publish(client, BRANCH, None, base, head,
                                                base64.b64encode(bundle).decode()), head)
            self.assertEqual(pushed, [head+":"+ref])
            self.assertEqual(agent_scope.inspect(repo, base, head)[0], ["Readme.org"])
