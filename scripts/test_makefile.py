"""Offline deployment regression tests. Never run a rebuild or contact SSH."""

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


MAKEFILE = Path(os.environ.get("REPO_MAKEFILE", Path(__file__).resolve().parents[1] / "Makefile"))


class HostSelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # No nixos-rebuild, sudo or SSH on the test PATH, even when testing plan.
        (self.root / "bash").symlink_to(shutil.which("bash"))
        hostname = self.root / "hostname"
        hostname.write_text(f"#!{shutil.which('bash')}\necho \"$TEST_HOSTNAME\"\n")
        hostname.chmod(0o700)

    def make(self, goal, *args, fails=False, **env):
        cmd = [shutil.which("make"), "--no-print-directory", "-f", MAKEFILE]
        if goal != "plan":
            cmd.append("-n")
        result = subprocess.run(
            [*cmd, goal, *args],
            cwd=self.root,
            env={"PATH": str(self.root), "TEST_HOSTNAME": "desktop", **env},
            capture_output=True, text=True, timeout=5,
        )
        if fails:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("Makefile", result.stderr)
            self.assertNotIn("nixos-rebuild", result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return shlex.split(result.stdout)

    def test_relay_operations_are_local_and_host_scoped(self):
        for args in ((), ("HOST=desktop",), ("HOST=104-vps", "deploy"),
                     ("HOST=racknerd-vps", "user-export")):
            self.make("user-list", *args, fails=True)
        for host in ("104-vps", "racknerd-vps"):
            cmd = self.make("user-rotate", "HOST=" + host, "USER=client-1")
            self.assertEqual(cmd[-3:], ["scripts/relay_users.py", host, "rotate"])
            self.assertNotIn("nixos-rebuild", cmd)

    def test_deployment_requires_explicit_configuration_and_target(self):
        for goal in ("plan", "deploy", "test_deploy"):
            for args in ((), ("HOST=",), ("HOST=unknown",), ("HOST=laptop vps",),
                         ("HOST=vps",), ("HOST=desktop",), ("HOST=laptop", "DEPLOY_HOST=")):
                with self.subTest(goal=goal, args=args):
                    self.make(goal, *args, fails=True)

    def test_host_defaults_match_for_environment_and_command_line(self):
        for host, destination in {
            "laptop": "oscar@192.168.1.7",
            "104-vps": "root@104-vps",
            "oracle-vps": "root@oracle-vps",
            "racknerd-vps": "root@racknerd-vps",
        }.items():
            for goal, action in (("deploy", "switch"), ("test_deploy", "test")):
                with self.subTest(host=host, goal=goal):
                    command = self.make(goal, HOST=host)
                    self.assertEqual(command, self.make(goal, f"HOST={host}"))
                    self.assertEqual(command[:4], ["nixos-rebuild", action, "--flake", f".#{host}"])
                    self.assertEqual(command[command.index("--target-host") + 1], destination)
                    self.assertEqual("--ask-sudo-password" in command, host == "laptop")
                    self.assertNotIn("--build-host", command)
                    if goal == "deploy":
                        self.assertEqual(command, self.make("plan", HOST=host))

    def test_plan_cannot_be_combined_with_activation(self):
        for goal in ("deploy", "test_deploy", "install", "boot"):
            with self.subTest(goal=goal):
                self.make(goal, "plan", "HOST=laptop", fails=True)

    def test_action_is_fixed_and_multiple_activations_are_rejected(self):
        for goal, action in (("test", "test"), ("install", "switch"), ("boot", "boot")):
            for poisoned in ("switch", "test", "boot"):
                self.assertEqual(self.make(goal, REBUILD_ACTION=poisoned)[2], action)
                self.assertEqual(self.make(goal, "REBUILD_ACTION=" + poisoned)[2], action)
        for a, b in (("test", "install"), ("boot", "test"),
                     ("deploy", "test_deploy"), ("install", "deploy")):
            self.make(a, b, "HOST=desktop", "DEPLOY_HOST=elsewhere", fails=True)

    def test_equivalent_ipv6_destinations(self):
        for endpoint in ("[2607:9d00:2000:307::45ce:7c0c]",
                         "2607:9D00:2000:0307:0000:0:45CE:7C0C", "[0:0:0:0:0:0:0:1]",
                         "1::2::3", "abcd:", "[::::]", "[::ffff:7f00:1]"):
            self.make("plan", "HOST=laptop", "DEPLOY_HOST=root@" + endpoint, fails=True)
        for endpoint in ("[2001:db8::1]", "2001:0db8::a:b:2", "2001:db8:0:0:0:0:0:1"):
            self.assertIn("root@" + endpoint, self.make("plan", "HOST=vps", "DEPLOY_HOST=root@" + endpoint))

    def test_maintenance_commands_are_standalone_and_validate_hosts(self):
        for goal in ("inspect", "impact", "lint", "unit", "cost", "verify"):
            with self.subTest(goal=goal):
                self.make(goal, "install", fails=True)
                args = self.make(goal, "HOST=laptop")
                self.assertIn("scripts/maintenance.py", args)
                if goal in ("cost", "verify"):
                    self.assertEqual(args[-1], "laptop")
                    self.make(goal, "HOST=unknown", fails=True)

    def test_delivery_and_public_checks_run_alone(self):
        for goal in ("worktree", "review", "draft-pr", "check-public"):
            with self.subTest(goal=goal):
                self.make(goal, "install", fails=True)
                cmd = self.make(goal)
                if goal == "check-public":
                    self.assertEqual(cmd[:2], ["nix", "eval"])
                    self.assertIn(".#lib.publicHostChecks", cmd)
                    self.assertIn("allow-import-from-derivation", cmd)
                else:
                    self.assertEqual(cmd, ["python3", "-B", "scripts/delivery.py", goal])

    def test_ci_commands_never_switch_or_build_a_system(self):
        for goal in ("check-all", "cost-report", "cost-gate", "scan-secrets"):
            self.make(goal, "install", fails=True)
            args = self.make(goal)
            self.assertNotIn("nixos-rebuild", args)
            self.assertNotIn("build", args)
            if goal == "check-all":
                self.assertIn("--offline", args)
                self.assertIn(".#lib.hostChecks", args)
            else:
                self.assertIn("scripts/ci_checks.py", args)

    def test_issue_queue_does_not_inherit_actions(self):
        self.make("issue-queue", "install", fails=True)
        self.assertEqual(self.make("issue-queue", PUBLISH="1", ACTION="blocked"),
                         ["python3", "-I", "-B", "scripts/issue_queue.py", "list"])

    def test_weekly_commands_are_isolated_read_only_entry_points(self):
        for goal in ("weekly", "weekly-verify"):
            self.make(goal, "install", fails=True)
            self.assertEqual(self.make(goal, CREATE="1", PUBLISH="1"),
                             ["python3", "-I", "-B", "scripts/weekly.py", goal])

    def test_rollout_requires_reviewed_paths_and_explicit_local_target(self):
        params = ("HOST=desktop", "TARGET=new", "RESTORE=old")
        self.make("rollout-test", HOST="desktop", TARGET="new", RESTORE="old", fails=True)
        self.make("rollout-test", *params[1:], fails=True)
        self.make("rollout-test", *params[:2], fails=True)
        self.make("rollout-test", "HOST=laptop", *params[1:], "ALLOW_HOST_MISMATCH=1", fails=True)
        for goal in ("rollout-plan", "rollout-test"):
            self.make(goal, *params, "test", fails=True)
            self.assertEqual(self.make(goal, *params), ["python3", "-I", "-B", "scripts/rollout.py", goal, "desktop"])

    def test_doctor_only_inspects_the_local_host(self):
        self.assertEqual(self.make("doctor"), ["python3", "-I", "-B", "scripts/doctor.py", "desktop"])
        self.assertEqual(self.make("doctor", TEST_HOSTNAME="laptop")[-1], "laptop")
        self.make("doctor", "HOST=laptop", "ALLOW_HOST_MISMATCH=1", fails=True)
        for goal in ("install", "deploy", "clean"):
            self.make("doctor", goal, fails=True)

    def test_mixed_overrides(self):
        command = self.make("deploy", "HOST=104-vps", HOST="laptop", BUILD_HOST="localhost")
        self.assertEqual(command, self.make("plan", HOST="104-vps"))
        command = self.make("test_deploy", "DEPLOY_HOST=user@alternate", HOST="vps",
                            BUILD_HOST="builder@other")
        self.assertIn("user@alternate", command)
        self.assertEqual(command[command.index("--build-host") + 1], "builder@other")

    def test_reject_known_conflicts_and_malformed_ssh_values(self):
        for dest in ("root@104-vps", "racknerd-vps", "root@RAKSMART-VPS.", "root@localhost",
                     "root@racknerd-vps-via-104", "root@2607:9d00:2000:307::45ce:7c0c",
                     "root@130.162.149.210", "-oProxyCommand", "foo' test", "foo bar"):
            with self.subTest(dest=dest):
                self.make("deploy", "HOST=laptop", DEPLOY_HOST=dest, fails=True)
        for laptop in ("laptop", "mylaptop", "192.168.1.7"):
            self.make("test_deploy", "DEPLOY_HOST=oscar@" + laptop, HOST="oracle-vps", fails=True)
            self.assertIn("oscar@" + laptop, self.make("plan", "DEPLOY_HOST=oscar@" + laptop, HOST="laptop"))
        for jump in ("104-vps-oscar", "oscar@100.81.103.90"):
            with self.subTest(jump=jump):
                self.make("plan", HOST="racknerd-vps", DEPLOY_HOST=jump, fails=True)
        self.make("plan", HOST="104-vps", BUILD_HOST="foo; exit", fails=True)

    def test_local_mapping_and_activation_guard(self):
        for goal in ("test", "install", "boot"):
            self.assertIn(".#laptop", self.make(goal, TEST_HOSTNAME="laptop"))
            self.assertIn(".#desktop", self.make(goal))
            self.make(goal, "HOST=laptop", fails=True)
            self.assertIn(".#laptop", self.make(goal, "HOST=laptop", "ALLOW_HOST_MISMATCH=1"))


if __name__ == "__main__":
    unittest.main()
