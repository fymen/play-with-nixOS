"""One isolated socket and one GitHub installation per system service. Never return tokens."""
import base64
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_roles as roles
import issue_implementation as implementation
from github_roles import require, REPO_ID, REPO, OWNER, SHA


ROOT = "/repos/" + REPO


def request(token, method, path, body=None):
    require(path.startswith("/") and not path.startswith("//") and "../" not in path and "#" not in path)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "play-with-nixos",
               "Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    else:
        require(method == "GET" and body is None and re.fullmatch(
            ROOT + r"/issues/[1-9][0-9]{0,9}(?:/(?:comments|events)\?per_page=100)?", path))
    conn = http.client.HTTPSConnection("api.github.com", timeout=35)
    try:
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        response = conn.getresponse()
        if response.status not in (200, 201, 204):
            raise ValueError("GitHub HTTP " + str(response.status))
        raw = response.read(16*1024*1024+1)
        require(len(raw) <= 16*1024*1024)
        return json.loads(raw) if raw else {}
    finally:
        conn.close()


def jwt(app, key):
    def encode(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=")
    now = int(time.time())
    claims = json.dumps(dict(iat=now-60, exp=now+300, iss=str(app))).encode()
    data = encode(b'{"alg":"RS256","typ":"JWT"}') + b"." + encode(claims)
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)], input=data,
                               capture_output=True, check=True, timeout=8).stdout
    return (data + b"." + encode(signature)).decode()


def validate(role, install, repos):
    app, uid, number = roles.ROLES[role]
    permissions = dict(roles.PERMISSIONS[role], metadata="read")
    require(install["id"] == number and install["app_id"] == app and install["account"]["id"] == OWNER
            and install["app_slug"] == "fymen-" + role and install["account"]["type"] == "User"
            and install["repository_selection"] == "selected" and install["suspended_at"] is None
            and install["permissions"] == permissions)
    require(repos["total_count"] == 1 and len(repos["repositories"]) == 1)
    repo = repos["repositories"][0]
    require(repo["id"] == REPO_ID and repo["full_name"] == REPO and repo["owner"]["id"] == OWNER)
    return [app, uid, number, REPO_ID]


class Client:
    def __init__(self, role, key):
        self.role = role
        self.key = key
        self.until = 0

    def authenticate(self, force=False):
        if not force and time.monotonic() < self.until:
            return self.identity
        self.until = 0
        app, uid, number = roles.ROLES[self.role]
        signed = jwt(app, self.key)
        info = request(signed, "GET", "/app")
        require(info["id"] == app and info["slug"] == "fymen-"+self.role and info["owner"]["id"] == OWNER)
        prefix = "/app/installations/" + str(number)
        install = request(signed, "GET", prefix)
        perms = roles.PERMISSIONS[self.role]
        require(install["permissions"] == dict(perms, metadata="read"))
        # Check the actual installation scope before using a repository-scoped token.
        require(install["repository_selection"] == "selected" and install["account"]["id"] == OWNER)
        token = request(signed, "POST", prefix+"/access_tokens", dict(permissions=perms))["token"]
        repos = request(token, "GET", "/installation/repositories?per_page=2")
        self.identity = validate(self.role, install, repos)
        self.token = token
        self.until = time.monotonic() + 1800
        return self.identity

    def api(self, method, path, body=None):
        self.authenticate()
        return request(self.token, method, path, body)


def ticket(client, n, base, head):
    require(type(n) is int and n > 0 and SHA.fullmatch(base) and SHA.fullmatch(head))
    pr = client.api("GET", ROOT + f"/pulls/{n}")
    require(pr["number"] == n and pr["state"] == "open" and pr["base"]["ref"] == "master"
            and pr["head"]["sha"] == head and pr["base"]["sha"] == base and pr["auto_merge"] is None
            and all(pr[k]["repo"]["id"] == REPO_ID for k in ("base", "head")))
    require(client.api("GET", ROOT+"/commits/master")["sha"] == base)
    return pr


def consent(rows, head, base):
    # Exact unedited human comment. Automation never submits one on the owner's behalf.
    require(len(rows) < 100)
    return any(roles.human(c["user"]) and not c.get("performed_via_github_app")
               and c["created_at"] == c["updated_at"]
               and c["body"].strip() == f"/agent approve-l5 {head} {base}" for c in rows)


def approved(client, n, head, base):
    checks = client.api("GET", ROOT+f"/commits/{head}/check-runs?check_name={roles.CHECK}&filter=latest&per_page=100")
    require(checks["total_count"] == len(checks["check_runs"]) < 100)
    selected = [c for c in checks["check_runs"] if c["app"]["id"] == roles.ROLES["reviewer"][0]]
    require(len(selected) == 1 and roles.passed(selected[0], n, base, head, "automatic"))


