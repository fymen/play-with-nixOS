"""Local Issue dispatcher. No network listener, no webhook text in prompts or logs."""
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_queue as q
import github_roles as roles
import issue_comments as comments
import maintenance_gate as gate
import issue_lifecycle as life
import pr_review
import review_runner
import evolution_watch
import evolution_metrics

EXTENSION = Path.home() / ".local/share/gh/extensions/gh-webhook/gh-webhook"
SHA256 = "685b6ff3106c76619c0203a4de6e0a1dfc9b229179c1c69afc26ecf766782683"


def event(raw):
    """The forwarding stream is only a wakeup. Never trust it as an authorization."""
    try:
        data = json.loads(raw)
        if roles.active() and "pull_request" in data.get("issue", {}):
            c = data.get("comment", {})
            n = data["issue"]["number"]
            if (data["repository"]["id"] == q.REPO_ID and data["action"] == "created"
                    and roles.human(data["sender"]) and roles.human(c["user"]) and not c.get("performed_via_github_app")
                    and c["body"].startswith("/agent approve-l5 ") and type(n) is int and n > 0):
                return n, "owner-review"
            return None
        if "pull_request" in data or "workflow_run" in data:
            return pr_review.event(data)
        issue = data["issue"]
        n = issue["number"]
        if not (data["repository"]["id"] == q.REPO_ID and data["sender"]["id"] == q.OWNER
                and roles.feedback(issue["user"]) and "pull_request" not in issue and issue["state"] == "open"
                and type(n) is int and 0 < n < 10**10):
            return None
        # Payload labels only filter traffic. Recheck after acquiring the shared lock.
        high = life.priority({l["name"] for l in issue.get("labels", [])}) == "high"
        if data["action"] == "created":
            comment = data["comment"]
            verb, _ = comments.parse(comment, q.OWNER)
            if verb in comments.DIAGNOSTICS:
                # Only the installed Maintainer route may send diagnostics.
                return (n, ("notice", comment["id"])) if roles.active() else None
            if verb and (high or verb in comments.CONTROL):
                return n, comment["id"]
        if high and data["action"] in ("labeled", "unlabeled"):
            name = data["label"]["name"]
            if name in life.WAKE or name in life.PRIORITIES or name.startswith(("host:", "agent:")):
                return n, "refresh"
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
        pass
    return None


def git(*args):
    return subprocess.run(["git", "--no-optional-locks", *args], capture_output=True,
                          text=True, timeout=30, check=True).stdout.strip()


def baseline():
    remote = "git@github.com:" + q.REPO + ".git"
    head = git("rev-parse", "HEAD")
    if (git("branch", "--show-current") != "master" or git("status", "--porcelain")
            or git("remote", "get-url", "--all", "origin") != remote
            or git("remote", "get-url", "--push", "--all", "origin") != remote
            or git("rev-parse", "origin/master") != head
            or q.api(f"repos/{q.REPO}/commits/master")["sha"] != head):
        raise ValueError("Unverified master")
    return head


def agent(lock, instruction):
    if not roles.active():
        raise ValueError("Not installed")
    import agent_developer
    return agent_developer.run(lock, instruction)


def notice(issue, key, message):
    marker = f"<!-- agent-reply-{issue['number']}-{key} -->"
    if any(roles.feedback(row["user"]) and marker in row["body"]
           for row in issue.get("_comments", [])):
        return
    q.api(q.endpoint(issue) + "/comments", method="POST",
          payload={"body": q.reply_body(message, marker)})


def reconcile(issue):
    labels = life.names(issue)
    if not q.eligible(issue):
        return
    rows = issue.get("_comments", [])
    if roles.active():
        for row in rows:
            verb, _ = comments.parse(row, q.OWNER)
            if verb in comments.DIAGNOSTICS:
                marker = comments.control_marker(issue["number"], row["id"])
                if not any(roles.feedback(c["user"]) and marker in c["body"] for c in rows):
                    control(issue["number"], row["id"], diagnostic=True)
    # A deferred command can be picked up by the daily run or a priority upgrade.
    for row in reversed(rows):
        verb, _ = comments.parse(row, q.OWNER)
        if verb in (None, "status"):
            continue
        if verb in comments.DIAGNOSTICS:
            return
        if verb in ("plan", "start", "resume") and project(issue, verb, row["id"]):
            return
        break
    if life.PAUSE in labels:
        return
    stage = life.stage(labels)
    if len(labels & life.STATUS) > 1:
        q.set_stage(issue, stage)
    if stage == "review":
        return
    problem = life.conflict(labels)
    if problem:
        q.set_stage(issue, "blocked")
        key = hashlib.sha256(problem.encode()).hexdigest()[:12]
        notice(issue, "conflict-" + key, problem + "。修正标签后会自动复查。")
        return
    if labels & life.TASKS and not q.classify(issue):
        result = comments.resolve(issue, labels, q.OWNER, q.label_grant(issue))
        if not result:
            q.set_stage(issue, "waiting")
            notice(issue, "expired", "当前授权无法核实，请核对范围并重新授权。")
    if len([s for s in labels if s.startswith("priority:")]) > 1:
        notice(issue, "priority", "多个优先级同时存在，本次按普通优先级处理。")


