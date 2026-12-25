"""Daily observations, private experience summaries and constrained public proposals."""
from collections import Counter
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import evolution_security as security
import evolution_signals as signals
import issue_queue as q
import github_roles as roles
import maintenance_gate as gate

WEEK_LIMIT = 3
COOLDOWN = timedelta(days=90)
MARKER = re.compile(r"<!-- evolution-v1:([a-z-]+):([0-9a-f]{20}) -->")
TITLES = {
    "guide-links": "核对失效的维护指南链接",
    "shared-module": "复核相同 Nix 模块的共享机会",
    "skill-example": "补全 nixos-config 的配置变更示例",
    "slow-checks": "定位耗时较长的主线检查步骤",
    "vps-cache": "减少仅修改维护工具或文档时触发的 VPS 缓存任务",
    "hyprland": "评估 Hyprland 稳定版对现有桌面工作流的改进",
    "test-overlap": "核对重复测试的场景覆盖与执行成本",
    "package-use": "复核缺少直接引用的本地软件包",
    "host-history": "复核长期没有目录改动的主机是否仍需维护",
}
# Broad matches defer to human review. Text from the API never enters a proposal.
RELATED = {
    "guide-links": r"指南链接|broken links",
    "shared-module": r"重复模块|相同 Nix 模块|duplicate module",
    "skill-example": r"配置变更示例|config-change.json",
    "slow-checks": r"检查耗时|耗时较长|slow checks",
    "vps-cache": r"vps_plan|vps.{0,20}(?:构建|缓存|build|cache)|(?:构建|缓存).{0,20}vps",
    "hyprland": r"hyprland",
    "test-overlap": r"重复测试|测试去重|duplicate test",
    "package-use": r"未引用|缺少直接引用|unused package",
    "host-history": r"闲置主机|主机归档|旧主机|inactive host",
}


def proposal(key, category, evidence, benefit, plan, risk, acceptance):
    signature = hashlib.sha256(evidence.encode()).hexdigest()[:20]
    return {
        "title": "[改进提案] " + TITLES[key],
        "labels": ["source:agent", "evolution:" + category],
        "body": (f"## 观察依据\n\n{evidence}\n\n## 预期收益\n\n{benefit}\n\n"
                 f"## 建议范围\n\n{plan}\n\n## 成本与风险\n\n{risk}\n\n"
                 f"## 验收与恢复\n\n{acceptance}\n\n"
                 "由维护 Agent 提议。控制器核实本机回执后按当前授权处理，可暂停或指定仅规划。\n\n"
                 f"<!-- evolution-v1:{key}:{signature} -->"),
    }


