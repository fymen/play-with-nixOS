"""Temporarily deselect an unreachable desktop exit node on the laptop."""

import json
import subprocess
import time


DESKTOP = "100.120.123.64"
NODE_ID = "nVxSyh24gR11CNTRL"
WAIT_SECONDS = {"direct": 60, "desktop": 30}


def tailscale(*args):
    return subprocess.run(
        ["tailscale", *args], capture_output=True, text=True, timeout=5
    )


def read_json(*args):
    result = tailscale(*args)
    result.check_returncode()
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def reachable(status):
    peers = status.get("Peer")
    if not isinstance(peers, dict):
        return None
    peer = next((p for p in peers.values() if isinstance(p, dict) and p.get("ID") == NODE_ID), None)
    if not peer or not isinstance(peer.get("TailscaleIPs"), list) or DESKTOP not in peer["TailscaleIPs"]:
        return None
    if peer.get("ExitNodeOption") is False:
        return False
    if peer.get("ExitNodeOption") is not True:
        return None
    ping = tailscale("ping", "--tsmp", "--c=1", "--timeout=3s", DESKTOP)
    if ping.returncode == 0:
        return True
    # Only a confirmed TSMP timeout counts as an outage. CLI failures and
    # unrecognized output interrupt the timer rather than changing the route.
    if ping.returncode == 1 and f'ping "{DESKTOP}" timed out' in (ping.stdout or "").splitlines():
        return False
    return None


class Failover:
    def __init__(self):
        # Direct access on startup may be intentional. Only undo our own fallback.
        self.fell_back = False
        self.restore_lan = False
        self.pending = None
        self.since = 0

    def allowed_target(self):
        prefs = read_json("debug", "prefs")
        if "ExitNodeID" not in prefs and "ExitNodeIP" not in prefs:
            raise ValueError("Missing exit node preferences")
        selected = prefs.get("ExitNodeID") or prefs.get("ExitNodeIP")
        if selected:
            self.fell_back = False
            self.restore_lan = prefs.get("ExitNodeAllowLANAccess") is True
            return "direct" if selected in (NODE_ID, DESKTOP) else None
        return "desktop" if self.fell_back else None

    def probe(self):
        status = read_json("status", "--json")
        if status.get("BackendState") != "Running":
            return None
        target = self.allowed_target()
        if not target:
            return None
        online = reachable(status)
        if online is None:
            return None
        desired = "desktop" if online else "direct"
        return desired if desired == target else None

    def check(self):
        try:
            action = self.probe()
            now = time.monotonic()
            if action != self.pending:
                self.pending = action
                self.since = now
                if action:
                    print("Waiting to switch to", action)
            if not action or now - self.since < WAIT_SECONDS[action]:
                return

            # A user may have changed exit nodes during the TSMP probe.
            self.pending = None
            if self.allowed_target() != action:
                return
            if action == "direct":
                args = ["--exit-node=", "--exit-node-allow-lan-access=false"]
            else:
                lan = "true" if self.restore_lan else "false"
                args = ["--exit-node=" + DESKTOP, "--exit-node-allow-lan-access=" + lan]
            tailscale("set", *args).check_returncode()
            self.fell_back = action == "direct"
            print("Switched to", action)
        except (subprocess.SubprocessError, ValueError, OSError) as exc:
            # A local daemon error is not evidence that desktop is down.
            self.pending = None
            print("Tailscale check or switch failed:", type(exc).__name__)


def main():
    failover = Failover()
    while True:
        start = time.monotonic()
        failover.check()
        time.sleep(max(1, 5 - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