def project(issue, verb, ident):
    """Reflect explicit owner controls, never synthesize an approval grant."""
    labels = life.names(issue)
    if verb not in {"plan", "start", "pause", "resume", "cancel"} or "status:review" in labels:
        return False
    inputs = [c for c in issue.get("_comments", [])
              if comments.parse(c, q.OWNER)[0] not in (None, "status")]
    if not inputs or inputs[-1]["id"] != ident:
        return False
    # Keep annotated commands bound to their original comment and scope.
    # Projecting a new intent could discard context or replace a planning decision.
    if comments.parse(inputs[-1], q.OWNER)[1] is not None:
        return False
    touched = comments.stamp(inputs[-1]["created_at"])
    if issue["lastEditedAt"] and comments.stamp(issue["lastEditedAt"]) >= touched:
        return False
    for event in issue["timelineItems"]["nodes"]:
        if event.get("label"):
            name = event["label"]["name"]
            if not name.startswith(("task:", "auth:", "control:", "host:", "agent:")):
                continue
        if not event.get("createdAt") or comments.stamp(event["createdAt"]) >= touched:
            return False
    path = q.endpoint(issue) + "/labels"
    if verb == "pause":
        if life.PAUSE not in labels:
            q.api(path, method="POST", payload={"labels": [life.PAUSE]})
        return True
    if verb == "resume" and life.PAUSE not in labels:
        return False
    if verb != "cancel" and ((life.PAUSE in labels and verb != "resume") or life.conflict(labels)):
        return False
    target = {"plan": "task:plan", "start": "task:implement", "resume": "task:plan"}.get(verb)
    if target and labels & life.WAKE == {target}:
        return False
    # Remove intent before approval. Interrupted transitions cannot grant implementation.
    for label in ("task:implement", "task:plan", life.AUTH, life.PAUSE):
        if label in labels and (label != life.PAUSE or verb == "resume"):
            q.api(path + "/" + label, method="DELETE")
    if target:
        live = next(i for i in q.issues() if i["number"] == issue["number"])
        if (not q.eligible(live) or life.names(live) & life.WAKE
                or live["title"] != issue["title"] or live["body"] != issue["body"]
                or live["lastEditedAt"] != issue["lastEditedAt"]
                or live.get("_comments") != issue.get("_comments")
                or life.names(live) - life.WAKE != labels - life.WAKE):
            raise ValueError("Concurrent command")
        q.api(path, method="POST", payload={"labels": [target]})
    return True


def control(number, ident, *, diagnostic=False):
    """Re-read the live Issue. No agent or development reservation for controls."""
    issue = next((i for i in q.issues() if i["number"] == number), None)
    if not issue or not q.known_author(issue) or issue["state"] != "OPEN":
        return True
    rows = issue.get("_comments", [])
    row = next((c for c in rows if c["id"] == ident), None)
    verb = comments.parse(row, q.OWNER)[0] if row else None
    if diagnostic:
        if roles.active() and q.eligible(issue) and verb in comments.DIAGNOSTICS:
            notice(issue, ident, comments.DIAGNOSTICS[verb])
        return True
    if not verb or verb in comments.DIAGNOSTICS:
        return True
    marker = comments.control_marker(number, ident)
    if any(roles.feedback(c["user"]) and marker in c["body"] for c in rows):
        return True
    if not q.eligible(issue):
        return True
    if verb not in comments.CONTROL and life.priority(life.names(issue)) != "high":
        return True
    projected = project(issue, verb, ident)
    if verb not in comments.CONTROL:
        # App label events cannot masquerade as the owner. Re-read the original
        # high-priority comment under the same lock after projecting its labels.
        return projected and not roles.active()
    states = life.names(issue)
    result = comments.resolve(issue, states, q.OWNER, q.label_grant(issue))
    item = q.classify(issue)
    problem = life.conflict(states)
    stage = life.stage(states)
    if not projected and verb != "status" and (not result or not result[1] or result[1]["id"] != ident):
        return True
    if verb == "cancel" and (projected or result[0] == "cancelled"):
        status = "已撤销当前任务"
    elif verb == "pause" or life.PAUSE in states or (result and result[0] == "paused"):
        status = "已暂停，后续写入将在授权复核时停止"
    elif problem:
        status = problem
    elif stage == "review":
        status = "已交付审查，PR 最新结果以 GitHub 为准"
    elif result and result[0] == "cancelled":
        status = "任务已撤销"
    else:
        progress = {"queued": "排队中", "working": "正在处理", "blocked": "遇到阻塞",
                    "waiting": "等待确认"}.get(stage, "尚未排队")
        mode = {"ready": "已提交实施需求", "approved": "已确认特定方案",
                "implementation": "仅批准指定方案至草稿", "planning": "仅规划"}.get(item and item["mode"], "无有效授权")
        status = f"{progress}，{mode}"
    if verb == "status":
        if item and not stage and item["priority"] != "high":
            status += "。普通和低优先级需求由每日巡检处理"
        day = gate.today()
        used, created, pending, _, _ = gate.snapshot(day)
        count = len(used | set(map(int, gate.claims(gate.STATE, day))))
        status += (f"。今日需求 {count}/{gate.ISSUE_LIMIT}，新建草稿 {created}/{gate.DRAFT_LIMIT}，"
                   f"待审 {pending}/{gate.PENDING_LIMIT}")
    body = q.reply_body(f"当前状态为{status}。本次查询没有启动开发、合并或部署。", marker)
    q.api(q.endpoint(issue) + "/comments", method="POST", payload={"body": body})
    print(f"issue={number} control={verb}", flush=True)
    return True


