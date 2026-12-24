"""Read-only local NixOS health report. Never start a service or probe a peer."""

from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory


_records = ContextVar("diagnostics", default=None)


def run(*args, timeout=4):
    """Do not print raw logs, daemon errors, network addresses or user details."""
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, errors="replace",
                                timeout=timeout, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def read(path):
    try:
        if path.is_file():
            with path.open() as stream:
                return stream.read(262144).strip()
    except (OSError, UnicodeError):
        pass
    return ""


def props(text):
    return dict(line.split("=", 1) for line in (text or "").splitlines() if "=" in line)


def report(label, message, ok=True, *, key=None, **metrics):
    level = "INFO" if ok is None else "OK" if ok else "WARN"
    records = _records.get()
    if records is None:
        print(f"[{level:4}] {label:<21} {message}")
    else:
        records[key or label] = {"level": level, "message": message, **metrics}


def local_spec(host):
    spec = inventory.load().get(host)
    if not spec or spec.get("localName", host) != os.uname().nodename:
        raise ValueError("仅支持清单中的本机")
    return spec


def required_units(spec):
    return list(dict.fromkeys(["sshd", "firewall", *spec["criticalServices"]]))


def generations(profiles=Path("/nix/var/nix/profiles"), runtime=Path("/run")):
    current = runtime / "current-system"
    booted = runtime / "booted-system"
    default = profiles / "system"
    if not all(p.is_dir() for p in (current, booted, default)):
        report("NixOS", "无法读取系统代", False)
        return
    names = {}
    for link in profiles.glob("system-*-link"):
        names.setdefault(link.resolve(), []).append(link.name.split("-")[1])
    primary = re.fullmatch(r"system-(\d+)-link", default.readlink().name) if default.is_symlink() else None

    def name(path):
        if path == default and primary:
            return primary[1]
        target = path.resolve()
        return "/".join(sorted(names.get(target, [target.name[:8]])))

    report("NixOS", f"本次开机 {name(booted)} · 当前运行 {name(current)} · 默认 {name(default)}",
           current.resolve() == default.resolve(), booted=name(booted), current=name(current),
           default=name(default), matchesDefault=current.resolve() == default.resolve(),
           currentPath=str(current.resolve()), defaultPath=str(default.resolve()), bootedPath=str(booted.resolve()))
    changes = [item for item in ("kernel", "initrd", "kernel-modules")
               if (booted / item).resolve() != (default / item).resolve()]
    report("Kernel", os.uname().release + (" · 下次启动变化 " + ", ".join(changes) if changes else ""),
           None if changes else True)


def workspace():
    changes = run("git", "--no-optional-locks", "status", "--porcelain", "-z", "--no-renames")
    if changes is not None:
        count = changes.count("\0")
        report("Git", f"{count} 个路径有未提交改动", None, pending=count)
    # Even offline Nix evaluation may try to fetch a missing private input.
    target = os.getenv("DOCTOR_SYSTEM")
    if target:
        if not re.fullmatch(r"/nix/store/[0-9a-z]{32}-nixos-system-[^/]+", target) or not Path(target).is_dir():
            report("Build", "请提供本机已构建的系统路径", False)
        elif Path(target) == Path("/run/current-system").resolve():
            report("Build", "指定构建与运行代一致")
        else:
            report("Build", "指定构建与运行代不同，尚未激活", None)


def disk(path, warning, critical):
    try:
        stats = os.statvfs(path)
    except OSError:
        report(path, "无法读取余量", False, critical=True)
        return
    free = stats.f_bavail * stats.f_frsize / 2**30
    note = " · 空间紧张" if free < critical else " · 余量偏低" if free < warning else ""
    report(path, f"普通用户可用 {free:.1f} GiB{note}", free >= warning,
           availableGiB=round(free, 2), critical=free < critical)