def review_check(client, number, base, head, kind, verdict, reason):
    import agent_scope
    pr = ticket(client, number, base, head)
    external = roles.proof(number, base, head, kind)
    if kind == "probe":
        require(pr["draft"] is True and roles.bot(pr["user"], "developer")
                and re.fullmatch("codex/daily-identity-check-[a-f0-9]{12}", pr["head"]["ref"])
                and verdict == "HUMAN_REQUIRED" and reason == "policy")
    elif kind == "owner":
        require((roles.human(pr["user"]) or roles.bot(pr["user"], "developer")) and verdict == "PASS")
        require(consent(client.api("GET", ROOT+f"/issues/{number}/comments?per_page=100"), head, base))
    else:
        require(roles.bot(pr["user"], "developer") and
                re.fullmatch(r"codex/daily-issue-[1-9][0-9]*-[a-f0-9]{24}", pr["head"]["ref"]))
        if verdict == "PASS":
            files = client.api("GET", ROOT+f"/pulls/{number}/files?per_page=100")
            require(len(files) == pr["changed_files"] and 0 < len(files) <= 100
                    and agent_scope.classify(files) in agent_scope.TIERS)
    if verdict == "PASS":
        require(reason == "clear")
        checks = client.api("GET", ROOT+f"/commits/{head}/check-runs?check_name=checks&per_page=100")
        require(checks["total_count"] == len(checks["check_runs"]) < 100
                and any(c["app"]["id"] == roles.CHECK_APP and c["head_sha"] == head
                        and c["name"] == "checks" and c["conclusion"] == "success" for c in checks["check_runs"]))
    conclusion = {"PASS":"success", "HUMAN_REQUIRED":"action_required",
                  "CHANGES_REQUESTED":"failure", "BLOCKED":"failure"}[verdict]
    summary = "仓库所有者已确认本次基线和候选提交。" if kind == "owner" else roles.RULES[reason]
    payload = dict(name=roles.CHECK, head_sha=head, external_id=external, status="completed",
                   conclusion=conclusion, output=dict(title=verdict, summary=summary))
    row = client.api("POST", ROOT+"/check-runs", payload)
    require(row["app"]["id"] == roles.ROLES["reviewer"][0] and row["head_sha"] == head
            and row["external_id"] == external and row["conclusion"] == conclusion)
    return dict(id=row["id"], conclusion=conclusion)


def implementation_grant(client, branch, base):
    """Independently recheck public owner evidence. The Developer has no private Issue access."""
    match = implementation.BRANCH.fullmatch(branch)
    require(match and SHA.fullmatch(base))
    n = int(match[1])
    repo = client.api("GET", ROOT)
    require(repo["id"] == REPO_ID and repo["full_name"] == REPO and repo["owner"]["id"] == OWNER
            and repo["private"] is False and repo["visibility"] == "public")
    route = ROOT + f"/issues/{n}"
    ticket = request(None, "GET", route)
    require(ticket["number"] == n and ticket["state"] == "open" and "pull_request" not in ticket
            and roles.human(ticket["user"]) and ticket["user"]["type"] == "User")
    labels = {v["name"] for v in ticket["labels"]}
    require("status:working" in labels)
    rows = request(None, "GET", route + "/comments?per_page=100")
    require(len(rows) == ticket["comments"])
    grant = implementation.approval(n, ticket["title"], ticket["body"], labels, rows)
    require(grant["branch"] == branch and grant["base"] == base)
    events = request(None, "GET", route + "/events?per_page=100")
    require(isinstance(events, list) and len(events) < 100)
    for event in events:
        if event["created_at"] >= grant["created"]:
            require(event["event"] not in ("closed", "reopened", "renamed", "transferred"))
            if event["event"] in ("labeled", "unlabeled"):
                require(not event["label"]["name"].startswith(("task:", "auth:", "control:", "host:", "agent:")))
    require(client.api("GET", ROOT + "/pulls?state=all&head=fymen:" + branch + "&per_page=1") == [])
    require(client.api("GET", ROOT + "/commits/master")["sha"] == base)
    return grant


