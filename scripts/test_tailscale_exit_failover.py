"""Exercise the laptop service with a simulated Tailscale CLI and monotonic clock."""

import json
import subprocess
import unittest
from unittest.mock import patch

import tailscale_exit_failover as exit_node


DIRECT = ["--exit-node=", "--exit-node-allow-lan-access=false"]
DESKTOP = ["--exit-node=" + exit_node.DESKTOP, "--exit-node-allow-lan-access=true"]


class FailoverTests(unittest.TestCase):
    def setUp(self):
        self.service = exit_node.Failover()
        self.clock = self.enterContext(patch.object(exit_node, "time"))
        self.run_cli = self.enterContext(patch.object(subprocess, "run", side_effect=self.cli))
        self.enterContext(patch("builtins.print"))
        self.peer = {"ID": exit_node.NODE_ID, "TailscaleIPs": [exit_node.DESKTOP],
                     "ExitNodeOption": True}
        self.status = {"BackendState": "Running", "Peer": {"key": self.peer}}
        self.prefs = {"ExitNodeID": exit_node.NODE_ID, "ExitNodeAllowLANAccess": True}
        self.online = False
        self.fail_set = False
        self.switches = []

    def cli(self, cmd, *, capture_output, text, timeout):
        self.assertEqual((cmd[0], capture_output, text, timeout), ("tailscale", True, True, 5))
        if cmd[1:] == ["status", "--json"]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.status))
        if cmd[1:] == ["debug", "prefs"]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.prefs))
        if cmd[1:] == ["ping", "--tsmp", "--c=1", "--timeout=3s", exit_node.DESKTOP]:
            return subprocess.CompletedProcess(cmd, int(not self.online),
                                               "" if self.online else f'ping "{exit_node.DESKTOP}" timed out\n')
        if cmd[1] == "set":
            self.switches.append(cmd[2:])
            if not self.fail_set:
                self.prefs = {"ExitNodeIP": cmd[2].split("=", 1)[1]}
            return subprocess.CompletedProcess(cmd, int(self.fail_set))
        self.fail(f"Unexpected command: {cmd}")

    def check(self, *times):
        for now in times:
            self.clock.monotonic.return_value = now
            self.service.check()

    def test_switches_only_at_full_failure_and_recovery_thresholds(self):
        self.check(0, 59)
        self.assertEqual(self.switches, [])
        self.check(60)
        self.online = True
        self.check(65, 94)
        self.assertEqual(self.switches, [DIRECT])
        self.check(95, 100, 160)
        self.assertEqual(self.switches, [DIRECT, DESKTOP])

    def test_manual_direct_and_unrelated_exit_are_preserved(self):
        self.online = True
        self.prefs = {"ExitNodeID": "", "ExitNodeIP": ""}
        self.check(0, 60)
        self.prefs = {"ExitNodeID": "other"}
        self.online = False
        self.check(65, 125)
        self.assertEqual(self.switches, [])

    def test_manual_selection_cancels_automatic_restore(self):
        self.check(0, 60)
        self.online = True
        self.check(65)
        self.prefs = {"ExitNodeIP": "100.64.0.1"}
        self.check(95)
        self.prefs = {"ExitNodeIP": ""}
        self.check(100, 130)
        self.assertEqual(self.switches, [DIRECT])

    def test_change_during_ping_is_rechecked_before_writing(self):
        self.check(0)
        with patch.object(exit_node, "reachable", return_value=False), patch.object(
            exit_node, "read_json", side_effect=[self.status, self.prefs, {"ExitNodeID": "other"}]
        ):
            self.check(60)
        self.assertEqual(self.switches, [])

    def test_restart_does_not_claim_an_existing_direct_connection(self):
        self.check(0, 60)
        self.service = exit_node.Failover()
        self.online = True
        self.check(65, 95)
        self.assertEqual(self.switches, [DIRECT])

    def test_consecutive_failures_required_even_when_selected_by_ip(self):
        self.prefs = {"ExitNodeIP": exit_node.DESKTOP}
        self.check(0, 50)
        self.online = True
        self.check(55)
        self.peer["ExitNodeOption"] = False
        self.check(60, 119)
        self.assertEqual(self.switches, [])
        self.check(120)
        self.assertEqual(self.switches, [DIRECT])

    def test_daemon_errors_reset_the_countdown(self):
        self.check(0)
        self.status["BackendState"] = "Stopped"
        self.check(60)
        self.status["BackendState"] = "Running"
        self.check(65)
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("tailscale", 5)):
            self.check(125)
        self.check(130)
        self.prefs = None
        self.check(190)
        self.prefs = {"ExitNodeID": exit_node.NODE_ID}
        self.check(195, 254)
        self.assertEqual(self.switches, [])
        self.check(255)
        self.assertEqual(self.switches, [DIRECT])

    def test_failed_deselection_does_not_authorize_recovery(self):
        self.fail_set = True
        self.check(0, 60)
        self.fail_set = False
        self.prefs = {"ExitNodeID": ""}
        self.online = True
        self.check(65, 95)
        self.assertEqual(self.switches, [DIRECT])

    def test_failed_restore_waits_for_another_stable_interval(self):
        self.check(0, 60)
        self.online = True
        self.fail_set = True
        self.check(65, 95)
        self.fail_set = False
        self.check(100, 129)
        self.assertEqual(self.switches, [DIRECT, DESKTOP])
        self.check(130)
        self.assertEqual(self.switches, [DIRECT, DESKTOP, DESKTOP])

    def test_uncertain_probes_never_trigger_direct(self):
        for result in (subprocess.CompletedProcess([], 2, "", "invalid flag"),
                       subprocess.CompletedProcess([], 1, "", "daemon unavailable")):
            self.check(0)
            self.run_cli.side_effect = lambda cmd, **kw: result if cmd[1] == "ping" else self.cli(cmd, **kw)
            self.check(60, 120)
            self.run_cli.side_effect = self.cli
            self.assertEqual(self.switches, [])
        self.status["Peer"] = {}
        self.check(125, 190)
        self.assertEqual(self.switches, [])

    def test_restores_original_lan_access_without_guessing_true(self):
        for access in (False, True, None):
            self.service = exit_node.Failover()
            self.prefs = {"ExitNodeID": exit_node.NODE_ID}
            if access is not None:
                self.prefs["ExitNodeAllowLANAccess"] = access
            self.switches.clear()
            self.online = False
            self.check(0, 60)
            self.online = True
            self.check(65, 95)
            restored = "--exit-node-allow-lan-access=" + ("true" if access else "false")
            self.assertEqual(self.switches, [DIRECT, [DESKTOP[0], restored]])


if __name__ == "__main__":
    unittest.main()
