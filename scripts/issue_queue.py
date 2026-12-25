"""Read owner-confirmed requests. Only explicit feedback subcommands can write."""
import argparse
from datetime import datetime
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
import issue_comments as comments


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
        data = api("graphql", payload={"query": QUERY, "variables": {"after": after}})
        if data.get("errors"):
            raise ValueError("Partial response")
        repo = data["data"]["repository"]
        if (data["data"]["viewer"]["databaseId"] != OWNER or repo["databaseId"] != REPO_ID
                or repo["owner"]["databaseId"] != OWNER):
            raise ValueError("Unexpected repository or account")
        page = repo["issues"]
        for issue in page["nodes"]:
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


def label_grant(issue, transition=None):
    """Require an unambiguous live label and a matching owner grant after edits."""
    number = issue["number"]
    if (type(number) is not int or not 0 < number < 10**10 or issue["state"] != "OPEN"
            or (issue["author"] or {}).get("databaseId") != OWNER):
        return None
    labels = {label["name"] for label in issue["labels"]["nodes"]}
    if len(labels) != issue["labels"]["totalCount"]:
        return None
    states = {l for l in labels if l.startswith("agent:")}
    if transition:
        if transition not in states:
            return None
        states.remove(transition)
        labels.remove(transition)
    if states not in ({"agent:ready"}, {"agent:planning"}, {"agent:approved"}):
        return None
    label, = states
    priorities = [l[9:] for l in labels if l.startswith("priority:")]
    if len(priorities) > 1 or (priorities and priorities[0] not in PRIORITIES):
        return None
    grant = None
    for event in reversed(issue["timelineItems"]["nodes"]):
        if event["__typename"] not in ("LabeledEvent", "UnlabeledEvent"):
            # Reopening, transferring and renaming require a new grant.
            return None
        # Removing a pause must never resurrect a prior grant.
        if event["label"]["name"] == "agent:paused":
            return None
        if event["label"]["name"] == label:
            grant = event
            break
    if (not grant or grant["__typename"] != "LabeledEvent"
            or (grant["actor"] or {}).get("databaseId") != OWNER or not grant["id"]):
        return None
    if issue["lastEditedAt"] and datetime.fromisoformat(issue["lastEditedAt"]) >= datetime.fromisoformat(grant["createdAt"]):
        return None
    snapshot = [issue["id"], number, grant["id"], sorted(labels),
                issue["title"], issue["body"], issue["lastEditedAt"]]
    revision = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()[:24]
    return {"number": number, "mode": label[6:], "task": f"daily-issue-{number}-{revision}",
            "priority": priorities[0] if priorities else "normal",
            "hosts": sorted(l[5:] for l in labels if l in ("host:desktop", "host:laptop", "host:vps"))}


def classify(issue, transition=None):
    base = label_grant(issue, transition)
    if not issue.get("_comments"):
        return base
    labels = {l["name"] for l in issue["labels"]["nodes"]}
    n = issue["number"]
    if (type(n) is not int or not 0 < n < 10**10 or issue["state"] != "OPEN"
            or (issue["author"] or {}).get("databaseId") != OWNER
            or len(labels) != issue["labels"]["totalCount"]):
        return None
    if transition:
        if transition not in labels:
            return None
        labels.remove(transition)
    priorities = [l[9:] for l in labels if l.startswith("priority:")]
    if len(priorities) > 1 or (priorities and priorities[0] not in PRIORITIES):
        return None
    result = comments.resolve(issue, labels, OWNER, base, transition)
    if not result:
        return base
    mode, latest, grant, context = result
    if mode == "paused":
        return None
    original = next((l for l in labels if l.startswith("agent:")), None)
    snapshot = [issue["id"], n, issue["title"], issue["body"], issue["lastEditedAt"],
                sorted(labels), base and base["task"], mode, grant, latest["id"], context]
    revision = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()[:24]
    return {"number": n, "mode": mode, "task": f"daily-issue-{n}-{revision}",
            "comment": latest["id"], "original": original,
            "priority": priorities[0] if priorities else "normal",
            "hosts": sorted(l[5:] for l in labels if l in ("host:desktop", "host:laptop", "host:vps"))}


