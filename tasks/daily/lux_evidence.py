"""Read and preserve battle evidence before dismissing the result screen."""

from datetime import datetime
from uuid import uuid4

from module.automation import auto
from module.config import cfg
from module.logger import log
from module.lux_run import LuxOutcome, LuxResult, classify_lux_settlement

CONFIRM = "battle/battle_finish_confirm_assets.png"
REWARDS = {
    "EXP": tuple(f"battle/clear_rewards_EXP_{n}_assets.png" for n in range(1, 4)),
    "thread": ("battle/clear_rewards_thread_assets.png",),
}


def lux_reward():
    kinds = [
        kind for kind, templates in REWARDS.items()
        if any(auto.find_element(path, model="clam", threshold=0.90) for path in templates)
    ]
    return kinds[0] if len(kinds) == 1 else "ambiguous" if kinds else None


def read_settlement(kind):
    confirm = auto.find_element(CONFIRM, model="clam")
    all_dead = (
        auto.find_element("battle/dead_all.png", model="clam")
        and auto.find_element("battle/dead_all_confirm_assets.png", model="clam")
    )
    if all_dead:
        return classify_lux_settlement(kind, confirm=False, all_dead=True, reward=None, headings=[])
    if not confirm:
        return None
    w, h = auto.screenshot.size
    try:
        # The result is in the right-hand scoreboard above the manager level.
        headings = auto.get_text_from_screenshot((int(w * .57), int(h * .10), int(w * .97), int(h * .24)))
    except Exception:
        log.debug("读取结算标题失败", exc_info=True)
        headings = []
    return classify_lux_settlement(
        kind, confirm=True, all_dead=False, reward=lux_reward(), headings=headings,
    )


def preserve_result(kind, outcome, reason):
    try:
        directory = cfg.config_path.with_name("lux-evidence")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        filename = f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{outcome}-{uuid4().hex[:8]}.png"
        path = directory / filename
        # Preserve the exact frame that caused the failure (not a later screen).
        frame = auto.screenshot
        if frame is None:
            raise ValueError("no frame")
        frame.save(path, format="PNG")
        if outcome is not LuxOutcome.VICTORY:
            log.warning(f"刷本失败截图已保存：{path.resolve()}")
        return LuxResult(outcome, reason, str(path))
    except (OSError, ValueError):
        log.warning("无法保存刷本画面", exc_info=True)
        if outcome is LuxOutcome.VICTORY:
            return LuxResult(LuxOutcome.UNKNOWN, "识别到胜利特征，但结算截图未保存")
        return LuxResult(outcome, reason)
