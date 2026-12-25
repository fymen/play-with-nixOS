"""Inventory, impact and preview contracts. No network, git writes or real builds."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

import inventory
import maintenance as m
import vps_plan


class InventoryTests(unittest.TestCase):
    def test_generated_makefile_matches_inventory(self):
        self.assertEqual(inventory.makefile(inventory.load()),
                         (inventory.DIRECTORY / "hosts.mk").read_text())

    def test_branch_publication_and_activation_are_distinct(self):
        hosts = inventory.load()
        self.assertEqual(vps_plan.HOSTS, ("vps", "oracle-vps", "racknerd-vps", "104-vps"))
        self.assertIn("104-vps", vps_plan.DEPLOY)
        self.assertEqual(
            {name for name, host in hosts.items() if host["useComin"]},
            {"laptop", "oracle-vps", "racknerd-vps", "104-vps"},
        )
        self.assertNotIn("vps", vps_plan.DEPLOY)
        self.assertFalse(hosts["laptop"]["useStylix"])

    def test_reject_ambiguous_and_invalid_inventory(self):
        for fields in ({"aliases": ["desktop"]}, {"useAgenix": "true"},
                       {"deployTarget": "root@desktop"}, {"useComin": False},
                       {"ci": "publish"}, {"ci": "cache"}, {"allowSystemSubstitutes": True},
                       {"aliases": ["unsafe$(bad)"]}):
            hosts = deepcopy(vps_plan.SYSTEMS)
            hosts["laptop"].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                inventory.validate(hosts)
        with self.assertRaises(ValueError):
            inventory.unique_keys([("a", {}), ("a", {})])


class MaintenanceTests(unittest.TestCase):
    def test_known_and_unknown_dependencies(self):
        for path, names in (
            ("hosts/vps/home.nix", {"vps", "oracle-vps"}),
            ("hosts/oracle-vps/secrets/tsubasa.age", {"oracle-vps", "desktop"}),
            ("hosts/racknerd-vps/cloudflare.json", {"racknerd-vps", "desktop"}),
            ("hosts/laptop/media.nix", {"laptop"}),
            ("scripts/laptop-media.sh", {"laptop"}),
            ("scripts/doctor.py", set(vps_plan.DEPLOY) | {"laptop"}),
            ("scripts/comin_accept.py", set(vps_plan.DEPLOY) | {"laptop"}),
            ("scripts/ci_checks.py", set()),
            ("checks/themes.nix", {"desktop"}),
            ("checks/hosts.nix", set(vps_plan.SYSTEMS)),
            ("scripts/tailscale_exit_failover.py", {"laptop"}),
            ("config/themes/home.nix", {"desktop"}),
            ("config/git.nix", {"desktop", "laptop", "vps", "oracle-vps"}),
            ("docs/architecture.org", set()), ("scripts/test_x.py", set()),
            ("scripts/rollout.py", set()), ("scripts/rollout-worker.sh", set()),
            ("unknown.nix", set(vps_plan.SYSTEMS)), ("flake.lock", set(vps_plan.SYSTEMS))
        ):
            with self.subTest(path=path):
                self.assertEqual(m.affected(path, vps_plan.SYSTEMS), names)

    def test_impact_includes_untracked_and_both_sides_of_renames(self):
        with patch.object(m, "git_paths", side_effect=[
            ["docs/a\nb.org", "hosts/laptop/home.nix"], ["config/themes/new.nix"]
        ]) as paths:
            result = m.impact(vps_plan.SYSTEMS)
        self.assertEqual(result["affected"], ["desktop", "laptop"])
        self.assertIn("HEAD", paths.call_args_list[0].args)
        self.assertIn("--no-renames", paths.call_args_list[0].args)
        self.assertIn("--others", paths.call_args_list[1].args)

    def test_cost_distinguishes_build_fetch_and_missing_data(self):
        output = ("this derivation will be built:\n  /nix/store/abc-emacs-31.drv\n"
                  "these 2 paths will be fetched (3.5 MiB download, 8 MiB unpacked):\n"
                  "  /nix/store/x-foo\n  /nix/store/y-bar\n")
        plan = m.parse_plan(output)
        self.assertEqual(plan["buildCount"], 1)
        self.assertEqual(plan["fetchCount"], 2)
        self.assertEqual(plan["download"], "3.5 MiB")
        self.assertEqual(plan["heavyCandidates"], ["abc-emacs-31.drv"])
        self.assertEqual(m.parse_plan("")["buildCount"], 0)
        with self.assertRaises(ValueError):
            m.parse_plan(output.replace("these 2", "these 3"))

    def test_cost_never_builds_even_with_cache_queries(self):
        for cache in (True, False):
            with patch.object(m, "run", return_value=subprocess.CompletedProcess([], 0, b"", b"")) as run:
                m.cost("desktop", cache)
            args = run.call_args.args[0]
            for flag in ("--dry-run", "--no-link", "--no-update-lock-file"):
                self.assertIn(flag, args)
            self.assertEqual(args[args.index("allow-import-from-derivation") + 1], "false")
            self.assertEqual("--offline" in args, not cache)

    def test_verify_runs_scoped_host_checks_without_building(self):
        output = StringIO()
        payload = b'{"drv": "/nix/store/demo.drv", "checks": ["ssh", "media"]}'
        with patch.dict(os.environ, MAINT_FORMAT="json"), patch.object(
            sys, "argv", ["maintenance", "verify", "laptop"]
        ), patch.object(m, "lint", return_value={}), patch.object(
            m, "unit", return_value=1
        ), patch.object(m, "run", return_value=subprocess.CompletedProcess([], 0, payload)) as run, \
                redirect_stdout(output):
            self.assertEqual(m.main(), 0)
        command = run.call_args.args[0]
        self.assertEqual(command[:3], ["nix", "eval", "--offline"])
        self.assertEqual(command[-1], ".#lib.hostChecks.laptop")
        self.assertEqual(command[command.index("allow-import-from-derivation") + 1], "false")
        result = json.loads(output.getvalue())
        self.assertEqual(result["hostChecks"], ["ssh", "media"])
        self.assertEqual(result["evaluationResult"], "/nix/store/demo.drv")
        self.assertEqual(result["activation"], "not_run")

    def test_verify_stops_on_failure_and_keeps_json_clean(self):
        output = StringIO()
        with patch.dict(os.environ, MAINT_FORMAT="json"), patch.object(
            sys, "argv", ["maintenance", "verify", "desktop"]
        ), patch.object(m, "lint", return_value={}), patch.object(
            m, "unit", side_effect=RuntimeError("mock failure")
        ), patch.object(m, "evaluate") as evaluate, redirect_stdout(output):
            self.assertEqual(m.main(), 1)
        evaluate.assert_not_called()
        result = json.loads(output.getvalue())
        self.assertEqual(result["unit"], "failed")
        for stage in ("evaluation", "integration", "build", "activation"):
            self.assertEqual(result[stage], "not_run")
