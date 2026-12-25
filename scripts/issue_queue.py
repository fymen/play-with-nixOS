"""Read owner-confirmed requests. Only explicit feedback subcommands can write."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import maintenance
import github_roles as roles
import agent_scope as scope
import issue_lifecycle as life
import issue_comments as comments
import issue_implementation as implementation


OWNER = 15723862
REPO_ID = 735209840
REPO = "fymen/play-with-nixOS"
TASK = re.compile(r"daily-issue-([1-9][0-9]{0,9})-[a-f0-9]{24}")
WEEK = re.compile(r"weekly-[0-9]{4}-w[0-9]{2}")
PRIORITIES = ("high", "normal", "low")
QUERY = """
query($after:String) {
  viewer { databaseId }
  repository(owner:"fymen",name:"play-with-nixOS") {
    databaseId
    owner { ... on User { databaseId } }
    issues(first:25,after:$after,states:[OPEN],filterBy:{createdBy:"fymen"},orderBy:{field:CREATED_AT,direction:ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id number state title body lastEditedAt createdAt
        author { ... on User { databaseId } }
        comments(first:1) { totalCount }
        labels(first:50) { totalCount nodes { name } }
        timelineItems(last:50,itemTypes:[LABELED_EVENT,UNLABELED_EVENT,REOPENED_EVENT,RENAMED_TITLE_EVENT,TRANSFERRED_EVENT]) {
          nodes {
            __typename
            ... on LabeledEvent { id createdAt actor { ... on User { databaseId } } label { name } }
            ... on UnlabeledEvent { createdAt label { name } }
            ... on ReopenedEvent { createdAt }
            ... on RenamedTitleEvent { createdAt }
            ... on TransferredEvent { createdAt }
          }
        }
      }
    }
  }
}
"""


def api(path, *args, method=None, payload=None):
    if roles.active():
        return roles.api(path, args, method, payload)
    command = ["gh", "api", "--hostname", "github.com", path, *args]
    if method:
        command.extend(["--method", method])
    if payload is not None:
        command.extend(["--input", "-"])
    result = subprocess.run(command, input=json.dumps(payload) if payload is not None else "",
                            cwd=maintenance.ROOT, text=True, capture_output=True, timeout=45,
                            env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    if result.returncode:
        raise RuntimeError("GitHub request failed")
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise RuntimeError("Invalid GitHub response") from None


def issues():
    after = None
    seen = set()
    while True:
        data = api("graphql", payload={"query": roles.QUERY if roles.active() else QUERY, "variables": {"after": after}})
        if data.get("errors"):
            raise ValueError("Partial response")
        repo = data["data"]["repository"]
        if (data["data"]["viewer"]["databaseId"] != (roles.ROLES["maintainer"][1] if roles.active() else OWNER) or repo["databaseId"] != REPO_ID
                or repo["owner"]["databaseId"] != OWNER):
            raise ValueError("Unexpected repository or account")
        page = repo["issues"]
        for issue in page["nodes"]:
            if roles.active() and not known_author(issue):
                continue
            if issue["number"] in seen:
                raise ValueError("Inconsistent pagination")
            seen.add(issue["number"])
            total = issue["comments"]["totalCount"]
            if total:
                pages = api(endpoint(issue) + "/comments?per_page=100", "--paginate", "--slurp")
                rows = [row for group in pages for row in group]
                if len(rows) != total or len({row["id"] for row in rows}) != total:
                    raise ValueError("Comments changed during pagination")
                issue["_comments"] = sorted(rows, key=lambda c: (c["created_at"], c["id"]))
            yield issue
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]
        if not cursor or cursor == after or not page["nodes"]:
            raise ValueError("Missing page")
        after = cursor


def known_author(issue):
    return (issue["author"] or {}).get("databaseId") == OWNER or roles.issue_bot(issue["author"])


def eligible(issue):
    n = issue["number"]
    return (type(n) is int and 0 < n < 10**10 and issue["state"] == "OPEN"
            and known_author(issue)
            and len(life.names(issue)) == issue["labels"]["totalCount"])


def from_agent(issue):
    return "source:agent" in life.names(issue) or "<!-- evolution-v1:" in (issue.get("body") or "")


def autonomous(*, proposals=False):
    # Import lazily: the review API uses this module for live Issue identity.
    import maintenance_gate as gate
    import pr_review
    cfg = pr_review.policy(gate.STATE)
    if (cfg["mode"] != "live" or set(cfg["categories"]) != scope.TIERS
            or (gate.STATE / "review-paused").exists() or (proposals and not cfg["proposals"])):
        return False
    ledger = pr_review.read_json(gate.STATE / "reviews.json", {})
    return ledger.get("halt") is False and "pending" not in ledger


def dispatchable(root):
    """Health of the controller gates development, even when only a webhook wakes us."""
    import maintenance_gate as gate
    import pr_review
    cfg = pr_review.policy(root)
    if set(cfg["categories"]) == scope.TIERS:
        return root == gate.STATE and autonomous()
    return not (root / "review-paused").exists()


def proposal_grant(issue, labels):
    if not from_agent(issue) or labels & life.WAKE or not autonomous(proposals=True):
        return None
    import maintenance_gate as gate
    import pr_review
    receipts = pr_review.read_json(gate.STATE / "evolution/proposals.json", [])
    return scope.proposal(issue, labels, receipts)


def label_grant(issue):
    """Require a fresh owner event for each independent authority dimension."""
    labels = life.names(issue)
    required = labels & (life.TASKS | {life.AUTH})
    if (not eligible(issue) or not required or life.conflict(labels)
            or life.PAUSE in labels or "status:review" in labels):
        return None
    grants = {}
    times = {}
    for event in reversed(issue["timelineItems"]["nodes"]):
        if event["__typename"] not in ("LabeledEvent", "UnlabeledEvent"):
            return None
        label = event["label"]["name"]
        if label == life.PAUSE or label.startswith("host:"):
            return None
        if label not in required or label in grants:
            continue
        if (event["__typename"] != "LabeledEvent" or not event.get("id")
                or (event.get("actor") or {}).get("databaseId") != OWNER
                or (issue["lastEditedAt"] and comments.stamp(issue["lastEditedAt"]) >=
                    comments.stamp(event["createdAt"]))):
            return None
        # A proposal cannot include its own approval at creation.
        if from_agent(issue) and comments.stamp(event["createdAt"]) <= comments.stamp(issue["createdAt"]):
            return None
        grants[label] = event["id"]
        times[label] = comments.stamp(event["createdAt"])
        if required == grants.keys():
            if life.AUTH in times and times[life.AUTH] < times["task:implement"]:
                return None
            mode = "planning" if "task:plan" in labels else "approved" if life.AUTH in labels else "ready"
            return {"mode": mode, "events": sorted(grants.items())}
    return None


def classify(issue):
    labels = life.names(issue)
    if not eligible(issue) or life.PAUSE in labels or life.conflict(labels) or "status:review" in labels:
        return None
    if any(l.startswith("host:") and l not in {"host:desktop", "host:laptop", "host:vps"} for l in labels):
        return None
    base = label_grant(issue) or proposal_grant(issue, labels)
    result = comments.resolve(issue, labels, OWNER, base)
    if result:
        mode, latest, grant, context = result
        if mode in ("paused", "cancelled", "invalid"):
            return None
    elif base:
        mode, latest, grant, context = base["mode"], None, None, []
    else:
        return None
    n = issue["number"]
    implementation_grant = None
    if mode == "implementation":
        try:
            if (not roles.active() or from_agent(issue) or issue["author"].get("databaseId") != OWNER
                    or len(issue["timelineItems"]["nodes"]) >= 50):
                return None
            proof = implementation.approval(n, issue["title"], issue["body"], labels,
                                            issue["_comments"], publishing=False)
            if proof["command"] != latest["id"] or proof["comment"] != grant[1][0]:
                return None
            implementation_grant = proof
        except (KeyError, TypeError, ValueError, IndexError):
            # A stale or inapplicable command never becomes ordinary development.
            mode, grant = "planning", None
    snapshot = [issue["id"], n, issue["title"], issue["body"], issue["lastEditedAt"],
                sorted(s for s in labels if s.startswith(("task:", "auth:", "host:"))),
                base, mode, grant, latest and latest["id"], context]
    revision = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()[:24]
    item = {"number": n, "mode": mode, "task": f"daily-issue-{n}-{revision}",
            "priority": life.priority(labels),
            "hosts": sorted(l[5:] for l in labels if l in ("host:desktop", "host:laptop", "host:vps"))}
    if from_agent(issue):
        item["proposal"] = True
    if implementation_grant:
        item["implementation"] = implementation_grant
    if latest:
        item["comment"] = latest["id"]
    return item


def require(task, mode=None):
    match = TASK.fullmatch(task)
    if not match:
        raise ValueError("Invalid request")
    for issue in issues():
        if issue["number"] != int(match[1]):
            continue
        item = classify(issue)
        if item and item["task"] == task and (not mode or item["mode"] == mode):
            return item, issue
    raise ValueError("No matching live owner grant")


def actionable(task):
    item, issue = require(task)
    if item["mode"] not in ("ready", "approved", "implementation"):
        raise ValueError("No live development grant")
    return item, issue


def endpoint(item):
    return f"repos/{REPO}/issues/{item['number']}"


def marker(item, kind):
    return f"<!-- {item['task']} {kind} -->"


def posted(item, kind):
    pages = api(endpoint(item) + "/comments?per_page=100", "--paginate", "--slurp")
    return any(roles.feedback(comment["user"]) and marker(item, kind) in comment["body"]
               for page in pages for comment in page)


def queue():
    tasks = []
    ignored = []
    for issue in issues():
        item = classify(issue)
        if not item:
            ignored.append(issue["number"])
        elif any(roles.feedback(row["user"]) and
                 any(marker(item, kind) in row["body"] for kind in ("blocked", "draft", "plan"))
                 for row in issue.get("_comments", [])):
            ignored.append(issue["number"])
        elif item["mode"] != "planning" or not posted(item, "plan"):
            tasks.append(item)
    tasks.sort(key=lambda i: (PRIORITIES.index(i["priority"]), i["number"]))
    return {"queue": tasks, "ignored": ignored}


def set_stage(issue, status, task=None):
    """Only mutate progress labels. Never replace a concurrent owner label."""
    if not eligible(issue) or status not in life.STAGES:
        raise ValueError("Invalid progress")
    target = "status:" + status
    path = endpoint(issue) + "/labels"
    labels = life.names(issue)
    if target not in labels:
        api(path, method="POST", payload={"labels": [target]})
    for old in sorted((labels & life.STATUS) - {target}):
        live = next((i for i in issues() if i["number"] == issue["number"]), None)
        if (not live or not eligible(live) or target not in life.names(live)
                or (life.names(live) - life.STATUS) != (labels - life.STATUS)
                or (task and target != "status:review" and (classify(live) or {}).get("task") != task)):
            raise ValueError("Concurrent update")
        api(path + "/" + old, method="DELETE")


def move(item, status):
    _, issue = require(item["task"])
    set_stage(issue, status, item["task"])


def reply_body(message, hidden_marker, heading=None):
    # Keep the plan heading first for existing approval readers.
    title = "**Agent 自动回复**"
    if heading:
        title = f"**{heading}** · {title}"
    return f"{title}\n\n{message}\n\n{hidden_marker}"


def feedback(task, kind, summary, *, offer=None):
    item, ticket = require(task, "planning" if kind == "plan" and not offer else None)
    if (kind not in ("plan", "blocked") or not summary.strip() or len(summary) > 400 or not summary.isprintable()
            or re.search(r"(?i)password|token|secret|bearer|密钥|密码|令牌|\d+\.\d+\.\d+\.\d+|[a-z0-9-]+\.[a-z]{2,}", summary)
            or re.search(r"[@<>#\x60/\\\[\]{}]|[a-zA-Z0-9_+=.-]{24,}|://", summary)):
        raise ValueError("Review public summary")
    if not posted(item, kind):
        heading = "建议方案" if kind == "plan" else "需要确认"
        message = reply_body(summary, marker(item, kind), heading)
        if offer:
            if (not roles.active() or kind != "plan" or from_agent(ticket)
                    or ticket["author"].get("databaseId") != OWNER):
                raise ValueError("Cannot propose controller implementation")
            base, paths = offer
            state = implementation.snapshot(item["number"], ticket["title"], ticket["body"],
                                            life.names(ticket), ticket.get("_comments", []))
            message = implementation.proposal(state, task, base, summary, paths)
        require(task)
        api(endpoint(item) + "/comments", method="POST", payload={"body": message})
    move(item, "blocked" if kind == "blocked" else "waiting")


def wait_for_plan(task):
    item, _ = require(task)
    if not posted(item, "plan"):
        require(task)
        message = "需要在最新主线上重新核实 L5 实施范围。请单独回复 `/agent plan`，等待带编号的方案。"
        api(endpoint(item) + "/comments", method="POST",
            payload={"body": reply_body(message, marker(item, "plan"), "等待确认")})
    move(item, "waiting")


def validate_draft(task, pr_number, head):
    if pr_number <= 0 or not re.fullmatch(r"[0-9a-f]{40}", head):
        raise ValueError("Invalid PR")
    item, _ = actionable(task)
    pr = api(f"repos/{REPO}/pulls/{pr_number}")
    branch = pr["head"]["ref"]
    if item["mode"] == "implementation":
        proof = item["implementation"]
        if (branch != proof["branch"] or pr["base"]["sha"] != proof["base"]
                or (pr["title"], pr["body"]) != implementation.draft(item["number"], proof, head)):
            raise ValueError("Unverified implementation draft")
    elif not (branch == "codex/" + task or (branch.startswith("codex/") and WEEK.fullmatch(branch[6:]))):
        raise ValueError("Unexpected draft branch")
    if (pr["state"] != "open" or pr["draft"] is not True or not roles.author(pr["user"])
            or pr["base"]["repo"]["id"] != REPO_ID or pr["base"]["ref"] != "master"
            or pr["head"]["repo"]["id"] != REPO_ID or pr["head"]["sha"] != head
            or f"Refs #{item['number']}" not in pr["body"].splitlines()):
        raise ValueError("Unverified draft")
    return item


def progress(task, pr_number=None, head=None):
    if pr_number is None:
        item, _ = actionable(task)
        stage = "started"
        message = "已开始处理，正在核对改动范围和验证条件。"
    else:
        item = validate_draft(task, pr_number, head)
        stage = "draft"
        message = f"本地验证已通过，已创建草稿 PR #{pr_number}，等待 CI 和独立审查。"
        if item.get("mode") == "implementation":
            message = f"已创建禁止部署的草稿 PR #{pr_number}，等待 CI 和本人审查。合并和更新运行器仍须分别审批。"
    if not posted(item, stage):
        actionable(task)
        api(endpoint(item) + "/comments", method="POST",
            payload={"body": reply_body(message, marker(item, stage))})


def review(task, pr_number, head):
    move(validate_draft(task, pr_number, head), "review")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="action", required=True)
    cmds.add_parser("list")
    for name in ("show", "check", "plan", "blocked", "started", "draft", "review"):
        sub = cmds.add_parser(name)
        sub.add_argument("task")
        if name in ("draft", "review"):
            sub.add_argument("pr", type=int)
            sub.add_argument("head")
    args = parser.parse_args()
    try:
        result = {"status": "ok"}
        if args.action == "list":
            result = queue()
        elif args.action in ("show", "check"):
            result, issue = actionable(args.task) if args.action == "check" else require(args.task)
            if args.action == "show":
                result["untrusted"] = {k: issue[k] for k in ("title", "body")}
                if result.get("comment"):
                    labels = {l["name"] for l in issue["labels"]["nodes"]}
                    _, _, grant, context = comments.resolve(
                        issue, labels, OWNER, label_grant(issue) or proposal_grant(issue, labels))
                    result["untrusted"]["replies"] = [body for _, body in context]
                    if result["mode"] == "approved" and isinstance(grant, tuple):
                        result["untrusted"]["plan"] = grant[1][1].split("<!--")[0]
        elif args.action == "started":
            progress(args.task)
        elif args.action == "draft":
            progress(args.task, args.pr, args.head)
        elif args.action == "review":
            review(args.task, args.pr, args.head)
        else:
            feedback(args.task, args.action, sys.stdin.read(402).removesuffix("\n"))
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, LookupError, RuntimeError, AttributeError, TypeError, subprocess.TimeoutExpired):
        print(json.dumps({"status": "blocked", "action": args.action}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
