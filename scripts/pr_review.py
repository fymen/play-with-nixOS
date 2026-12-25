"""Read-only PR evidence and decision rules. No PR code is imported or executed."""
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_queue as q
import issue_implementation as implementation
import github_roles as roles
import maintenance_gate as gate
import review_code as code
import agent_scope as scope


REPO = "repos/" + q.REPO
SHA = re.compile("[0-9a-f]{40}")
CATEGORIES = {"readme", "guide"} | code.GROUPS | scope.TIERS
# Explicit files, not a directory or the path-based reviewLevel heuristic.
GUIDES = {"docs/douyin-open-cli.org", "docs/yxer.org", "docs/strata-qwen4.org"}
RULES = {
    "scope": "需求范围或实施授权需要复核",
    "regression": "存在行为回归风险",
    "tests": "缺少必要的回归覆盖",
    "text": "说明文字存在错误",
    "privacy": "需要本地复核安全或隐私边界",
    "cost": "构建或运行成本需要复核",
    "release": "变更影响发布选择或系统激活",
    "policy": "涉及维护规则或高权限入口",
    "review": "需要审查者进一步确认",
    "clear": "未发现阻断项",
}
CHECK_APP = 15368
WORKFLOW = 440883620


def api(path, **kwargs):
    return q.api(REPO + "/" + path, **kwargs)


def ensure(ok, message="Evidence changed"):
    if not ok:
        raise ValueError(message)


def identity(pr, n):
    return (pr["number"] == n and pr["state"] == "open" and roles.author(pr["user"])
            and pr["base"]["ref"] == "master" and (pr["head"]["repo"] or {}).get("id") == q.REPO_ID
            and pr["base"]["repo"]["id"] == q.REPO_ID
            and SHA.fullmatch(pr["head"]["sha"]) and SHA.fullmatch(pr["base"]["sha"]))


def event(data):
    """A webhook can request a fresh lookup, never approve or identify a revision."""
    if data.get("repository", {}).get("id") != q.REPO_ID:
        return None
    pr = data.get("pull_request")
    action = data.get("action")
    if pr and action in ("opened", "reopened", "synchronize", "ready_for_review", "converted_to_draft"):
        n = pr.get("number")
        if type(n) is int and 0 < n < 10**10 and identity(pr, n):
            if pr.get("draft") and implementation.BRANCH.fullmatch(pr["head"]["ref"]):
                return n, "l5-hints"
            if action != "converted_to_draft":
                return n, "review"
    run = data.get("workflow_run") or {}
    # Master changes do not necessarily generate synchronize events for open PRs.
    if ((action == "closed" and pr and pr.get("merged") is True and pr["base"]["ref"] == "master")
            or (action == "completed" and run.get("event") == "push" and run.get("head_branch") == "master"
                and run.get("path") == ".github/workflows/vps-cache.yml")):
        return None, "l5-hints"
    if (data.get("action") == "completed" and run.get("workflow_id") == WORKFLOW
            and run.get("event") == "pull_request" and len(run.get("pull_requests", [])) == 1):
        n = run["pull_requests"][0]["number"]
        if type(n) is int and 0 < n < 10**10:
            return n, "review"
    return None


def original_grant(pr):
    """Re-evaluate the owner grant without re-enqueuing a delivered task."""
    match = gate.ISSUE.fullmatch(pr["head"]["ref"])
    if not match:
        return None
    n = int(match[1])
    task = pr["head"]["ref"].removeprefix("codex/")
    if re.findall(r"^Refs #(\d+)$", pr.get("body") or "", re.M) != [str(n)]:
        return None
    live = next((i for i in q.issues() if i["number"] == n), None)
    if not live or not q.eligible(live) or q.life.names(live) & q.life.STATUS != {"status:review"}:
        return None
    labels = [l for l in live["labels"]["nodes"] if l["name"] != "status:review"]
    projection = dict(live, labels={"nodes": labels, "totalCount": len(labels)})
    item = q.classify(projection)
    if not item or item["task"] != task or item["mode"] not in ("ready", "approved"):
        return None
    names = q.life.names(projection)
    base = q.label_grant(projection) or q.proposal_grant(projection, names)
    result = q.comments.resolve(projection, names, q.OWNER, base)
    context = [text for _, text in result[3]] if result else []
    if result and isinstance(result[2], tuple):
        context.append(result[2][1][1].split("<!--")[0])
    for row in live.get("_comments", []):
        if (roles.coordinator(row.get("user")) and row.get("created_at") == row.get("updated_at")
                and q.marker(item, "draft") in row["body"] and re.search(rf"PR #{pr['number']}(?!\d)", row["body"])):
            return {"task": task, "mode": item["mode"], "title": live["title"], "body": live["body"],
                    "hosts": item["hosts"], "context": context, "proposal": bool(item.get("proposal"))}
    return None


