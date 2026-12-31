"""A bounded, one-off Luxcavation request and its battle result."""

import re
from dataclasses import dataclass
from enum import StrEnum

MAX_LUX_RUNS = 99
# Account has unlocked Lv60; never spend a Thread reward on a lower stage.
MIN_THREAD_LEVEL = 60
LUX_COMMANDS = {"xp-only": "EXP", "thread-only": "thread"}


class LuxOutcome(StrEnum):
    VICTORY = "victory"
    DEFEAT = "defeat"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class LuxResult:
    outcome: LuxOutcome
    reason: str
    screenshot: str | None = None


def parse_lux_request(args: list[str]) -> tuple[str, int]:
    if len(args) != 2 or args[0] not in LUX_COMMANDS or not re.fullmatch(r"[1-9][0-9]?", args[1]):
        raise ValueError(f"用法：xp-only 或 thread-only，后跟 1–{MAX_LUX_RUNS} 的次数")
    return LUX_COMMANDS[args[0]], int(args[1])


def read_lux_level(texts: list[str]) -> int | None:
    levels = {
        int(number.upper().replace("O", "0"))
        for text in texts
        for number in re.findall(
            r"(?i)(?:\bLv[.]?\s*|\bdif{1,2}i?culty[:：\s]*l[vy][.]?\s*|等级\s*)([1-9][0-9o]?)\b",
            text,
        )
    }
    return levels.pop() if len(levels) == 1 else None


def classify_lux_settlement(
    kind: str, *, confirm: bool, all_dead: bool, reward: str | None, headings: list[str],
) -> tuple[LuxOutcome, str] | None:
    """Evaluate evidence from one frame. A shared confirmation button is neutral."""
    if all_dead:
        return LuxOutcome.DEFEAT, "全员阵亡"
    if not confirm:
        return None
    words = {" ".join(text.casefold().strip().split()) for text in headings}
    win_titles = {"victory", "battle won", "战斗胜利", "战斗成功", "胜利", "戰鬥勝利", "勝利", "전투 승리"}
    lose_titles = {"defeat", "battle lost", "battle failed", "战斗失败", "失败", "戰鬥失敗", "失敗", "전투 패배"}
    has_win_title = not words.isdisjoint(win_titles)
    has_lose_title = not words.isdisjoint(lose_titles)
    if has_lose_title:
        return (LuxOutcome.UNKNOWN, "胜负标记冲突") if has_win_title or reward else (LuxOutcome.DEFEAT, "失败标题")
    if reward and reward != kind:
        return LuxOutcome.UNKNOWN, "结算奖励类型与关卡不符"
    if reward == kind:
        return LuxOutcome.VICTORY, "对应副本奖励"
    if has_win_title:
        return LuxOutcome.VICTORY, "胜利标题"
    return LuxOutcome.UNKNOWN, "仅识别到结算确认按钮"
