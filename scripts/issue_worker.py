"""Local Issue dispatcher. No network listener, no webhook text in prompts or logs."""
import hashlib
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import tempfile
import threading

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_queue as q
import maintenance_gate as gate


MODES = {"agent:planning", "agent:ready", "agent:approved"}
EXTENSION = Path.home() / ".local/share/gh/extensions/gh-webhook/gh-webhook"
SHA256 = "685b6ff3106c76619c0203a4de6e0a1dfc9b229179c1c69afc26ecf766782683"


def event(raw):
    """The forwarding stream is only a wakeup. Never trust it as an authorization."""
    try:
        data = json.loads(raw)
        issue = data["issue"]
        n = issue["number"]
        label = data["label"]["name"]
        if (data["action"] == "labeled" and label in MODES and
                data["repository"]["id"] == q.REPO_ID and data["sender"]["id"] == q.OWNER
                and issue["user"]["id"] == q.OWNER and "pull_request" not in issue
                and type(n) is int and 0 < n < 10**10):
            return n, label[6:]
    except (KeyError, ValueError, TypeError, RecursionError):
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
    policy = (gate.STATE / "policy.txt").read_text()
    # The trusted policy lives outside the checkout. No Issue body or title in argv.
    command = ["codex", "exec", "--approve-for-me", "--ephemeral", "--color", "never", "-"]
    with tempfile.TemporaryDirectory(dir=gate.STATE) as directory:
        reply = Path(directory) / "result"
        command[-1:-1] = ["--output-last-message", str(reply)]
        execute(command, lock, policy + "\n\n" + instruction)
        if reply.is_file() and sys.argv[1:] == ["daily"]:
            print(reply.read_text()[:4000], flush=True)


def execute(command, lock, prompt):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, text=True, start_new_session=True,
                          pass_fds=(lock.fileno(),)) as proc:
        try:
            proc.communicate(prompt, timeout=5400)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            raise
        if proc.returncode:
            raise RuntimeError("Worker failed")


def handle(trigger=None, *, root=gate.STATE):
    """None is the scheduled daily run. A webhook can only request its own ticket."""
    with gate.exclusive(root) as lock:
        day, commit = gate.today(), baseline()
        attempted = set()
        for _ in range(gate.LIMIT):
            items = q.queue()["queue"]
            work = [i for i in items if i["number"] not in attempted
                    and (trigger is None or (i["number"], i["mode"]) == trigger)]
            if not work:
                break
            if day != gate.today() or baseline() != commit:
                raise ValueError("Baseline changed")
            for item in work:
                attempted.add(item["number"])
                if gate.reserve(root, day, item):
                    break
            else:
                break
            print(f"issue={item['number']} reserved", flush=True)
            agent(lock, f"仅处理已登记的单个 Issue，日期 {day}，任务 {item['task']}，授权 {item['mode']}。"
                        "禁止执行日常维护、处理其他需求或补发旧任务。")
            if trigger is not None:
                break
        if trigger is None and day == gate.today() and baseline() == commit:
            used, created, pending, routine, _ = gate.snapshot(day)
            report_only = bool(used or gate.claims(root, day) or routine or q.queue()["queue"]
                               or max(created, pending) >= gate.LIMIT)
            agent(lock, "仅执行每日巡检和周一汇总，不处理 Issue。" +
                  ("本轮禁止交付，只做只读巡检。" if report_only else "符合条件才可交付一项非 Issue 维护。"))
        print(f"completed attempts={len(attempted)}", flush=True)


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
    cmd = [str(EXTENSION), "forward", "--repo=" + q.REPO, "--events=issues", "--github-host=github.com"]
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
            handle()
        elif sys.argv[1:] == ["report"]:
            day = gate.today()
            used, created, pending, routine, active = gate.snapshot(day)
            print(json.dumps(dict(day=day, issues=sorted(used | set(map(int, gate.claims(gate.STATE, day)))),
                                  created=created, pending=pending, routine=routine)))
        else:
            sys.exit("Use listen, daily or report")
    except Exception as error:
        sys.exit("Maintenance stopped: " + type(error).__name__)
