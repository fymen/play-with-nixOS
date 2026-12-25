"""Plan and verify a Comin release. Only waves can fast-forward deploy refs on CI."""
import json
import os
import re
import subprocess
import sys


if __name__ == "__main__":
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_roles as roles

TITLE = "[agent-reviewed] "
PREFIX = "Agent-Targets: "
PUBLISH = {"104-vps", "oracle-vps", "racknerd-vps"}
BOOT = "laptop"
CACHE = PUBLISH | {"vps"}
MANAGED = PUBLISH | {BOOT}
SHA = re.compile("[0-9a-f]{40}")


def require(value):
    if not value:
        raise ValueError("Invalid release evidence")


def ref(host):
    return "refs/heads/deploy/" + host


def manifest(base, head, targets, refs):
    hosts = sorted(set(targets))
    require(hosts and set(hosts) <= CACHE | {BOOT} and SHA.fullmatch(base) and SHA.fullmatch(head))
    previous = {h: refs[ref(h)] for h in hosts if h in MANAGED}
    require(all(SHA.fullmatch(sha) for sha in previous.values()))
    return PREFIX + json.dumps(dict(base=base, head=head, targets=hosts, previous=previous),
                               sort_keys=True, separators=(",", ":"))


def plan(title, body, before, parents, refs):
    require(re.fullmatch(r"\[agent-reviewed\] PR #[1-9][0-9]*", title)
            and body.startswith(PREFIX) and len(body) <= 1024)
    base, head = parents
    require(base == before)
    row = json.loads(body[len(PREFIX):])
    hosts = row["targets"]
    require(body == manifest(base, head, hosts, refs))
    return [h for h in hosts if h in CACHE], [h for h in hosts if h in PUBLISH], BOOT in hosts


def verify(entry, jobs, current):
    targets = set(entry["targets"])
    require(targets and targets <= CACHE | {BOOT})
    expected = {"checks / checks": "success", "plan": "success",
                "promote": "success" if targets & PUBLISH else "skipped",
                "laptop": "success" if BOOT in targets else "skipped"}
    for host in targets & CACHE:
        expected[f"cache ({host})"] = "success"
    if not targets & CACHE:
        expected["cache"] = "skipped"
    require(len(jobs) == len(expected) and {j["name"]: j["conclusion"] for j in jobs} == expected)
    wanted = dict(entry["refs"])
    for host in targets & MANAGED:
        wanted[ref(host)] = entry["sha"]
    require(wanted == current)


def git(*args):
    return subprocess.run(["git", *args], check=True, text=True, capture_output=True, timeout=25).stdout.strip()


def main(before):
    require(os.environ["GITHUB_EVENT_NAME"] == "push" and os.environ["GITHUB_ACTOR_ID"] == str(roles.ROLES["maintainer"][1])
            and os.environ["GITHUB_REPOSITORY"] == "fymen/play-with-nixOS"
            and os.environ["GITHUB_REF"] == "refs/heads/master"
            and git("rev-parse", "HEAD") == os.environ["GITHUB_SHA"])
    parents = git("log", "-1", "--format=%P").split()
    require(len(parents) == 2 and git("rev-parse", "HEAD^{tree}") == git("rev-parse", "HEAD^2^{tree}"))
    git("merge-base", "--is-ancestor", parents[0], parents[1])
    refs = {ref(h): git("rev-parse", "refs/remotes/origin/deploy/" + h) for h in MANAGED}
    cache, publish, boot = plan(git("log", "-1", "--format=%s"), git("log", "-1", "--format=%b"),
                                before, parents, refs)
    for h in publish + ([BOOT] if boot else []):
        git("merge-base", "--is-ancestor", refs[ref(h)], parents[0])
    print("hosts=" + json.dumps(cache))
    print("deploy=" + " ".join(publish))
    print("laptop=" + ("yes" if boot else "no"))
    print("previous=" + json.dumps({h: refs[ref(h)] for h in publish + ([BOOT] if boot else [])},
                                   sort_keys=True, separators=(",", ":")))
    print("release=yes")



STATIC = "system/relay-monitor/monitor.html"
REVERSIBLE = {"104-vps", "racknerd-vps"}


