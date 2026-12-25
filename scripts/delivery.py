"""Prepare isolated tasks and review changes. Previews use local Git only."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import issue_queue
import maintenance_gate
import maintenance as m
from vps_plan import SYSTEMS


REPOSITORY = "fymen/play-with-nixOS"
BASE = "refs/remotes/origin/master"
TASK = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SHA = re.compile(r"[0-9a-f]{40}")


def git(*args):
    return os.fsdecode(m.run(["git", "--no-optional-locks", *args]).stdout).rstrip("\n")


def commit(ref):
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}")


def check_slug(slug):
    if len(slug) > 64 or not TASK.fullmatch(slug):
        raise ValueError("Use a short lowercase task name with single hyphens")


def worktree(task, create):
    check_slug(task)
    branch = "codex/" + task
    base = commit(BASE)
    # The first entry is the main checkout, even from a linked worktree.
    first = git("worktree", "list", "--porcelain", "-z").split("\0", 1)[0]
    main = Path(first.removeprefix("worktree "))
    if not main.is_absolute():
        raise ValueError("Could not identify the main checkout")
    path = main.with_name(f"{main.name}-codex-{task}")
    if os.path.lexists(path) or git("for-each-ref", "--format=%(refname)",
                                   "refs/heads/" + branch, "refs/remotes/origin/" + branch):
        raise ValueError("Task branch or worktree already exists")
    if create:
        git("worktree", "add", "--no-track", "-b", branch, str(path), base)
    return {"branch": branch, "base": base, "path": str(path), "created": create}


def level(path):
    """Conservative review hints. A path never grants permission to act."""
    if (path in {"AGENTS.md", "docs/security.org", "scripts/delivery.py", "scripts/issue_queue.py",
                 "scripts/honk_snapshot.py", "scripts/relay_users.py", "scripts/ci_checks.py"}
            or path.startswith(("inventory/", ".github/workflows/", "skills/", "scripts/evolution"))
            or path in {"scripts/pr_review.py", "scripts/review_code.py", "scripts/review_runner.py", "scripts/issue_worker.py", "scripts/maintenance_gate.py", "scripts/issue_comments.py", "scripts/issue_lifecycle.py"}
            or "secrets" in Path(path).parts
            or path.endswith((".age", ".pem", ".key", "hardware-configuration.nix", "configuration.nix"))
            or path in {"hosts/laptop/media.nix", "scripts/laptop-media.sh"}):
        return 5
    if path.startswith("deploy/") or path in {
        "Makefile", "scripts/vps_plan.py", "flake.nix", "scripts/rollout.py",
        "scripts/rollout-worker.sh", "scripts/doctor.py", "scripts/comin_accept.py", "system/comin-acceptance.nix",
    }:
        return 4
    if (path.startswith("docs/") or path in {"Readme.org", "agents.org", ".github/pull_request_template.md"}
            or (path.startswith("scripts/test_") and path.endswith(".py"))):
        return 1
    return 2


def review(base="origin/master"):
    if base != "origin/master" and not SHA.fullmatch(base):
        raise ValueError("Use origin/master or the full base commit SHA")
    target = commit(BASE if base == "origin/master" else base)
    head = commit("HEAD")
    fork = git("merge-base", target, head)
    diff = ("diff", "--no-renames", "--no-ext-diff", "--name-only")
    committed = set(m.git_paths(*diff, fork, head))
    # Preserve both views if an unstaged edit reverses an indexed change.
    pending = set(m.git_paths(*diff, "--cached", head))
    pending.update(m.git_paths(*diff))
    pending.update(m.git_paths("ls-files", "--others", "--exclude-standard"))
    paths = committed | pending
    levels = {name: "L" + str(level(name)) for name in sorted(paths)}
    return {"base": target, "mergeBase": fork, "head": head,
            "branch": git("branch", "--show-current") or None,
            "committed": sorted(committed), "pending": sorted(pending),
            "reviewLevel": max(levels.values(), default="L0"), "levels": levels,
            **m.describe_changes(paths, SYSTEMS)}


def markdown(report):
    # Never interpolate paths, commit messages, arbitrary refs or diff contents
    # into a public PR or Actions step summary.
    names = report["affected"]
    hosts = ", ".join(names) or "无已知系统配置变更"
    checks = [f"- [ ] `make {cmd}`" for cmd in report["checks"]]
    checks.extend(f"- [ ] `make cost HOST={name}`" for name in names)
    return "\n".join([
        "## 变更范围", "",
        f"- 版本 `{report['mergeBase'][:12]}` → `{report['head'][:12]}`",
        f"- 共 {len(report['changes'])} 个路径，含 {len(report['pending'])} 个未提交路径",
        f"- 涉及主机 {hosts}",
        f"- 建议复核等级 {report['reviewLevel']}，仅按路径估计，不代表授权",
        "", "## 待核对", "", *checks,
        "- [ ] 记录实际验证结果、未验证项和恢复方式",
        "- [ ] 独立审查差异、敏感信息和合并后的发布范围",
        "", "合并到 master 可能推进 VPS 部署分支。请单独确认合并与部署权限。",
    ])


def draft(report, publish, issue_task=""):
    branch = report["branch"] or ""
    if not branch.startswith("codex/"):
        raise ValueError("Draft PRs require a codex/ task branch")
    slug = branch.removeprefix("codex/")
    check_slug(slug)
    if not report["changes"]:
        raise ValueError("No changes to review")
    title = slug.replace("-", " ").capitalize()
    body = markdown(report)
    if slug.startswith("daily-issue-"):
        if issue_task and issue_task != slug:
            raise ValueError("Conflicting Issue task")
        issue_task = slug
    if issue_task:
        ticket = issue_queue.TASK.fullmatch(issue_task)
        if not ticket or (slug != issue_task and not issue_queue.WEEK.fullmatch(slug)):
            raise ValueError("Unexpected Issue task or branch")
        body = f"Refs #{ticket[1]}\n\n" + body
        title = f"Issue #{ticket[1]} maintenance"
    result = {"baseBranch": "master", "title": title, "body": body, "published": False}
    if not publish:
        return result
    if report["pending"] or not report["committed"]:
        raise ValueError("Commit the intended changes separately and use a clean worktree")
    if publish != report["head"] or not SHA.fullmatch(publish):
        raise ValueError("PUBLISH must match the full reviewed HEAD commit")
    # Explicit --head prevents gh from offering to fork or push. Check both
    # remote tips against the reviewed local refs before creating anything.
    url = git("remote", "get-url", "origin")
    if url not in {f"git@github.com:{REPOSITORY}.git", f"https://github.com/{REPOSITORY}.git",
                   f"https://github.com/{REPOSITORY}"}:
        raise ValueError("Expected the configured GitHub repository as origin")
    refs = {"refs/heads/master": report["base"], "refs/heads/" + branch: publish}
    remote = git("ls-remote", "--refs", "origin", *refs)
    if {ref: oid for oid, ref in (row.split("\t") for row in remote.splitlines())} != refs:
        raise ValueError("Remote base or feature branch differs from the reviewed revisions")
    if issue_task:
        try:
            issue_queue.actionable(issue_task)
        except (OSError, ValueError, RuntimeError, LookupError, TypeError, AttributeError, subprocess.TimeoutExpired):
            raise ValueError("Cannot confirm current Issue authorization") from None
    if slug.startswith("daily-honk-"):
        import honk_snapshot
        try:
            honk_snapshot.run("verify", publish)
        except (honk_snapshot.Blocked, OSError, ValueError, RuntimeError, LookupError, subprocess.TimeoutExpired):
            raise ValueError("Honk snapshot verification failed") from None
    if branch.startswith(maintenance_gate.AUTO):
        import ci_checks
        if ci_checks.cost_report(False, base=report["base"], gate=True, emit=False):
            raise ValueError("Incremental cost requires manual review")
        maintenance_gate.allow_publish(issue_task)
    if review() != report:
        raise ValueError("Worktree changed during preflight")
    if issue_task:
        issue_queue.actionable(issue_task)
    response = subprocess.run(
        ["gh", "pr", "create", "--repo", "github.com/" + REPOSITORY, "--draft",
         "--base", "master", "--head", branch, "--title", title, "--body-file", "-"],
        cwd=m.ROOT, input=body, text=True, capture_output=True, timeout=60,
        env={**os.environ, "GH_PROMPT_DISABLED": "1"},
    )
    if response.returncode:
        raise RuntimeError("Check GitHub for an existing draft and verify CLI access before retrying")
    return {**result, "published": True, "url": response.stdout.strip()}


def main(command):
    fmt = os.getenv("MAINT_FORMAT", "text")
    task, base, create, publish = (os.getenv("DELIVERY_" + key, "")
                                   for key in ("TASK", "BASE", "CREATE", "PUBLISH"))
    try:
        if fmt not in ("text", "json") and not (command == "review" and fmt == "markdown"):
            raise ValueError("Use text or json, or markdown for review")
        if command == "worktree" and not (base or publish) and create in ("", "0", "1"):
            report = worktree(task, create == "1")
        elif command == "review" and not (task or create or publish):
            report = review(base or "origin/master")
        elif command == "draft-pr" and not (task or base or create):
            scope = review()
            report = {**scope, **draft(scope, publish, os.getenv("DELIVERY_ISSUE_TASK", ""))}
        else:
            raise ValueError("Unexpected options for this delivery command")
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        error = "Timeout. Check the operation before retrying" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        if fmt == "json":
            print(json.dumps({"command": command, "status": "failed", "error": error}))
        else:
            print(error, file=sys.stderr)
        return 1
    if fmt == "json":
        print(json.dumps({"command": command, "status": "passed", **report}))
    elif command == "review":
        print(markdown(report))
        if fmt == "text":
            for path, risk in report["levels"].items():
                print(risk, repr(path))
    elif command == "draft-pr":
        print(report.get("url") or f"# {report['title']}\n\n{report['body']}")
    else:
        print("Created" if report["created"] else "Preview", report["branch"], report["base"], report["path"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
