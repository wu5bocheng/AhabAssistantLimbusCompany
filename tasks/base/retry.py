import re
import time
from time import sleep

import psutil

from module.automation import auto
from module.config import cfg
from module.game_and_screen import game_process, screen
from module.logger import log
from module.my_error.my_error import cannotOperateGameError
from module.platform_compat import IS_LINUX, IS_WINDOWS, kill_pid, kill_process_by_name, uses_x11_background_input
from utils.utils import check_game_running

_last_title_screen_tap_time = 0.0
_last_simulator_alive_check_time = 0.0
DEFAULT_TASK_STALL_TIMEOUT = 90
MIN_TASK_STALL_TIMEOUT = 30


def ensure_simulator_game_started() -> bool:
    """模拟器模式下确认游戏仍在前台，不在时尝试拉起游戏。"""
    global _last_simulator_alive_check_time
    if not cfg.simulator:
        return False

    now = time.time()
    if now - _last_simulator_alive_check_time < 5:
        return False
    _last_simulator_alive_check_time = now

    if cfg.simulator_type == 0 and IS_WINDOWS:
        from module.automation.input_handlers.simulator.mumu_control import (
            MumuControl,
        )

        connection_device = MumuControl.connection_device
    else:
        from module.automation.input_handlers.simulator.simulator_control import (
            SimulatorControl,
        )

        connection_device = SimulatorControl.connection_device

    if connection_device is None:
        return False

    if connection_device.check_game_alive():
        return False

    log.info("检测到游戏未运行或不在前台，尝试自动启动游戏")
    connection_device.start_game()
    sleep(3)
    return True