def matches(item, trigger):
    if trigger is None:
        return True
    if item["priority"] != "high":
        return False
    number, value = trigger
    if value == "refresh":
        return item["number"] == number
    return type(value) is int and item["number"] == number and item.get("comment") == value


def handle(trigger=None, *, root=gate.STATE):
    """None runs the daily queue. A master wakeup only refreshes L5 draft hints."""
    with gate.exclusive(root) as lock:
        if trigger and trigger[1] == "l5-hints":
            return review_runner.refresh_hints(root, trigger[0])
        day, commit = gate.today(), baseline()
        if trigger and trigger[1] == "owner-review":
            return review_runner.owner_check(root, baseline, trigger[0])
        if trigger and trigger[1] == "review":
            return review_runner.run(root, baseline, trigger[0])
        if trigger is None and (root / "review-policy.json").exists():
            try:
                review_runner.run(root, baseline)
            except Exception as exc:
                print("Review blocked: " + type(exc).__name__, flush=True)
            commit = baseline()
        if trigger and isinstance(trigger[1], tuple):
            kind, ident = trigger[1]
            if kind == "notice" and type(ident) is int and ident > 0:
                control(trigger[0], ident, diagnostic=True)
            return
        if trigger and type(trigger[1]) is int and control(*trigger):
            return
        if not q.dispatchable(root):
            print("Controller paused or awaiting verification", flush=True)
            return
        if root == gate.STATE and Path(__file__).resolve() == root / "runtime/scripts/issue_worker.py":
            # The installed dispatcher must never fall back to a permissive policy.
            if not q.autonomous():
                return
            review_runner.installed(root)
        if trigger is None or trigger[1] == "refresh":
            for issue in q.issues():
                if trigger is not None:
                    if issue["number"] != trigger[0]:
                        continue
                    if not q.eligible(issue) or life.priority(life.names(issue)) != "high":
                        return
                reconcile(issue)
        attempted = set()
        for _ in range(gate.ISSUE_LIMIT):
            items = q.queue()["queue"]
            work = [i for i in items if i["number"] not in attempted
                    and matches(i, trigger)]
            if not work:
                break
            if day != gate.today() or baseline() != commit or not q.dispatchable(root):
                raise ValueError("Baseline changed")
            for item in work:
                attempted.add(item["number"])
                if gate.reserve(root, day, item):
                    q.move(item, "working")
                    break
                if item["task"] not in gate.claims(root, day).get(str(item["number"]), "").split(","):
                    _, live = q.require(item["task"])
                    q.set_stage(live, "queued", item["task"])
                    notice(live, "queued-" + item["task"], "额度或重复交付保护生效，保留排队，稍后复查。")
            else:
                break
            print(f"issue={item['number']} reserved", flush=True)
            agent(lock, f"仅处理已登记的单个 Issue，日期 {day}，任务 {item['task']}，授权 {item['mode']}。"
                        "禁止执行日常维护、处理其他需求或补发旧任务。")
            if trigger is not None:
                break
        if trigger is None and day == gate.today() and baseline() == commit and q.dispatchable(root):
            used, created, pending, routine, _ = gate.snapshot(day)
            report_only = bool(used or gate.claims(root, day) or routine or q.queue()["queue"]
                               or gate.drafts_full(created, pending))
            agent(lock, "仅执行每日巡检和周一汇总，不处理 Issue。" +
                  ("本轮禁止交付，只做只读巡检。" if report_only else "符合条件才可交付一项非 Issue 维护。"))
        print(f"completed attempts={len(attempted)}", flush=True)