def publish(client, branch, old, base, head, bundle):
    import agent_scope
    require(roles.BRANCH.fullmatch(branch) and all(SHA.fullmatch(v) for v in (base, head))
            and (old is None or SHA.fullmatch(old)))
    blob = base64.b64decode(bundle, validate=True)
    require(0 < len(blob) <= 8*1024*1024)
    require(client.api("GET", ROOT+"/commits/master")["sha"] == base)
    url = "https://github.com/" + REPO + ".git"
    ref = "refs/heads/" + branch
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(PATH=os.environ["PATH"], HOME=tmp, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                   GIT_ALLOW_PROTOCOL="https:file", GIT_SSL_CAINFO="/etc/ssl/certs/ca-certificates.crt",
                    GIT_NO_REPLACE_OBJECTS="1")
        def git(*args, push=False):
            runenv = env.copy()
            if push:
                client.authenticate()
                value = base64.b64encode(("x-access-token:"+client.token).encode()).decode()
                runenv.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                              GIT_CONFIG_VALUE_0="Authorization: Basic "+value)
            return subprocess.run(["git", *args], cwd=tmp, env=runenv, check=True, timeout=100,
                                  capture_output=True, text=True).stdout.strip()
        git("init", "--bare", "--quiet")
        require(git("ls-remote", "--refs", url, ref) == (old+"\t"+ref if old else ""))
        git("fetch", "--no-tags", "--depth=1", url, base)
        git("update-ref", "refs/heads/baseline", base)
        path = Path(tmp)/"input.bundle"
        path.write_bytes(blob)
        require(git("bundle", "list-heads", str(path)) == head+" HEAD")
        git("bundle", "unbundle", str(path))
        git("merge-base", "--is-ancestor", base, head)
        if old:
            git("merge-base", "--is-ancestor", old, head)
        # New branches contain one commit. Repairs and refreshes must fast-forward the exact tip.
        parents = git("show", "-s", "--format=%P", head).split()
        require(parents == [old or base] or old and parents == [old, base])
        if implementation.BRANCH.fullmatch(branch):
            require(old is None)
            grant = implementation_grant(client, branch, base)
            agent_scope.inspect(Path(tmp), base, head, implementation_paths=grant["paths"])
        else:
            agent_scope.inspect(Path(tmp), base, head)
        require(client.api("GET", ROOT+"/commits/master")["sha"] == base)
        require(git("ls-remote", "--refs", url, ref) == (old+"\t"+ref if old else ""))
        git("push", "--no-verify", url, head+":"+ref, push=True)
        require(git("ls-remote", "--refs", url, ref) == head+"\t"+ref)
    return head


def draft(client, branch, head, title, body):
    require(roles.BRANCH.fullmatch(branch) and SHA.fullmatch(head) and 0 < len(title) <= 160
            and 0 < len(body) <= 48000)
    match = implementation.BRANCH.fullmatch(branch)
    if match:
        base = client.api("GET", ROOT + "/commits/master")["sha"]
        grant = implementation_grant(client, branch, base)
        require((title, body) == implementation.draft(int(match[1]), grant, head))
        commit = client.api("GET", ROOT + "/commits/" + head)
        require(commit["sha"] == head and [p["sha"] for p in commit["parents"]] == [base])
        require(0 < len(commit["files"]) <= len(grant["paths"]) and all(
            row["status"] == "modified" and row["filename"] in grant["paths"] for row in commit["files"]))
    require(client.api("GET", ROOT+"/git/ref/heads/"+branch)["object"]["sha"] == head)
    return client.api("POST", ROOT+"/pulls", dict(title=title, base="master", head=branch, body=body, draft=True))


def refresh_hint(client, number, head, base):
    """The caller cannot supply a body, path, branch, comment or approval."""
    pr = ticket(client, number, base, head)
    body = implementation.refreshed_body(pr)
    if body == pr["body"]:
        return False
    route = ROOT + f"/pulls/{number}"
    ref = ROOT + "/git/ref/heads/" + pr["head"]["ref"]
    require(client.api("GET", ref)["object"]["sha"] == head)
    # A body PATCH replaces the whole text. Stop on concurrent edits and verify delivery.
    current = client.api("GET", route)
    require(current["number"] == number and current["body"] == pr["body"]
            and current["updated_at"] == pr["updated_at"]
            and implementation.refreshed_body(current) == body)
    client.api("PATCH", route, {"body": body})
    verified = ticket(client, number, base, head)
    require(verified["body"] == body == implementation.refreshed_body(verified))
    return True


