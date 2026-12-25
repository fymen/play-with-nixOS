"""Public, owner-bound Issue controller proposals. Shared by the worker and Developer broker."""
from datetime import datetime
import hashlib
import json
import re

import github_roles as roles
import issue_lifecycle as life
from github_roles import require


# No new paths, system services, identity, review, deployment or grant-verification modules.
FILES = frozenset({"docs/issue-intake.org", "docs/issue-webhook.org"}) | {
    f"scripts/{prefix}issue_{name}.py"
    for name in ("comments", "queue", "worker") for prefix in ("", "test_")
}
COMMAND = re.compile(r"/agent approve-implementation ([0-9a-f]{32})")
BRANCH = re.compile(r"codex/daily-l5-([1-9][0-9]{0,9})-([0-9a-f]{32})")
PREFIX = "**建议方案** · **Agent 自动回复**\n\n"
NOTICE = "仅批准上述方案在所列文件内开发、验证并提交禁止部署的草稿。合并和更新运行器仍须分别审批。"
DETAILS = re.compile(r"(?P<summary>[^\n]+)\n\nL5 方案基线 (?P<base>[0-9a-f]{40})\n"
                     r"允许修改 (?P<paths>[^\n]+)\n" + re.escape(NOTICE) +
                     r"\n\n`(?P<command>/agent approve-implementation [0-9a-f]{32})`")
TAG = re.compile(r"<!-- (daily-issue-([1-9][0-9]{0,9})-[a-f0-9]{24}) plan -->")


def owner(row):
    return (roles.human(row.get("user")) and row["user"].get("type") == "User"
            and not row.get("performed_via_github_app") and type(row.get("id")) is int
            and row["id"] > 0 and row.get("created_at") and row["created_at"] == row.get("updated_at"))


def snapshot(number, title, body, labels, rows):
    """Stable across REST/GraphQL and progress label changes. Bind all prior owner input."""
    require(type(number) is int and 0 < number < 10**10)
    require(not life.conflict(labels) and not labels & {life.PAUSE, "status:review", "source:agent"})
    require(not any(s.startswith("host:") and s not in {"host:desktop", "host:laptop", "host:vps"}
                    for s in labels))
    def normalize(text):
        return (text or "").replace("\r\n", "\n")
    context = [(c["id"], c["updated_at"], normalize(c["body"])) for c in rows if roles.human(c["user"])]
    return [roles.REPO_ID, number, normalize(title), normalize(body),
            sorted(s for s in labels if s.startswith(("task:", "auth:", "host:"))), context]


def proposal(state, task, base, summary, paths):
    tag = f"<!-- {task} plan -->"
    match = TAG.fullmatch(tag)
    require(match and int(match[2]) == state[1] and roles.SHA.fullmatch(base))
    require(summary and summary.isprintable() and len(summary) <= 400)
    require(paths and sorted(set(paths)) == paths and set(paths) <= FILES)
    data = ["issue-implementation-v1", state, task, base, summary, paths]
    ident = hashlib.sha256(json.dumps(data).encode()).hexdigest()[:32]
    return (PREFIX + summary + "\n\nL5 方案基线 " + base + "\n允许修改 " + " ".join(paths)
            + "\n" + NOTICE + "\n\n`/agent approve-implementation " + ident + "`"
            + "\n\n" + tag)


def approval(number, title, body, labels, rows, *, publishing=True):
    """Reconstruct the canonical offer from live data. Never trust the command alone."""
    require(rows and len(rows) < 100 and len({c["id"] for c in rows}) == len(rows))
    require(rows == sorted(rows, key=lambda c: (c["created_at"], c["id"])))
    index = next((i for i in reversed(range(len(rows))) if
                  roles.bot(rows[i]["user"], "maintainer") and rows[i]["body"].startswith(PREFIX)), None)
    require(index is not None)
    plan = rows[index]
    after = rows[index+1:]
    # Queue reconciliation still needs the task ID after its terminal feedback is posted.
    if publishing:
        require(not any(roles.bot(c["user"], "maintainer") and
                        re.search(r"<!-- daily-issue-\S+ (blocked|draft) -->$", c["body"]) for c in after))
    command, = [c for c in after if roles.human(c["user"])
                and not (owner(c) and c["body"].strip() == "/agent status")]
    match = COMMAND.fullmatch(command["body"].strip())
    require(owner(command) and match and plan["created_at"] == plan["updated_at"]
            and datetime.fromisoformat(plan["created_at"]) < datetime.fromisoformat(command["created_at"]))
    ident = match[1]
    content, _, marker = plan["body"].removeprefix(PREFIX).rpartition("\n\n")
    tag, details = TAG.fullmatch(marker), DETAILS.fullmatch(content)
    require(tag and details and details["command"] == command["body"].strip())
    base, paths, summary = details["base"], details["paths"].split(), details["summary"]
    state = snapshot(number, title, body, labels, rows[:index])
    require(proposal(state, tag[1], base, summary, paths) == plan["body"])
    return dict(plan=ident, base=base, paths=paths, summary=summary, command=command["id"],
                comment=plan["id"], created=plan["created_at"], branch=f"codex/daily-l5-{number}-{ident}")


