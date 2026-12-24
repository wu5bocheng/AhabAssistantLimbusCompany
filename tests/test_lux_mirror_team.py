from types import SimpleNamespace

import pytest

from module.lux_team import mirror_lux_team, read_participant_count


def preset(game_team, *, fixed=False, use=1, order=(4, 2, 1, 0, 0, 3, 0, 0, 0, 0, 0, 0)):
    return SimpleNamespace(
        team_number=game_team, fixed_team_use=fixed, fixed_team_use_select=use, sinner_order=order,
    )


def test_uses_game_team_number_and_order_from_current_eligible_mirror_slot():
    queue = [4, 1, 2]
    teams = {"4": preset(9, fixed=True, use=0), "1": preset(3, fixed=True), "2": preset(2)}
    normal = mirror_lux_team(teams, queue, hard_mirror=False)
    hard = mirror_lux_team(teams, queue, hard_mirror=True)
    assert (normal.slot, normal.game_team, normal.roster) == (1, 3, (3, 2, 6, 1))
    assert (hard.slot, hard.game_team) == (4, 9)
    assert queue == [4, 1, 2]


@pytest.mark.parametrize("order", [(0,) * 12, (2, 2) + (0,) * 10, (1, 3) + (0,) * 10])
def test_malformed_order_stops_instead_of_guessing(order):
    with pytest.raises(ValueError, match="出战顺序无效"):
        mirror_lux_team({"1": preset(3, order=order)}, [1], hard_mirror=False)


def test_does_not_fall_back_to_an_inactive_preset():
    teams = {"1": preset(3, fixed=True, use=0), "2": preset(2)}
    with pytest.raises(ValueError, match="没有适用"):
        mirror_lux_team(teams, [1], hard_mirror=False)


def test_participant_count_accepts_live_thread_ocr_variants():
    assert read_participant_count(["1/G", "Participant", "Limit"]) == (1, 6)
    assert read_participant_count(["Particigant", "3", "/6", "Limit"]) == (3, 6)
    assert read_participant_count(["Participant", "3", "3/6", "Limit"]) == (3, 6)
    assert read_participant_count(["1/G", "4/6"]) is None
