"""The part of a Mirror team configuration shared with Luxcavations."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class LuxMirrorTeam:
    slot: int
    game_team: int
    # One-based sinner slots, listed in deployment order.
    roster: tuple[int, ...]


def mirror_lux_team(teams, queue, hard_mirror):
    """Read the first eligible Mirror preset without advancing its queue."""
    for slot in queue:
        team = teams.get(str(slot))
        if team is None:
            continue
        if team.fixed_team_use and team.fixed_team_use_select != (0 if hard_mirror else 1):
            continue

        orders = team.sinner_order
        pairs = sorted((order, index) for index, order in enumerate(orders, start=1) if order)
        if (
            len(orders) != 12 or not pairs or [order for order, _ in pairs] != list(range(1, len(pairs) + 1))
            or not 1 <= team.team_number <= 40
        ):
            raise ValueError(f"镜牢队伍配置 #{slot} 的编队编号或出战顺序无效")
        return LuxMirrorTeam(slot, team.team_number, tuple(index for _, index in pairs))

    raise ValueError("没有适用于当前难度的已启用镜牢队伍，请先在镜牢队伍设置中启用")


def read_participant_count(texts):
    """Read the participant counter, allowing the observed 6/G OCR confusion."""
    def candidates(lines):
        pairs = set()
        for text in lines:
            for n, cap in re.findall(r"(?<!\d)(\d{1,2})\s*[/／]\s*(\d{1,2}|[Gg])(?!\w)", text):
                selected = int(n)
                limit = 6 if cap.lower() == "g" else int(cap)
                if 0 <= selected <= 12 and 1 <= limit <= 12:
                    pairs.add((selected, limit))
        return pairs

    found = candidates(texts)
    if not found:
        # A slash and the digits can arrive in separate adjacent OCR fragments.
        found = candidates([" ".join(texts)])
    return found.pop() if len(found) == 1 else None
