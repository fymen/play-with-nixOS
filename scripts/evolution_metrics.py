"""Private evidence for project maintenance. Never evaluate text from the ledger."""
from collections import Counter
from datetime import date, datetime
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time

import pr_review as review
import agent_release as release
from agent_scope import require


WINDOWS = (7, 30, 90)
FOLLOW = (1, 7, 30)
FOCUS = ("retrospective", "architecture", "upstream", "tests", "cost", "guides", "reliability")
# Relative importance, not authority. Privacy, scope and quota gates always run separately.
WEIGHTS = (30, 25, 20, 15, 10)


def private(folder):
    folder.mkdir(mode=0o700, exist_ok=True)
    require(not folder.is_symlink() and folder.is_dir() and folder.stat().st_uid == os.getuid()
            and not folder.stat().st_mode & 0o077)
    return folder


def atomic(path, text):
    require(not path.is_symlink())
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def save(path, data):
    atomic(path, json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n")


def number(value):
    return type(value) in (int, float) and 0 <= value < 10**15


def trends(history, day):
    """Use one observation per Beijing day. Missing days are never zeroes."""
    results = {}
    for length in WINDOWS:
        rows, seen = [], set()
        for key, row in sorted(history.items()):
            if not 0 <= (day - date.fromisoformat(key)).days < length:
                continue
            sample = dict(row["metrics"])
            if row.get("run") in seen:
                for field in ("ciSeconds", "cacheSeconds", "cacheJobs"):
                    sample.pop(field, None)
            if row.get("run"):
                seen.add(row["run"])
            rows.append(sample)
        summary = {}
        for name in sorted(set().union(*(r.keys() for r in rows))):
            values = [r[name] for r in rows if number(r.get(name))]
            if values:
                summary[name] = dict(n=len(values), median=statistics.median(values),
                                     delta=values[-1]-values[0] if len(values) > 1 else None)
        results[str(length)] = summary
    return results


def score(factors):
    require(len(factors) == len(WEIGHTS) and all(type(v) is int and 0 <= v <= 5 for v in factors))
    return sum(w*v for w, v in zip(WEIGHTS, factors)) // 5


def schedule(day):
    return list(dict.fromkeys([FOCUS[day.weekday()]] + (["assets", "architecture"] if day.day == 1 else [])))


def command(*args, timeout=45):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                          check=True, timeout=timeout, text=True).stdout.strip()


def tracked_debt():
    tracked = set(command("git", "ls-files", "-z").strip("\0").split("\0"))
    missing, tests, modules = 0, 0, Counter()
    for name in sorted(tracked):
        path = Path(name)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024*1024:
            continue
        if name in {"AGENTS.md", "agents.org"} or name.startswith(("docs/", "skills/")):
            if path.suffix not in (".md", ".org"):
                continue
            text = path.read_text()
            links = re.findall(r"\[\[file:([^\]\n]+)\]|]\(([^() \n]+)\)", text)
            for org, md in links:
                target = (org or md).split("#")[0].split("::")[0]
                if target and ":" not in target and not target.startswith(("/", "~")):
                    # Compare only to the tracked-file set. Never follow a link from prose.
                    local = os.path.normpath(str(path.parent / target))
                    if local not in tracked and not any(f.startswith(local + "/") for f in tracked):
                        missing += 1
        if name.startswith("scripts/test_") and path.suffix == ".py":
            tests += sum(isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name.startswith("test_")
                         for cls in ast.parse(path.read_bytes()).body if isinstance(cls, ast.ClassDef) for f in cls.body)
        if name.startswith(("modules/", "system/", "config/")) and path.suffix == ".nix":
            data = path.read_bytes().strip()
            if len(data) >= 256:
                modules[hashlib.sha256(data).digest()] += 1
    return {"brokenLinks": missing, "testCount": tests, "duplicateModules": sum(n > 1 for n in modules.values()),
            "trackedFiles": len(tracked)}


