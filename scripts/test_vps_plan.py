"""Exercise the workflow's plan without fetching or pushing Git refs."""

import subprocess
import unittest
from unittest.mock import patch

import vps_plan as plan


class DeploymentPlanTests(unittest.TestCase):
    def select(self, *paths):
        with patch.object(plan, "changes", return_value=paths):
            return plan.select("1" * 40)

    def test_local_and_documentation_changes(self):
        self.assertEqual(self.select("config/emacs/emacs.org", "config/wallpapers/photo.jpg",
                                     "hosts/desktop/configuration.nix", "config/hyprland.nix",
                                     "config/chromium.nix", "config/fcitx.nix", "config/mpv.nix",
                                     "config/firefox.nix", "scripts/ci_checks.py", "scripts/delivery.py",
                                     "scripts/rollout.py", "scripts/rollout-worker.sh",
                                     ".github/pull_request_template.md",
                                     "config/honk/dns.dae", "config/honk/routing.dae", "scripts/honk_rules.py",
                                     "docs/overview.org", "hosts/104-vps/README.md",
                                     "hosts/laptop/home.nix", "Readme.org"), [])

    def test_maintenance_only_push(self):
        self.assertEqual(self.select(
            "agents.org", "docs/continuous-improvement.org", "scripts/delivery.py",
            "scripts/evolution.py", "scripts/evolution_signals.py", "scripts/issue_comments.py",
            "scripts/issue_queue.py", "scripts/issue_worker.py", "scripts/maintenance_gate.py",
            "scripts/test_evolution.py",
        ), [])

    def test_acceptance_sources_follow_managed_hosts(self):
        for path in ("scripts/doctor.py", "scripts/comin_accept.py", "system/comin-acceptance.nix"):
            self.assertEqual(set(self.select(path)), {"104-vps", "oracle-vps", "racknerd-vps"})
            self.assertEqual(self.select("scripts/issue_queue.py", path), self.select(path))

    def test_owner_and_shared_home(self):
        self.assertEqual(self.select("hosts/104-vps/configuration.nix", "docs/file"), ["104-vps"])
        self.assertEqual(self.select("hosts/vps/home.nix"), ["vps", "oracle-vps"])
        self.assertEqual(self.select("hosts/vps/configuration.nix"), ["vps"])

    def test_unknown_or_shared_changes_build_all(self):
        for path in ("flake.nix", "flake.lock", "system/system.nix", "config/git.nix",
                     ".github/workflows/ci.yml", "new-module.nix", "hosts/unknown/config.nix",
                     "config/new-module.nix", "scripts/test_shared.nix", "scripts/inventory.py",
                     "scripts/vps_plan.py", "scripts/issue_other.py", "scripts/evolution_extra.py",
                     "scripts/maintenance_gate.py.bak"):
            with self.subTest(path=path):
                self.assertEqual(self.select("Readme.org", path), list(plan.HOSTS))

    def test_stale_deployment_is_not_hidden_by_a_newer_maintenance_push(self):
        latest = ["Readme.org", "scripts/issue_worker.py"]

        def paths(base):
            if base == "refs/remotes/origin/deploy/racknerd-vps":
                return latest + ["system/system.nix"]
            return latest

        with patch.object(plan, "changes", side_effect=paths):
            self.assertEqual(plan.select("a" * 40), ["racknerd-vps"])

    def test_manual_or_missing_base(self):
        with patch.object(plan, "changes", return_value=None):
            for before in ("", "0" * 40, "2" * 40):
                self.assertEqual(plan.select(before), list(plan.HOSTS))

    def test_renames_report_both_paths_even_with_newlines(self):
        data = b"docs/a\nb.org\0hosts/oracle-vps/home.nix\0"
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, data)) as run:
            paths = plan.changes("base")
            self.assertIn("--no-renames", run.call_args.args[0])
            self.assertIn("-z", run.call_args.args[0])
            self.assertEqual(self.select(*paths), ["oracle-vps"])