def candidates(report):
    """Only reviewed prose, bounded integers, versions and known upstream topics are public."""
    workflow = report["workflow"] or {}
    if not workflow.get("passed"):
        return
    if (workflow.get("maintenanceOnly") and workflow["caches"] >= 2 and workflow["selected"] >= 2
            and all(type(workflow[k]) is int and 0 < workflow[k] < 10**14
                    for k in ("run", "caches", "selected", "seconds"))):
        run = workflow["run"]
        yield proposal("vps-cache", "performance",
                       f"[主分支工作流](https://github.com/{q.REPO}/actions/runs/{run}) 的首父差异仅含维护工具、"
                       f"文档或模板。该次仍运行了 {workflow['caches']} 个 VPS 缓存作业，"
                       f"作业耗时合计 {workflow['seconds']} 秒（含准备和上传，不能据此推断重新编译）。",
                       "减少与主机无关的 CI 工作，缩短维护变更等待时间。",
                       "检查 scripts/vps_plan.py 与实际引用，只对已证明不进入系统闭包的路径做精确排除。",
                       "需要对照六台主机的派生并补充选择器测试。过宽的排除可能漏掉共享变更。",
                       "回放上述变更，验证仅排除无关路径。系统脚本、未知路径和未发布的历史差异仍须触发检查。"
                       "如有漏选，撤回新增的排除规则。")
    release = report["releases"].get("hyprland")
    if release and release["newer"] and signals.VERSION.fullmatch(release["latest"]):
        topics = [name for name in signals.TOPICS if name in release["topics"]]
        if topics and signals.VERSION.fullmatch(release["locked"]):
            version = release["latest"]
            yield proposal("hyprland", "upstream",
                           f"[Hyprland {version}](https://github.com/hyprwm/Hyprland/releases/tag/v{version}) "
                           f"比当前求值版本 {release['locked']} 更新。发行说明与配置都提到 {', '.join(topics)}。",
                           "确认现有配置是否可简化或存在兼容性变化。关键词匹配仅为复核线索。",
                           "对照 config/hyprland.nix 逐项核对相关变化，先给出采用或暂缓的理由。",
                           "检查依赖和缓存成本，避免为单个桌面功能批量升级。",
                           "保留现有行为和回退路径。未经单独批准不切换系统或重启会话。")
    debt = report["debt"] or {}
    for key, field, summary, plan in (
        ("test-overlap", "duplicateGroups", "存在至少三条语句且语法树相同的测试体分组",
         "核对依赖、夹具、行为和历史回归场景。仅在覆盖等价且实测耗时有收益时考虑参数化。"),
        ("package-use", "unreferenced", "其他受跟踪 Nix 文件未直接提及文件名的包定义",
         "核实动态导入、独立输出和外部使用者，先列出保留与归档选项。"),
        ("host-history", "quietHostDirs", "目录超过两年没有直接提交的主机",
         "核对共享模块、实际用途和维护者意愿，不能据此推断主机已闲置。"),
    ):
        n = debt.get(field)
        if type(n) is int and 0 < n < 100000:
            yield proposal(key, "cleanup" if key != "test-overlap" else "performance",
                           f"在仓库静态检查中发现{summary}，数量为 {n}。",
                           "减少重复维护并保留有效覆盖。", plan,
                           "静态分析存在误判，需要人工确认，禁止自动删除。",
                           "记录逐项依据和反例，保留原有配置。任何清理另行审查并保留可恢复版本。")


    checks = report.get("publicChecks", {})
    for key, field, summary, plan in (
        ("guide-links", "brokenLinks", "维护指南中不在版本控制清单中的相对链接", "核实目标是否为生成产物，修正可证实的文档链接。"),
        ("shared-module", "duplicateModules", "正文完全相同且至少 256 字节的 Nix 模块分组",
         "比较调用上下文与相对路径。只在六机派生相同时提取公共部分，不删除主机。"),
        ("skill-example", "missingExample", "nixos-config 中缺少 config-change.json 的示例场景",
         "仅按 agent_scope.SCENARIOS 新增 skills/nixos-config/examples/config-change.json，不修改技能正文。"),
    ):
        n = checks.get(field)
        if type(n) is int and 0 < n < 10000:
            yield proposal(key, "cleanup", f"对公开仓库进行静态检查，发现{summary}，数量为 {n}。",
                           "缩短维护流程并减少重复判断。", plan,
                           "静态检查可能误判。保留原授权范围与人工审批边界。",
                           "用原始样本复核，六台系统派生必须相同。发现偏差即停止并撤回建议。")
    seconds = workflow.get("ciSeconds")
    if type(seconds) is int and 600 < seconds < 86400 and type(workflow.get("run")) is int:
        yield proposal("slow-checks", "performance",
                       f"[主线检查](https://github.com/{q.REPO}/actions/runs/{workflow['run']}) 耗时 {seconds} 秒。",
                       "定位可重复的等待时间。", "核对作业各步骤耗时，先复现再优化测试准备过程。",
                       "单次耗时可能受网络影响，禁止弱化检查或改动工作流权限。",
                       "对照同一输入多次运行，比较中位数和覆盖范围。无改善则撤回优化。")


# Estimated benefit, breadth, evidence, ease of validation, reversibility.
PRIORITIES = {
    "vps-cache": (5, 4, 5, 4, 4), "hyprland": (3, 2, 3, 2, 3),
    "test-overlap": (3, 4, 3, 3, 4), "package-use": (2, 2, 2, 3, 3),
    "host-history": (2, 1, 2, 2, 1), "guide-links": (2, 4, 4, 5, 5),
    "shared-module": (3, 4, 4, 3, 4), "skill-example": (3, 4, 5, 5, 5),
    "slow-checks": (4, 5, 3, 4, 4),
}


def ranked(report):
    import evolution_metrics as metrics
    items = list(candidates(report))
    def priority(payload):
        key = MARKER.search(payload["body"])[1]
        return -metrics.score(PRIORITIES[key]), key
    return sorted(items, key=priority)


def identity():
    if roles.active():
        roles.verify()
    if (not roles.active() and q.api("user")["id"] != q.OWNER) or q.api(signals.REPO)["id"] != q.REPO_ID:
        raise ValueError("Unexpected identity")


def history():
    rows = gate.pages("issues?state=all")
    seen = set()
    for row in rows:
        if (row["number"] in seen or type(row["number"]) is not int or row["number"] <= 0
                or row["state"] not in ("open", "closed")):
            raise ValueError("Bad issue list")
        seen.add(row["number"])
    return rows


