from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from module.mirror_resume import parse_mirror_resume
from tasks.base import script_task_scheme as scheme
from tasks.base.task_hooks import TaskHooks


@pytest.mark.parametrize("args", [
    ["resume-mirror", "0"], ["resume-mirror", "10000"],
    ["resume-mirror", "-5"], ["resume-mirror", "3", "start"],
])
def test_resume_never_falls_back_to_unbounded_start(args):
    with pytest.raises(ValueError):
        parse_mirror_resume(args)


def test_resume_uses_budget_without_changing_profile_and_checkpoints_before_cleanup(monkeypatch):
    remaining = parse_mirror_resume(["resume-mirror", "3"])
    settings = SimpleNamespace(
        set_mirror_count=12, infinite_dungeons=False, save_rewards=False, hard_mirror=False, auto_hard_mirror=False,
        teams_active_queue=[1], config=SimpleNamespace(teams={"1": SimpleNamespace(fixed_team_use=False)}),
        get_value=lambda key: [True], normalize_and_sync_team_state=Mock(), rotate_team_queue=Mock(),
    )
    events = []
    round_fn = Mock(return_value=True)
    monkeypatch.setattr(scheme, "cfg", settings)
    monkeypatch.setattr(scheme, "onetime_mir_process", round_fn)
    monkeypatch.setattr(scheme, "back_init_menu", lambda: events.append("menu"))
    monkeypatch.setattr(scheme, "log", SimpleNamespace(info=events.append))
    make_module = Mock()
    monkeypatch.setattr(scheme, "make_enkephalin_module", make_module)
    scheme.Mirror_task(TaskHooks(), limit=remaining)
    assert round_fn.call_count == 3
    assert settings.set_mirror_count == 12
    make_module.assert_not_called()
    assert events.index("AALC_MIRROR_BUDGET_V1 1 2") < events.index("menu")
    assert "AALC_MIRROR_BUDGET_V1 3 0" in events


def test_bounded_resume_accepts_mirror_only_without_relaxing_speed_preset():
    from module.mirror_resume import safe_mirror_profile, safe_resume_profile
    profile = SimpleNamespace(mirror=True, simulator=False, skip_enkephalin=False,
                              daily_task=False, get_reward=False, buy_enkephalin=False)
    assert safe_resume_profile(profile)
    assert not safe_mirror_profile(profile)
    profile.skip_enkephalin = True
    assert safe_resume_profile(profile)
    assert safe_mirror_profile(profile)
    profile.buy_enkephalin = True
    assert not safe_resume_profile(profile)