def palette(text):
    """The only reversible delta is six-digit CSS colors in the static root palette."""
    block, = re.findall(r"(?m)^:root\{color-scheme:dark;(?:--[a-z]+:#[a-f0-9]{6};?)+\}$", text)
    return text.replace(block, re.sub(r"#[a-f0-9]{6}", "#COLOR", block), 1)


def reversible(base, head, host):
    if host not in REVERSIBLE:
        return False
    if git("diff", "--name-only", "--no-renames", base, head) != STATIC:
        return False
    if not all(git("ls-tree", rev, "--", STATIC).startswith("100644 blob ") for rev in (base, head)):
        return False
    before, after = (git("show", rev + ":" + STATIC) for rev in (base, head))
    try:
        return before != after and palette(before) == palette(after)
    except ValueError:
        return False


def context(run, index):
    require(type(run["id"]) is int and run["id"] > 0 and run["run_attempt"] == 1
            and type(index) is int and 0 <= index < len(PUBLISH))
    return f"comin/{run['id']}/1/{index}"


def decision(rows, name):
    require(isinstance(rows, list) and len(rows) < 100)
    found = [r for r in rows if r["context"] == name]
    if not found:
        return None
    record, = found
    require(roles.bot(record["creator"], "maintainer") and record["state"] == "success"
            and record["description"] in {"proceed", "recover"})
    return record["description"]


def remote(name):
    value, branch = git("ls-remote", "--exit-code", "origin", name).split()
    require(branch == name and SHA.fullmatch(value))
    return value


def confirm(sha, name):
    import time
    for _ in range(80):
        require(remote("refs/heads/master") == sha)
        response = subprocess.run(["gh", "api", "repos/fymen/play-with-nixOS/commits/" + sha +
                                   "/statuses?per_page=100"], timeout=15, capture_output=True, check=True)
        result = decision(json.loads(response.stdout), name)
        if result:
            return result
        time.sleep(15)
    raise ValueError("Confirmation unavailable")


def waves():
    """Runs only in the push workflow, never on the desktop."""
    sha = os.environ["GITHUB_SHA"]
    run = dict(id=int(os.environ["GITHUB_RUN_ID"]), run_attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]))
    context(run, 0)
    parents = git("log", "-1", "--format=%P").split()
    env = os.environ
    require(env["GITHUB_EVENT_NAME"] == "push" and env["GITHUB_ACTOR_ID"] == str(roles.ROLES["maintainer"][1])
            and env["GITHUB_REPOSITORY"] == "fymen/play-with-nixOS" and env["GITHUB_REF"] == "refs/heads/master"
            and SHA.fullmatch(sha) and git("rev-parse", "HEAD") == sha and len(parents) == 2
            and git("rev-parse", "HEAD^{tree}") == git("rev-parse", "HEAD^2^{tree}"))
    git("merge-base", "--is-ancestor", *parents)
    previous = json.loads(env["EXPECTED"])
    refs = {ref(h): s for h, s in previous.items()}
    _, hosts, _ = plan(git("log", "-1", "--format=%s"), git("log", "-1", "--format=%b"),
                       env["BEFORE"], parents, refs)
    require(hosts and hosts == env["DEPLOY_HOSTS"].split())
    expected = {ref(h): previous[h] for h in PUBLISH if h in previous}
    def guard():
        require(remote("refs/heads/master") == sha and all(remote(k) == v for k, v in expected.items()))
    for i, host in enumerate(hosts):
        branch = ref(host)
        old = previous[host]
        git("merge-base", "--is-ancestor", old, parents[0])
        guard()
        git("push", "origin", sha + ":" + branch)
        expected[branch] = sha
        guard()
        result = confirm(sha, context(run, i))
        guard()
        if result == "recover":
            require(reversible(*parents, host))
            # Forward-only recovery on a single deploy ref. Never change master.
            recovery = git("-c", "user.name=Comin recovery", "-c", "user.email=actions@users.noreply.github.com",
                           "commit-tree", old + "^{tree}", "-p", sha, "-m", "Restore verified Comin tree")
            require(SHA.fullmatch(recovery))
            guard()
            git("push", "origin", recovery + ":" + branch)
            raise ValueError("Recovery requested. Further promotion halted.")
        require(result == "proceed")


if __name__ == "__main__":
    if sys.argv[1:] == ["waves"]:
        waves()
    else:
        main(sys.argv[1])
