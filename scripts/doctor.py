"""Read-only local NixOS health report. Never start a service or probe a peer."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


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


def report(label, message, ok=True):
    level = "INFO" if ok is None else "OK" if ok else "WARN"
    print(f"[{level:4}] {label:<21} {message}")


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
           current.resolve() == default.resolve())
    changes = [item for item in ("kernel", "initrd", "kernel-modules")
               if (booted / item).resolve() != (default / item).resolve()]
    report("Kernel", os.uname().release + (" · 下次启动变化 " + ", ".join(changes) if changes else ""),
           None if changes else True)


def workspace():
    changes = run("git", "--no-optional-locks", "status", "--porcelain", "-z", "--no-renames")
    if changes is not None:
        count = changes.count("\0")
        report("Git", f"{count} 个路径有未提交改动", None)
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
        report(path, "无法读取余量", False)
        return
    free = stats.f_bavail * stats.f_frsize / 2**30
    note = " · 空间紧张" if free < critical else " · 余量偏低" if free < warning else ""
    report(path, f"普通用户可用 {free:.1f} GiB{note}", free >= warning)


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
    restarts = state.get("NRestarts")
    if legacy and state.get("LoadState") == "not-found":
        report(name, "未发现旧用户服务")
    elif active is None:
        report(name, "无法读取服务状态", False)
    else:
        healthy = active == ("inactive" if legacy else "active") and restarts == "0"
        report(name, f"{active} · 自动重启 {restarts or '?'} 次", healthy)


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
           f" · {warnings} 条健康告警", online and enabled and not warnings)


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
        report(label, "回环缺少 " + ", ".join(missing) if missing else "回环端口已监听", not missing)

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
        report("Data", target + (" 已挂载" if ok else " 挂载缺失或来源不符"), ok)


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
    local = os.uname().nodename
    if host != ("laptop" if local == "vivobook-nixos" else local):
        raise SystemExit("仅支持本机检查")
    report("Host", f"{local} → {host}")
    generations()
    workspace()
    disk("/", 10, 5)
    if host in ("desktop", "laptop"):
        disk("/home", 25, 15)
        disk("/boot", 0.25, 0.1)
    clock()
    if host in ("desktop", "laptop", "vps"):
        service("tailscaled")
    if host == "desktop":
        data_mounts(Path.home())
        service("honk-core")
        service("104-vps-monitor-tunnel", user=True)
        service("mihomo", user=True, legacy=True)
        service("desktop-polkit-agent", user=True)
        exit_node()
        listeners()
        display()
        resume_history()
        editor()
    elif host == "laptop":
        service("tailscale-exit-failover")


if __name__ == "__main__":
    main(sys.argv[1])
