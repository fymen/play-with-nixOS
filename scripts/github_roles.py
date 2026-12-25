"""Pinned identities for fymen/play-with-nixOS. Contains no credentials."""
from pathlib import Path
import base64
import json
import os
import re
import socket
import stat
import subprocess

OWNER = 15723862
REPO = "fymen/play-with-nixOS"
REPO_ID = 735209840
CHECK = "agent-review"
READY = ("mutation($id:ID!){markPullRequestReadyForReview(input:{pullRequestId:$id})"
         "{pullRequest{id isDraft}}}")
SHA = re.compile("[0-9a-f]{40}")
BRANCH = re.compile(r"codex/(?:daily|weekly)-[a-z0-9][a-z0-9-]{1,70}")
ROLES = {
    "developer": (6391379, 373509328, 197332005),
    "reviewer": (6391381, 373509360, 197332026),
    "maintainer": (6391382, 373509388, 197332063),
}
QUERY = """
query($after:String) {
  viewer { databaseId }
  repository(owner:"fymen",name:"play-with-nixOS") {
    databaseId
    owner { ... on User { databaseId } }
    issues(first:25,after:$after,states:[OPEN],orderBy:{field:CREATED_AT,direction:ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id number state title body lastEditedAt createdAt
        author { ... on User { databaseId } ... on Bot { login id } }
        comments(first:1) { totalCount }
        labels(first:50) { totalCount nodes { name } }
        timelineItems(last:50,itemTypes:[LABELED_EVENT,UNLABELED_EVENT,REOPENED_EVENT,RENAMED_TITLE_EVENT,TRANSFERRED_EVENT]) {
          nodes {
            __typename
            ... on LabeledEvent { id createdAt actor { ... on User { databaseId } ... on Bot { id login } } label { name } }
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


PERMISSIONS = {
    "developer": dict(contents="write", pull_requests="write"),
    "reviewer": dict(actions="read", checks="write", contents="read", issues="read", pull_requests="read"),
    "maintainer": dict(actions="read", checks="read", contents="write", issues="write",
                       pull_requests="write", statuses="write"),
}
SOCKET = "/run/play-with-nixos-{}.sock"
RUNTIME = Path.home() / ".local/state/play-with-nixos/runtime/scripts"


def require(ok):
    if not ok:
        raise ValueError("Identity verification failed")


def active():
    # No environment toggle, and no fallback to a desktop login after installation.
    return Path(__file__).resolve().parent == RUNTIME


def login(role):
    require(role in ROLES)
    return "fymen-" + role + "[bot]"


def bot(user, role):
    return bool(user and user.get("type") == "Bot" and user.get("id") == ROLES[role][1]
                and user.get("login") == login(role))


def issue_bot(user):
    return bool(active() and user and user.get("login") == login("maintainer")
                and user.get("id") == "BOT_kgDOFkNNDA")


def human(user):
    return bool(user and user.get("id") == OWNER and user.get("type", "User") == "User")


def author(user):
    return bot(user, "developer") if active() else human(user)


def coordinator(user):
    return bot(user, "maintainer") if active() else human(user)


def feedback(user):
    # Keep historical owner receipts for quota reconciliation, never use them
    # to pass an app check or qualify a new automatic merge.
    return human(user) or active() and bot(user, "maintainer")


def call(role, op, **fields):
    require(role in ROLES and active())
    path = SOCKET.format(role)
    info = os.lstat(path)
    require(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(180)
        channel.connect(path)
        channel.sendall(json.dumps(dict(op=op, **fields)).encode() + b"\n")
        with channel.makefile("rb") as stream:
            result = json.loads(stream.readline(32*1024*1024))
    require(result.get("role") == role and result.get("ok") is True)
    return result["value"]


def author_args():
    name = login("developer")
    return ("-c", "user.name=" + name, "-c",
            f"user.email={ROLES['developer'][1]}+{name}@users.noreply.github.com",
            "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null")


def verify():
    for role, (app, uid, install) in ROLES.items():
        require(call(role, "identity") == [app, uid, install, REPO_ID])


def api(path, args=(), method=None, payload=None):
    require(tuple(args) in ((), ("--paginate", "--slurp")))
    return call("maintainer", "api", path=path, paginate=bool(args), method=method, payload=payload)


def proof(number, base, head, kind):
    require(type(number) is int and number > 0 and SHA.fullmatch(base) and SHA.fullmatch(head)
            and kind in {"automatic", "owner", "probe"})
    return f"review-v1/{REPO_ID}/{number}/{base}/{head}/{kind}"


def passed(row, n, base, head, kind):
    return (row.get("name") == CHECK and row.get("head_sha") == head and
            (row.get("app") or {}).get("id") == ROLES["reviewer"][0] and
            row.get("external_id") == proof(n, base, head, kind) and
            row.get("status") == "completed" and row.get("conclusion") == "success")


def check_run(s, report, kind="automatic"):
    return call("reviewer", "check", number=s["number"], base=s["base"], head=s["head"],
                kind=kind, verdict=report["verdict"], reason=report["reason"])


def require_pass(s):
    result = api(f"repos/{REPO}/commits/{s['head']}/check-runs?check_name={CHECK}&filter=latest&per_page=100")
    require(result["total_count"] == len(result["check_runs"]) < 100)
    rows = [r for r in result["check_runs"] if r.get("app", {}).get("id") == ROLES["reviewer"][0]]
    require(len(rows) == 1 and passed(rows[0], s["number"], s["base"], s["head"], "automatic"))


def push(directory, branch, old, head, base):
    """Transfer commit objects only. Git credentials never enter a worktree or its configuration."""
    require(BRANCH.fullmatch(branch) and all(SHA.fullmatch(v) for v in (base, head)) and
            (old is None or SHA.fullmatch(old)))
    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", *args], cwd=directory, check=True,
                              capture_output=True, timeout=60).stdout
    require(git("rev-parse", "HEAD").decode().strip() == head and not git("status", "--porcelain"))
    bundle = git("bundle", "create", "-", "HEAD", "^" + base)
    require(0 < len(bundle) <= 8*1024*1024)
    require(call("developer", "push", branch=branch, old=old, base=base, head=head,
                 bundle=base64.b64encode(bundle).decode()) == head)


def draft(branch, head, title, body):
    row = call("developer", "draft", branch=branch, head=head, title=title, body=body)
    require(author(row["user"]) and row["head"]["sha"] == head and row["draft"] is True
            and row["base"]["ref"] == "master" and row["head"]["ref"] == branch)
    return f"https://github.com/{REPO}/pull/{int(row['number'])}"
