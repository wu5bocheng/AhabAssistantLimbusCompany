from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from module import farm_preset as speed
from module.my_error.my_error import cannotOperateGameError


@pytest.fixture
def install(monkeypatch):
    bridge = Mock(side_effect=lambda action: "normal" if action == "normal" else "ok")
    monkeypatch.setattr(speed, "IS_LINUX", True)
    monkeypatch.setattr(speed, "CONNECTOR", SimpleNamespace(is_file=lambda: True))
    monkeypatch.setattr(speed.FarmPreset, "_call", staticmethod(bridge))
    return bridge


def _profile(**overrides):
    flags = {
        "simulator": False,
        "mirror": True,
        "daily_task": False,
        "get_reward": False,
        "buy_enkephalin": False,
        "re_claim_rewards": False,
        "skip_enkephalin": True,
        "get_value": lambda key, fallback=False: True,
    }
    return SimpleNamespace(**(flags | overrides))


def test_checked_mirror_preset_arms_only_after_the_game_is_reset(install):
    calls = Mock()
    calls.attach_mock(install, "preset")
    stop = Mock(return_value=True)
    calls.attach_mock(stop, "game")
    runner = speed.FarmPreset()
    runner.prepare(_profile(), stop)
    runner.close()
    runner.close()
    assert calls.mock_calls == [
        call.preset("normal"),
        call.preset("check"),
        call.game(),
        call.preset("cleaned"),
        call.preset("boost"),
        call.preset("release"),
    ]


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("daily_task", True),
        ("get_reward", True),
        ("buy_enkephalin", True),
        ("re_claim_rewards", True),
        ("skip_enkephalin", False),
    ],
)
def test_a_mixed_task_stays_normal_even_if_speed_is_checked(install, flag, value):
    stop = Mock()
    runner = speed.FarmPreset()
    runner.prepare(_profile(**{flag: value}), stop)
    runner.close()
    install.assert_called_once_with("normal")
    stop.assert_not_called()


def test_no_new_workflow_when_a_boosted_session_cannot_be_normalized(install):
    install.return_value = "restart"
    install.side_effect = None
    with pytest.raises(cannotOperateGameError, match="重置 Limbus"):
        speed.FarmPreset().prepare(_profile(daily_task=True), Mock(return_value=False))
    install.assert_called_once_with("normal")


def test_daily_clears_previous_boost_only_after_the_old_session_ends(install):
    install.side_effect = ["restart", "normal"]
    stop = Mock(return_value=True)
    speed.FarmPreset().prepare(_profile(get_reward=True), stop)
    stop.assert_called_once_with()
    assert install.call_args_list == [call("normal"), call("cleaned")]


def test_partial_arm_is_released_when_the_connector_fails(install):
    install.side_effect = ["normal", "available", "normal", cannotOperateGameError("start"), "stopped"]
    runner = speed.FarmPreset()
    with pytest.raises(cannotOperateGameError, match="start"):
        runner.prepare(_profile(), Mock(return_value=True))
    runner.close()
    assert install.call_args_list[-1] == call("release")
