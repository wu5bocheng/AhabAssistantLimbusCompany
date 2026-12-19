from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

battle = import_module("tasks.battle.battle")


@pytest.mark.parametrize(
    ("focused", "drag_result", "pause_scores", "keys", "confirmed"),
    [
        pytest.param(False, None, [None, 0.55, 0.97], ["enter"], True, id="guard-then-start"),
        pytest.param(True, None, [0.55, 0.97], ["enter"], True, id="focused-delayed-start"),
        pytest.param(False, False, [], ["p", "enter"], False, id="drag-failed"),
        pytest.param(False, True, [0.55], ["enter", "p", "enter"], False, id="start-not-confirmed"),
    ],
)
def test_defense_only_counts_a_round_after_confirmed_start(
    monkeypatch, focused, drag_result, pause_scores, keys, confirmed
):
    now = 0.0
    pause_score = 0.0
    scores = iter(pause_scores)
    key_press = Mock()

    def sleep(seconds):
        nonlocal now
        now += seconds

    def capture(**_kwargs):
        nonlocal pause_score
        if not key_press.called:
            return [[0]]
        score = next(scores, 0.55)
        if score is None:
            return None
        pause_score = score
        return [[0]]

    def match(target, threshold=0.8, **_kwargs):
        if target == "battle/pause_assets.png":
            return (1179, 42) if pause_score >= threshold else None
        return anchors.get(target)

    anchors = (
        {
            "battle/schadenfreude_left.png": (165, 465),
            "battle/skill_table_left.png": (200, 548),
            "battle/skill_table_right.png": (350, 548),
        }
        if focused
        else {"battle/gear_left.png": (200, 548), "battle/gear_right.png": (801, 548)}
    )
    fake_auto = SimpleNamespace(
        find_element=match,
        key_press=key_press,
        mouse_click=Mock(),
        mouse_click_blank=Mock(),
        mouse_drag_link=Mock(return_value=drag_result),
        mouse_to_blank=Mock(),
        take_screenshot=capture,
    )
    logger = Mock()
    monkeypatch.setattr(battle, "auto", fake_auto)
    monkeypatch.setattr(battle, "cfg", SimpleNamespace(set_win_size=720, simulator=False, mouse_action_interval=0.5))
    monkeypatch.setattr(battle, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(battle, "sleep", sleep)
    monkeypatch.setattr(battle, "log", logger)
    if focused:
        monkeypatch.setattr(battle, "find_enemy_skills", lambda _: [{"center": (500, 200)}])

    defense_budget = battle.DefenseForSoloState(remaining_turns=2)
    actual = battle.Battle()._battle_operation(
        first_turn=True,
        defense_first_round=True,
        avoid_skill_3=False,
        defense_for_solo_state=defense_budget,
    )

    assert [call.args[0] for call in key_press.call_args_list] == keys
    assert actual is confirmed
    assert defense_budget.remaining_turns == (1 if confirmed else 2)
    if confirmed:
        logger.debug.assert_called_with("小指良单通连续防御后确认开战")
    else:
        logger.debug.assert_called_with("小指良单通连续防御未确认开战，本回合改为P+Enter")
