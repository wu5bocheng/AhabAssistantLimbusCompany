import ctypes
import os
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
from utils.os_flags import IS_LINUX, IS_WINDOWS

# SetThreadExecutionState 常量
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002
_power_keep_awake_lock = threading.Lock()
# SetThreadExecutionState 绑定调用线程，因此这里不能用单个全局 depth 表达状态。
_power_keep_awake_depths: dict[int, int] = {}
# Linux 下以 systemd-inhibit 子进程持有抑制锁
_linux_inhibit_process: subprocess.Popen | None = None
_linux_inhibit_depth = 0


def supports_power_actions() -> bool:
    return IS_LINUX or IS_WINDOWS


def _set_thread_execution_state(state: int) -> None:
    result = ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(state))
    if result == 0:
        raise ctypes.WinError()


def _update_keep_awake_depth(delta: int) -> tuple[int, int]:
    # 启用与释放必须在同一线程配对，避免误清理其他线程的执行状态。
    thread_id = threading.get_ident()
    with _power_keep_awake_lock:
        previous_depth = _power_keep_awake_depths.get(thread_id, 0)
        current_depth = max(0, previous_depth + delta)
        if current_depth == 0:
            _power_keep_awake_depths.pop(thread_id, None)
        else:
            _power_keep_awake_depths[thread_id] = current_depth
        return previous_depth, current_depth


def apply_power_keep_awake(enable: bool) -> None:
    """
    使用 SetThreadExecutionState 阻止系统休眠和关闭显示器。
    状态绑定在调用线程上，线程结束时由 Windows 自动回收，无需手动 CloseHandle。
    这里按线程维护深度计数，避免跨线程共享全局状态导致错误释放。
    """
    if IS_LINUX:
        _apply_linux_power_keep_awake(enable)
        return
    if os.name != "nt":
        return

    try:
        if enable:
            previous_depth, _ = _update_keep_awake_depth(1)
            if previous_depth == 0:
                state = _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED
                _set_thread_execution_state(state)
                log.info("已启用运行时防息屏和保持显示器常亮")
        else:
            previous_depth, current_depth = _update_keep_awake_depth(-1)
            if previous_depth > 0 and current_depth == 0:
                _set_thread_execution_state(_ES_CONTINUOUS)
                log.info("已恢复系统默认息屏策略")
    except Exception:
        log.exception("设置防息屏状态失败")

def _apply_linux_power_keep_awake(enable: bool) -> None:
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
        if IS_WINDOWS:
            ok = run_command(["rundll32.exe", "powrprof.dll,SetSuspendState", "Sleep"]) == 0
        else:
            ok = run_command(["systemctl", "suspend"]) == 0
        if ok:
            log.info("已执行：睡眠")
        return
    if power_action == POWER_ACTION_HIBERNATE:
        if IS_WINDOWS:
            ok = run_command(["rundll32.exe", "powrprof.dll,SetSuspendState", "Hibernate"]) == 0
        else:
            ok = run_command(["systemctl", "hibernate"]) == 0
        if ok:
            log.info("已执行：休眠")
        return
    if power_action == POWER_ACTION_SHUTDOWN:
        if IS_WINDOWS:
            ok = run_command(["shutdown", "/s", "/t", "30"]) == 0
        else:
            ok = run_command(["shutdown", "-h", "+1"]) == 0
        if ok:
            log.info("已执行：关机（稍后）")
        return
    if power_action == POWER_ACTION_LOCK:
        if IS_WINDOWS:
            if ctypes.windll.user32.LockWorkStation() == 0:
                log.warning("执行锁屏失败：LockWorkStation 返回 0")
            else:
                log.info("已执行：锁屏")
        else:
            if run_command(["loginctl", "lock-session"]) == 0:
                log.info("已执行：锁屏")
            else:
                log.warning("执行锁屏失败：loginctl 不可用或返回错误")
        return
    log.warning(f"未知电源动作: {power_action}")
