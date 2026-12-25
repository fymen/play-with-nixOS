"""Bounded observations. Public proposals never include raw upstream or local text."""
import ast
from collections import Counter
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import subprocess

import issue_queue as q
import maintenance_gate as gate
import vps_plan

REPO = "repos/" + q.REPO
VERSION = re.compile(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}")
RELEASES = {
    "hyprland": ("hyprwm/Hyprland", "v"),
    "codex-bin": ("openai/codex", "rust-v"),
    "ghostel": ("dakra/ghostel", "v"),
    "douyin-data-review": ("ZhangYukwiver/DouyinDataReview", "v"),
    "v2raya": ("v2rayA/v2rayA", "v"),
}
TOPICS = {"hdr": r"\b(?:hdr|sdr|color management)\b",
          "xwayland": r"\bxwayland\b", "workspace": r"\bworkspaces?\b",
          "input": r"\b(?:input|keybinds?)\b"}
ERRORS = (OSError, RuntimeError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError)


def command(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=90, check=True).stdout.strip()


def stamp(text):
    result = datetime.fromisoformat(text)
    if result.tzinfo is None:
        raise ValueError("missing timezone")
    return result.astimezone(gate.ZONE)


def versions():
    data = command("nix", "eval", "--offline", "--no-update-lock-file",
                   "--option", "allow-import-from-derivation", "false", "--json",
                   ".#nixosConfigurations", "--apply", """hosts: let
  count = f: builtins.length (builtins.filter (s: f s.config.services) (builtins.attrValues hosts));
  desktop = hosts.desktop.config;
in {
  hyprland = desktop.programs.hyprland.package.version;
  nix = desktop.nix.package.version;
  enabled = {
    redis = count (s: builtins.any (x: x.enable or false) (builtins.attrValues (s.redis.servers or {})));
    nginx = count (s: s.nginx.enable or false);
    writefreely = count (s: s.writefreely.enable or false);
    discourse = count (s: s.discourse.enable or false);
    openssh = count (s: s.openssh.enable or false);
    postgresql = count (s: s.postgresql.enable or false);
  };
}""")
    result = json.loads(data)
    enabled = result.pop("enabled")
    if not all(type(n) is int and 0 <= n <= len(vps_plan.SYSTEMS) for n in enabled.values()):
        raise ValueError("unexpected counts")
    if set(result) != {"hyprland", "nix"} or not all(VERSION.fullmatch(v) for v in result.values()):
        raise ValueError("unexpected versions")
    return {**result, "enabled": enabled}


def release(package, local):
    upstream, prefix = RELEASES[package]
    if package != "hyprland":
        source = Path("packages", package + ".nix").read_text()
        local = re.search(r'(?m)^\s*version = "([0-9.]+)";', source)[1]
    row = q.api("repos/" + upstream + "/releases/latest")
    tag = row["tag_name"]
    latest = tag.removeprefix(prefix)
    if (row["draft"] or row["prerelease"] or not tag.startswith(prefix)
            or not VERSION.fullmatch(latest) or not VERSION.fullmatch(local)):
        raise ValueError("unsupported release")
    result = {"locked": local, "latest": latest,
              "newer": tuple(map(int, latest.split("."))) > tuple(map(int, local.split(".")))}
    if package == "hyprland":
        cfg = Path("config/hyprland.nix").read_text().lower()
        result["topics"] = [name for name, pattern in TOPICS.items()
                            if name in cfg and re.search(pattern, row["body"] or "", re.I)]
    return result


def advisories(project, now, local):
    # No package names, descriptions or host details leave this process.
    rows = q.api(f"repos/NixOS/{project}/security-advisories?state=published&per_page=100&sort=updated&direction=desc")
    cutoff = now - timedelta(days=30)
    if not isinstance(rows, list) or (len(rows) >= 100 and stamp(rows[-1]["updated_at"]) >= cutoff):
        raise ValueError("incomplete advisory window")
    lock = json.loads(Path("flake.lock").read_text())["nodes"]
    pin = lock[lock["root"]["inputs"]["nixpkgs"]]
    branch = pin["original"]["ref"].removeprefix("nixos-")
    rev = pin["locked"]["rev"]
    if not re.fullmatch(r"\d\d\.\d\d", branch) or not re.fullmatch("[a-f0-9]{40}", rev):
        raise ValueError("unexpected lock")
    results = {}
    for row in rows:
        if stamp(row["updated_at"]) < cutoff or row.get("withdrawn_at"):
            continue
        ident = row["ghsa_id"]
        if not re.fullmatch(r"GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}", ident):
            raise ValueError("invalid advisory")
        severity = row["severity"] if row["severity"] in ("critical", "high", "medium", "low") else "unknown"
        signal = {"severity": severity, "fix": "unknown"}
        results[ident] = signal
        if project != "nixpkgs":
            continue
        names = {item["package"]["name"].removeprefix("services.").removeprefix("nixos/")
                 for item in row.get("vulnerabilities") or []}
        counts = [n for service, n in (local or {}).get("enabled", {}).items() if service in names]
        if len(counts) == 1 and len(names) == 1:
            signal["moduleEnabledCount"] = counts[0]
        patches = {m[1] for item in row.get("vulnerabilities") or []
                   if (m := re.fullmatch(re.escape(branch) + r" \(([a-f0-9]{40})\)", item.get("patched_versions") or ""))}
        if len(patches) == 1:
            # Ancestry is evidence about a commit, not proof of host exposure.
            try:
                status = q.api(f"repos/NixOS/nixpkgs/compare/{patches.pop()}...{rev}?per_page=1")["status"]
                signal["fix"] = {"behind": "not-in-pin", "ahead": "in-pin",
                                 "identical": "in-pin"}.get(status, "unknown")
            except ERRORS:
                pass
    return results


