"""Owner directives and untrusted clarifications for Issue intake."""
from datetime import datetime
import re

COMMANDS = {"plan": "planning", "start": "ready", "approve": "approved"}
CONTROL = {"pause", "status"}
AGENT = re.compile(r"<!--\s*(?:daily-issue-|agent-reply-)", re.I)


def kind(comment, owner):
    """Never execute edited comments, bot replies or command-looking prose."""
    body = (comment.get("body") or "").strip()
    user = comment.get("user") or {}
    if (user.get("id") != owner or user.get("type") != "User"
            or comment.get("performed_via_github_app") or not body or AGENT.search(body)
            or not comment.get("created_at") or comment["created_at"] != comment.get("updated_at")
            or type(comment.get("id")) is not int or comment["id"] <= 0):
        return None
    match = re.fullmatch(r"/agent (plan|start|approve|retry|pause|status)", body)
    if match:
        return match[1]
    if body.startswith("/") or body.startswith((">", "```", "<!--")):
        return None
    return "reply"


def stamp(text):
    return datetime.fromisoformat(text)


def resolve(issue, labels, owner, base, transition=None):
    """Return the effective mode, latest input and plain context, or no grant."""
    states = {s for s in labels if s.startswith("agent:")}
    if len(states) > 1 or states - {"agent:planning", "agent:approved", "agent:ready", "agent:blocked"}:
        return None
    mode = base and base["mode"]
    cutoff = stamp(issue["lastEditedAt"]) if issue["lastEditedAt"] else None
    events = issue["timelineItems"]["nodes"]
    for e in reversed(events):
        kind_name = e["__typename"]
        if kind_name in ("LabeledEvent", "UnlabeledEvent"):
            label = e["label"]["name"]
            if not label.startswith("agent:") or (transition == label and kind_name == "LabeledEvent"):
                continue
        if not e.get("createdAt"):
            return None
        cutoff = max(cutoff, stamp(e["createdAt"])) if cutoff else stamp(e["createdAt"])
        break

    latest, grant, plan = None, None, None
    context = []
    paused = False
    blocked = states == {"agent:blocked"}
    for c in issue.get("_comments", []):
        if cutoff and stamp(c["created_at"]) <= cutoff:
            continue
        # Bind approval to the last unedited plan from this Issue version.
        if ((c.get("user") or {}).get("id") == owner and c["user"].get("type") == "User"
                and not c.get("performed_via_github_app") and c["created_at"] == c.get("updated_at")
                and c["body"].startswith("**建议方案**")
                and re.search(r"<!-- daily-issue-%d-[0-9a-f]{24} plan -->$" % issue["number"], c["body"])):
            plan = (c["id"], c["body"])
            continue
        verb = kind(c, owner)
        if not verb or verb == "status":
            continue
        if verb == "reply":
            context.append((c["id"], c["body"]))
            plan = None
        if verb == "pause":
            plan = None
            paused, mode, latest, grant = True, None, c, None
        elif verb in COMMANDS:
            paused, mode, latest, grant = False, COMMANDS[verb], c, c["id"]
            if verb == "approve":
                if plan is None:
                    mode = "planning"
                else:
                    grant = (c["id"], plan)
            plan = None
        elif not paused and (mode or blocked):
            # Clarification never extends an approved scope to new instructions.
            if not mode or (mode == "approved" and verb == "reply"):
                mode = "planning"
            latest = c
    if paused:
        return "paused", latest, None, []
    if not mode or not latest:
        return None
    return mode, latest, grant, context


def control_marker(number, ident):
    return f"<!-- agent-reply-{number}-{ident} -->"