def observe(*, write, security_only=False):
    """Independent of developer dispatch. Never invoked from the webhook listener."""
    import evolution
    from contextlib import nullcontext
    with gate.exclusive(gate.STATE) if write else nullcontext():
        head = baseline()
        if write:
            runtime = gate.STATE / "runtime"
            if Path(__file__).resolve() != runtime / "scripts/issue_worker.py":
                raise ValueError("Not installed")
            for name in ("issue_worker", "issue_queue", "issue_comments", "issue_lifecycle",
                         "maintenance_gate", "evolution", "evolution_signals", "evolution_security",
                         "evolution_metrics", "evolution_delivery", "evolution_probe", "evolution_watch",
                         "github_roles", "github_broker", "agent_developer", "delivery", "weekly",
                         "honk_snapshot", "honk_rules", "honk_dns",
                         "vps_plan", "inventory", "maintenance", "pr_review", "review_runner", "ci_checks", "review_code", "agent_scope", "autonomy", "agent_release"):
                source = Path("scripts", name + ".py")
                if not review_runner.matched(runtime, source):
                    raise ValueError("Refresh installed runtime")
            if Path("inventory/hosts.json").read_bytes() != (runtime / "inventory/hosts.json").read_bytes():
                raise ValueError("Refresh installed inventory")
        result = evolution.run(head, baseline, gate.STATE, write=write, security_only=security_only)
        # Detailed advisory and host information belongs only in the local record.
        print(json.dumps({"evolution": result["day"], "attentionCount": len(result["attention"]),
                          "security": result["securitySummary"],
                          "unavailable": result["signals"]["unavailable"],
                          "lessons": result.get("experience", {}).get("lessons", []),
                          "focus": result.get("insight", {}).get("focus", []),
                          "observationDays": result.get("insight", {}).get("days"),
                          "incompleteSources": len(result.get("insight", {}).get("unavailable", [])),
                          "localDrafts": len(result.get("insight", {}).get("drafts", [])),
                          "outcomes": result.get("insight", {}).get("outcomes"),
                          "accepted": list(result.get("insight", {}).get("health", {}).values()).count("healthy"),
                          "scores": result.get("scores", {}),
                          "candidates": result["candidates"], "published": result["published"]}), flush=True)


def consume(work):
    while True:
        trigger = work.get()
        try:
            handle(trigger)
        except Exception:
            print("issue worker blocked", flush=True)


def listen():
    if hashlib.sha256(EXTENSION.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Unverified extension")
    work = queue.Queue(maxsize=64)
    threading.Thread(target=consume, args=(work,), daemon=True).start()
    cmd = [str(EXTENSION), "forward", "--repo=" + q.REPO, "--events=issues,issue_comment,pull_request,workflow_run", "--github-host=github.com"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as stream:
        def status():
            for line in stream.stderr:
                if b"Forwarding Webhook events from GitHub" in line:
                    print("issues stream connected", flush=True)
        threading.Thread(target=status, daemon=True).start()
        for raw in stream.stdout:
            trigger = event(raw)
            if trigger:
                try:
                    work.put_nowait(trigger)
                except queue.Full:
                    print("queue full, defer to daily", flush=True)
    raise RuntimeError("Stream ended")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["check"]:
            baseline()
            print("verified master")
        elif sys.argv[1:] == ["listen"]:
            listen()
        elif sys.argv[1:] == ["daily"]:
            evolution_watch.daily(sys.modules[__name__])
        elif sys.argv[1:] == ["watch"]:
            if Path(__file__).resolve() != gate.STATE / "runtime/scripts/issue_worker.py":
                raise ValueError("Not installed")
            evolution_watch.watch(sys.modules[__name__])
        elif sys.argv[1:] == ["security"]:
            observe(write=True, security_only=True)
        elif sys.argv[1:] == ["observe"]:
            observe(write=True)
        elif sys.argv[1:] == ["preview"]:
            observe(write=False)
        elif sys.argv[1:] == ["report"]:
            day = gate.today()
            used, created, pending, routine, active = gate.snapshot(day)
            ledger = pr_review.read_json(gate.STATE / "reviews.json", None)
            reservations = len(pr_review.merge_records(ledger, day)) if ledger is not None else None
            print(json.dumps(dict(day=day, issues=sorted(used | set(map(int, gate.claims(gate.STATE, day)))),
                                  created=created, pending=pending, routine=routine, mergeReservations=reservations,
                                  limits=dict(issues=gate.ISSUE_LIMIT, created=gate.DRAFT_LIMIT,
                                              pending=gate.PENDING_LIMIT, merges=gate.MERGE_LIMIT))))
        else:
            sys.exit("Use listen, daily, watch, observe, security, preview, check or report")
    except Exception as error:
        sys.exit("Maintenance stopped: " + type(error).__name__)
