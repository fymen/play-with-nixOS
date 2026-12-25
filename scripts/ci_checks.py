"""Redacted Gitleaks checks and advisory cache-aware dry runs."""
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


def cost_report(public):
    summary = ["## Nix build preview", "",
               "| Host | Build | Fetch | Download | Advisory |",
               "| --- | ---: | ---: | ---: | --- |"]
    for host in vps_plan.SYSTEMS:
        if public and host == "desktop":
            summary.append("| desktop | – | – | – | Private input, run locally |")
            continue
        try:
            plan = maintenance.cost(host, cache=True, quiet=True)
            size, flags = estimate(plan)
            counts = f"{plan['buildCount']} | {plan['fetchCount']} | {size}"
        except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired):
            flags = ["estimate unavailable"]
            counts = "– | – | –"
        note = ", ".join(flags) or "OK"
        summary.append(f"| {host} | {counts} | {note} |")
        if flags and public:
            print(f"::warning title=Nix cost ({host})::{note}")
    text = "\n".join(summary) + "\n"
    print(text)
    if public and os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as output:
            output.write(text)
    return 0


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["scan"]:
            sys.exit(scan(baseline()))
        if sys.argv[1:] == ["cost"]:
            sys.exit(cost_report(os.getenv("GITHUB_ACTIONS") == "true"))
        sys.exit("Expected scan or cost")
    except (ValueError, OSError, subprocess.TimeoutExpired):
        sys.exit("CI check unavailable")
