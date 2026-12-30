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
        logger.warning.assert_called_with("小指良单通连续防御未确认开战，本场剩余回合改为P+Enter")


@pytest.mark.parametrize("mode", ["opening", "limited", "always"])
def test_failed_defense_uses_winrate_for_rest_of_battle(monkeypatch, mode):
    fake_auto = SimpleNamespace(mouse_click_blank=Mock(), find_element=Mock(return_value=None))
    monkeypatch.setattr(battle, "auto", fake_auto)
    instance = battle.Battle()
    instance.defense_all_time = mode == "always"
    defense = Mock(return_value=False)
    monkeypatch.setattr(instance, "_defense_this_round", defense)
    winrate = Mock(side_effect=[False, False, True])
    monkeypatch.setattr(instance, "_start_winrate_round", winrate)
    budget = battle.DefenseForSoloState(remaining_turns=2) if mode == "limited" else None
    for expected_failures in (1, 2, 0):
        assert not instance._battle_operation(
            first_turn=True, defense_first_round=mode == "opening", avoid_skill_3=True,
            defense_for_solo_state=budget,
        )
        assert instance._fallback_failures == expected_failures
    defense.assert_called_once_with()
    assert winrate.call_count == 3
    if budget:
        assert budget.remaining_turns == 2


def test_normal_defense_waits_between_clicks_and_stops_on_failure(monkeypatch):
    anchors = {"battle/gear_left.png": (200, 548), "battle/gear_right.png": (801, 548)}
    fake_auto = SimpleNamespace(
        find_element=lambda target: anchors.get(target),
        mouse_click=Mock(side_effect=[True, False]),
        mouse_drag_link=Mock(),
    )
    delay = Mock()
    monkeypatch.setattr(battle, "auto", fake_auto)
    monkeypatch.setattr(battle, "cfg", SimpleNamespace(set_win_size=720, simulator=False, mouse_action_interval=0.5))
    monkeypatch.setattr(battle, "sleep", delay)
    assert battle.Battle()._defense_this_round() is False
    delay.assert_called_once_with(0.5 / 1.5)
    fake_auto.mouse_drag_link.assert_not_called()


def test_winrate_fallback_clicks_visible_start_if_enter_unconfirmed(monkeypatch):
    fake_auto = SimpleNamespace(
        mouse_click_blank=Mock(),
        key_press=Mock(),
        take_screenshot=Mock(return_value=[[0]]),
        find_element=Mock(side_effect=lambda target, **kw: (10, 10) if target == "battle/turn_assets.png" else None),
        click_element=Mock(return_value=True),
    )
    monkeypatch.setattr(battle, "auto", fake_auto)
    monkeypatch.setattr(battle, "sleep", Mock())
    instance = battle.Battle()
    monkeypatch.setattr(instance, "_submit_prepared_round", Mock(return_value=False))
    monkeypatch.setattr(instance, "_wait_for_round_submission", Mock(return_value=True))
    assert instance._start_winrate_round()
    fake_auto.key_press.assert_called_once_with("p")
    fake_auto.click_element.assert_called_once_with("battle/gear_right.png", model="clam")


def test_focused_defense_does_not_retry_target_assignment(monkeypatch):
    anchors = {
        "battle/schadenfreude_left.png": (165, 465),
        "battle/skill_table_left.png": (200, 548),
        "battle/skill_table_right.png": (350, 548),
    }
    fake_auto = SimpleNamespace(
        find_element=lambda target, **kw: anchors.get(target),
        mouse_click=Mock(return_value=True),
        mouse_click_blank=Mock(),
        take_screenshot=Mock(return_value=[[0]]),
    )
    monkeypatch.setattr(battle, "auto", fake_auto)
    monkeypatch.setattr(battle, "cfg", SimpleNamespace(set_win_size=720, simulator=False, mouse_action_interval=0.5))
    monkeypatch.setattr(battle, "sleep", Mock())
    detect = Mock(return_value=[])
    monkeypatch.setattr(battle, "find_enemy_skills", detect)
    instance = battle.Battle()
    monkeypatch.setattr(instance, "_start_winrate_round", Mock(return_value=True))
    assert not instance._battle_operation(first_turn=True, defense_first_round=True, avoid_skill_3=False)
    detect.assert_called_once()
    instance._start_winrate_round.assert_called_once()
