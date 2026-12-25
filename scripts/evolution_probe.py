"""Bounded, read-only Comin checks over existing authenticated desktop aliases."""
import json
from pathlib import Path
import re
import subprocess
import tempfile

import agent_release as release
from agent_scope import require

# Use the Python interpreter of the existing system service. Never evaluate the
# unit's arguments, candidate scripts, raw journals or SSH output as commands.
REMOTE = r"""
import json,os,subprocess,re,sys,hashlib
from pathlib import Path
def read(*cmd):
    return subprocess.run(cmd,capture_output=True,timeout=6,text=True,check=True).stdout.strip()
host=sys.argv[1]
assert host == os.uname().nodename
def unit(name):
    return read("systemctl","show",name,"-p","ActiveState","--value")
def path(p):
    return os.path.realpath(p) if os.path.exists(p) else ""
def digest(p):
    return hashlib.sha256(p.encode()).hexdigest() if p else ""
def check():
    raw=json.loads(read("comin","status","--json"))
    g=raw["builder"]["generation"]
    git=g["source"]["git"]
    fetched=raw["fetcher"]["git_repository_status"]["selected_commit_id"]
    deployed=raw["deployer"]["deployment"]
    live=path("/run/current-system")
    target=g.get("out_path")
    profile=path("/nix/var/nix/profiles/system-profiles/comin")
    selected=git["selected_commit_id"]
    boot=host=="laptop"
    staged=bool(boot and live and live!=target and live in (path("/run/booted-system"),path("/nix/var/nix/profiles/system")))
    matched=bool(live and live==target)
    base=dict(commit=selected,branch=git["selected_branch_name"]=="deploy/"+host,latest=fetched==selected,
              built=g["eval_status"]=="evaluated" and g["build_status"]=="built",
              deployed=deployed["status"]=="done" and raw["deployer"]["is_suspended"] is False,
              boot=not boot or (deployed.get("operation")=="boot" and
                   (deployed.get("generation") or {}).get("out_path")==target),
              current=matched,staged=staged,profile=bool(profile and profile==target),
              generation=digest(profile),live=digest(live))
    base["services"]=all(unit(n)=="active" for n in sys.argv[2:])
    result=read("systemctl","show","comin-acceptance.service","--value","-p","Result")
    stamp=int(read("systemctl","show","comin-acceptance.service","--value","-p","ExecMainExitTimestampMonotonic"))
    age=int(float(Path("/proc/uptime").read_text().split()[0])-stamp/1000000)
    # Bind the existing consecutive samples to this exact commit and timer cycle.
    lines=read("journalctl","--quiet","-b","-u","comin-acceptance.service","--since=-22min",
               "--grep=^(accepted|pending-boot|rejected) host=","-n","1","-o","cat","--no-pager")
    want=("pending-boot" if staged else "accepted")+" host="+host+" commit="+selected+" samples=2"
    base.update(age=age,fresh=stamp>0 and 0<=age<=1320, timer=unit("comin-acceptance.timer")=="active",
                accepted=result=="success" and lines==want,
                rejected=result=="exit-code" and lines.startswith("rejected host="+host+" checks="))
    base["monitorFailure"]=bool(base["rejected"] and lines=="rejected host="+host+" checks=monitor")
    return base
print(json.dumps(check()))
"""
# Fixed service subset supplements comin-acceptance's more detailed host-specific checks.
EXTRA = {"laptop": ["NetworkManager", "display-manager", "home-manager-oscar", "jellyfin", "samba-smbd"],
         "104-vps": ["relay-monitor", "systemd-networkd", "systemd-resolved"],
         "racknerd-vps": ["racknerd-monitor"], "oracle-vps": ["cf-relay-tunnel", "home-manager-oscar"]}
SSH = ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oUpdateHostKeys=no",
       "-oConnectTimeout=7", "-oClearAllForwardings=yes", "-oForwardAgent=no", "-oControlMaster=no",
       "-oControlPath=none", "-oPermitLocalCommand=no", "-oForwardX11=no", "-oRemoteCommand=none"]


def request(host, folder):
    import inventory
    require(host in release.MANAGED)
    args = SSH.copy()
    if host == "oracle-vps":
        # Only an already trusted installed revision supplies the pinned public host key.
        pinned = Path(__file__).resolve().parents[1] / "revision"
        sha = pinned.read_text().strip() if pinned.is_file() else "HEAD"
        require(sha == "HEAD" or release.SHA.fullmatch(sha))
        public = subprocess.run(["git", "show", sha + ":hosts/oracle-vps/secrets/secrets.nix"],
                                check=True, capture_output=True, timeout=10, text=True).stdout
        key, = re.findall(r'(?m)^\s*oracleVps = "(ssh-ed25519 [A-Za-z0-9+/=]+)(?: [^"]*)?";', public)
        known = folder / "known"
        known.write_text(host + " " + key + "\n")
        args += ["-oHostKeyAlias=" + host, "-oUserKnownHostsFile=" + str(known)]
    elif host == "laptop":
        args += ["-oHostKeyAlias=192.168.1.7", "-oProxyCommand=/run/current-system/sw/bin/tailscale nc laptop %p",
                 "-l", "oscar"]
    units = ["sshd", "firewall", "comin", *inventory.load()[host]["criticalServices"], *EXTRA[host]]
    require(all(re.fullmatch("[a-zA-Z0-9@_.-]+", s) for s in units))
    command = r"""set -eu
test "$(cat /proc/sys/kernel/hostname)" = HOST || exit 11
py=$(systemctl show comin-acceptance.service -p ExecStart --value | grep -Eo '/nix/store/[a-z0-9]{32}-python[0-9.-]+/bin/python3[.0-9]*' | head -1)
test -n "$py" || exit 12
exec "$py" -IB - HOST UNITS""".replace("HOST", host).replace("UNITS", " ".join(units))
    return args + [host, command]


def probe(host):
    try:
        with tempfile.TemporaryDirectory() as folder:
            p = subprocess.run(request(host, Path(folder)), input=REMOTE, timeout=32, text=True,
                               capture_output=True)
        if p.returncode:
            return {"state": "identity" if p.returncode == 11 or "Host key verification failed" in p.stderr
                    else "unavailable", "code": p.returncode}
        return validate(json.loads(p.stdout))
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return {"state": "unavailable"}


def validate(row):
    flags = {"branch", "latest", "built", "deployed", "boot", "profile", "services", "fresh", "timer", "accepted"}
    require(release.SHA.fullmatch(row["commit"]) and
            all(type(row[f]) is bool for f in flags | {"staged", "current", "monitorFailure", "rejected"}))
    require(all(re.fullmatch("[0-9a-f]{64}", row[f]) for f in ("generation", "live")))
    require(not row["staged"] or not row["current"])
    if row["profile"]:
        require(row["current"] == (row["generation"] == row["live"]))
    require(type(row["age"]) is int)
    missing = sorted(f for f in flags if not row[f])
    if not row["staged"] and not row["current"]:
        missing.append("current")
    state = "unhealthy" if missing or row["rejected"] else "pending-boot" if row["staged"] else "healthy"
    return dict(state=state, commit=row["commit"], generation=row["generation"], live=row["live"],
                failed=missing, age=row['age'], monitorFailure=row["monitorFailure"] and row["rejected"])


def inspect(host, expected):
    result = probe(host)
    if result.get("commit") and result["commit"] != expected:
        result["state"] = "stale"
    if result["state"] == "pending-boot" and host != "laptop":
        result["state"] = "unhealthy"
    return result
