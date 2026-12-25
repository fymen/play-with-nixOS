"""Desktop half of the Comin handshake. Only the CI job can move a deploy ref."""
from datetime import datetime
import hashlib
import time

import agent_release as release
from agent_scope import require
import autonomy
import evolution_metrics as metrics
import evolution_probe as probe
import maintenance_gate as gate
import pr_review as review


def digest(path):
    return hashlib.sha256(path.encode()).hexdigest()


def healthy(host, row):
    return row["state"] == "healthy" or (host == release.BOOT and row["state"] == "pending-boot")


def prepare(root, s, targets, refs):
    managed = sorted(set(targets) & release.MANAGED)
    if not managed:
        return {}
    require(metrics.enabled(root))
    base, head = s["base"], s["head"]
    before, after = autonomy.view(base), autonomy.view(head)
    plans = {}
    for host in managed:
        old = refs[release.ref(host)]
        row = probe.inspect(host, old)
        require(healthy(host, row) and row["generation"] == digest(before[host]["path"]))
        plans[host] = dict(previous=row["generation"], desired=digest(after[host]["path"]),
                           reversible=release.reversible(base, head, host))
    return plans


def recovery(row, plan, now):
    # Unknown, stale, suspended, identity mismatch, boot, transport and previous
    # failures never qualify. Require a fresh, isolated failure after promotion.
    if not (plan["reversible"] and row["state"] == "unhealthy" and row["failed"] == ["accepted"]
            and row["monitorFailure"] and row["generation"] == row["live"] == plan["desired"]
            and plan["desired"] != plan["previous"] and 0 <= row["age"] < now-plan["seen"]-5):
        plan.pop("failure", None)
        return False
    return now - plan.setdefault("failure", now) >= 45


def allowed(root, sha):
    import review_runner as runner
    cfg = runner.active(root)
    require(cfg["mode"] == "live" and cfg["release"] == "comin" and metrics.enabled(root)
            and review.api("commits/master")["sha"] == sha and review.protected(review.api("rules/branches/master")))


def advance(root, data, run):
    import review_runner as runner
    entry = data["pending"]
    sha, plans = entry["sha"], entry["machines"]
    require(data["halt"] and run["head_sha"] == sha and run["event"] == "push" and run["head_branch"] == "master")
    require(run["head_commit"]["message"].startswith(release.TITLE))
    current = runner.deployments()
    expected = dict(entry["refs"])
    if release.BOOT in plans and current[release.ref(release.BOOT)] == sha:
        expected[release.ref(release.BOOT)] = sha
    for index, host in enumerate(sorted(set(plans) & release.PUBLISH)):
        plan = plans[host]
        if "signal" in plan:
            require(plan.get("confirmed") and plan["signal"] == "proceed")
            expected[release.ref(host)] = sha
            continue
        if current[release.ref(host)] != sha:
            require(current == expected)
            return
        expected[release.ref(host)] = sha
        require(current == expected)
        name = release.context(run, index)
        plan.setdefault("seen", int(time.time()))
        row = probe.inspect(host, sha)
        now = int(time.time())
        if row["state"] == "healthy" and row["generation"] == plan["desired"]:
            signal = "proceed"
        elif host in release.REVERSIBLE and recovery(row, plan, now):
            signal = "recover"
        else:
            plan["state"] = row["state"]
            runner.save(root, data)
            return
        allowed(root, sha)
        require(runner.deployments() == expected)
        require(release.decision(review.api(f"commits/{sha}/statuses?per_page=100"), name) is None)
        plan.update(signal=signal, context=name, state=row["state"])
        runner.save(root, data)
        ack = review.api("statuses/" + sha, method="POST", payload=dict(state="success", context=name,
                                                                       description=signal))
        require(ack["context"] == name and release.decision([ack], name) == signal)
        plan["confirmed"] = True
        runner.save(root, data)
        return
    require(current == expected)


def verify(entry, run):
    plans = entry["machines"]
    require(set(plans) == set(entry["targets"]) & release.MANAGED)
    for i, host in enumerate(sorted(set(plans) & release.PUBLISH)):
        plan = plans[host]
        require(plan["confirmed"] and plan["signal"] == "proceed" and plan["context"] == release.context(run, i))
    states = {}
    for host, plan in plans.items():
        row = probe.inspect(host, entry["sha"])
        require(healthy(host, row) and row["generation"] == plan["desired"])
        states[host] = row["state"]
    return states


def recovered(entry, current):
    """Record evidence only. Even a healthy restoration leaves all automatic writes halted."""
    for host, plan in entry["machines"].items():
        if plan.get("restored"):
            return True
        if host not in release.REVERSIBLE or plan.get("signal") != "recover" or not plan.get("confirmed"):
            continue
        old = entry["refs"][release.ref(host)]
        sha = current[release.ref(host)]
        if sha == entry["sha"]:
            return False
        prior, restored = (review.api("git/commits/" + rev) for rev in (old, sha))
        require([p["sha"] for p in restored["parents"]] == [entry["sha"]]
                and restored["tree"]["sha"] == prior["tree"]["sha"])
        row = probe.inspect(host, sha)
        if row["state"] == "healthy" and row["generation"] == plan["previous"]:
            plan.update(restored=sha, checked=datetime.now(gate.ZONE).isoformat())
            return True
    return False