def owned(row):
    return roles.feedback(row["user"]) or roles.author(row["user"])


def agent_proposal(row):
    return ("pull_request" not in row and owned(row) and
            (any(l["name"] == "source:agent" for l in row["labels"]) or MARKER.search(row["body"] or "")))


def week(day):
    return day.strftime("%G-W%V")


def decision(payload, rows, reservations, now):
    key, digest = MARKER.search(payload["body"]).groups()
    current = week(now)
    numbers = set()
    for row in rows:
        text = row["title"] + "\n" + (row["body"] or "")
        marker = MARKER.search(text)
        if agent_proposal(row) and week(signals.stamp(row["created_at"])) == current:
            numbers.add(row["number"])
        if marker and marker[1] == key and marker[2] == digest:
            return "same-evidence"
        if ((marker and marker[1] == key) or TITLES[key] in text or re.search(RELATED[key], text, re.I)):
            if row["state"] == "open":
                return "open-conflict"
            if "pull_request" not in row and signals.stamp(row["closed_at"]) + COOLDOWN > now:
                return "cooldown"
    for attempt in reservations:
        if not attempt.get("number"):
            return "uncertain-write"
        if attempt["key"] == key and (attempt["digest"] == digest or
                                     signals.stamp(attempt["time"]) + COOLDOWN > now):
            return "reserved"
        if week(signals.stamp(attempt["time"])) == current:
            numbers.add(attempt["number"])
    if len(numbers) >= WEEK_LIMIT:
        return "weekly-limit"
    if any(signals.stamp(a["time"]).date() == now.date() for a in reservations):
        return "daily-limit"
    return "eligible"


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(data, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def reconcile(rows, reservations):
    """Only a unique owner-created receipt can resolve a previous lost response."""
    for attempt in reservations:
        if attempt.get("number"):
            continue
        matches = [r for r in rows if agent_proposal(r)
                   and (m := MARKER.search(r["body"] or "")) and m.groups() == (attempt["key"], attempt["digest"])
                   and signals.stamp(r["created_at"]) >= signals.stamp(attempt["time"]) - timedelta(minutes=1)]
        if len(matches) == 1:
            attempt["number"] = matches[0]["number"]


def publish(payload, folder, reservations, now, commit, baseline, report):
    """Under the worker lock. A lost response blocks further writes pending reconciliation."""
    if not q.dispatchable(gate.STATE):
        return "paused"
    if payload not in candidates(report):
        raise ValueError("Unexpected proposal content")
    key, digest = MARKER.search(payload["body"]).groups()
    identity()
    labels = {l["name"] for l in gate.pages("labels?page=1")}
    if not set(payload["labels"]) <= labels:
        return "missing-labels"
    rows = history()
    reason = decision(payload, rows, reservations, now)
    if reason != "eligible":
        return reason
    if (baseline() != commit or gate.today() != now.date().isoformat()
            or signals.workflow(commit) != report["workflow"]):
        return "stale"
    entry = {"key": key, "digest": digest, "time": now.isoformat()}
    reservations.append(entry)
    save(folder / "proposals.json", reservations)
    row = q.api(signals.REPO + "/issues", method="POST", payload=payload)
    number = row["number"]
    if type(number) is not int or number <= 0:
        raise ValueError("Bad receipt")
    live = q.api(signals.REPO + "/issues/" + str(number))
    if (not roles.coordinator(live['user']) or "pull_request" in live or live["number"] != number or live["state"] != "open"
            or live["title"] != payload["title"] or live["body"].replace("\r\n", "\n") != payload["body"]
            or {l["name"] for l in live["labels"]} != set(payload["labels"])):
        raise ValueError("Unverified proposal")
    # Lost-response recovery is sufficient for deduplication, never for implementation.
    if (q.autonomous(proposals=True) and live.get("node_id") and live.get("created_at")):
        entry.update(node=live["node_id"], created=live["created_at"],
                     proof=q.scope.binding(payload["title"], payload["body"], payload["labels"]))
    entry["number"] = number
    save(folder / "proposals.json", reservations)
    return number


def experience(rows, now, root):
    """Small allowlisted facts for retrospective analysis. Never persist free text."""
    recent = {}
    for r in rows:
        if not owned(r) or signals.stamp(r["updated_at"]) < now - timedelta(days=30):
            continue
        pull = r.get("pull_request")
        kind = "pr" if pull else "proposal" if agent_proposal(r) else "issue"
        state = "merged" if pull and pull.get("merged_at") else r["state"]
        if state not in {"open", "closed", "merged"}:
            raise ValueError("invalid state")
        progress = sorted(l["name"] for l in r["labels"] if l["name"] in q.life.STATUS)
        recent[str(r["number"])] = {"kind": kind, "state": state, "progress": progress,
                                    "updated": signals.stamp(r["updated_at"]).date().isoformat()}
    attempts = Counter()
    for offset in range(7):
        day = (now.date() - timedelta(days=offset)).isoformat()
        for number, value in gate.claims(root, day).items():
            attempts[number] += len(value.split(","))
    lessons = []
    if any(count > 1 for count in attempts.values()):
        lessons.append("review-repeated-attempts")
    if any("status:blocked" in item["progress"] for item in recent.values() if item["state"] == "open"):
        lessons.append("review-blocked-tasks")
    if any(i["kind"] == "proposal" and i["state"] == "closed" for i in recent.values()):
        lessons.append("review-proposal-outcomes")
    for number, item in recent.items():
        if item["kind"] == "pr" and item["state"] == "open" and item["updated"] < (now.date() - timedelta(days=7)).isoformat():
            lessons.append("review-stale-pr")
            break
    return {"recent": recent, "attempts7d": dict(attempts), "lessons": lessons}


def findings(report):
    return [ident for items in report["security"].values() for ident, info in (items or {}).items()
            if info.get("risk", "Unknown") in {"P0", "P1", "Unknown"} and not info.get("withdrawn")]


def run(commit, baseline, root, *, write=False, security_only=False):
    """Call only under the maintenance lock for writes. Observation has no code delivery path."""
    now = datetime.now(gate.ZONE)
    folder = root / "evolution"
    ledger = folder / "proposals.json"
    if folder.is_symlink() or ledger.is_symlink():
        raise ValueError("Unexpected state paths")
    if write:
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
            raise PermissionError("Private state required")
    records, evidence = security.load(folder, now.date())
    tracked = {}
    for source in security.SOURCES:
        entries = records.get(source, {})
        ids = entries.keys() | evidence.get(source, {}).keys()
        tracked[source] = sorted(ids, key=lambda k: (entries.get(k, {}).get("lastSeen", ""), k))
    report = signals.observe(commit, now, tracked, security_only=security_only)
    day = now.date().isoformat()
    risks = security.update(report, records, evidence, day, commit)
    result = {"day": day, "commit": commit, "attention": findings(report), "securitySummary": risks,
              "signals": report, "candidates": {}, "published": None}
    if write:
        if baseline() != commit or gate.today() != day:
            raise ValueError("Stale security observation")
        save(folder / "security-history.json", records)
        if risks["newUrgent"]:
            try:
                subprocess.run(["notify-send", "--urgency=critical", "NixOS 本地安全巡检",
                                "发现新增 P0 风险，请查看本地巡检记录。"],
                               capture_output=True, timeout=5, check=True)
            except (OSError, subprocess.SubprocessError):
                report["unavailable"].append("local-notification")
    if security_only:
        return result
    reservations = json.loads(ledger.read_text()) if ledger.exists() else []
    if not isinstance(reservations, list):
        raise ValueError("Corrupt ledger")
    path = folder / (result["day"] + ".json")
    try:
        identity()
        rows = history()
        reconcile(rows, reservations)
        if write and reservations:
            save(ledger, reservations)
        result["experience"] = experience(rows, now, root)
        import evolution_metrics as metrics
        if write and metrics.enabled(root):
            result["insight"] = metrics.collect(root, report, result["experience"], now, commit)
            if baseline() != commit or gate.today() != day:
                raise ValueError("Stale observations")
        result["scores"] = {}
        for payload in ranked(report):
            key = MARKER.search(payload["body"])[1]
            result["scores"][key] = metrics.score(PRIORITIES[key])
            result["candidates"][key] = decision(payload, rows, reservations, now)
        if write:
            save(path, result)
            for payload in ranked(report):
                key = MARKER.search(payload["body"])[1]
                if result["candidates"][key] != "eligible":
                    continue
                receipt = publish(payload, folder, reservations, now, commit, baseline, report)
                if type(receipt) is int:
                    result["published"] = receipt
                    result["candidates"][key] = "created"
                else:
                    result["candidates"][key] = receipt
                break
    except signals.ERRORS:
        report["unavailable"].append("proposal-or-history")
    if write:
        save(path, result)
    return result
