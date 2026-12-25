"""Controller-side evidence for owner-delegated L1–L4 changes."""
import json
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_release as release
import agent_scope as scope
import ci_checks
from agent_scope import require


# Evaluate a second view of authority-sensitive options, independent of the
# path classifier. Only opaque digests leave the evaluator.
TRUST = r"""
systems: builtins.mapAttrs (_: system:
  let
    c = system.config;
    users = builtins.mapAttrs (_: user: {
      inherit (user) uid group extraGroups isNormalUser isSystemUser;
      authorized = user.openssh.authorizedKeys.keys;
    }) c.users.users;
    groups = builtins.mapAttrs (_: g: { inherit (g) gid members; }) c.users.groups;
    storage = builtins.mapAttrs (_: f: { inherit (f) device fsType options; }) c.fileSystems;
    nix = c.nix.settings;
    ssh = c.services.openssh;
    fw = c.networking.firewall;
  in { path = c.system.build.toplevel.outPath;
       drv = c.system.build.toplevel.drvPath;
       trust = builtins.hashString "sha256" (builtins.toJSON {
    inherit users groups storage;
    sudo = { inherit (c.security.sudo) enable wheelNeedsPassword extraRules extraConfig; };
    nixTrust = { inherit (nix) trusted-users trusted-public-keys substituters;
                 allowed = nix.allowed-users or null; };
    sshTrust = { inherit (ssh) enable ports;
                 root = ssh.settings.PermitRootLogin or null;
                 passwords = ssh.settings.PasswordAuthentication or null;
                 keyboard = ssh.settings.KbdInteractiveAuthentication or null; };
    firewall = { inherit (fw) enable trustedInterfaces allowedTCPPorts allowedUDPPorts; };
    polkit = { inherit (c.security.polkit) enable extraConfig; };
  }); }) systems
"""

def view(sha):
    require(re.fullmatch("[0-9a-f]{40}", sha))
    source = "git+" + Path.cwd().as_uri() + "?rev=" + sha + "&allRefs=1#nixosConfigurations"
    p = subprocess.run(["nix", "eval", "--offline", "--no-update-lock-file", "--option",
                        "allow-import-from-derivation", "false", "--json", source, "--apply", TRUST],
                       check=True, timeout=420, capture_output=True)
    data = json.loads(p.stdout)
    require(data.keys() == release.CACHE | {"laptop", "desktop"})
    for h in data.values():
        require(re.fullmatch("[0-9a-f]{64}", h["trust"]) and h["drv"].startswith("/nix/store/")
                and h["drv"].endswith(".drv") and h["path"].startswith("/nix/store/"))
    return data


def evidence(s, hosts):
    before, after = hosts(s["base"]), hosts(s["head"])
    require(before.keys() == after.keys() == release.CACHE | {"laptop", "desktop"})
    require(all(before[h]["checks"] == after[h]["checks"] for h in before))
    changed = sorted(h for h in before if before[h]["drv"] != after[h]["drv"])
    if s.get("files") and any(scope.EXAMPLE.fullmatch(p) for p in scope.paths(s["files"])):
        require(not changed)
    old, new = view(s["base"]), view(s["head"])
    for host in before:
        require(old[host]["drv"] == before[host]["drv"] and new[host]["drv"] == after[host]["drv"])
        require(old[host]["trust"] == new[host]["trust"])
    for host in changed:
        left, right = ({"outPath": v[host]["path"], "drvPath": v[host]["drv"]} for v in (old, new))
        _, warnings, allowed = ci_checks.preview(host, left, right)
        require(allowed and not warnings)
    allowed = set(s["grant"].get("hosts", []))
    if "vps" in allowed:
        allowed.update(release.CACHE)
    require(not allowed or set(changed) <= allowed)
    return dict(scope=scope.BOUNDARY, task=s["grant"]["task"], hostsChecked=len(before),
                changed=changed, equal=not changed, costOK=True, trustOK=True)


def check(s):
    require(s["class"] in scope.TIERS and s["class"] == scope.classify(s["files"]))
    files, rows = scope.inspect(Path.cwd(), s["base"], s["head"])
    require(files == scope.paths(s["files"]))
    return rows


def report(s, hosts, assess):
    result = dict(number=s["number"], **{"class":s["class"]}, equal=False, once=False, ci=s["ci"],
                  wouldMerge=False, verdict="HUMAN_REQUIRED", reason="scope", row=0)
    try:
        rows = check(s)
        require(s["ci"] in ("passed", "failed"))
        decision = assess(rows)
        require(decision["risk"] in scope.TIERS and decision["verdict"] in ("PASS", "CHANGES_REQUESTED",
                                                                            "BLOCKED", "HUMAN_REQUIRED"))
        result.update(decision)
        if decision["row"]:
            result["line"] = rows[decision["row"]-1][1]
        if s["ci"] != "passed" and decision["verdict"] != "CHANGES_REQUESTED":
            result.update(verdict="BLOCKED", reason="tests")
        elif decision["verdict"] == "PASS":
            result.update(verdict="BLOCKED", reason="cost")
            result.update(evidence(s, hosts))
            result.update(verdict="PASS", reason="clear", wouldMerge=True)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError):
        result.update(verdict="HUMAN_REQUIRED", reason="policy", wouldMerge=False)
    return result


def targets(s, report, refs, hosts):
    if s["class"] not in scope.TIERS:
        return []
    result = sorted(set(report["changed"]) & (release.CACHE | {release.BOOT}))
    # Never publish a previous isolated system change as a side effect of this PR.
    prior = {}
    for host in set(result) & release.MANAGED:
        previous = refs[release.ref(host)]
        if previous == s["base"]:
            continue
        for rev in (previous, s["base"]):
            if rev not in prior:
                prior[rev] = hosts(rev)
        require(prior[previous][host]["drv"] == prior[s["base"]][host]["drv"])
    return result


if __name__ == "__main__":
    # The daily developer runs this installed copy from its registered worktree
    # before pushing. Never run the proposed checkout's copy as a gate.
    try:
        import issue_queue as q
        import maintenance_gate as gate
        import review_runner as runner
        require(len(sys.argv) == 4 and q.autonomous())
        base, head, task = sys.argv[1:]
        item, _ = q.actionable(task)
        require(runner.git("rev-parse", "HEAD") == head and runner.git("rev-parse", "origin/master") == base
                and runner.git("branch", "--show-current") == "codex/" + task
                and not runner.git("status", "--porcelain") and
                Path(__file__).resolve() == gate.STATE / "runtime/scripts/autonomy.py")
        paths, rows = scope.inspect(Path.cwd(), base, head)
        checked = evidence(dict(base=base, head=head, grant=item,
                                files=[{"filename": p, "status": "modified"} for p in paths]), runner.hosts)
        require(q.autonomous() and q.actionable(task)[0] == item)
        print(json.dumps({"level": max(scope.level(p) for p in paths),
                          "files": len(paths), "rows": len(rows), "changed": checked["changed"], "write": False}))
    except Exception:
        sys.exit("Manual L5 or incomplete evidence. Do not publish.")
