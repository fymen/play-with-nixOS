"""Exercise the firewall hook with fake NetworkManager and iptables commands."""
import hashlib
from pathlib import Path
import subprocess
import unittest


SCRIPT = Path(__file__).with_name("laptop-media.sh")
PROFILE = "11111111-2222-3333-4444-555555555555"
DIGEST = hashlib.sha256(PROFILE.encode()).hexdigest()
STUBS = r"""
nmcli() {
  case "$4" in
    GENERAL.CON-UUID) [[ -n $profile ]] || return 1; echo "$profile" ;;
    802-11-wireless-security.key-mgmt) echo "$auth" ;;
    *) return 2 ;;
  esac
}
iptables() { echo "$*"; }
profile=$1
auth=$2
script=$3
shift 3
source "$script"
"""


class MediaTests(unittest.TestCase):
    def hook(self, action="up", profile=PROFILE, auth="sae", interface="wlp1s0"):
        result = subprocess.run(
            ["bash", "-c", STUBS, "mock", profile, auth, SCRIPT, DIGEST, interface, action],
            check=True, capture_output=True, text=True, timeout=5,
        )
        return result.stdout

    def test_reopen_only_for_encrypted_home_profile(self):
        for action in ("up", "reload", "dhcp4-change", "reapply"):
            log = self.hook(action)
            self.assertLess(log.index("-D nixos-fw"), log.index("-I nixos-fw"))
            self.assertIn("-i wlp1s0 -s 192.168.1.0/24 -p tcp -m multiport --dports 445,8096", log)

    def test_revoke_on_disconnect_roam_failure_or_untrusted_profile(self):
        for options in ({"action": "pre-up"}, {"action": "down"}, {"action": "pre-down"},
                        {"profile": ""}, {"auth": "none"}, {"profile": "0" * 36}):
            log = self.hook(**options)
            self.assertIn("-D nixos-fw", log)
            self.assertNotIn("-I nixos-fw", log)
        self.assertEqual(self.hook(interface="tailscale0"), "")