def clock():
    sync = Path("/run/systemd/timesync/synchronized").exists()
    adjtime = read(Path("/etc/adjtime")).splitlines()
    rtc = adjtime[2] if len(adjtime) == 3 and adjtime[2] in ("LOCAL", "UTC") else "未知"
    note = "本次开机已同步" if sync else "未发现 timesyncd 同步标记"
    report("NTP / RTC", f"{note} · RTC {rtc}", sync)
    jump = run("journalctl", "-q", "-b", "-u", "systemd-journald.service", "-n", "1",
               "--no-pager", "-o", "cat", "--grep=Time jumped backwards")
    if jump:
        report("Clock", "本次开机有时钟回拨记录", False)


def service(name, *, user=False, legacy=False):
    state = props(run("systemctl", *(["--user"] if user else []), "show",
                      "-p", "LoadState,ActiveState,NRestarts", name + ".service"))
    active = state.get("ActiveState")
    if active not in {"active", "inactive", "activating", "deactivating", "failed", "reloading", "maintenance"}:
        active = None
    restarts = state.get("NRestarts", "")
    count = int(restarts) if re.fullmatch("[0-9]{1,10}", restarts) else None
    if legacy and state.get("LoadState") == "not-found":
        report(name, "未发现旧用户服务")
    elif active is None:
        report(name, "无法读取服务状态", False, active=None, restarts=None)
    else:
        healthy = state.get("LoadState") == "loaded" and active == ("inactive" if legacy else "active") and count == 0
        report(name, f"{active} · 自动重启 {count if count is not None else '?'} 次", healthy,
               active=active, restarts=count, loaded=state.get("LoadState") == "loaded")


def nix_trust():
    # Inspect only the generated file. Never print user names or follow includes.
    config = read(Path("/etc/nix/nix.conf"))
    values = re.findall(r"(?m)^[ \t]*(?:extra-)?trusted-users[ \t]*=[ \t]*([^#\n]*)", config)
    if not values:
        report("Nix trust", "未确认本机 trusted-users 配置", None)
        return
    wheel = any("@wheel" in value.split() for value in values)
    report("Nix trust", "发现 @wheel 信任" if wheel else "主配置未列出 @wheel", not wheel,
           wheelTrusted=wheel)


def exit_node():
    try:
        status = json.loads(run("tailscale", "status", "--json", "--peers=false") or "{}")
        node = status.get("Self") or {}
        online = status.get("BackendState") == "Running" and node.get("Online") is True
        enabled = node.get("ExitNodeOption") is True
        warnings = len(status.get("Health") or [])
        if not node:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        report("Tailscale", "无法读取本机出口状态", False)
        return
    report("Tailscale", f"{'在线' if online else '离线'} · 出口{'已启用' if enabled else '未启用'}"
           f" · {warnings} 条健康告警", online and enabled and not warnings,
           online=online, exitNode=enabled, warnings=warnings)


def listeners():
    text = run("ss", "-H", "-lntu")
    if text is None:
        report("Listeners", "无法读取监听端口", False)
        return
    sockets = {(fields[0], fields[4]) for line in text.splitlines()
               if len(fields := line.split()) >= 5}
    for label, ports in (("Honk DNS", (("tcp", 53), ("udp", 53))),
                         ("Doona", (("tcp", 9090),)),
                         ("104 VPS monitor", (("tcp", 9092),))):
        missing = [f"{proto}/{port}" for proto, port in ports
                   if (proto, f"127.0.0.1:{port}") not in sockets]
        extra = any(proto == transport and address.endswith(f":{port}")
                    and address.rsplit(":", 1)[0] not in {"127.0.0.1", "127.0.0.53", "127.0.0.54", "[::1]"}
                    for proto, address in sockets for transport, port in ports)
        note = "回环缺少 " + ", ".join(missing) if missing else "回环端口已监听"
        report(label, note + (" · 同端口有其他地址监听" if extra else ""), not missing and not extra,
               missing=missing, otherBindings=extra)

    # Inspect the generated alias only. Running ssh -G could run a Match exec hook.
    ssh = read(Path.home() / ".ssh/config")
    block = re.search(r"(?ims)^Host\s+racknerd-vps[ \t]*$(.*?)(?=^Host\s|^Match\s|\Z)", ssh)
    if (block and re.search(r"(?im)^\s*HostName\s+[0-9a-f:]*:[0-9a-f:]+\s*$", block[1])
            and not re.search(r"(?im)^\s*Proxy(?:Jump|Command)\s+", block[1])):
        report("RackNerd SSH", "已配置 IPv6 直连，未发起连接")
    elif block and re.search(r"(?im)^\s*ProxyJump\s+104-vps-oscar\s*$", block[1]):
        report("RackNerd SSH", "已配置 104 跳板，未发起连接")
    elif block and "127.0.0.1:20171" in block[1]:
        report("RackNerd SSH", "仍依赖本地 20171", ("tcp", "127.0.0.1:20171") in sockets)
    else:
        report("RackNerd SSH", "未识别 IPv6 直连或跳板配置", False)


