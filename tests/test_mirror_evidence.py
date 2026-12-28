from unittest.mock import Mock

import pytest
from PIL import Image

from tasks.battle import mirror_evidence


def test_mirror_failure_saves_the_exact_frame_and_bounds_retention(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mirror_evidence, "MAX_FAILURE_SCREENSHOTS", 2)
    logger = Mock()
    monkeypatch.setattr(mirror_evidence, "log", logger)
    for color in (10, 20, 30):
        frame = Image.new("L", (16, 16), color)
        mirror_evidence.record_mirror_failure("all-dead", 5, frame, "options=3")
    paths = sorted((tmp_path / "logs" / "mirror-failures").glob("*.png"))
    assert len(paths) == 2
    with Image.open(paths[-1]) as saved:
        assert saved.getpixel((0, 0)) == 30
    assert any("楼层=5" in str(call) and "options=3" in str(call) for call in logger.warning.call_args_list)


def test_mirror_evidence_does_not_interrupt_recovery_on_write_failure(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "logs").write_text("not a directory")
    logger = Mock()
    monkeypatch.setattr(mirror_evidence, "log", logger)
    mirror_evidence.record_mirror_failure("give-up-click", 5, Image.new("L", (8, 8)))
    logger.warning.assert_called_with("无法保存镜牢失败截图", exc_info=True)


@pytest.mark.parametrize("fight_to_last_man", [True, False])
def test_mirror_fight_to_last_man_bypasses_early_withdrawal(monkeypatch, fight_to_last_man):
    from importlib import import_module
    from types import SimpleNamespace

    battle_module = import_module("tasks.battle.battle")
    current = 0
    frame = Image.new("L", (16, 16))
    automation = Mock(screenshot=frame)
    automation.get_restore_time.return_value = None

    def capture():
        nonlocal current
        current += 1
        return frame

    def match(asset, **kwargs):
        if asset == "mirror/road_in_mir/legend_assets.png":
            return current > 1 and fight_to_last_man
        if current == 1:
            return asset in (
                "battle/in_mirror_assets.png",
                "battle/more_information_assets.png",
                "battle/dead.png",
            ) and (5, 5)
        return None

    automation.take_screenshot.side_effect = capture
    automation.find_element.side_effect = match
    automation.find_language_text.return_value = True
    automation.click_element.side_effect = lambda asset, **kwargs: asset == "battle/give_up_assets.png"
    evidence = Mock()
    monkeypatch.setattr(battle_module, "auto", automation)
    monkeypatch.setattr(battle_module, "cfg", SimpleNamespace(
        fight_to_last_man=fight_to_last_man, set_win_size=720,
    ))
    monkeypatch.setattr(battle_module, "record_mirror_failure", evidence)
    monkeypatch.setattr(battle_module, "select_sinner_for_check", lambda *_: False)
    monkeypatch.setattr(battle_module, "sleep", lambda *_: None)
    runner = battle_module.Battle()
    run_round = Mock(return_value=False)
    monkeypatch.setattr(runner, "_battle_operation", run_round)

    assert runner.fight(mirror_floor=5) is False
    if fight_to_last_man:
        evidence.assert_not_called()
        automation.click_element.assert_not_called()
        run_round.assert_called_once()
    else:
        assert [call.args[0] for call in evidence.call_args_list] == [
            "sinner-dead-withdraw", "give-up-click",
        ]
        automation.click_element.assert_called_once_with("battle/give_up_assets.png")
        run_round.assert_not_called()
