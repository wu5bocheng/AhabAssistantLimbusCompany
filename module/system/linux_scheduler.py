"""Linux user scheduling via systemd timers and XDG autostart."""

import json
import os
import re
import shlex
import subprocess
import sys

from module.logger import log

_SYSTEMD_USER_DIR = os.path.expanduser("~/.config/systemd/user")
_AUTOSTART_DIR = os.path.expanduser("~/.config/autostart")


def _app_command_args(cmd_line: str) -> list[str]:
    """构造启动命令：冻结可执行文件直接带参数；源码运行时补上 main.py"""
    if getattr(sys, "frozen", False):
        return [sys.executable, *shlex.split(cmd_line)]
    return [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "main.py"), *shlex.split(cmd_line)]


def _app_working_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _unit_suffix(task_name: str) -> str:
    sanitized = re.sub(r"[^a-zA-Z0-9]+", "-", task_name).strip("-").lower()
    return sanitized or "aalc-task"


def _run_systemctl(*args: str) -> bool:
    try:
        result = subprocess.run(  # noqa: S603
            ["systemctl", "--user", *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            log.debug(f"systemctl --user {' '.join(args)} 失败: {result.stderr.strip()}")
        return result.returncode == 0
    except Exception as e:
        log.debug(f"systemctl 调用异常: {e}")
        return False


class ScheduleHelper_Linux:
    """Schedule Helper 在 Linux 平台的实现（systemd 用户定时器 + XDG autostart）"""

    def register_daily_task(self, task_name: str, cmd_line: str, h: int, m: int):
        suffix = _unit_suffix(task_name)
        service_name = f"aalc-daily-{suffix}.service"
        timer_name = f"aalc-daily-{suffix}.timer"
        service_path = os.path.join(_SYSTEMD_USER_DIR, service_name)
        timer_path = os.path.join(_SYSTEMD_USER_DIR, timer_name)

        exec_args = _app_command_args(cmd_line)
        # systemd 不启动 shell，使用 C 风格引号并转义参数展开符。
        exec_str = " ".join(json.dumps(arg, ensure_ascii=False).replace("%", "%%").replace("$", "$$") for arg in exec_args)

        service_content = "\n".join(
            [
                "[Unit]",
                f"Description={task_name}",
                "",
                "[Service]",
                "Type=oneshot",
                "WorkingDirectory=" + json.dumps(_app_working_dir(), ensure_ascii=False).replace("%", "%%"),
                f"ExecStart={exec_str}",
                "",
            ]
        )
        # OnCalendar 需要两位补零的 HH:MM
        calendar = f"*-*-* {h:02d}:{m:02d}:00"
        timer_content = "\n".join(
            [
                "[Unit]",
                f"Description={task_name} (timer)",
                "",
                "[Timer]",
                f"OnCalendar={calendar}",
                "Persistent=false",
                f"Unit={service_name}",
                "",
                "[Install]",
                "WantedBy=timers.target",
                "",
            ]
        )

        try:
            os.makedirs(_SYSTEMD_USER_DIR, exist_ok=True)
            with open(service_path, "w", encoding="utf-8") as f:
                f.write(service_content)
            with open(timer_path, "w", encoding="utf-8") as f:
                f.write(timer_content)
        except OSError as e:
            log.error(f"创建任务 {task_name} 失败: {e}")
            raise

        if not (_run_systemctl("daemon-reload") and _run_systemctl("enable", "--now", timer_name)):
            log.error(f"启用定时器 {timer_name} 失败")
            raise RuntimeError(f"启用 systemd 定时器失败: {timer_name}")
        log.info(f"创建每日任务成功，执行时间为每日{h:02d}:{m:02d}")

    def register_onstart_task(self, task_name: str, cmd_line: str):
        os.makedirs(_AUTOSTART_DIR, exist_ok=True)
        desktop_path = os.path.join(_AUTOSTART_DIR, f"{_unit_suffix(task_name)}.desktop")
        # Desktop Entry 的 Exec 使用双引号；$、反引号和 % 必须保留为字面值。
        exec_str = " ".join(
            json.dumps(arg, ensure_ascii=False).replace("$", r"\$").replace("`", r"\`").replace("\\", "\\\\").replace("%", "%%")
            for arg in _app_command_args(cmd_line)
        )
        content = "\n".join(
            [
                "[Desktop Entry]",
                "Type=Application",
                f"Name={task_name}",
                f"Exec={exec_str}",
                f"Path={_app_working_dir()}",
                "Terminal=false",
                "X-GNOME-Autostart-enabled=true",
                "",
            ]
        )
        try:
            with open(desktop_path, "w", encoding="utf-8") as f:
                f.write(content)
        except OSError as e:
            log.error(f"创建自启动项 {task_name} 失败: {e}")
            raise

    def unregister_task(self, task_name: str):
        suffix = _unit_suffix(task_name)
        # 每日任务：停用定时器并删除单元文件
        timer_name = f"aalc-daily-{suffix}.timer"
        service_name = f"aalc-daily-{suffix}.service"
        _run_systemctl("disable", "--now", timer_name)
        for file_name in (timer_name, service_name):
            path = os.path.join(_SYSTEMD_USER_DIR, file_name)
            if os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError as e:
                    log.debug(f"删除单元文件失败 {path}: {e}")
        _run_systemctl("daemon-reload")

        # 登录自启动：删除 .desktop
        desktop_path = os.path.join(_AUTOSTART_DIR, f"{suffix}.desktop")
        if task_name == "AALC Autostart" and os.path.exists(desktop_path):
            try:
                os.unlink(desktop_path)
                log.debug(f"已移除启动项: {task_name}")
            except OSError as e:
                log.debug(f"通过移除自启动文件移除启动项失败: {e}")
