"""Desktop-only, one-way export. Never display policy text, diffs or CLI diagnostics."""
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_roles as roles
import ci_checks
import honk_rules as rules
import maintenance as m


TOOL = "/run/current-system/sw/bin/honk-rules"
AUDIT_DIR = "/tmp"
MESSAGE = "chore: refresh sanitized Honk snapshots"
BASE = "refs/remotes/origin/master"
FILES = tuple("config/honk/" + name for name in rules.FILES)
PREDICATE = re.compile(r"(domain|qname|ip|dip|geoip|pname|sport|dport|l4proto|upstream)\(([^()]+)\)")
SHA = re.compile(r"[0-9a-f]{40}")


class Blocked(Exception):
    pass


def guard(ok, reason):
    if not ok:
        raise Blocked(reason)


def git(*args):
    return m.run(["git", "--no-optional-locks", *args], quiet=True).stdout


def task():
    return datetime.now(timezone(timedelta(hours=8))).strftime("daily-honk-%Y-%m-%d")


def honk(action, directory):
    guard(action in ("check", "diff", "export"), "command")
    result = subprocess.run([TOOL, action, "--dir", str(directory)], timeout=100,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, cwd=m.ROOT)
    guard(result.returncode == 0 or (action == "diff" and result.returncode == 1), action)
    return result.returncode


def parse_rule(line):
    """Only a small subset may be rearranged. Leave opaque lines unchanged."""
    if line.startswith("fallback: "):
        return [], line.removeprefix("fallback: ")
    condition, arrow, target = line.partition(" -> ")
    if not arrow:
        return None
    values = []
    for clause in condition.split(" && "):
        match = PREDICATE.fullmatch(clause)
        if not match:
            return None
        for value in match[2].split(","):
            value = value.strip(" ")
            if not value or not value.isascii() or not value.isprintable():
                return None
            values.append((match[1], value))
    return values, target


def privacy(saved, candidate):
    rules.safe(saved)
    rules.safe(candidate)
    # The built-in check protects live exemptions. Protect those on master too.
    rules.protect_exceptions(saved[1], candidate[1])
    rules.protect_exceptions(candidate[1], saved[1])
    for old, new in zip(saved, candidate, strict=True):
        guard(re.findall(r"#.*", old) == re.findall(r"#.*", new), "private_text")
        public = set(old.split("\n"))
        args, targets = set(), set()
        for line in public:
            parsed = parse_rule(line.lstrip(" "))
            if parsed and "#" not in line and "//" not in line:
                args.update(parsed[0])
                targets.add(parsed[1])
        for line in new.split("\n"):
            if line in public or not line:
                continue
            guard(line.isascii() and line.isprintable() and "#" not in line and "//" not in line,
                  "private_text")
            parsed = parse_rule(line.lstrip(" "))
            guard(parsed and parsed[1] in targets and set(parsed[0]) <= args, "unpublished_value")


def scan(directory):
    # Resolve the pinned scanner without a build, substitution or lock update.
    out = m.run(["nix", "eval", "--offline", *m.NIX_FLAGS, "--raw",
                 ".#packages.x86_64-linux.gitleaks.outPath"], timeout=120, quiet=True).stdout.decode()
    exe = Path(out) / "bin/gitleaks"
    guard(Path(out).parent == Path("/nix/store") and exe.is_file(), "scanner_unavailable")
    with redirect_stdout(StringIO()):
        guard(ci_checks.scan("", root=directory, executable=str(exe)) == 0, "credential_scan")


def blobs(revision):
    return [git("cat-file", "blob", revision + ":" + path).decode() for path in FILES]


def read(directory):
    files = [directory / name for name in rules.FILES]
    guard(not directory.is_symlink() and not directory.parent.is_symlink()
          and all(p.is_file() and not p.is_symlink() for p in files), "files")
    return [p.read_bytes().decode() for p in files]