def maintenance_only(paths):
    return bool(paths) and all(
        p.startswith(("docs/", "skills/", ".github/ISSUE_TEMPLATE/", "scripts/test_"))
        or p in {"AGENTS.md", "agents.org", "scripts/maintenance_gate.py", "scripts/delivery.py"}
        or re.fullmatch(r"scripts/(issue_[a-z_]+|evolution(?:_[a-z_]+)?)\.py", p)
        for p in paths)


def workflow(commit):
    """Use the exact master run, never a PR head or an unrelated green job."""
    runs = q.api(REPO + "/actions/workflows/vps-cache.yml/runs?branch=master&event=push&head_sha="
                 + commit + "&per_page=10")["workflow_runs"]
    run = next(r for r in runs if r["head_sha"] == commit and r["head_branch"] == "master"
               and r["event"] == "push")
    number = run["id"]
    if type(number) is not int or number <= 0:
        raise ValueError("bad run")
    if run["conclusion"] != "success" or run["status"] != "completed":
        return {"passed": False}
    jobs = q.api(f"{REPO}/actions/runs/{number}/jobs?per_page=100")["jobs"]
    caches = [j for j in jobs if j["name"].startswith("cache (") and j["conclusion"] == "success"]
    paths = command("git", "diff", "--name-only", "--no-renames", commit + "^1", commit, "--").splitlines()
    return {"passed": True, "run": number, "caches": len(caches),
            "seconds": int(sum((stamp(j["completed_at"]) - stamp(j["started_at"])).total_seconds()
                               for j in caches)),
            "maintenanceOnly": maintenance_only(paths),
            "selected": sum(any(vps_plan.affects(p, h) for p in paths) for h in vps_plan.HOSTS)}


def debt(now):
    # Count identical test bodies as leads, never assume equivalence of fixtures.
    bodies = Counter()
    for file in Path("scripts").glob("test_*.py"):
        for node in ast.walk(ast.parse(file.read_bytes())):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                body = ast.dump(ast.Module(body=node.body, type_ignores=[]))
                if len(node.body) >= 3:
                    bodies[hashlib.sha256(body.encode()).digest()] += 1
    tracked = command("git", "ls-files", "-z", "--", "*.nix").strip("\0").split("\0")
    sources = {p: Path(p).read_text() for p in tracked if not Path(p).is_symlink()}
    packages = [p for p in sources if re.fullmatch(r"packages/[^/]+\.nix", p)]
    missing = [p for p in packages if not any(Path(p).name in s for name, s in sources.items() if name != p)]
    stale = 0
    if command("git", "rev-parse", "--is-shallow-repository") != "false":
        raise ValueError("missing history")
    for host in vps_plan.SYSTEMS:
        last = command("git", "log", "-1", "--format=%cI", "--", "hosts/" + host)
        if last and stamp(last) < now - timedelta(days=730):
            stale += 1
    # Only counts. History, names and literal source text stay out of the ledger.
    return {"packages": len(packages), "unreferenced": len(missing), "quietHostDirs": stale,
            "duplicateGroups": sum(n > 1 for n in bodies.values())}


def observe(commit, now):
    unavailable = []

    def read(key, fn):
        try:
            return fn()
        except ERRORS + (StopIteration, SyntaxError):
            unavailable.append(key)
            return None

    local = read("versions", versions)
    security = {p: read(p, lambda: advisories(p, now, local)) for p in ("nixpkgs", "nix")}
    releases = {p: read(p, lambda: release(p, (local or {}).get("hyprland"))) for p in RELEASES}
    return {"security": security, "versions": local, "releases": releases,
            "workflow": read("workflow", lambda: workflow(commit)), "debt": read("debt", lambda: debt(now)),
            "unavailable": unavailable}
