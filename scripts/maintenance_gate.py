"""Serialize desktop automation and reconcile Beijing daily limits with GitHub."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_queue as q
import github_roles as roles
import issue_implementation as implementation


ZONE = timezone(timedelta(hours=8))
ISSUE_LIMIT = 10
DRAFT_LIMIT = 10
PENDING_LIMIT = 5
MERGE_LIMIT = 5
STATE = Path.home() / ".local/state/play-with-nixos"
AUTO = ("codex/daily-", "codex/weekly-")
ISSUE = re.compile(r"codex/daily-issue-([1-9][0-9]*)-[0-9a-f]{24}")
MARKER = re.compile(r"<!-- daily-issue-([1-9][0-9]*)-[0-9a-f]{24} (?:plan|started|draft|blocked) -->")


def today():
    return datetime.now(ZONE).date().isoformat()


@contextmanager
def exclusive(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError("Private state required")
    with (root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield lock


def pages(path):
    result = q.api(f"repos/{q.REPO}/{path}&per_page=100", "--paginate", "--slurp")
    if not result or not all(isinstance(p, list) for p in result):
        raise ValueError("Missing pages")
    return [item for page in result for item in page]


def snapshot(day):
    start = datetime.fromisoformat(day).replace(tzinfo=ZONE).astimezone(timezone.utc)
    since = (start - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    used, created, pending, routine, active = set(), set(), set(), set(), set()
    for pr in pages("pulls?state=all"):
        name = pr["head"]["ref"]
        if not name.startswith(AUTO):
            continue
        number = pr["number"]
        ticket = ISSUE.fullmatch(name) or implementation.BRANCH.fullmatch(name)
        refs = re.findall(r"^Refs #([1-9][0-9]*)$", pr["body"] or "", re.M)
        numbers = {int(ticket[1])} if ticket else {int(n) for n in refs}
        if pr["state"] == "open":
            pending.add(number)
            active.update(numbers)
        if datetime.fromisoformat(pr["created_at"]) >= start:
            created.add(number)
            used.update(numbers)
            if not numbers:
                routine.add(number)
    for c in pages("issues/comments?since=" + since):
        if not roles.feedback(c["user"]) or datetime.fromisoformat(c["created_at"]) < start:
            continue
        for number in MARKER.findall(c["body"] or ""):
            if c["issue_url"] == f"https://api.github.com/repos/{q.REPO}/issues/{number}":
                used.add(int(number))
    return used, len(created), len(pending), len(routine), active


def claims(root, day):
    path = root / (day + ".json")
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict) or not all(k.isdecimal() and isinstance(v, str) for k, v in data.items()):
        raise ValueError("Bad ledger")
    return data


def proposal_limit(day):
    """Count all automatic PRs for proposed Issues, including merged and closed PRs."""
    week = datetime.fromisoformat(day).isocalendar()[:2]
    proposals = {row["number"] for row in pages("issues?state=all") if "pull_request" not in row
                 and ("<!-- evolution-v1:" in (row["body"] or "") or
                      any(label["name"] == "source:agent" for label in row["labels"]))}
    count = 0
    for pr in pages("pulls?state=all"):
        name = pr["head"]["ref"]
        if not name.startswith(AUTO) or datetime.fromisoformat(pr["created_at"]).astimezone(ZONE).isocalendar()[:2] != week:
            continue
        ticket = ISSUE.fullmatch(name)
        refs = {int(n) for n in re.findall(r"^Refs #([1-9][0-9]*)$", pr["body"] or "", re.M)}
        if ticket:
            refs.add(int(ticket[1]))
        if proposals & refs:
            count += 1
    return count >= 2


def drafts_full(created, pending):
    return created >= DRAFT_LIMIT or pending >= PENDING_LIMIT


def reserve(root, day, item):
    # Caller owns the worker lock for the entire run, including the agent process.
    used, created, pending, _, active = snapshot(day)
    data = claims(root, day)
    used.update(map(int, data))
    n = item["number"]
    # The daily budget counts numbers. Exact deliveries are idempotent even
    # after a different version of that same Issue has been attempted.
    previous = data.get(str(n), "").split(",")
    if (item["task"] in previous or n in active or day != today()
            or (n not in used and len(used) >= ISSUE_LIMIT)
            or (n in used and not item.get("comment") and not data.get(str(n)))):
        return False
    if item["mode"] != "planning" and drafts_full(created, pending):
        return False
    if item.get("proposal") and item["mode"] != "planning" and proposal_limit(day):
        return False
    if q.require(item["task"])[0] != item:
        raise ValueError("Stale grant")
    data[str(n)] = ",".join([item["task"], *filter(None, previous)])
    with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as tmp:
        json.dump(data, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, root / (day + ".json"))
    return True


def allow_publish(task):
    day = today()
    used, created, pending, routine, active = snapshot(day)
    if drafts_full(created, pending) or day != today():
        raise ValueError("PR limit")
    if task:
        item, _ = q.actionable(task)
        if item.get("proposal") and proposal_limit(day):
            raise ValueError("Weekly proposal PR limit")
        n = item["number"]
        data = claims(STATE, day)
        if (data.get(str(n), "").split(",")[0] != task or n in active or
                len(used | set(map(int, data))) > ISSUE_LIMIT):
            raise ValueError("Missing reservation or duplicate")
    elif routine:
        raise ValueError("Routine PR limit")