def maintain(client, path, method, payload, paginate):
    import issue_lifecycle as life
    import agent_release as release
    if path == "graphql":
        require(not paginate and set(payload) == {"query", "variables"} and
                payload["query"] in (roles.QUERY, roles.READY))
        return client.api("POST", "/graphql", payload)
    path = "/" + path
    require(re.fullmatch(r"/[a-zA-Z0-9_./?%&=:+-]+", path) and "../" not in path)
    if method in (None, "GET"):
        require(path == ROOT or path.startswith(ROOT+"/") or re.fullmatch(
            r"/repos/[\w.-]+/[\w.-]+/(?:releases/latest|security-advisories.*|pulls/[0-9]+|commits/.*|compare/.*|branches/.*|git/.*)",path))
        if not paginate:
            return client.api("GET", path)
        require(path.startswith(ROOT+"/") and "per_page=100" in path)
        pages = []
        for i in range(1, 101):
            url = re.sub(r"([?&])page=1(&|$)", r"\1", path).rstrip("&?")
            page = client.api("GET", url+("&" if "?" in url else "?")+"page="+str(i))
            require(isinstance(page, list))
            pages.append(page)
            if len(page) < 100:
                return pages
        raise ValueError("Pagination limit")
    require(not paginate and path.startswith(ROOT+"/"))
    route = path[len(ROOT):]
    if method == "POST":
        if route == "/issues":
            require(set(payload) == {"title","labels","body"} and payload["title"].startswith("[改进提案] ")
                    and payload["labels"][0] == "source:agent")
        elif re.fullmatch(r"/issues/[1-9][0-9]*/comments", route):
            require(set(payload) == {"body"} and "<!--" in payload["body"]
                    and not payload["body"].startswith("/agent"))
        elif re.fullmatch(r"/issues/[1-9][0-9]*/labels", route):
            require(set(payload) == {"labels"} and len(payload["labels"]) == 1 and payload["labels"][0]
                    in life.STATUS | life.TASKS | {life.PAUSE})
        elif re.fullmatch(r"/statuses/[a-f0-9]{40}", route):
            require(set(payload) == {"state","description","context"} and payload["state"] == "success"
                    and re.fullmatch(r"comin/[0-9]+/1/[012]", payload["context"])
                    and payload["description"] in ("proceed", "recover"))
        else:
            raise ValueError("Unsupported write")
    elif method == "DELETE":
        require(re.fullmatch(r"/issues/[1-9][0-9]*/labels/[a-z:-]+", route) and payload is None and
                route.split("/")[-1] in life.STATUS | life.TASKS | {life.AUTH, life.PAUSE})
    elif method == "PUT":
        m = re.fullmatch(r"/pulls/([1-9][0-9]*)/merge", route)
        require(m and set(payload)=={"sha","merge_method","commit_title","commit_message"}
                and payload["merge_method"]=="merge")
        n = int(m[1])
        base = client.api("GET", ROOT+"/commits/master")["sha"]
        head = payload["sha"]
        pr = ticket(client, n, base, head)
        require(roles.bot(pr["user"],"developer") and not pr["draft"] and not pr["labels"]
                and re.fullmatch(r"codex/daily-issue-[1-9][0-9]*-[0-9a-f]{24}", pr["head"]["ref"]))
        approved(client, n, head, base)
        title, message = payload["commit_title"], payload["commit_message"]
        if title == release.TITLE + f"PR #{n}":
            refs = {r["ref"]:r["object"]["sha"] for r in client.api("GET", ROOT+"/git/matching-refs/heads/deploy/")}
            release.plan(title, message, base, [base, head], refs)
        else:
            require(title == f"[agent-no-deploy] PR #{n}" and message == "Agent-Deployment: disabled")
    else:
        raise ValueError("Unsupported operation")
    return client.api(method, path, payload)


def dispatch(client, data):
    op = data.pop("op")
    if op == "identity":
        return client.authenticate()
    handler = {("developer","push"):publish, ("developer","draft"):draft,
               ("developer","approval-hint"):refresh_hint,
               ("reviewer","check"):review_check, ("maintainer","api"):maintain}.get((client.role,op))
    require(handler)
    return handler(client, **data)


def serve(role):
    import struct
    import pwd
    require(os.environ["LISTEN_PID"] == str(os.getpid()) and os.environ["LISTEN_FDS"] == "1")
    client = Client(role, Path(os.environ["CREDENTIALS_DIRECTORY"])/("github-"+role))
    with socket.socket(fileno=3) as listener:
        while True:
            connection, _ = listener.accept()
            with connection:
                try:
                    connection.settimeout(180)
                    _, uid, _ = struct.unpack("3i",connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                    require(uid == pwd.getpwnam(sys.argv[2]).pw_uid)
                    with connection.makefile("rb") as stream:
                        obj = json.loads(stream.readline(12*1024*1024))
                    out = dict(ok=True, role=role, value=dispatch(client,obj))
                except Exception as exc:
                    # Never log payloads, response bodies, environment or exception messages.
                    print("request failed", role, type(exc).__name__, flush=True)
                    out = dict(ok=False)
                try:
                    connection.sendall(json.dumps(out).encode()+b"\n")
                except OSError:
                    pass


if __name__ == "__main__":
    os.umask(0o077)
    serve(sys.argv[1])