def category(files):
    paths = {f["filename"] for f in files}
    if any(scope.level(p) == 5 for p in paths):
        return "protected"
    if not files or len(paths) != len(files):
        return "manual"
    if paths & {"scripts/vps_plan.py", "scripts/comin_accept.py", "scripts/doctor.py",
                "system/comin-acceptance.nix", "Makefile", "flake.nix"}:
        return "release"
    if any(p.startswith((".github/", "inventory/", "skills/", "docs/decisions/"))
           or p in {"scripts/review_code.py", "scripts/review_runner.py", "scripts/pr_review.py", "scripts/issue_worker.py", "AGENTS.md", "agents.org", "flake.lock", "docs/security.org"}
           or "/secrets/" in p or p.endswith((".key", ".age", ".pem")) for p in paths):
        return "protected"
    if (all(f["status"] == "modified" and not f.get("previous_filename") for f in files)
            and len(files) <= 2 and 0 < sum(f["changes"] for f in files) <= 60):
        if paths == {"Readme.org"}:
            return "readme"
        if paths <= GUIDES:
            return "guide"
    return code.candidate(files) or "manual"


def workflow(n, head, base, branch):
    rows = api(f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=1")["workflow_runs"]
    if not rows:
        return 0, "waiting"
    run = rows[0]
    if not (run["workflow_id"] == WORKFLOW and run["path"] == ".github/workflows/ci.yml"
            and run["event"] == "pull_request" and run["head_repository"]["id"] == q.REPO_ID
            and run["head_sha"] == head and run["head_branch"] == branch
            and any(p["number"] == n and p["head"]["sha"] == head and p["base"]["sha"] == base
                    for p in run["pull_requests"])):
        return run["id"], "stale"
    if run["status"] != "completed":
        return run["id"], "waiting"
    checks = api(f"commits/{head}/check-runs?per_page=100")
    rows = checks["check_runs"]
    complete = checks["total_count"] == len(rows)
    if roles.active():
        rows = [c for c in rows if not (c["name"] == roles.CHECK and c["app"]["id"] == roles.ROLES["reviewer"][0])]
    verified = (run["conclusion"] == "success" and complete
                and all(c["status"] == "completed" and c["conclusion"] == "success" for c in rows)
                and any(c["name"] == "checks" and c["head_sha"] == head and c["app"]["id"] == CHECK_APP
                        and c["check_suite"]["id"] == run["check_suite_id"] for c in rows))
    return run["id"], "passed" if verified else "failed"


def snapshot(n, base):
    ensure(type(n) is int and 0 < n < 10**10 and SHA.fullmatch(base))
    pr = api(f"pulls/{n}")
    ensure(identity(pr, n), "Not an open owner PR from this repository")
    head, branch = pr["head"]["sha"], pr["head"]["ref"]
    files = api(f"pulls/{n}/files?per_page=100")
    ensure(0 < len(files) == pr["changed_files"] <= 100, "Incomplete change list")
    run, ci = workflow(n, head, base, branch)
    if pr["base"]["sha"] != base:
        ci = "stale"
    return {"number": n, "base": base, "head": head, "branch": branch, "node": pr["node_id"],
            "draft": pr["draft"], "native": pr["auto_merge"] is not None,
            "clear": (not pr["requested_reviewers"] and not pr.get("requested_teams")
                      and pr["mergeable"] is True and (pr["mergeable_state"] in ("clean", "draft", "blocked")
                           or (ci == "stale" and pr["mergeable_state"] == "behind")
                           or (ci == "failed" and pr["mergeable_state"] == "unstable"))),
            "class": scope.classify(files) if set(policy(gate.STATE)["categories"]) == scope.TIERS
                     else category(files), "ci": ci, "run": run, "files": files,
            "grant": original_grant(pr), "labels": sorted(l["name"] for l in pr["labels"])}


def protected(rules):
    kinds = {r["type"] for r in rules}
    if roles.active() and not any(
            c.get("context") == roles.CHECK and c.get("integration_id") == roles.ROLES["reviewer"][0]
            for r in rules if r["type"] == "required_status_checks" for c in r["parameters"]["required_status_checks"]):
        return False
    return ({"deletion", "non_fast_forward", "pull_request", "required_status_checks"} <= kinds
            and any(r["type"] == "pull_request"
                    and r["parameters"].get("required_review_thread_resolution") is True for r in rules)
            and any(r["type"] == "required_status_checks"
                    and r["parameters"].get("strict_required_status_checks_policy") is True
                    and any(c.get("context") == "checks" and c.get("integration_id") == CHECK_APP
                            for c in r["parameters"]["required_status_checks"]) for r in rules))


def key(s):
    suffix = "-tiers" if s["class"] in scope.TIERS else ""
    return f"{s['number']}-{s['base']}-{s['head']}-{s['run']}" + suffix


def history(data, group, today):
    # Count one final owner decision per PR, never an automatic merge voting for itself.
    rows = [r for r in data["reviews"].values()
            if r["class"] == group and r.get("human") in ("merge", "reject")]
    results = {r["number"]: r for r in rows}
    hits = sum((r["human"] == "merge") == r["wouldMerge"] for r in results.values())
    false_pass = sum(r["human"] == "reject" and r["wouldMerge"] for r in results.values())
    age = (date.fromisoformat(today) - min((date.fromisoformat(r["day"]) for r in results.values()),
                                         default=date.fromisoformat(today))).days
    return {"samples": len(results), "agreement": hits, "falsePass": false_pass, "days": age,
            "qualified": len(results) >= 15 and age >= 14 and not false_pass
                         and hits * 100 >= 95 * len(results)}


def merge_records(data, day):
    """Read the old single receipt or the new ordered reservations without rewriting history."""
    days = data["days"]
    ensure(isinstance(days, dict))
    if day not in days:
        return []
    rows = days[day]
    if isinstance(rows, dict):
        rows = [rows]
    ensure(isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows))
    return rows