def worktrees():
    rows = command("git", "worktree", "list", "--porcelain", "-z")
    total = candidates = 0
    for row in rows.split("\0\0"):
        fields = row.split("\0")
        if not fields or not fields[0].startswith("worktree "):
            continue
        total += 1
        branch = next((x[7:] for x in fields if x.startswith("branch refs/heads/codex/")), "")
        head = next((x[5:] for x in fields if x.startswith("HEAD ")), "")
        if not branch or not review.SHA.fullmatch(head) or any(x.startswith("locked") for x in fields):
            continue
        check = subprocess.run(["git", "merge-base", "--is-ancestor", head, "HEAD"],
                               capture_output=True, timeout=10)
        require(check.returncode in (0, 1))
        candidates += int(check.returncode == 0)
    return {"worktrees": total, "mergedWorktrees": candidates}


def systems():
    import autonomy
    start = time.monotonic()
    data = autonomy.view(command("git", "rev-parse", "HEAD"))
    result = {"sixHostEvalMs": round(1000 * (time.monotonic() - start))}
    for name, row in data.items():
        path = row["path"]
        if Path(path).exists():
            try:
                size = int(command("nix", "path-info", "--offline", "--closure-size", path).split()[-1])
                if 0 < size < 10**15:
                    result["closureBytes." + name] = size
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
    result["localClosures"] = sum(key.startswith("closureBytes.") for key in result)
    return result


def boot_metrics():
    from shutil import disk_usage
    mem = Path("/proc/meminfo").read_text()
    available = int(re.search(r"MemAvailable:\s+([0-9]+)", mem)[1])
    failed = command("systemctl", "list-units", "--state=failed", "--no-legend", "--plain")
    return dict(memoryAvailableKiB=available, storeFreeBytes=disk_usage("/nix/store").free,
                failedUnits=len(failed.splitlines()), uptimeSeconds=int(float(Path("/proc/uptime").read_text().split()[0])))


def ledger_metrics(data):
    rows = list(data["reviews"].values())
    receipts = [r for day in data["days"] for r in review.merge_records(data, day)]
    return dict(reviews=len(rows), interventions=sum(r.get("verdict") == "HUMAN_REQUIRED" for r in rows),
                changesRequested=sum(r.get("verdict") == "CHANGES_REQUESTED" for r in rows),
                repairs=sum(data["repairs"].values()), verifiedMerges=sum(bool(r.get("verified")) for r in receipts),
                unverifiedMerges=sum(not r.get("verified") for r in receipts))

# Templates are chosen by code, never by the text of a ticket or a model output.
LESSONS = {
    "retry": ("同一需求多次尝试", "先核对任务版本、已有分支和交付回执，再决定重试。"),
    "blocked": ("需求未解除阻塞", "检查计划、暂停指令、依赖和验证条件，先解决原阻塞。"),
    "tests": ("回归检查未通过", "先用最小输入复现失败，用同一输入复核修正并保留原断言。"),
    "cost": ("构建预览需要复核", "固定基线并比较变更主机，分别统计源码、包装和配置生成。"),
    "regression": ("独立审查发现回归", "复现旧行为和新行为，在同一边界条件做前后对照。"),
    "scope": ("范围需要复核", "核实当前需求与主机清单，不沿用其他任务的授权。"),
    "stale": ("待审草稿长期未更新", "核实主线和最近检查对应的版本，留意其他修改。"),
    "delivery": ("重复的交付流程", "逐项核实原始需求、基线、验证结果和发布回执。"),
    "outcome": ("效果复核发现退化", "按同一指标回放基线和改动，确认其他提交的影响。"),
}


def memory(data, experience, outcomes):
    """Deduplicate evidence by PR or Issue, not by the number of daily polls."""
    counts = Counter()
    for kind in ("tests", "cost", "regression", "scope"):
        counts[kind] = len({v["number"] for v in data["reviews"].values() if v.get("reason") == kind})
    counts["retry"] = sum(n > 1 for n in experience["attempts7d"].values())
    counts["blocked"] = sum("status:blocked" in v["progress"] and v["state"] == "open"
                            for v in experience["recent"].values())
    counts["stale"] = int("review-stale-pr" in experience["lessons"])
    counts["delivery"] = len({r["key"] for day in data["days"] for r in review.merge_records(data, day)
                              if r.get("verified")})
    counts["outcome"] = sum(any(v["result"] == "regressed" for v in row["observations"].values())
                            for row in outcomes.values())
    return {k: counts[k] for k in LESSONS if counts[k]}