def display():
    driver = read(Path("/sys/module/nvidia/version"))
    report("NVIDIA", driver or "无法读取驱动版本", bool(driver))
    try:
        monitors = json.loads(run("hyprctl", "-j", "monitors") or "[]")
        monitor = next(m for m in monitors if not m.get("disabled"))
        mode = f"{monitor['width']}×{monitor['height']} {monitor['refreshRate']:.1f} Hz"
        color = monitor.get("colorManagementPreset", "?")
        report("Hyprland", f"{mode} · {color} · {monitor.get('currentFormat', '?')}", None)
    except (ValueError, StopIteration, KeyError, TypeError, AttributeError):
        report("Hyprland", "没有可读取的图形会话", None)


def resume_history():
    # Limit the query to this boot and fixed messages. RTC corrections can make
    # wall-clock ranges misleading. Never print journal lines or process names.
    pattern = (r"^(Linux version |NVRM: Xid |PM: suspend (entry|exit)|"
               r"spd5118 .*PM: failed to resume|Failed to freeze unit 'user.slice'|"
               r"desktop-polkit-agent\.service: Main process exited, code=dumped|"
               r"\[drm:.*nvidia.*Flip event timeout)")
    events = run("journalctl", "-q", "-b", "--no-pager", "-o", "cat", "--grep", pattern,
                 "_TRANSPORT=kernel", "+", "_COMM=systemd-sleep", "+",
                 "USER_UNIT=desktop-polkit-agent.service")
    if not events:
        report("Boot log", "无法读取本次启动日志", None)
        return
    ok = True if events.startswith("Linux version ") else None
    if ok is None:
        report("Boot log", "本次启动日志不完整，仅统计可见记录", None)
    xids = re.findall(r"^NVRM: Xid .*?\): (\d+)\b", events, re.M)
    codes = "、".join(sorted(set(xids)))
    flips = events.count("Flip event timeout")
    report("GPU", f"本次开机 Xid {len(xids)} 次" + (f"（{codes}）" if codes else "")
           + f" · 显示翻转超时 {flips} 次", False if xids or flips else ok)
    entries = events.count("PM: suspend entry")
    exits = events.count("PM: suspend exit")
    freezes = events.count("Failed to freeze unit 'user.slice'")
    sensors = events.count("PM: failed to resume")
    if entries or exits or freezes or sensors:
        healthy = entries == exits and not (freezes or sensors)
        report("Suspend", f"进入 {entries} 次 · 返回 {exits} 次 · 用户进程冻结失败 {freezes} 次"
               f" · SPD5118 恢复错误 {sensors} 条", ok if healthy else False)
    else:
        report("Suspend", "本次开机未见挂起记录", None)
    crashes = events.count("desktop-polkit-agent.service: Main process exited, code=dumped")
    if crashes:
        report("PolicyKit", f"本次开机认证代理崩溃 {crashes} 次", False)