def merge_available(data, day, number):
    # An unverified reservation consumes its slot and prevents further merges.
    rows = merge_records(data, day)
    if len(rows) >= gate.MERGE_LIMIT:
        return False
    seen = set()
    for row in rows:
        key = row.get("key", "")
        pr = key.partition("-")[0]
        if (not pr.isdecimal() or pr == str(number) or pr in seen or not SHA.fullmatch(row.get("sha", ""))
                or type(row.get("verified")) is not int or row["verified"] <= 0):
            return False
        seen.add(pr)
    return True


def admit(s, data, policy, day, *, exception=False):
    reasons = []
    report = data["reviews"].get(key(s))
    if s["ci"] != "passed":
        reasons.append("ci-" + s["ci"])
    if not s["grant"]:
        reasons.append("no-current-grant")
    if not s["clear"] or s["native"] or s["labels"]:
        reasons.append("hold")
    group = s["class"]
    tiered = group in scope.TIERS
    if not report or report["verdict"] != "PASS" or not (tiered or report["equal"]):
        reasons.append("review-or-host-evidence")
    if tiered and not (report and s["grant"] and not exception and scope.classify(s["files"]) == group
                       and report["class"] == group and report.get("scope") == scope.BOUNDARY
                       and report.get("task") == s["grant"]["task"] and report.get("hostsChecked") == 6
                       and report.get("costOK") is True and report.get("trustOK") is True
                       and report.get("risk") in scope.TIERS and isinstance(report.get("changed"), list)
                       and (not report["changed"] or policy.get("release") == "comin")):
        reasons.append("scope-or-system-evidence")
    if group in code.GROUPS:
        if (not report or report.get("validatedCode") != code.VERSION or report["class"] != group
                or category(s["files"]) != group or exception):
            reasons.append("code-evidence")
    if exception:
        reasons.append("no-exceptions")
    else:
        if group not in CATEGORIES or group not in policy["categories"]:
            reasons.append("manual-category")
        if group == "guide" and not history(data, group, day)["qualified"]:
            reasons.append("insufficient-history")
    if policy["mode"] != "live":
        reasons.append("shadow")
    if data["halt"] or "pending" in data or group in data["frozen"]:
        reasons.append("frozen")
    if not merge_available(data, day, s["number"]):
        reasons.append("daily-limit")
    return reasons


def empty():
    return {"reviews": {}, "days": {}, "repairs": {}, "frozen": [], "halt": False}


def read_json(path, default):
    if not path.exists():
        return default
    ensure(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid()
           and not path.stat().st_mode & 0o077, "Private state required")
    return json.loads(path.read_text())


def policy(root):
    cfg = read_json(root / "review-policy.json", {"mode": "off", "categories": []})
    ensure(cfg["mode"] in {"off", "shadow", "live"} and isinstance(cfg["categories"], list)
           and set(cfg["categories"]) <= CATEGORIES)
    if set(cfg["categories"]) & scope.TIERS:
        ensure(set(cfg["categories"]) == scope.TIERS and cfg.get("release") == "comin"
               and type(cfg.get("proposals")) is bool)
    return cfg


def plan(n, root=gate.STATE):
    base = api("commits/master")["sha"]
    s = snapshot(n, base)
    data = read_json(root / "reviews.json", empty())
    report = data["reviews"].get(key(s))
    reasons = admit(s, data, policy(root), gate.today())
    if (root / "review-paused").exists() or not (root / "reviews.json").exists():
        reasons.append("paused-or-no-ledger")
    if not protected(api("rules/branches/master")):
        reasons.append("missing-protection")
    return {**{k:s[k] for k in ("number", "base", "head", "run", "ci", "class", "draft")},
            "decision": "HUMAN_REQUIRED" if "manual-category" in reasons else
                        "BLOCKED" if reasons else "RECHECK_REQUIRED",
            "verdict": report and report["verdict"], "reasons": reasons,
            "history": history(data, s["class"], gate.today()), "write": False}


if __name__ == "__main__":
    try:
        print(json.dumps(plan(int(os.environ["REVIEW_NUMBER"]))))
    except (KeyError, ValueError, OSError, RuntimeError, TypeError, subprocess.TimeoutExpired):
        sys.exit("Review evidence unavailable. No changes made.")