def click_title_screen_safely() -> None:
    """标题页点击入口，避开账号、清缓存和中间弹窗区域。"""
    global _last_title_screen_tap_time
    x11_background = not cfg.simulator and IS_LINUX and uses_x11_background_input(cfg.win_input_type)
    if not cfg.simulator and not x11_background:
        auto.mouse_click_blank()
        return

    now = time.monotonic()
    if now - _last_title_screen_tap_time < (3 if x11_background else 15):
        return

    if x11_background:
        frame = auto.screenshot
        if frame is None:
            return
        # Wine may ignore corner clicks on the title screen. Use the visible
        # Touch to Start area, scaled from the actual game client image.
        _last_title_screen_tap_time = now
        auto.mouse_click(round(frame.width * 0.50), round(frame.height * 0.77))
        return

    _last_title_screen_tap_time = now

    height = int(cfg.set_win_size or 1080)
    width = int(height * 16 / 9)
    tap_points = ((0.86, 0.80), (0.74, 0.83), (0.91, 0.58))
    index = int(now // 10) % len(tap_points)
    x_ratio, y_ratio = tap_points[index]
    auto.mouse_click(int(width * x_ratio), int(height * y_ratio))


def _game_processes():
    """遍历名字含 cfg.game_process_name 的进程（与下面的退出等待同一判据）。"""
    target = cfg.game_process_name.strip().lower()
    if not target:
        return
    for proc in psutil.process_iter(["name"]):
        try:
            proc_name = (proc.info["name"] or "").lower()
            # Wine's Linux comm can truncate LimbusCompany.exe to 15 characters.
            truncated = not IS_WINDOWS and target.endswith(".exe") and proc_name == target[:15]
            if target in proc_name or truncated:
                yield proc
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue


def _alive_game_processes(procs):
    """过滤掉已退出/僵尸的进程对象（psutil 的状态查询本身也会抛异常）。"""
    alive = []
    for proc in procs:
        try:
            if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                alive.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return alive


def _terminate_game_processes(grace: float = 10.0) -> int:
    """非 Windows 平台的结束游戏：先 SIGTERM，宽限期内没退出再 SIGKILL。

    返回被处理的进程数（0 = 本来就没在跑，属正常情况）。
    """
    procs = list(_game_processes())
    if not procs:
        return 0
    for proc in procs:
        try:
            proc.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    deadline = time.time() + grace
    while time.time() < deadline and _alive_game_processes(procs):
        sleep(1)
    lingering = _alive_game_processes(procs)
    for proc in lingering:
        try:
            proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    if lingering:
        log.warning(f"游戏进程未在 {grace:.0f}s 内退出，已强制结束 {len(lingering)} 个")
    return len(procs)


def kill_game():
    """关闭游戏"""
    if cfg.simulator:
        if cfg.simulator_type == 0 and IS_WINDOWS:
            from module.automation.input_handlers.simulator.mumu_control import (
                MumuControl,
            )

            connection_device = MumuControl.connection_device
        else:
            from module.automation.input_handlers.simulator.simulator_control import (
                SimulatorControl,
            )

            connection_device = SimulatorControl.connection_device
        if connection_device is None:
            log.warning("模拟器连接当前不可用，跳过关闭游戏；后续初始化将重建连接")
            return
        connection_device.close_current_app()
        return
    if IS_LINUX:
        if not game_process.stop_proton_game():
            raise cannotOperateGameError("Limbus Steam 会话未能完全退出，请在 Steam 库中停止游戏后重试")
        return
    # 通过窗口句柄/进程名关闭游戏进程（Windows 与 Linux 通用逻辑）
    pid = getattr(screen.handle, "pid", 0)
    if pid:
        kill_pid(pid)
    elif IS_WINDOWS:
        kill_process_by_name(cfg.game_process_name)
    else:
        _terminate_game_processes()
    sleep(10)
    wait_start = time.time()
    while True:
        # 仅当遍历后找不到任何游戏进程时，才认为游戏已退出
        if not list(_game_processes()):
            break
        if time.time() - wait_start > 30:
            log.warning("等待游戏进程退出超时(30s)，继续后续流程")
            break
        sleep(1)


def get_task_stall_timeout() -> int:
    """读取页面卡死等待时间，并为异常配置提供安全下限。"""
    try:
        configured_timeout = int(cfg.get_value("task_stall_timeout", DEFAULT_TASK_STALL_TIMEOUT))
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_TASK_STALL_TIMEOUT
    return max(MIN_TASK_STALL_TIMEOUT, configured_timeout)


def check_times(start_time, timeout=None, logs=True):
    """检查是否卡死超时，若是则尝试关闭重启游戏"""
    if timeout is None:
        timeout = get_task_stall_timeout()
    now_time = time.time()
    if logs and int(now_time - start_time) > 9 and int(now_time - start_time) % 10 == 0:
        log.info(
            f"初始时间为{time.strftime('%H:%M:%S', time.localtime(start_time))}，"
            f"此刻时间为{time.strftime('%H:%M:%S', time.localtime(now_time))}，"
            f"已卡死{int(now_time - start_time)}秒"
        )
        sleep(1)
    if now_time - start_time > timeout:
        log.info(f"已卡死超过{timeout}秒，尝试关闭重启游戏")
        kill_game()
        restart_game()
        return True
    else:
        return False


def dismiss_level_cap_popup():
    """Handle only the identity level-cap announcement, including its new button skin."""
    if auto.screenshot is None:
        return False
    position = auto.find_element("base/leave_up_confirm_assets.png", model="clam")
    if position is None and not auto.find_element(
        "home/enkephalin_box_assets.png", model="clam", threshold=0.75
    ):
        return False
    w, h = auto.screenshot.size
    texts = auto.get_text_from_screenshot(
        (round(.20 * w), round(.25 * h), round(.80 * w), round(.55 * h))
    )
    raw_title = " ".join(texts or [])
    title = re.sub(r"[^a-z]", "", raw_title.lower())
    if not re.search(r"identitymaxl[vu]expanded", title):
        return False
    if position is None:
        # The redesigned dialog has a gold check on a dark button, so the
        # original black-check template does not match. Prefer OCR in the
        # dialog button area; a verified level increase and exact dialog
        # title permit its fixed Confirm position when OCR misses the label.
        crop = (round(.35 * w), round(.70 * h), round(.65 * w), round(.80 * h))
        label = auto.find_text_element("Confirm", my_crop=crop)
        if label:
            position = (round(crop[0] + label[0]), round(crop[1] + label[1]))
        else:
            level_change = re.search(r"\b(\d{2})\D{0,6}(\d{2})\b", raw_title)
            if not level_change or int(level_change[2]) <= int(level_change[1]):
                return True  # Keep the underlying home page blocked.
            position = (round(.50 * w), round(.75 * h))
    log.info("检测到人格等级上限更新弹窗，确认后继续")
    auto.mouse_click(*position)
    sleep(.5)
    return True


def retry(*, allow_restart: bool = True):
    """重试连接。

    为保证稳定性，retry 内循环始终刷新截图，避免复用旧帧导致误判。
    """
    start_time = time.time()
    is_windows = not cfg.config.simulator
    if is_windows:
        saved_hwnd = screen.handle.hwnd
    while True:
        if ensure_simulator_game_started():
            start_time = time.time()
            continue
        if is_windows and screen.handle.hwnd != saved_hwnd:
            # 句柄发生变化则重置初始时间, 以免误判卡死
            saved_hwnd = screen.handle.hwnd
            start_time = time.time()
        if auto.get_restore_time() is not None:
            start_time = max(start_time, auto.get_restore_time())
        if (allow_restart and check_times(start_time)) or (
            not allow_restart and time.time() - start_time >= get_task_stall_timeout()
        ):
            return False
        if auto.take_screenshot() is None:
            continue
        if auto.find_element("base/connecting_assets.png"):
            continue
        if position := auto.find_element("base/retry_countdown.png"):
            sleep(5)
            auto.mouse_click(position[0], position[1], times=3)
            continue
        if auto.click_element("base/retry.png", threshold=0.9):
            auto.mouse_to_blank()
            continue
        if (
            auto.find_element("base/retry_countdown.png")
            or auto.find_element("base/retry.png")
            or auto.find_element("base/try_again.png")
        ):
            auto.click_element("base/retry.png", threshold=0.9)
            continue
        if auto.find_element("base/clear_all_caches_assets.png", model="clam"):
            if auto.click_element("base/update_confirm_assets.png"):
                continue
            click_title_screen_safely()
            continue
        if dismiss_level_cap_popup():
            continue
        if auto.click_element("base/only_option_assets.png", model="clam"):
            sleep(5)
            if not check_game_running():
                if not allow_restart:
                    return False
                log.debug("检测到游戏未运行，调用 init_game() 重新初始化")
                from tasks.base.script_task_scheme import init_game

                init_game()
            continue
        break


def restart_game():
    """重启游戏"""
    from tasks.base.back_init_menu import back_init_menu
    from tasks.base.script_task_scheme import init_game

    init_game()
    sleep(3)
    if IS_LINUX and not cfg.simulator:
        if back_init_menu(allow_restart=False) is False:
            raise cannotOperateGameError("Limbus 已重启，但未能确认主界面；请检查游戏窗口后重试")
    else:
        back_init_menu()

