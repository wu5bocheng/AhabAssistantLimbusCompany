"""Linux power operations and systemd-inhibit ownership."""

import shutil
import subprocess
import threading

from module.after_completion_types import (
    POWER_ACTION_HIBERNATE,
    POWER_ACTION_LOCK,
    POWER_ACTION_NONE,
    POWER_ACTION_SHUTDOWN,
    POWER_ACTION_SLEEP,
)
from module.logger import log
from module.system.shell import run_command

_power_keep_awake_lock = threading.Lock()
_linux_inhibit_process: subprocess.Popen | None = None
_linux_inhibit_depth = 0


def apply_power_keep_awake(enable: bool) -> None:
    global _linux_inhibit_process, _linux_inhibit_depth

    try:
        with _power_keep_awake_lock:
            if enable:
                if _linux_inhibit_depth == 0:
                    executable = shutil.which("systemd-inhibit")
                    if executable is None:
                        log.warning("未找到 systemd-inhibit，无法阻止系统休眠/息屏")
                        return
                    _linux_inhibit_process = subprocess.Popen(
                        [executable, "--what=sleep:idle", "sleep", "infinity"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                _linux_inhibit_depth += 1
            elif _linux_inhibit_depth:
                _linux_inhibit_depth -= 1
                if _linux_inhibit_depth == 0:
                    process, _linux_inhibit_process = _linux_inhibit_process, None
                    if process is not None and process.poll() is None:
                        process.terminate()
                        process.wait(timeout=5)
    except Exception:
        log.exception("设置 Linux 防息屏状态失败")


def run_power_action(power_action: str) -> None:
    if power_action == POWER_ACTION_NONE:
        return
    if power_action == POWER_ACTION_SLEEP:
        if run_command(["systemctl", "suspend"]) == 0:
            log.info("已执行：睡眠")
        return
    if power_action == POWER_ACTION_HIBERNATE:
        if run_command(["systemctl", "hibernate"]) == 0:
            log.info("已执行：休眠")
        return
    if power_action == POWER_ACTION_SHUTDOWN:
        if run_command(["shutdown", "-h", "+1"]) == 0:
            log.info("已执行：关机（稍后）")
        return
    if power_action == POWER_ACTION_LOCK:
        if run_command(["loginctl", "lock-session"]) == 0:
            log.info("已执行：锁屏")
        else:
            log.warning("执行锁屏失败：loginctl 不可用或返回错误")
        return
    log.warning(f"未知电源动作: {power_action}")
