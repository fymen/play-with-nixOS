"""Plan and verify an explicit Comin release. No pushes or system activation here."""
import json
import os
import re
import subprocess
import sys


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
    require(os.environ["GITHUB_EVENT_NAME"] == "push" and os.environ["GITHUB_ACTOR_ID"] == "15723862"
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


if __name__ == "__main__":
    main(sys.argv[1])
