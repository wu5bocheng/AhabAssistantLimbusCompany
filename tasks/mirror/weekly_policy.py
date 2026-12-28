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
