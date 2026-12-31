from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from module.lux_run import LuxOutcome, LuxResult
from module.my_error.my_error import cannotOperateGameError
from tasks.daily import lux_workflow as workflow


def test_victory_is_recorded_before_confirm_click(monkeypatch):
    events = []
    ledger = Mock()
    ledger.reserve.return_value = "reserved"
    ledger.record.side_effect = lambda *args: events.append("record")
    monkeypatch.setattr(workflow, "cfg", SimpleNamespace(
        lux_follow_mirror_team=False, targeted_teaming_EXP=False, daily_teams=1,
    ))
    monkeypatch.setattr(workflow, "EXP_luxcavation", Mock(return_value=60))
    monkeypatch.setattr(workflow, "select_battle_team", Mock(return_value=True))
    monkeypatch.setattr(workflow, "battle", SimpleNamespace(
        to_lux_battle=lambda reserve, **kwargs: reserve(),
        fight=Mock(return_value=LuxResult(LuxOutcome.VICTORY, "verified")),
    ))
    monkeypatch.setattr(workflow, "auto", SimpleNamespace(
        click_element=lambda *args, **kwargs: events.append("confirm") or True,
    ))

    assert workflow.run_lux_once("EXP", 1, 3, ledger=ledger).outcome is LuxOutcome.VICTORY
    ledger.reserve.assert_called_once_with("EXP", 3)
    ledger.record.assert_called_once_with("reserved", "EXP", LuxOutcome.VICTORY)
    assert events == ["record", "confirm"]


def test_standalone_lux_stops_on_unverified_result(monkeypatch):
    run = Mock(return_value=LuxResult(LuxOutcome.UNKNOWN, "unverified"))
    monkeypatch.setattr(workflow, "auto", SimpleNamespace(
        take_screenshot=Mock(return_value=True), find_element=Mock(return_value=False),
    ))
    monkeypatch.setattr(workflow, "back_init_menu", Mock(return_value=True))
    monkeypatch.setattr(workflow, "run_lux_once", run)

    with pytest.raises(cannotOperateGameError):
        workflow.run_lux_only("EXP", 3)
    run.assert_called_once_with("EXP", 1, 3)



def test_daily_exchange_failure_recovers_home(monkeypatch):
    home = Mock(return_value=True)
    monkeypatch.setattr(workflow, "back_init_menu", home)
    monkeypatch.setattr(workflow, "make_enkephalin_module", Mock(return_value=False))
    workflow._prepare_daily_lux_home()
    assert home.call_count == 2
    home.assert_called_with(allow_restart=False)


def test_daily_exchange_failure_does_not_enter_battle_from_unknown_page(monkeypatch):
    home = Mock(side_effect=[True, False])
    monkeypatch.setattr(workflow, "back_init_menu", home)
    monkeypatch.setattr(workflow, "make_enkephalin_module", Mock(return_value=False))
    with pytest.raises(cannotOperateGameError):
        workflow._prepare_daily_lux_home()


@pytest.mark.parametrize("level", [None, 40, 50, 59])
def test_thread_low_or_unknown_level_never_reserves_or_starts(monkeypatch, level):
    ledger = Mock()
    monkeypatch.setattr(workflow, "cfg", SimpleNamespace(
        lux_follow_mirror_team=False, targeted_teaming_thread=False, daily_teams=1,
    ))
    monkeypatch.setattr(workflow, "thread_luxcavation", Mock(return_value=level))
    select_team = Mock()
    start = Mock()
    monkeypatch.setattr(workflow, "select_battle_team", select_team)
    monkeypatch.setattr(workflow, "battle", SimpleNamespace(to_lux_battle=start))
    monkeypatch.setattr(workflow, "preserve_result", lambda kind, outcome, reason: LuxResult(outcome, reason))

    result = workflow.run_lux_once("thread", 1, 3, ledger=ledger)
    assert result.outcome is LuxOutcome.UNKNOWN
    assert "拒绝出战" in result.reason
    select_team.assert_not_called()
    start.assert_not_called()
    ledger.reserve.assert_not_called()
