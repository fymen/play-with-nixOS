"""Single-flight daily dispatch, watchdog and local disaster recovery evidence."""
from datetime import date, datetime, timedelta
import subprocess

from agent_scope import require
import evolution_metrics as metrics
import maintenance_gate as gate
import pr_review as review


def today(root, day):
    return review.read_json(root / "evolution/daily.json", {}).get(day)


def record(root, day, status):
    path = root / "evolution/daily.json"
    history = review.read_json(path, {})
    history[day] = {"status": status, "at": datetime.now(gate.ZONE).isoformat()}
    metrics.save(path, {d: history[d] for d in sorted(history)[-90:]})


def due(now, start, row):
    return now.date() >= date.fromisoformat(start) and 10 <= now.hour < 23 and row is None


def backup(root, now):
    """Seven private daily snapshots. Never restore a quota or an authority file automatically."""
    folder = metrics.private(root / "evolution/backups")
    path = folder / (str(now.weekday()) + ".json")
    day = now.date().isoformat()
    if review.read_json(path, {}).get("day") == day:
        return
    names = ["reviews.json", "review-policy.json", "evolution-policy.json", "evolution/proposals.json",
             "evolution/daily.json", "evolution/leads.json", "evolution/outcomes.json", "evolution/learning.json"]
    names.extend((now.date() - timedelta(days=i)).isoformat() + ".json" for i in range(7))
    files = {f: review.read_json(root / f, None) for f in names if (root / f).exists()}
    require("reviews.json" in files and "review-policy.json" in files)
    metrics.save(path, dict(day=day, records=files))


def daily(worker):
    root = gate.STATE
    with gate.exclusive(root):
        day = gate.today()
        if today(root, day) is not None:
            print("daily=already-claimed", flush=True)
            return
        require(metrics.enabled(root) and not (root / "review-paused").exists())
        worker.baseline()
        worker.review_runner.installed(root)
        backup(root, datetime.now(gate.ZONE))
        record(root, day, "started")
    try:
        worker.observe(write=True)
        require(day == gate.today())
        worker.handle()
    except Exception:
        with gate.exclusive(root):
            record(root, day, "interrupted")
        raise
    with gate.exclusive(root):
        record(root, day, "finished")


def stream():
    try:
        service = "nixos-issue-webhook.service"
        pid = metrics.command("systemctl", "--user", "show", service, "--value", "-p", "MainPID")
        if not pid.isdigit() or int(pid) <= 1:
            return False
        lines = metrics.command("journalctl", "--user", "-b", "-u", service, "_PID=" + pid, "-q",
                                "-n", "1", "--grep=^issues stream connected$", "-o", "cat", "--no-pager")
        return lines == "issues stream connected"
    except (OSError, subprocess.SubprocessError):
        return False


def notify(alerts):
    try:
        subprocess.run(["notify-send", "NixOS 自动维护", "请查看本机维护状态，待复核项 " + str(len(alerts))],
                       timeout=5, capture_output=True, check=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def watch(worker):
    root = gate.STATE
    with gate.exclusive(root):
        require(metrics.enabled(root))
        cfg = review.read_json(root / "evolution-policy.json", None)
        now = datetime.now(gate.ZONE)
        day = now.date().isoformat()
        row = today(root, day)
        alerts = []
        paused = (root / "review-paused").exists() or review.policy(root)["mode"] != "live"
        data = review.read_json(root / "reviews.json", None)
        if not stream():
            alerts.append("webhook")
        if not paused and data.get("pending"):
            try:
                worker.review_runner.installed(root)
                require(worker.baseline() == data["pending"]["sha"])
                worker.review_runner.settle(root, data)
            except Exception:
                alerts.append("promotion")
        if data["halt"] and "pending" not in data:
            alerts.append("halt")
        if row and (row["status"] == "interrupted" or row["status"] == "started" and
                    now - datetime.fromisoformat(row["at"]) > timedelta(hours=4)):
            alerts.append("daily")
        if row and row["status"] == "finished":
            info = review.read_json(root / ("evolution/" + day + ".json"), {}).get("insight", {})
            if not info or info.get("unavailable"):
                alerts.append("evidence")
            if any(v not in ("healthy", "pending-boot") for v in info.get("health", {}).values()):
                alerts.append("hosts")
            if info.get("alerts") or info.get("lessons", {}).get("outcome"):
                alerts.append("performance")
        launch = not paused and not data["halt"] and due(now, cfg["firstCatchUp"], row)
        path = root / "evolution/watch.json"
        old = review.read_json(path, {})
        sent = old.get("day") == day and old.get("alerts") == alerts and old.get("notified")
        if alerts and not sent:
            sent = notify(alerts)
        metrics.save(path, dict(day=day, at=now.isoformat(), alerts=alerts, notified=bool(sent),
                                catchUp=launch, paused=paused, pending="pending" in data))
        backup(root, now)
    if launch:
        daily(worker)