def require(task, mode=None, transition=None):
    match = TASK.fullmatch(task)
    if not match:
        raise ValueError("Invalid request")
    for issue in issues():
        if issue["number"] != int(match[1]):
            continue
        item = classify(issue, transition)
        if item and item["task"] == task and (not mode or item["mode"] == mode):
            return item, issue
    raise ValueError("No matching live owner grant")


def actionable(task):
    item, issue = require(task)
    if item["mode"] not in ("ready", "approved"):
        raise ValueError("No live development grant")
    return item, issue


def endpoint(item):
    return f"repos/{REPO}/issues/{item['number']}"


def marker(item, kind):
    return f"<!-- {item['task']} {kind} -->"


def posted(item, kind):
    pages = api(endpoint(item) + "/comments?per_page=100", "--paginate", "--slurp")
    return any((comment["user"] or {}).get("id") == OWNER and marker(item, kind) in comment["body"]
               for page in pages for comment in page)


def queue():
    tasks = []
    ignored = []
    for issue in issues():
        item = classify(issue)
        if not item:
            ignored.append(issue["number"])
        elif item.get("original") == "agent:blocked" and posted(item, "blocked"):
            ignored.append(issue["number"])
        elif item["mode"] != "planning" or not posted(item, "plan"):
            tasks.append(item)
    tasks.sort(key=lambda i: (PRIORITIES.index(i["priority"]), i["number"]))
    return {"queue": tasks, "ignored": ignored}


def move(item, status):
    # Adding before removing leaves an inert conflict if interrupted.
    task = item["task"]
    path = endpoint(item) + "/labels"
    require(task)
    original = item.get("original", "agent:" + item["mode"])
    if original == status:
        return
    api(path, method="POST", payload={"labels": [status]})
    require(task, transition=status)
    if original:
        api(path + "/" + original, method="DELETE")


def reply_body(message, hidden_marker, heading=None):
    # Keep the plan heading first for existing approval readers.
    title = "**Agent 自动回复**"
    if heading:
        title = f"**{heading}** · {title}"
    return f"{title}\n\n{message}\n\n{hidden_marker}"


def feedback(task, kind, summary):
    item, _ = require(task, "planning" if kind == "plan" else None)
    if (kind not in ("plan", "blocked") or not summary.strip() or len(summary) > 400 or not summary.isprintable()
            or re.search(r"(?i)password|token|secret|bearer|密钥|密码|令牌|\d+\.\d+\.\d+\.\d+|[a-z0-9-]+\.[a-z]{2,}", summary)
            or re.search(r"[@<>#\x60/\\\[\]{}]|[a-zA-Z0-9_+=.-]{24,}|://", summary)):
        raise ValueError("Review public summary")
    if not posted(item, kind):
        heading = "建议方案" if kind == "plan" else "需要确认"
        require(task)
        api(endpoint(item) + "/comments", method="POST",
            payload={"body": reply_body(summary, marker(item, kind), heading)})
    if kind == "blocked":
        move(item, "agent:blocked")


def validate_draft(task, pr_number, head):
    if pr_number <= 0 or not re.fullmatch(r"[0-9a-f]{40}", head):
        raise ValueError("Invalid PR")
    item, _ = actionable(task)
    pr = api(f"repos/{REPO}/pulls/{pr_number}")
    branch = pr["head"]["ref"]
    if (pr["state"] != "open" or pr["draft"] is not True or pr["user"]["id"] != OWNER
            or pr["base"]["repo"]["id"] != REPO_ID or pr["base"]["ref"] != "master"
            or pr["head"]["repo"]["id"] != REPO_ID or pr["head"]["sha"] != head
            or not (branch == "codex/" + task or
                    (branch.startswith("codex/") and WEEK.fullmatch(branch[6:])))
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
        message = f"本地验证已通过，已创建草稿 PR #{pr_number}，请查看 CI 结果并人工审查。"
    if not posted(item, stage):
        actionable(task)
        api(endpoint(item) + "/comments", method="POST",
            payload={"body": reply_body(message, marker(item, stage))})


def review(task, pr_number, head):
    move(validate_draft(task, pr_number, head), "agent:review")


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
                    _, _, grant, context = comments.resolve(issue, labels, OWNER, label_grant(issue))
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
