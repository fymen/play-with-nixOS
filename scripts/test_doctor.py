"""Exercise local reporting with fake status data and disposable directories."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import doctor


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.output = StringIO()
        self.enterContext(redirect_stdout(self.output))

    def test_generation_comparison_includes_changed_initrd(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for n in ("11", "12"):
            system = root / n
            system.mkdir()
            (root / f"system-{n}-link").symlink_to(system)
            for item in ("kernel", "kernel-modules"):
                (system / item).symlink_to(root / item)
        (root / "system").symlink_to("system-12-link")
        (root / "current-system").symlink_to("12")
        (root / "booted-system").symlink_to("11")
        doctor.generations(root, root)
        self.assertIn("本次开机 11 · 当前运行 12 · 默认 12", self.output.getvalue())
        self.assertIn("下次启动变化 initrd", self.output.getvalue())

    def test_available_disk_excludes_reserved_blocks(self):
        stats = SimpleNamespace(f_bavail=14, f_bfree=35, f_frsize=2**30)
        with patch.object(doctor.os, "statvfs", return_value=stats):
            doctor.disk("/home", 25, 15)
        self.assertIn("[WARN]", self.output.getvalue())
        self.assertIn("14.0 GiB", self.output.getvalue())

    def test_service_restart_even_while_active(self):
        data = "ActiveState=active\nNRestarts=13\nLoadState=loaded"
        with patch.object(doctor, "run", return_value=data):
            doctor.service("tunnel", user=True)
        self.assertIn("[WARN]", self.output.getvalue())
        self.assertIn("13", self.output.getvalue())

    def test_missing_tcp_dns_and_wrong_address_are_not_healthy(self):
        data = ("udp UNCONN 0 0 127.0.0.1:53 *:*\n"
                "tcp LISTEN 0 0 0.0.0.0:53 *:*\n"
                "tcp LISTEN 0 0 127.0.0.1:9090 *:*")
        with patch.object(doctor, "run", return_value=data), patch.object(
            doctor, "read", return_value="Host racknerd-vps\n  proxyJump 104-vps-oscar\n"):
            doctor.listeners()
        self.assertIn("[WARN] Honk DNS", self.output.getvalue())
        self.assertIn("tcp/53", self.output.getvalue())
        self.assertNotIn("[WARN] Doona", self.output.getvalue())
        self.assertNotIn("[WARN] RackNerd", self.output.getvalue())

    def test_racknerd_direct_with_separate_jump_alias(self):
        ssh = ("Host racknerd-vps\n  HostName 2607:9d00:2000:307::45ce:7c0c\n"
               "Host racknerd-vps-via-104\n  ProxyJump 104-vps-oscar\n")
        with patch.object(doctor, "run", return_value=""), patch.object(doctor, "read", return_value=ssh):
            doctor.listeners()
        self.assertIn("IPv6 直连", self.output.getvalue())

    def test_exit_status_and_bad_responses_do_not_expose_details(self):
        for data in (None, "invalid", "[]", '{"BackendState":"Running","Self":{"Online":true,'
                     '"ExitNodeOption":true,"HostName":"private"},"Health":["private"]}'):
            with patch.object(doctor, "run", return_value=data) as run:
                doctor.exit_node()
                run.assert_called_once_with("tailscale", "status", "--json", "--peers=false")
        self.assertEqual(self.output.getvalue().count("[WARN]"), 4)
        self.assertNotIn("private", self.output.getvalue())

    def test_workspace_check_does_not_evaluate_or_connect(self):
        with patch.dict(doctor.os.environ, {}, clear=True), patch.object(
            doctor, "run", return_value=" M file\0") as run:
            doctor.workspace()
            self.assertEqual([c.args[0] for c in run.call_args_list], ["git"])
            self.assertIn("--no-optional-locks", run.call_args.args)
            self.assertIn("1 个路径", self.output.getvalue())

    def test_timeout_is_reported_as_unknown(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("systemctl", 4)):
            doctor.service("honk-core")
        self.assertIn("[WARN]", self.output.getvalue())
        self.assertNotIn("inactive", self.output.getvalue())

    def test_resume_counts_errors_separately_from_cycles(self):
        data = """Linux version 6.18
NVRM: Xid (PCI:0000:01:00): 31, pid=123, name=private
Failed to freeze unit 'user.slice': Connection timed out
PM: suspend entry (deep)
spd5118 0-0050: PM: failed to resume async: error -6
spd5118 0-0052: PM: failed to resume async: error -6
PM: suspend exit
desktop-polkit-agent.service: Main process exited, code=dumped, status=6/ABRT"""
        with patch.object(doctor, "run", return_value=data) as run:
            doctor.resume_history()
            self.assertIn("-b", run.call_args.args)
        result = self.output.getvalue()
        self.assertIn("Xid 1 次（31）", result)
        self.assertIn("进入 1 次 · 返回 1 次", result)
        self.assertIn("冻结失败 1 次", result)
        self.assertIn("恢复错误 2 条", result)
        self.assertIn("认证代理崩溃 1 次", result)
        self.assertNotIn("private", result)

    def test_missing_logs_and_incomplete_suspend_are_distinct(self):
        with patch.object(doctor, "run", side_effect=[None, "PM: suspend entry (deep)"]):
            doctor.resume_history()
            self.assertNotIn("Xid", self.output.getvalue())
            doctor.resume_history()
        self.assertIn("日志不完整", self.output.getvalue())
        self.assertIn("[WARN] Suspend", self.output.getvalue())

    def test_no_suspend_does_not_imply_resume_was_tested(self):
        with patch.object(doctor, "run", return_value="Linux version 6.18"):
            doctor.resume_history()
        self.assertIn("[INFO] Suspend", self.output.getvalue())
        self.assertIn("未见挂起记录", self.output.getvalue())

    def test_mounts_require_exact_subdirectory_on_the_data_device(self):
        with patch.object(doctor, "run", side_effect=[
            "8:2", "8:2 /projects/anime/martial-motion/generated", None,
            "8:3 /models/strata-qwen4/models", "8:2 /models/strata-qwen4/wrong",
        ]):
            doctor.data_mounts(Path("/home/test"))
        self.assertEqual(self.output.getvalue().count("[WARN]"), 3)
        with patch.object(doctor, "run", return_value=None) as query:
            doctor.data_mounts(Path("/home/test"))
        self.assertEqual(query.call_count, 1)
        self.assertIn("/data", self.output.getvalue())

    def test_desktop_checks_standalone_editor_without_daemon(self):
        for name in ("generations", "workspace", "disk", "clock", "data_mounts",
                     "exit_node", "listeners", "display", "resume_history"):
            self.enterContext(patch.object(doctor, name))
        self.enterContext(patch.object(doctor.os, "uname", return_value=SimpleNamespace(nodename="desktop")))
        with patch.object(doctor, "editor") as editor, patch.object(doctor, "service") as service:
            doctor.main("desktop")
        editor.assert_called_once()
        self.assertNotIn("emacs", [call.args[0] for call in service.call_args_list])