def advice(root):
    """Only local constant strings can enter the next developer's instructions."""
    data = review.read_json(root / "evolution/learning.json", {})
    codes = [k for k in LESSONS if type(data.get(k)) is int and data[k] > 0]
    return " ".join(LESSONS[k][1] for k in codes[:4])


def drafts(folder, counts):
    """Write proposals outside all skill-discovery paths. Nothing is sourced from here."""
    target = private(folder / "drafts")
    generated = []
    for name, (title, action) in LESSONS.items():
        n = counts.get(name, 0)
        if n < (3 if name == "delivery" else 2):
            continue
        note = f"观察到 {n} 起独立样本。建议先回放成功和失败两类任务，核对原有权限与停止条件。"
        if n >= 3:
            text = (f"---\nname: verify-{name}\ndescription: 在本仓库复核{title}时使用，核对证据与停止条件。\n---\n\n"
                    f"# {title}\n\n{action}\n\n缺失证据时标记未知，保留原始记录。记录复现方法与复核结果。\n")
            atomic(target / (name + ".skill.md"), text)
            generated.append("skill-" + name)
        if name != "delivery":
            atomic(target / (name + ".agents.md"), f"## {title}\n\n{action}\n\n{note}\n")
            atomic(target / (name + ".adr.org"), f"#+TITLE: 提案 · {title}\n\n* 证据\n{note}\n\n"
                   f"* 建议\n{action}\n\n* 取舍\n增加复核时间，减少重复尝试。保留现状作为对照组。\n\n"
                   "* 验收与撤销\n比较随后七天同类返工率和漏检情况。若无收益，撤回这一流程建议。\n")
            generated.extend(["agents-" + name, "adr-" + name])
    return generated


def compare(before, after):
    if not number(before) or not number(after):
        return "unknown"
    delta = after - before
    if abs(delta) < max(1, before * .1):
        return "stable"
    return "regressed" if delta > 0 else "improved"


def followup(rows, metrics, now, commit):
    """Snapshot the first sample for each due interval. No retrospective backfill."""
    for entry in rows.values():
        hours = (now - datetime.fromisoformat(entry["merged"])).total_seconds() / 3600
        for days in FOLLOW:
            key = str(days)
            if hours < days * 24 or key in entry["observations"]:
                continue
            metric = entry["metric"]
            after = metrics.get(metric)
            result = compare(entry["before"], after)
            if hours >= (days + 2) * 24:
                result = "missed"
            elif commit != entry["sha"] and result != "unknown":
                result = "confounded"
            entry["observations"][key] = dict(result=result, after=after, day=now.date().isoformat())
    return rows



# Maintenance can point to new kinds of local evidence, but can neither supply
# instructions to the next run nor turn the pointer into a public proposal.
LEAD = re.compile(r"evolution-find (latency|redundancy|coverage|maintenance|usability) "
                  r"((?:scripts|system|modules|config|docs)/[a-zA-Z0-9_./-]+\.(?:py|nix|org|sh)) ([1-9][0-9]{0,4})")


def remember_lead(root, reply, day):
    match = LEAD.fullmatch(reply.strip().splitlines()[-1]) if reply.strip() else None
    if not match:
        return
    topic, name, line = match.groups()
    path = Path(name)
    if (".." in path.parts or path.as_posix() != name or path.is_symlink()
            or any(p.startswith(".") for p in path.parts) or not path.is_file()
            or path.stat().st_size > 512000 or re.search(r"(?i)secret|private|password|token|key|credential", name)):
        return
    sha = command("git", "rev-parse", "HEAD")
    if not release.SHA.fullmatch(sha) or command("git", "ls-tree", "--name-only", sha, "--", name) != name:
        return
    lines = command("git", "show", sha + ":" + name).splitlines()
    if int(line) > len(lines):
        return
    store = root / "evolution/leads.json"
    items = review.read_json(store, {})
    items.setdefault(day, dict(topic=topic, path=name, line=int(line), sha=sha))
    save(store, items)


def agenda(root, day):
    items = review.read_json(root / "evolution/leads.json", {})
    recent = [v["topic"] for k, v in items.items() if 0 < (day-date.fromisoformat(k)).days <= 30
              and v.get("topic") in {"latency", "redundancy", "coverage", "maintenance", "usability"}]
    repeat = [k for k, n in Counter(recent).items() if n >= 2]
    return schedule(day) + repeat