def data_mounts(home):
    """A writable underlying directory is not a successful bind mount."""
    device = run("findmnt", "-nro", "MAJ:MIN", "--mountpoint", "/data")
    motion = "projects/anime/martial-motion"
    bindings = {
        f"{motion}/generated": f"/{motion}/generated",
        f"{motion}/archive": f"/{motion}/archive",
        ".local/share/strata-qwen4/models": "/models/strata-qwen4/models",
        ".local/share/strata-qwen4/packs": "/models/strata-qwen4/packs",
    }
    if not device:
        report("Data", "/data 未挂载或无法核实，暂停依赖该盘的写入", False)
        return
    for target, source in bindings.items():
        value = run("findmnt", "-nro", "MAJ:MIN,FSROOT", "--mountpoint", str(home / target))
        ok = value == f"{device} {source}"
        report("Data", target + (" 已挂载" if ok else " 挂载缺失或来源不符"), ok, key="mount:" + target)


def editor():
    ghostel = run("emacs", "-Q", "--batch", "--eval",
                  '(princ (if (locate-library "ghostel") "yes" "no"))')
    report("Emacs", "Ghostel 可用" if ghostel == "yes" else "未确认 Ghostel 可用", ghostel == "yes")
    required = ("wrapfig.sty", "capt-of.sty", "ctexbook.cls", "xeCJK.sty", "fvextra.sty")
    missing = [file for file in required if not run("kpsewhich", file)]
    if not shutil.which("xelatex"):
        missing.append("xelatex")
    report("Org PDF", "未找到 " + ", ".join(missing) if missing else "XeLaTeX 与中文宏包可用",
           not missing)


def main(host):
    spec = local_spec(host)
    report("Host", f"{os.uname().nodename} → {host}")
    generations()
    workspace()
    disk("/", 10, 5)
    if host in ("desktop", "laptop"):
        disk("/home", 25, 15)
        disk("/boot", 0.25, 0.1)
    clock()
    nix_trust()
    for name in required_units(spec):
        service(name)
    if spec["useComin"]:
        service("comin")
    if host == "desktop":
        data_mounts(Path.home())
        service("hermes-agent", user=True)
        service("hermes-backend", user=True)
        service("104-vps-monitor-tunnel", user=True)
        service("mihomo", user=True, legacy=True)
        service("desktop-polkit-agent", user=True)
        exit_node()
        listeners()
        display()
        resume_history()
        editor()
    elif host == "laptop":
        service("jellyfin")
        service("samba-smbd")
    elif host in ("104-vps", "racknerd-vps"):
        service("relay-monitor" if host == "104-vps" else "racknerd-monitor")


def revisions():
    # The nixpkgs revision is not the configuration revision.
    head = run("git", "--no-optional-locks", "rev-parse", "--verify", "HEAD")
    try:
        current = json.loads(run("nixos-version", "--json") or "{}").get("configurationRevision")
    except (ValueError, AttributeError):
        current = None

    def valid(value):
        return value if isinstance(value, str) and re.fullmatch("[0-9a-f]{40}", value) else None

    head, current = valid(head), valid(current)
    return {"head": head, "running": current, "sameRevision": head == current if head and current else None}


def snapshot(host):
    spec = local_spec(host)
    records = {}
    token = _records.set(records)
    try:
        main(host)
    finally:
        _records.reset(token)
    required = required_units(spec)
    unavailable = [name for name in required
                   if records.get(name, {}).get("active") != "active" or not records[name].get("loaded")]
    warnings = [key for key, row in records.items() if row["level"] == "WARN"]
    return {"schema": 1, "host": host, "timestamp": int(time.time()), "revision": revisions(),
            "status": "warning" if warnings or unavailable else "ok", "warnings": warnings,
            "requiredUnits": required, "unavailable": unavailable, "checks": records}


def cli(host, fmt):
    try:
        if fmt == "json":
            print(json.dumps(snapshot(host), ensure_ascii=False))
        elif fmt == "text":
            main(host)
        else:
            raise ValueError("Expected FORMAT=text or FORMAT=json")
    except (ValueError, OSError) as error:
        if fmt == "json":
            print(json.dumps({"host": host, "status": "error", "error": type(error).__name__}))
        else:
            print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1], os.getenv("DOCTOR_FORMAT", "text")))
