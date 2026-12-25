"""Redacted Gitleaks checks and advisory cache-aware dry runs."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import maintenance
import vps_plan


RULES = """
[extend]
useDefault = true

[[rules]]
id = "relay-link"
description = "Private relay link"
regex = '''(?i)(vless|trojan|ss|vmess)://[a-z0-9+/_=-]{16,}'''

[[rules]]
id = "age-identity"
description = "Age identity"
regex = '''AGE-SECRET-KEY-1[0-9A-Z]{50,}'''
"""
BUILD_LIMIT = 20
DOWNLOAD_LIMIT = 1024**3


def baseline():
    base = os.getenv("CI_BASE", "")
    if base and not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("invalid base")
    return "" if base == "0" * 40 else base


def scan(base, *, root=None, executable="gitleaks"):
    # Use the pinned rules, no inline suppressions, no report files or raw
    # process output. A leak and an unavailable scanner both block the job.
    with tempfile.TemporaryDirectory() as directory:
        config = Path(directory) / "rules.toml"
        config.write_text(RULES)
        ignore = Path(directory) / ".gitleaksignore"
        ignore.touch()
        runs = [("dir", ".")]
        if base:
            runs.append(("git", "--log-opts=" + base + "..HEAD", "."))
        for args in runs:
            result = subprocess.run(
                [executable, *args, "--no-banner", "--no-color", "--redact=100",
                 "--config", str(config), "--gitleaks-ignore-path", str(ignore),
                 "--ignore-gitleaks-allow", "--exit-code=23"],
                cwd=root or maintenance.ROOT, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
            )
            if result.returncode == 23:
                print(f"Credential pattern detected ({args[0]}). Review the changes locally.")
                return 1
            if result.returncode:
                print(f"Credential scanner failed ({args[0]}).")
                return 1
            print(f"Credential scan passed ({args[0]}).")
    return 0


def estimate(plan):
    # Never emit derivation names, Nix stderr or unvalidated text into
    # workflow commands and Markdown summaries.
    flags = []
    heavy = len(plan["heavyCandidates"])
    if heavy:
        flags.append(f"heavy candidates: {heavy}")
    if plan["buildCount"] >= BUILD_LIMIT:
        flags.append("many derivations")
    size = plan["download"]
    match = re.fullmatch(r"(\d+(?:\.\d+)?) (B|KiB|MiB|GiB|TiB)", size)
    if not match:
        size = "unknown"
        flags.append("unknown download size")
    elif float(match[1]) * 1024 ** ("B", "KiB", "MiB", "GiB", "TiB").index(match[2]) >= DOWNLOAD_LIMIT:
        flags.append("large download")
    return size, flags


CATEGORIES = ("heavy", "source", "wrapper", "assembly", "config", "unknown")
ERRORS = (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired, KeyError, TypeError, AttributeError)
DRV = re.compile(r"[a-z0-9]{32}-[A-Za-z0-9+._?=-]+\.drv")


def classify(drv):
    """Identify likely work, without evaluating or printing build commands."""
    env = drv.get("structuredAttrs") or drv["env"]
    if "__json" in env:
        env = json.loads(env["__json"])
    name = drv.get("name") or env["name"]
    inputs = drv.get("inputs", {}).get("drvs", drv.get("inputDrvs", {}))
    no_cc = any("-stdenv-" in key and "-no-cc." in key for key in inputs)
    compiler = any(re.search(r"-(?:gcc-wrapper|clang-wrapper|rustc|go|ghc)-\d", key) for key in inputs)
    source = bool(env.get("src") or env.get("srcs") or env.get("buildPhase"))
    # A compiler in a user profile can itself be an item being linked.
    if compiler and not (no_cc and name in ("home-manager-path", "system-path", "user-environment")):
        source = True
    if maintenance.heavy_source(name) and (source or not no_cc):
        return "heavy"
    if source:
        return "source"
    if no_cc and env.get("buildCommand"):
        if re.search(r"(?:-with-packages(?:-|$)|-wrapper(?:-|$)|^emacs-packages-deps$)", name):
            return "wrapper"
        if name.startswith(("nixos-system-", "initrd-linux-")) or name in {
                "etc", "system-units", "user-units", "home-manager-path", "home-manager-generation",
                "home-manager-files", "user-environment", "system-path", "dbus-1", "initrd",
                "firmware", "udev-rules", "nixos-tmpfiles.d", "graphics-drivers", "system-generators"}:
            return "assembly"
        if ("text" in env or name in ("hosts", "default.el") or name.startswith(("unit-", "etc-", "hm_", "X-Restart-", "X-Reload-"))
                or name.endswith((".json", ".yaml", ".conf", ".xml", ".ini", ".toml", ".desktop"))):
            return "config"
    return "unknown"


def categories(names):
    counts = dict.fromkeys(CATEGORIES, 0)
    names = sorted(names)
    if not all(DRV.fullmatch(name) for name in names):
        raise ValueError("Malformed derivation")
    for index in range(0, len(names), 32):
        batch = names[index:index+32]
        raw = json.loads(maintenance.run(
            ["nix", "derivation", "show", *["/nix/store/" + d for d in batch]], quiet=True).stdout)
        metadata = {Path(k).name: v for k, v in raw.get("derivations", raw).items()}
        for name in batch:
            counts[classify(metadata[name])] += 1
    return counts


def systems(ref, hosts):
    # Restrict evaluation to the requested hosts, especially in public CI.
    # An attribute set containing outPath serializes as a string in Nix.
    expression = ('s: builtins.listToAttrs (map (name: { inherit name; value = '
                  'let t = s.${name}.config.system.build.toplevel; in { inherit (t) drvPath; path = t.outPath; }; }) [ '
                  + ' '.join(map(json.dumps, hosts)) + ' ])')
    data = json.loads(maintenance.run(
        ["nix", "eval", *maintenance.NIX_FLAGS, "--json", ref + "#nixosConfigurations",
         "--apply", expression], quiet=True, timeout=420).stdout)
    for host in hosts:
        data[host]["outPath"] = data[host].pop("path")
        if not (re.fullmatch(r"/nix/store/[a-z0-9]{32}-nixos-system-[\w.+-]+", data[host]["outPath"])
                and DRV.fullmatch(data[host]["drvPath"].removeprefix("/nix/store/"))
                and data[host]["drvPath"].startswith("/nix/store/")):
            raise ValueError("Invalid system")
    return data


def plan(host, drv):
    # Nix may recover from a transient narinfo error and still emit a warning.
    # Require a clean preview on retry. Persistent cache failures stay unknown.
    try:
        return maintenance.cost(host, cache=True, quiet=True, drv=drv)
    except maintenance.CacheUnavailable:
        return maintenance.cost(host, cache=True, quiet=True, drv=drv)


def preview(host, before, after):
    if before["outPath"] == after["outPath"]:
        return "0 | 0 | 0 | 0 | 0 | 0 | 0 | –", [], True
    old, new = (plan(host, s["drvPath"]) for s in (before, after))
    counts = categories(set(new["derivations"]) - set(old["derivations"]))
    fetch = len(set(new["fetchPaths"]) - set(old["fetchPaths"]))
    size, flags = estimate(dict(new, buildCount=counts["source"], heavyCandidates=[]))
    if counts["heavy"]:
        flags.append("new heavy builds")
    if counts["unknown"]:
        flags.append("unclassified builds")
    columns = [str(counts[k]) for k in CATEGORIES] + [str(fetch), size]
    return " | ".join(columns), flags, not (counts["heavy"] or counts["unknown"] or size == "unknown")


def compare(base, hosts):
    if not base or not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("Missing comparison base")
    maintenance.run(["git", "merge-base", "--is-ancestor", base, "HEAD"], quiet=True)
    common = maintenance.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], quiet=True)
    repo = Path(os.fsdecode(common.stdout).strip()).parent.as_uri()
    return systems(f"git+{repo}?rev={base}&allRefs=1", hosts), systems(".", hosts)


def cost_report(public, *, base=None, gate=False, emit=True):
    summary = ["## Incremental Nix preview", "",
               "| Host | Heavy | Source | Wrapper | Assembly | Config | Unknown | New fetch | Total download | Advisory |",
               "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    hosts = [h for h in vps_plan.SYSTEMS if not public or h != "desktop"]
    empty = "– | – | – | – | – | – | – | –"
    if public:
        summary.append(f"| desktop | {empty} | Private input, run locally |")
    try:
        if base is None:
            base = baseline() if public or "CI_BASE" in os.environ else maintenance.run(
                ["git", "rev-parse", "--verify", "origin/master"], quiet=True).stdout.decode().strip()
        before, after = compare(base, hosts)
        # On master, evaluate potential catch-up against the last actual
        # laptop publication, even after skipped or superseded runs.
        previous = os.getenv("LAPTOP_BEFORE") if public else None
        if previous and previous != base:
            if not re.fullmatch("[0-9a-f]{40}", previous):
                raise ValueError("Invalid laptop base")
            earlier, _ = compare(previous, ["laptop"])
            before["laptop"] = earlier["laptop"]
    except ERRORS:
        before, after = {}, {}
    allowed = {}
    for host in hosts:
        try:
            counts, flags, allowed[host] = preview(host, before[host], after[host])
        except ERRORS:
            counts, flags, allowed[host] = empty, ["estimate unavailable"], False
        note = ", ".join(flags) or "OK"
        summary.append(f"| {host} | {counts} | {note} |")
        if flags and public:
            print(f"::warning title=Nix cost ({host})::{note}")
    summary.extend(["", "Build and fetch counts are additions by store identity. Download is the full candidate plan.",
                    "An unchanged system skips both dry runs. A missing estimate is never approval."])
    text = "\n".join(summary) + "\n"
    if emit:
        print(text)
    if public and os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as output:
            output.write(text)
    if public and os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print("laptop_safe=" + ("yes" if allowed.get("laptop") else "no"), file=output)
    return int(gate and not all(allowed.values()))


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["scan"]:
            sys.exit(scan(baseline()))
        if sys.argv[1:] == ["cost"]:
            sys.exit(cost_report(os.getenv("GITHUB_ACTIONS") == "true"))
        if sys.argv[1:] == ["gate"]:
            sys.exit(cost_report(False, gate=True))
        sys.exit("Expected scan, cost or gate")
    except (ValueError, OSError, subprocess.TimeoutExpired):
        sys.exit("CI check unavailable")
