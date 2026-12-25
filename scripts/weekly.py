"""Weekly read-only GitHub report and strict checks for one proposed package patch."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.request import urlopen

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_roles as roles
import ci_checks
import delivery
import maintenance as m


PROJECT = "repos/" + delivery.REPOSITORY
PACKAGE = "douyin-data-review"
SOURCE = f"packages/{PACKAGE}.nix"
UPSTREAM = "ZhangYukwiver/DouyinDataReview"
MAX_BYTES = 256 * 1024**2
BEIJING = timezone(timedelta(hours=8))
# Only query fixed public upstreams, even if the local lock file changes.
TRACKED = {
    "agenix": "ryantm/agenix",
    "agent-skills-nix": "Kyure-A/agent-skills-nix",
    "comin": "nlewo/comin",
    "emacs-overlay": "nix-community/emacs-overlay",
    "home-manager": "nix-community/home-manager",
    "hypruse": "IlyasKhallouki/hypruse",
    "nix-skills": "olafkfreund/nix-skills",
    "nixpkgs": "NixOS/nixpkgs",
    "stylix": "danth/stylix",
}
FAILURES = (KeyError, IndexError, TypeError, ValueError, OSError, RuntimeError,
            http.client.HTTPException, subprocess.TimeoutExpired)


def stylix_head():
    # The locked danth/stylix name redirects to nix-community/stylix. Resolve
    # its immutable public repository ID without sending any installation token.
    conn = http.client.HTTPSConnection("api.github.com", timeout=20)
    try:
        conn.request("GET", "/repositories/323381043/commits/HEAD", headers={
            "User-Agent": "play-with-nixos", "Accept": "application/vnd.github.sha"})
        result = conn.getresponse()
        if result.status != 200:
            raise ValueError("Cannot verify public Stylix HEAD")
        return sha(result.read(41).decode("ascii"))
    finally:
        conn.close()


def api(path):
    if roles.active():
        if path == "repos/danth/stylix/commits/HEAD":
            return {"sha": stylix_head()}
        return roles.api(path)
    cmd = ["gh", "api", "--hostname", "github.com", "--method", "GET", path]

    def read():
        result = m.run(cmd, env={"GH_PROMPT_DISABLED": "1"}, timeout=20, quiet=True)
        return json.loads(result.stdout)

    try:
        return read()
    except (RuntimeError, subprocess.TimeoutExpired):
        # One retry for read-only requests. A second failure blocks delivery.
        time.sleep(1)
        return read()


def sha(value):
    if not delivery.SHA.fullmatch(value):
        raise ValueError("Invalid commit")
    return value


def inspect_input(nodes, name, repo):
    node = nodes[nodes["root"]["inputs"][name]]
    ref = "nixos-26.11" if name == "nixpkgs" else "HEAD"
    source = node["original"]
    if (source["type"] != "github" or source.get("ref", "HEAD") != ref
            or source["owner"] + "/" + source["repo"] != repo):
        raise ValueError("Input source changed")
    pin = node["locked"]
    if any(pin[key] != source[key] for key in ("type", "owner", "repo")):
        raise ValueError("Locked source changed")
    locked = sha(pin["rev"])
    head = sha(api(f"repos/{repo}/commits/{ref}")["sha"])
    return {"locked": locked[:12], "head": head[:12],
            "status": "current" if locked == head else "different"}


def actions(run):
    if run["status"] != "completed":
        return "pending"
    if run["conclusion"] == "success":
        return "passed"
    return "attention"


def repository(task):
    master = sha(api(PROJECT + "/commits/master")["sha"])
    runs = api(PROJECT + "/actions/workflows/vps-cache.yml/runs?event=push&branch=master&per_page=1")
    run = runs["workflow_runs"][0]
    state = actions(run) if run["head_sha"] == master else "pending"
    prs = api(PROJECT + "/pulls?state=open&per_page=100")
    if not isinstance(prs, list) or len(prs) >= 100:
        raise ValueError("Incomplete PR list")
    used = api(PROJECT + "/pulls?state=all&head=fymen:codex/" + task + "&per_page=1")
    if not isinstance(used, list):
        raise ValueError("Unknown weekly quota")
    report = {"master": master, "masterCI": state, "run": int(run["id"]),
              "weekUsed": bool(used), "conflict": False, "open": []}
    for pr in prs:
        number = int(pr["number"])
        files = api(f"{PROJECT}/pulls/{number}/files?per_page=100")
        if not isinstance(files, list) or len(files) >= 100:
            raise ValueError("Incomplete PR files")
        if pr["head"]["ref"].startswith("codex/weekly-") or any(
                SOURCE in (f["filename"], f.get("previous_filename")) for f in files):
            report["conflict"] = True
        head = sha(pr["head"]["sha"])
        checks = api(f"{PROJECT}/actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=1")
        latest = checks["workflow_runs"]
        report["open"].append({"number": number, "draft": bool(pr["draft"]),
                               "ci": actions(latest[0]) if latest and latest[0]["head_sha"] == head else "unknown"})
    return report


def package(source, release):
    current, = re.findall(r'^  version = "(\d+\.\d+\.\d+)";$', source, re.M)
    match = re.fullmatch(r"v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))", release["tag_name"])
    if not match or release["draft"] is not False or release["prerelease"] is not False:
        raise ValueError("Expected a stable release")
    latest = match[1]
    info = {"current": current, "latest": latest, "status": "review"}
    old = tuple(map(int, current.split(".")))
    new = tuple(map(int, latest.split(".")))
    if old == new:
        info["status"] = "current"
    if not old[0] or old[:2] != new[:2] or new <= old:
        return info
    name = f"DouyinDataReview-{latest}-x86_64.AppImage"
    url = f"https://github.com/{UPSTREAM}/releases/download/v{latest}/{name}"
    asset, = (a for a in release["assets"] if a["name"] == name)
    if (asset["browser_download_url"] != url or not 0 < asset["size"] <= MAX_BYTES
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset["digest"])):
        raise ValueError("Unexpected release metadata")
    digest = bytes.fromhex(asset["digest"][7:])
    return dict(info, status="patch", url=url, size=asset["size"],
                hash="sha256-" + base64.b64encode(digest).decode("ascii"))


def report():
    task = datetime.now(BEIJING).strftime("weekly-%G-w%V")
    base = sha(delivery.commit(delivery.BASE))
    lock = json.loads(delivery.git("show", base + ":flake.lock"))
    if lock["root"] != "root":
        raise ValueError("Unexpected lock root")
    nodes = lock["nodes"]
    source = delivery.git("show", base + ":" + SOURCE)
    result = {"task": task, "base": base, "inputs": {}, "unavailable": []}

    def try_read(label, read):
        try:
            return read()
        except FAILURES:
            result["unavailable"].append(label)
            return {"status": "unavailable"}

    repo = result["repository"] = try_read("github", lambda: repository(task))
    for name, upstream in TRACKED.items():
        result["inputs"][name] = try_read(name, lambda: inspect_input(nodes, name, upstream))
    info = result["package"] = try_read(PACKAGE, lambda: package(
        source, api(f"repos/{UPSTREAM}/releases/latest")))
    result["eligible"] = (not result["unavailable"] and info["status"] == "patch"
                          and repo["master"] == base and repo["masterCI"] == "passed"
                          and not repo["weekUsed"] and not repo["conflict"])
    return result


def expected_source(original, info):
    url = f"https://github.com/{UPSTREAM}/releases/download/v${{version}}/DouyinDataReview-${{version}}-x86_64.AppImage"
    if original.count(f'url = "{url}";') != 1:
        raise ValueError("Source template changed")
    version = f'  version = "{info["current"]}";'
    if original.count(version) != 1:
        raise ValueError("Version changed")
    updated = original.replace(version, f'  version = "{info["latest"]}";')
    updated, count = re.subn(r'^    hash = "sha256-[a-zA-Z0-9+/]{43}=";$',
                             f'    hash = "{info["hash"]}";', updated, flags=re.M)
    if count != 1 or info["hash"] in original:
        raise ValueError("Expected one new digest")
    return updated


def verify_scope(result):
    base = result["base"]
    review = delivery.review()
    if (not result["eligible"] or result["task"] != datetime.now(BEIJING).strftime("weekly-%G-w%V")
            or review["branch"] != "codex/" + result["task"]
            or review["base"] != base or review["mergeBase"] != base
            or review["pending"] or review["committed"] != [SOURCE]
            or delivery.git("rev-list", "--parents", "-1", "HEAD") != review["head"] + " " + base):
        raise ValueError("Expected one clean weekly patch")
    changes = delivery.git("diff", "--raw", "--no-renames", base, "HEAD", "--")
    if not changes.startswith(":100644 100644 "):
        raise ValueError("Expected a regular file")
    original = m.run(["git", "show", base + ":" + SOURCE], quiet=True).stdout.decode()
    expected = expected_source(original, result["package"]).encode()
    if (m.run(["git", "show", "HEAD:" + SOURCE], quiet=True).stdout != expected
            or (m.ROOT / SOURCE).read_bytes() != expected):
        raise ValueError("Unexpected change")
    return review["head"]


def verify_asset(info):
    digest = hashlib.sha256()
    total = 0
    deadline = time.monotonic() + 300
    # Stream bytes only. Do not save, extract or execute the AppImage.
    with urlopen(info["url"], timeout=30) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("Unexpected download protocol")
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > info["size"] or time.monotonic() > deadline:
                raise ValueError("Asset download exceeded limits")
            digest.update(chunk)
    if total != info["size"] or "sha256-" + base64.b64encode(digest.digest()).decode() != info["hash"]:
        raise ValueError("Asset mismatch")


def package_cost(info):
    plan = m.run(["nix", "build", "--dry-run", "--no-link", *m.NIX_FLAGS,
                  "--option", "print-missing", "true", "--log-format", "raw", ".#" + PACKAGE],
                 timeout=300, quiet=True)
    costs = m.parse_plan(plan.stderr.decode())
    size, flags = ci_checks.estimate(costs)
    version = re.escape(info["latest"])
    wrapper = rf"[a-z0-9]{{32}}-({PACKAGE}-{version}(-[a-z0-9-]+)?|DouyinDataReview-{version}-x86_64\.AppImage)\.drv"
    if flags or any(not re.fullmatch(wrapper, drv) for drv in costs["derivations"]):
        raise ValueError("Cost warning")
    return {"build": costs["buildCount"], "fetch": costs["fetchCount"], "download": size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("weekly", "weekly-verify"))
    args = parser.parse_args()
    stage = "report"
    try:
        result = report()
        if args.action == "weekly-verify":
            stage = "scope"
            head = verify_scope(result)
            stage = "cost"
            result["cost"] = package_cost(result["package"])
            stage = "asset"
            verify_asset(result["package"])
            stage = "recheck"
            if repository(result["task"]) != result["repository"] or verify_scope(result) != head:
                raise ValueError("Review changed")
            result["verifiedHead"] = head
        print(json.dumps(result, sort_keys=True))
        return int(bool(result["unavailable"]))
    except FAILURES:
        print(json.dumps({"failed": stage, "eligible": False}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
