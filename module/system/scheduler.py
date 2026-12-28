import datetime
import getpass
import json
import os
import re
import shlex
import subprocess
import sys
from typing import Protocol

from module.logger import log
from utils.os_flags import IS_LINUX, IS_WINDOWS

if IS_WINDOWS:
    import winreg

    import win32com.client
    from pywintypes import com_error


_SYSTEMD_USER_DIR = os.path.expanduser("~/.config/systemd/user")
_AUTOSTART_DIR = os.path.expanduser("~/.config/autostart")


class SchedulerBackend(Protocol):
    """`cmd_line` 是传给 AALC 可执行文件的命令行参数。"""

    def register_daily_task(self, task_name: str, cmd_line: str, h: int, m: int) -> None: ...

    def register_onstart_task(self, task_name: str, cmd_line: str) -> None: ...

    def unregister_task(self, task_name: str) -> None: ...


class UnsupportedSchedulerError(RuntimeError):
    pass


def _platform_backend() -> SchedulerBackend:
    if IS_WINDOWS:
        return WindowsTaskScheduler()
    if IS_LINUX:
        return ScheduleHelper_Linux()
    raise UnsupportedSchedulerError("当前系统暂不支持计划任务")


class ScheduleHelper:
    def __init__(self):
        self._impl = _platform_backend()

    def register_daily_task(self, task_name: str, cmd_line: str, h: int, m: int) -> None:
        if (h not in range(24)) or (m not in range(60)):
            raise ValueError("无效参数")
        self._impl.register_daily_task(task_name, cmd_line, h, m)

    def register_onstart_task(self, task_name: str, cmd_line: str) -> None:
        self._impl.register_onstart_task(task_name, cmd_line)

    def unregister_task(self, task_name: str) -> None:
        self._impl.unregister_task(task_name)
        log.info("移除每日任务成功")


_TRIGGER_DAILY = 2
_TRIGGER_LOGON = 9
_ACTION_EXEC = 0
_RUNLEVEL_HIGHEST = 1
_LOGON_INTERACTIVE_TOKEN = 3
_TASK_CREATE_OR_UPDATE = 6
# 早期版本把登录自启动写在注册表 Run 项里，注销时一并清理。
_LEGACY_AUTOSTART_TASK = "AALC Autostart"


class WindowsTaskScheduler:
    def __init__(self):
        self.scheduler = win32com.client.Dispatch("Schedule.Service")
        self.scheduler.Connect()
        self.root = self.scheduler.GetFolder("\\")

    def register_daily_task(self, task_name: str, cmd_line: str, h: int, m: int) -> None:
        task_def = self._new_task_definition(task_name, cmd_line, "AALC Daily Task")
        trigger = task_def.Triggers.Create(_TRIGGER_DAILY)
        trigger.StartBoundary = datetime.datetime.now().replace(hour=h, minute=m, second=0, microsecond=0).isoformat()
        trigger.DaysInterval = 1
        trigger.Enabled = True
        self._register(task_name, task_def)
        log.info(f"创建每日任务成功，执行时间为每日{h:02d}:{m:02d}")

    def register_onstart_task(self, task_name: str, cmd_line: str) -> None:
        task_def = self._new_task_definition(task_name, cmd_line, "AALC OnStart Task")
        trigger = task_def.Triggers.Create(_TRIGGER_LOGON)
        trigger.Enabled = True
        self._register(task_name, task_def)

    def unregister_task(self, task_name: str) -> None:
        try:
            if task_name == _LEGACY_AUTOSTART_TASK:
                self._remove_registry_autostart(task_name)
            self.root.DeleteTask(task_name, 0)
        except com_error as e:
            log.warning(f"尝试删除不存在的任务 {task_name}")
            raise e

    def _new_task_definition(self, task_name: str, cmd_line: str, description: str):
        task_def = self.scheduler.NewTask(0)
        task_def.RegistrationInfo.Description = description
        task_def.RegistrationInfo.Author = getpass.getuser()

        action = task_def.Actions.Create(_ACTION_EXEC)
        action.Path = sys.executable
        action.Arguments = cmd_line
        action.WorkingDirectory = os.path.dirname(sys.executable)

        task_def.Principal.RunLevel = _RUNLEVEL_HIGHEST
        task_def.Principal.LogonType = _LOGON_INTERACTIVE_TOKEN
        task_def.Principal.Id = task_name
        task_def.Settings.Enabled = True
        task_def.Settings.Hidden = False
        task_def.Settings.ExecutionTimeLimit = "PT0S"
        task_def.Settings.DisallowStartIfOnBatteries = False
        task_def.Settings.StopIfGoingOnBatteries = False
        return task_def

    def _register(self, task_name: str, task_def) -> None:
        try:
            self.root.RegisterTaskDefinition(
                task_name, task_def, _TASK_CREATE_OR_UPDATE, None, None, _LOGON_INTERACTIVE_TOKEN
            )
        except com_error as e:
            log.error(f"创建任务 {task_name} 失败")
            raise e

    @staticmethod
    def _remove_registry_autostart(task_name: str) -> None:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE)
            winreg.DeleteValue(key, task_name)
            winreg.CloseKey(key)
            log.debug(f"已移除启动项: {task_name}")
        except FileNotFoundError:
            pass  # 已经不存在了
        except Exception as e:
            log.debug(f"通过移除注册表移除启动项失败: {e}")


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