HINT_OPEN = "<!-- agent-l5-approval:v1 -->"
HINT_CLOSE = "<!-- /agent-l5-approval:v1 -->"


def approval_command(head, base):
    require(roles.SHA.fullmatch(head) and roles.SHA.fullmatch(base))
    return f"/agent approve-l5 {head} {base}"


def approval_hint(head, base):
    return (f"{HINT_OPEN}\n### 本人审批（L5）\n\n"
            "审阅本次改动后，如同意，请复制下方整行，在本 PR 的 Conversation 中单独发表评论。"
            "仅接受你本人发送且未经编辑的评论。\n\n"
            f"```text\n{approval_command(head, base)}\n```\n\n"
            "指令依次绑定当前 PR 提交和 master 提交。任一提交变化后请重新审阅。"
            "正文不代表批准，合并和更新运行器仍须分别授权。\n"
            f"{HINT_CLOSE}")


def draft_details(number, grant):
    require(grant["branch"] == f"codex/daily-l5-{number}-{grant['plan']}")
    title = f"[agent-no-deploy] Issue #{number} · L5 implementation draft"
    body = (f"Refs #{number}\n\nAgent-Deployment: disabled\n\n"
            f"方案 {grant['plan']}\n\n基线 {grant['base']}\n\n"
            f"本人批准的文件范围\n\n" + "\n".join("- " + p for p in grant["paths"]) +
            "\n\n仅供人工审阅。禁止自动合并、部署或更新运行器。")
    return title, body


def draft(number, grant, head):
    title, body = draft_details(number, grant)
    return title, body + "\n\n" + approval_hint(head, grant["base"])


def refreshed_body(pr):
    """Only migrate our exact old template or replace one intact generated block."""
    head, base, body = pr["head"], pr["base"], pr["body"]
    match = BRANCH.fullmatch(head["ref"])
    require(match and roles.bot(pr["user"], "developer") and pr["state"] == "open"
            and pr["draft"] is True and pr["auto_merge"] is None and base["ref"] == "master"
            and all(side["repo"]["id"] == roles.REPO_ID for side in (head, base))
            and isinstance(body, str) and 0 < len(body) <= 48000)
    # GitHub's editor can use CRLF. Normalize only for checks, never rewrite surrounding text.
    body = body.replace("\r\n", "\n")
    # The implementation grant stays pinned even when master advances.
    original = re.search(r"\n\n基线 ([0-9a-f]{40})\n\n本人批准的文件范围\n\n((?:- [^\n]+\n)+)", body)
    require(original)
    paths = [p[2:] for p in original[2].splitlines()]
    require(paths == sorted(set(paths)) and set(paths) <= FILES)
    title, description = draft_details(int(match[1]), dict(branch=head["ref"], plan=match[2],
                                                           base=original[1], paths=paths))
    require(pr["title"] == title and body.startswith(description))
    if body == description:
        return pr["body"] + "\n\n" + approval_hint(head["sha"], base["sha"])
    require(body.count(HINT_OPEN) == body.count(HINT_CLOSE) == body.count("/agent approve-l5") == 1)
    _, _, rest = body.partition(HINT_OPEN)
    block, end, _ = rest.partition(HINT_CLOSE)
    pair = re.search(r"\n/agent approve-l5 ([0-9a-f]{40}) ([0-9a-f]{40})\n", block)
    require(pair and end and HINT_OPEN + block + end == approval_hint(*pair.groups()))
    return pr["body"].replace(pair[0].strip(), approval_command(head["sha"], base["sha"]))