def enabled(root):
    cfg = review.read_json(root / "evolution-policy.json", {})
    return cfg.get("version") == 1 and cfg.get("mode") == "live"


def outcome_seed(root, s, merged):
    if not root or not enabled(root):
        return {}
    history = review.read_json(root / "evolution/metrics.json", {})
    base = next((v["metrics"] for _, v in sorted(history.items(), reverse=True)
                 if v["sha"] == s["base"]), {})
    paths = [file["filename"] for file in s["files"]]
    metric = ("brokenLinks" if all(p.startswith(("docs/", "skills/")) for p in paths) else
              "cacheSeconds" if "scripts/vps_plan.py" in paths else
              "ciSeconds" if all(p.startswith("scripts/") for p in paths) else "sixHostEvalMs")
    return dict(merged=merged, metric=metric, before=base.get(metric), observations={})


def collect(root, report, experience, now, commit):
    from review_runner import deployments
    import evolution_probe as probe
    folder = private(root / "evolution")
    data = review.read_json(root / "reviews.json", None)
    metrics = ledger_metrics(data)
    unavailable = []
    day = now.date()
    for fn in (tracked_debt, systems, worktrees, boot_metrics):
        try:
            metrics.update(fn())
        except (OSError, ValueError, subprocess.SubprocessError, TypeError, KeyError, RuntimeError, SyntaxError):
            unavailable.append(fn.__name__)
    run = report.get("workflow") or {}
    if run.get("passed"):
        metrics.update(ciSeconds=run.get("ciSeconds"), cacheSeconds=run.get("seconds"),
                       cacheJobs=run.get("caches"))
    metrics.update(queueBlocked=sum("status:blocked" in r["progress"] and r["state"] == "open"
                                    for r in experience["recent"].values()),
                   issuesAttempted7d=len(experience["attempts7d"]))
    health = {}
    try:
        refs = deployments()
        for host in sorted(release.MANAGED):
            health[host] = probe.inspect(host, refs[release.ref(host)])
        require(refs == deployments())
    except (OSError, ValueError, subprocess.SubprocessError, TypeError, KeyError, RuntimeError):
        health = {}
        unavailable.append("references")
    metrics["acceptedHosts"] = sum(v["state"] == "healthy" for v in health.values()) if health else None
    history = review.read_json(folder / "metrics.json", {})
    history[day.isoformat()] = dict(sha=commit, metrics=metrics, run=run.get("run"), health=health)
    history = {k: v for k, v in history.items() if 0 <= (day - date.fromisoformat(k)).days < 120}
    save(folder / "metrics.json", history)
    summary = trends(history, day)
    save(folder / "trends.json", summary)
    outcomes = review.read_json(folder / "outcomes.json", {})
    for d in data["days"]:
        for row in review.merge_records(data, d):
            if row.get("verified") and row.get("outcome"):
                outcomes.setdefault(row["sha"], dict(row["outcome"], sha=row["sha"]))
    followup(outcomes, metrics, now, commit)
    save(folder / "outcomes.json", outcomes)
    counts = memory(data, experience, outcomes)
    save(folder / "learning.json", counts)
    generated = drafts(folder, counts)
    focus = agenda(root, day)
    public = {k: metrics[k] for k in ("brokenLinks", "duplicateModules", "testCount") if k in metrics}
    example = "skills/nixos-config/examples/config-change.json"
    if (counts.get("delivery", 0) >= 3 and not Path(example).exists()
            and Path("skills/nixos-config/SKILL.md").is_file()):
        public["missingExample"] = 1
    report["publicChecks"] = public
    return dict(focus=focus, unavailable=unavailable, days=len(history), lessons=counts,
                drafts=generated, outcomes=len(outcomes), health={h: v["state"] for h, v in health.items()},
                alerts=[k for k, v in summary["7"].items() if v["n"] >= 3 and
                        (k.startswith("closureBytes.") or k in ("ciSeconds", "cacheSeconds", "sixHostEvalMs"))
                        and v["delta"] is not None and v["delta"] > .15 * v["median"]])