def candidate_for(saved):
    with tempfile.TemporaryDirectory(prefix="honk-audit-", dir=AUDIT_DIR) as temp:
        root = Path(temp)
        old, new = root / "baseline", root / "candidate"
        old.mkdir(mode=0o700)
        new.mkdir(mode=0o700)
        for name, block in zip(rules.FILES, saved, strict=True):
            (old / name).write_bytes(block.encode())
        honk("check", old)
        if not honk("diff", old):
            return None
        honk("export", new)
        guard(set(p.name for p in new.iterdir()) == set(rules.FILES), "files")
        blocks = read(new)
        guard(blocks != saved, "live_changed")
        honk("check", new)
        scan(new)
        privacy(saved, blocks)
        guard(read(new) == blocks and not honk("diff", new), "live_changed")
        return blocks


def scope(action, revision, base, saved):
    """Bind a write to a fresh linked worktree or verify exactly one direct child."""
    head = git("rev-parse", "HEAD").decode().strip()
    branch = git("branch", "--show-current").decode().strip()
    guard((m.ROOT / ".git").is_file() and branch == "codex/" + task(), "worktree")
    guard(SHA.fullmatch(revision) and head == revision and not git("status", "--porcelain", "-uall"),
          "dirty_or_moved")
    paths = read(m.ROOT / "config/honk")
    if action == "prepare":
        guard(head == base and paths == saved, "baseline")
    else:
        parents = git("rev-list", "--parents", "-1", "HEAD").decode().split()
        guard(git("show", "-s", "--format=%B", head).rstrip(b"\n") == MESSAGE.encode(), "commit_message")
        changes = git("diff", "--no-renames", "--name-only", "-z", base, head, "--").decode().split("\0")[:-1]
        guard(parents == [head, base] and changes and set(changes) <= set(FILES)
              and not git("diff", "--summary", base, head, "--") and paths == blobs(head), "commit_scope")
    allowed = {b"git@github.com:fymen/play-with-nixOS.git", b"https://github.com/fymen/play-with-nixOS.git",
               b"https://github.com/fymen/play-with-nixOS"}
    for flags in ([], ["--push"]):
        guard(git("remote", "get-url", *flags, "--all", "origin").strip() in allowed, "origin")
    guard(git("rev-parse", BASE).strip() == base.encode() and
          git("ls-remote", "--refs", "https://github.com/"+roles.REPO+".git" if roles.active() else "origin", "refs/heads/master").split() ==
          [base.encode(), b"refs/heads/master"], "stale_master")
    return paths


def run(action, revision=""):
    guard(socket.gethostname() == "desktop", "host")
    guard(action in ("inspect", "prepare", "verify"), "command")
    base = git("rev-parse", BASE).decode().strip()
    guard(SHA.fullmatch(base), "baseline")
    saved = blobs(base)
    if action != "inspect":
        scope(action, revision, base, saved)
    blocks = candidate_for(saved)
    if blocks is None:
        guard(action == "inspect", "no_difference")
        return {"status": "unchanged"}
    changed = [path for path, old, new in zip(FILES, saved, blocks, strict=True) if old != new]
    result = {"status": "eligible", "task": task(), "base": base, "changed": changed}
    if action == "inspect":
        return result
    current = scope(action, revision, base, saved)
    if action == "prepare":
        directory = m.ROOT / "config/honk"
        rules.export([directory / name for name in rules.FILES], blocks)
        guard(read(directory) == blocks, "write")
        result["status"] = "prepared"
    else:
        guard(current == blocks, "live_changed")
        result.update(status="verified", verifiedHead=revision)
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("inspect")
    for name in ("prepare", "verify"):
        commands.add_parser(name).add_argument("revision")
    args = parser.parse_args()
    try:
        result = run(args.action, getattr(args, "revision", ""))
    except (Blocked, OSError, ValueError, LookupError, RuntimeError, subprocess.TimeoutExpired) as error:
        reason = str(error) if isinstance(error, Blocked) else "validation_unavailable"
        print(json.dumps({"status": "blocked", "reason": reason}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
