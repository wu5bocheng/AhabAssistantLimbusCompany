"""Persistent weekly hard-mirror policy, independent of task orchestration."""

from datetime import datetime

from module.logger import log
from utils.utils import check_hard_mirror_time


def prepare_auto_hard_mirror(cfg):
    if not cfg.auto_hard_mirror:
        return
    once = cfg.auto_hard_mirror_once
    if check_hard_mirror_time():
        chance = 1 if once else 3
        log.info(f"检测到新的困牢周期，设置困牢次数为{chance}")
        cfg.set_value("last_auto_change", datetime.now().timestamp())
        cfg.set_value("hard_mirror_chance", chance)
        cfg.set_value("hard_mirror", True)
        cfg.save(instant=True)
    elif once:
        # Keep the pending weekly round across process/host restarts.
        chance = min(1, max(0, cfg.hard_mirror_chance))
        if cfg.hard_mirror_chance != chance or bool(cfg.hard_mirror) != bool(chance):
            cfg.set_value("hard_mirror_chance", chance)
            cfg.set_value("hard_mirror", bool(chance))
            cfg.save(instant=True)


def complete_auto_hard_mirror(cfg):
    if cfg.hard_mirror and cfg.auto_hard_mirror:
        chance = max(0, cfg.hard_mirror_chance - 1)
        cfg.set_value("hard_mirror_chance", chance)
        if chance == 0:
            cfg.set_value("hard_mirror", False)
            if cfg.auto_hard_mirror_once:
                log.info("本周困牢已完成，后续切换普牢")
        cfg.save(instant=True)


WEEKLY_BONUS_POLICY_V1 = True


def inspect_weekly_lobby():
    """Navigate only to the lobby; do not press Enter, Resume or Forfeit."""
    from time import sleep

    from module.automation import auto
    from module.my_error.my_error import cannotOperateGameError
    from module.ocr import ocr
    from tasks.base.back_init_menu import back_init_menu
    from tasks.mirror.weekly_bonus import read_weekly_lobby

    previous = None
    returned_home = False
    for _ in range(12):
        auto.mouse_to_blank(move_back=False)
        frame = auto.take_screenshot()
        if frame is None:
            continue
        if (auto.find_element("mirror/road_to_mir/enter_assets.png", model="normal")
                or auto.find_element("mirror/road_to_mir/resume_assets.png", model="normal")):
            result = ocr.run(frame)
            words = list(zip(result.txts or (), result.boxes if result.boxes is not None else ()))
            lobby = read_weekly_lobby(frame, words)
            if lobby is not None and lobby == previous:
                log.info(f"AALC_WEEKLY_BONUS_V1 remaining={lobby.remaining} active={lobby.active} hard={lobby.hard}")
                return lobby
            previous = lobby
        elif auto.click_element("home/mirror_dungeons_assets.png", model="normal"):
            previous = None
        elif auto.click_element("home/drive_assets.png", model="normal"):
            previous = None
        elif not returned_home:
            # A saved run can be left for the lobby without forfeiting it.
            returned_home = True
            previous = None
            if back_init_menu(allow_restart=False) is False:
                break
        else:
            previous = None
        sleep(0.7)
    raise cannotOperateGameError("无法确认镜牢大厅周加成三格状态，保留现场；不盲选普牢或困牢")


def select_live_hard_mirror(cfg, lobby, *, weekly_only=False):
    """Existing runs keep their difficulty; new runs follow the live bonus."""
    if weekly_only and (lobby.remaining == 0 or (lobby.active and lobby.hard is not True)):
        return False
    if lobby.active:
        # When a saved run's tag is not readable, do not switch the stored
        # difficulty. Weekly-only mode above never adopts an unverified run.
        hard = bool(cfg.hard_mirror) if lobby.hard is None else lobby.hard
    else:
        hard = lobby.remaining > 0
    cfg.set_value("hard_mirror", hard)
    cfg.set_value("hard_mirror_chance", int(lobby.remaining > 0))
    cfg.save(instant=True)
    log.info(f"按游戏周加成选择{'困牢' if hard else '普牢'}; 剩余={lobby.remaining}/3")
    return True
