"""Owner directives and untrusted clarifications for Issue intake."""
from datetime import datetime
import re

import issue_lifecycle as life
import issue_implementation as implementation
import github_roles as roles

COMMANDS = {"plan": "planning", "start": "ready", "approve": "approved"}
CONTROL = {"pause", "status", "cancel"}
AGENT = re.compile(r"<!--\s*(?:daily-issue-|agent-reply-|evolution-v1:)", re.I)


def parse(comment, owner):
    """Return a trusted verb and untrusted context, or a diagnostic only."""
    body = (comment.get("body") or "").strip()
    user = comment.get("user") or {}
    if (user.get("id") != owner or user.get("type") != "User"
            or comment.get("performed_via_github_app") or not body or AGENT.search(body)
            or not comment.get("created_at") or comment["created_at"] != comment.get("updated_at")
            or type(comment.get("id")) is not int or comment["id"] <= 0):
        return None, None
    if implementation.COMMAND.fullmatch(body):
        return "approve-implementation", None
    if re.match(r"/agent\b", body, re.I):
        if re.search(r"/agent\b", body[6:], re.I):
            return "conflict", None
        match = re.fullmatch(r"/agent (plan|start|retry)(?:[ \t\r\n]+(.+))?", body, re.S)
        if match:
            return match[1], match[2]
        match = re.fullmatch(r"/agent (approve|pause|status|resume|cancel)", body)
        if match:
            return match[1], None
        return "invalid", None
    if body.startswith(("/", ">", "```", "<!--")):
        return None, None
    return "reply", comment["body"]


DIAGNOSTICS = {
    "invalid": "指令格式无效，本次未执行。请核对指令名称，批准和控制指令须单独发送且不能附加说明。",
    "conflict": "同一评论包含多条指令，本次未执行。请每次只发送一条指令。",
}


def kind(comment, owner):
    """Diagnostics are never executable commands."""
    verb, _ = parse(comment, owner)
    return None if verb in DIAGNOSTICS else verb


def stamp(text):
    return datetime.fromisoformat(text)


def resolve(issue, labels, owner, base):
    """Replay owner commands after the last scope or authorization change."""
    if life.conflict(labels) or "status:review" in labels:
        return None
    mode = base and base["mode"]
    cutoff = stamp(issue["lastEditedAt"]) if issue["lastEditedAt"] else None
    for e in reversed(issue["timelineItems"]["nodes"]):
        if e["__typename"] in ("LabeledEvent", "UnlabeledEvent"):
            if roles.issue_bot(e.get("actor")):
                # An App projection records a command but cannot itself authorize it.
                continue
            label = e["label"]["name"]
            if not label.startswith(("task:", "auth:", "control:", "host:", "agent:")):
                continue
        if not e.get("createdAt"):
            return None
        cutoff = max(cutoff, stamp(e["createdAt"])) if cutoff else stamp(e["createdAt"])
        break

    latest, grant, plan = None, None, None
    context = []
    invalid = None
    blocked = False
    paused = life.PAUSE in labels
    for c in issue.get("_comments", []):
        if cutoff and stamp(c["created_at"]) <= cutoff:
            continue
        # Progress labels rotate. Only a marked reply records that a particular
        # attempt was blocked, even after the next attempt moves to working.
        if (roles.feedback(c.get("user"))
                and re.search(r"<!-- daily-issue-%d-[0-9a-f]{24} blocked -->$" % issue["number"], c["body"])):
            blocked, plan = True, None
            continue
        # Bind approval to the last unedited plan from this Issue version.
        if (((roles.human(c.get("user")) and c["user"].get("type") == "User"
                  and not c.get("performed_via_github_app")) or
                 (roles.active() and roles.bot(c.get("user"), "maintainer")))
                and c["created_at"] == c.get("updated_at")
                and c["body"].startswith("**建议方案**")
                and re.search(r"<!-- daily-issue-%d-[0-9a-f]{24} plan -->$" % issue["number"], c["body"])):
            plan = (c["id"], c["body"])
            continue
        verb, note = parse(c, owner)
        if not verb or verb == "status":
            continue
        if verb in DIAGNOSTICS:
            invalid, plan = c, None
            continue
        invalid = None
        if verb == "cancel":
            paused, mode, latest, grant, plan = False, "cancelled", c, None, None
            context = []
            continue
        if verb == "resume" and paused and life.PAUSE not in labels:
            paused, mode, latest, grant = False, "planning", c, None
            continue
        if paused or (mode == "cancelled" and verb not in ("start", "plan")):
            continue
        if note is not None:
            context.append((c["id"], note))
            plan = None
            if verb != "reply" and (mode in ("approved", "implementation") or blocked):
                mode, grant = "planning", None
                if verb == "start":
                    verb = "plan"
        if verb == "pause":
            plan = None
            paused, mode, latest, grant = True, None, c, None
        elif verb == "approve-implementation":
            # The queue must still bind the exact plan, source, original owner and current context.
            mode, latest, grant = "planning", c, None
            if plan and roles.active():
                mode, grant = "implementation", (c["id"], plan)
            plan, blocked = None, False
        elif verb in COMMANDS:
            blocked = False
            paused, mode, latest, grant = False, COMMANDS[verb], c, c["id"]
            if verb == "approve":
                if plan is None or "L5 方案基线 " in plan[1]:
                    mode = "planning"
                else:
                    grant = (c["id"], plan)
            plan = None
        elif not paused and mode and verb in ("reply", "retry"):
            # Clarification never extends an approved scope to new instructions.
            if blocked or mode == "implementation" or (mode == "approved" and verb == "reply"):
                grant = None
                mode = "planning"
            latest = c
    if paused and latest:
        return "paused", latest, None, []
    if invalid:
        return "invalid", invalid, None, []
    if not mode or not latest:
        return None
    return mode, latest, grant, context


def control_marker(number, ident):
    return f"<!-- agent-reply-{number}-{ident} -->"
