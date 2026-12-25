"""Replay failure modes without credentials, SSH connections, Git writes or activation."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import agent_release as release
import agent_scope as scope
import evolution as evo
import evolution_delivery as delivery
import evolution_metrics as metrics
import evolution_probe as probe
import evolution_watch as watch
import maintenance_gate as gate
import pr_review as review
import review_runner as runner


NOW = datetime(2026, 12, 25, 12, tzinfo=gate.ZONE)
BASE, HEAD, SHA = "a"*40, "b"*40, "c"*40
RUN = dict(id=123, run_attempt=1, event="push", head_branch="master", head_sha=SHA,
           head_commit=dict(message="[agent-reviewed] PR #1"))
HOST = "104-vps"
REFS = {release.ref(h): BASE for h in release.MANAGED}


class Measurement(unittest.TestCase):
    def test_sparse_windows_and_ranking(self):
        rows = {(NOW.date()-timedelta(days=i)).isoformat(): dict(metrics=dict(t=i, unknown=None))
                for i in [0, 6, 7, 30, 89, 90]}
        result = metrics.trends(rows, NOW.date())
        self.assertEqual([row["t"]["n"] for row in result.values()], [2, 3, 5])
        self.assertNotIn("unknown", result["7"])
        self.assertEqual(result["7"]["t"]["delta"], -6)
        self.assertEqual(metrics.score([5]*5), 100)
        self.assertEqual(metrics.score([5, 0, 0, 0, 0]), 30)
        self.assertIn("assets", metrics.schedule(NOW.replace(day=1).date()))
        self.assertEqual(evo.PRIORITIES.keys(), evo.TITLES.keys())
        report = dict(workflow=dict(passed=True), debt=dict(quietHostDirs=3), releases={},
                      publicChecks=dict(brokenLinks=2, missingExample=1, duplicateModules="private"))
        payloads = evo.ranked(report)
        self.assertEqual(len(payloads), 3)
        self.assertNotIn("private", json.dumps(payloads))
        self.assertEqual(payloads[0]["title"], "[改进提案] " + evo.TITLES["skill-example"])
        report["workflow"] = {}
        self.assertFalse(evo.ranked(report))

    def test_untrusted_leads_and_duplicate_workflow(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            metrics.private(root/"evolution")
            for reply in ("evolution-find latency scripts/../../x.py 3",
                          "evolution-find coverage config/secrets.nix 12", "arbitrary reply"):
                metrics.remember_lead(root, reply, "2026-12-25")
            self.assertFalse((root/"evolution/leads.json").exists())
        rows = {d:dict(run=1, metrics=dict(ciSeconds=60)) for d in ("2026-12-25", "2026-12-24")}
        self.assertEqual(metrics.trends(rows, NOW.date())["7"]["ciSeconds"]["n"], 1)

    def test_outcomes_and_missing_evidence(self):
        row = dict(merged=NOW.isoformat(), sha=SHA, metric="cost", before=100, observations={})
        follow = lambda n, rev: metrics.followup({SHA: row}, {"cost": 130}, NOW+timedelta(hours=n), rev)
        follow(23, SHA)
        self.assertFalse(row["observations"])
        follow(24, SHA)
        follow(168, HEAD)
        follow(800, SHA)
        self.assertEqual([r["result"] for r in row["observations"].values()],
                         ["regressed", "confounded", "missed"])
        self.assertEqual(metrics.compare(None, 1), "unknown")
        self.assertEqual(metrics.compare(100, 85), "improved")

    def test_templates_and_private_backup(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folder = metrics.private(root/"evolution")
            counts = {"cost": 2, "tests": 3, "arbitrary": "do not copy this"}
            metrics.save(folder/"learning.json", counts)
            self.assertNotIn("copy", metrics.advice(root))
            generated = metrics.drafts(folder, counts)
            self.assertIn("skill-tests", generated)
            self.assertNotIn("skill-cost", generated)
            self.assertIn("adr-cost", generated)
            self.assertFalse(list(folder.rglob("SKILL.md")))
            for name in ("reviews", "review-policy"):
                metrics.save(root/(name+".json"), {"ok":True})
            watch.backup(root, NOW)
            backup = folder/"backups/4.json"
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            metrics.save(root/"reviews.json", {})
            watch.backup(root, NOW)
            self.assertTrue(json.loads(backup.read_text())["records"]["reviews.json"]["ok"])

    def test_no_daily_replay_or_double_quota(self):
        start = NOW.date().isoformat()
        self.assertFalse(watch.due(NOW.replace(hour=9), start, None))
        self.assertFalse(watch.due(NOW, "2026-12-26", None))
        self.assertTrue(watch.due(NOW, start, None))
        for status in ("started", "interrupted", "finished"):
            self.assertFalse(watch.due(NOW, start, dict(status=status)))
        with tempfile.TemporaryDirectory() as d, patch.object(gate, "STATE", Path(d)):
            metrics.private(Path(d)/"evolution")
            worker = Mock()
            worker.observe.side_effect = ValueError
            with patch.object(metrics, "enabled", return_value=True), patch.object(watch, "backup"):
                with self.assertRaises(ValueError):
                    watch.daily(worker)
                watch.daily(worker)
            worker.observe.assert_called_once()
            worker.handle.assert_not_called()

    def test_restricted_examples(self):
        path = "skills/nixos-config/examples/config-change.json"
        self.assertEqual(scope.level(path), 1)
        for p in ("skills/nixos-config/SKILL.md", "skills/nixos-config/examples/commands.sh",
                  "AGENTS.md", "docs/decisions/0013.org", "scripts/nixos-evolution-watch.service",
                  "scripts/evolution_delivery.py", "scripts/test_evolution_runtime.py"):
            self.assertEqual(scope.level(p), 5)
        body = json.dumps(dict(scenario="config-change", checks=scope.SCENARIOS["config-change"]), indent=2)+"\n"
        scope.example(path, None, b"100644", body, [path])
        for mode, old, content, files in [(b"100755", None, body, [path]), (b"100644", b"100644", body, [path]),
                                           (b"100644", None, body+"extra", [path]),
                                           (b"100644", None, body, [path, "a"])]:
            with self.assertRaises(ValueError):
                scope.example(path, old, mode, content, files)


class Control(unittest.TestCase):
    def test_health_and_pending_boot(self):
        row = dict(commit=SHA, branch=True, latest=True, built=True, deployed=True, boot=True, profile=True,
                   services=True, fresh=True, timer=True, accepted=True, rejected=False, age=12, staged=False,
                   current=True, monitorFailure=False, generation="0"*64, live="0"*64)
        self.assertEqual(probe.validate(row)["state"], "healthy")
        for flag in ("accepted", "deployed", "timer", "profile", "services", "branch", "latest", "fresh"):
            self.assertEqual(probe.validate(dict(row, **{flag: False}))["state"], "unhealthy")
        pending = probe.validate(dict(row, staged=True, current=False, live="1"*64))
        with patch.object(probe, "probe", side_effect=lambda h: pending.copy()):
            self.assertEqual(probe.inspect("laptop", SHA)["state"], "pending-boot")
            self.assertEqual(probe.inspect("laptop", BASE)["state"], "stale")
            self.assertEqual(probe.inspect(HOST, SHA)["state"], "unhealthy")

    def test_no_bad_baseline(self):
        with (patch.object(metrics, "enabled", return_value=True),
              patch.object(delivery.autonomy, "view", return_value={HOST:{"path":"a"}}),
              patch.object(probe, "inspect", return_value={"state":"unavailable"})):
            with self.assertRaises(ValueError):
                delivery.prepare(None, dict(base=BASE, head=HEAD), [HOST], REFS)

    def test_previous_tree_and_generation_must_both_be_verified(self):
        plan = dict(previous="old", signal="recover", confirmed=True)
        entry = dict(machines={HOST:plan}, sha=SHA, refs=REFS)
        remote = {release.ref(HOST):HEAD}
        before, restored = dict(tree=dict(sha=BASE)), dict(tree=dict(sha=BASE), parents=[dict(sha=SHA)])
        with (patch.object(review, "api", side_effect=[before, restored]*3),
              patch.object(probe, "inspect", side_effect=[dict(state="unavailable"),
                            dict(state="healthy", generation="wrong"), dict(state="healthy", generation="old")])):
            self.assertFalse(delivery.recovered(entry, remote))
            self.assertFalse(delivery.recovered(entry, remote))
            self.assertTrue(delivery.recovered(entry, remote))
            self.assertEqual(plan["restored"], HEAD)

    def test_recovery_policy(self):
        css = ":root{color-scheme:dark;--base:#232136;--line:#403d52}"
        self.assertEqual(release.palette(css), release.palette(css.replace("232136","111111")))
        self.assertNotEqual(release.palette(css), release.palette(css+"\n<script>"))
        for h in ("laptop", "oracle-vps", "vps", "desktop"):
            self.assertFalse(release.reversible(BASE, HEAD, h))
        plan = dict(reversible=True, desired="a", previous="b", seen=100)
        row = dict(state="unhealthy", failed=["accepted"], monitorFailure=True, generation="a", live="a", age=5)
        for delta in (dict(state="unavailable"), dict(state="identity"), dict(age=900),
                      dict(failed=["deployed","accepted"]), dict(state="stale"), dict(monitorFailure=False)):
            self.assertFalse(delivery.recovery(dict(row, **delta), dict(plan, failure=80), 200))
        self.assertFalse(delivery.recovery(row, plan, 200))
        self.assertFalse(delivery.recovery(row, plan, 230))
        self.assertTrue(delivery.recovery(row, plan, 245))
        self.assertFalse(delivery.recovery(row, dict(plan, reversible=False), 300))

    def test_spoofed_duplicated_or_retried_signal(self):
        ctx = release.context(RUN, 0)
        ok = dict(context=ctx, creator=dict(id=373509388,type="Bot",login="fymen-maintainer[bot]"), state="success", description="proceed")
        self.assertEqual(release.decision([ok], ctx), "proceed")
        self.assertIsNone(release.decision([], ctx))
        for items in ([ok, ok], [dict(ok, creator=dict(id=7))], [dict(ok, state="pending")], [ok]*100):
            with self.assertRaises(ValueError):
                release.decision(items, ctx)
        with self.assertRaises(ValueError):
            release.context(dict(RUN, run_attempt=2), 0)

    def test_ack_loss_never_resends(self):
        entry = dict(refs=REFS, machines={HOST:dict(desired="new")}, sha=SHA)
        data = dict(halt=True, pending=entry)
        with (patch.object(runner, "deployments", return_value={**REFS, release.ref(HOST):SHA}),
              patch.object(delivery, "allowed"), patch.object(runner, "save") as save,
              patch.object(probe, "inspect", return_value=dict(state="healthy", generation="new")),
              patch.object(review, "api", side_effect=[[], TimeoutError]) as api):
            with self.assertRaises(TimeoutError):
                delivery.advance(None, data, RUN)
            save.assert_called_once()
            with self.assertRaises(ValueError):
                delivery.advance(None, data, RUN)
            self.assertEqual(api.call_count, 2)
            self.assertTrue(data["halt"])

    def test_ci_first_wave_gates_second_and_recovery_stops(self):
        hosts = [HOST, "oracle-vps"]
        body = release.manifest(BASE, HEAD, hosts, REFS)
        env = dict(GITHUB_SHA=SHA, GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1",
                   GITHUB_EVENT_NAME="push", GITHUB_ACTOR_ID="373509388", GITHUB_REF="refs/heads/master",
                   GITHUB_REPOSITORY="fymen/play-with-nixOS", BEFORE=BASE, DEPLOY_HOSTS=" ".join(hosts),
                   EXPECTED=json.dumps({h:BASE for h in hosts}))
        for signal, expected in (("proceed", [HOST, hosts[1]]), ("recover", [HOST, HOST]), ("timeout", [HOST])):
            remote = {**REFS, "refs/heads/master":SHA}
            pushes = []
            def git(*args):
                if args[0] == "log":
                    return {"--format=%P": BASE+" "+HEAD, "--format=%b":body,
                            "--format=%s":"[agent-reviewed] PR #1"}[args[-1]]
                if args[0] == "rev-parse":
                    return SHA
                if args[0] == "push":
                    sha, ref = args[2].split(":")
                    self.assertNotEqual(ref, "refs/heads/master")
                    pushes.append(ref.split("/")[-1])
                    remote[ref] = sha
                if args[0] == "-c":
                    self.assertIn(BASE+"^{tree}", args)
                    self.assertIn(SHA, args)
                    return "f"*40
            def confirm(sha, context):
                self.assertEqual(context, release.context(RUN, len(pushes)-1))
                if signal == "timeout":
                    raise TimeoutError
                return signal
            with (patch.dict(release.os.environ, env), patch.object(release, "remote", side_effect=remote.get),
                  patch.object(release, "git", side_effect=git), patch.object(release, "reversible", return_value=True),
                  patch.object(release, "confirm", side_effect=confirm)):
                if signal == "proceed":
                    release.waves()
                else:
                    with self.assertRaises((ValueError, TimeoutError)):
                        release.waves()
                self.assertEqual(pushes, expected)


if __name__ == "__main__":
    unittest.main()
