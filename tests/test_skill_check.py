from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np
import pytest
from PIL import Image, ImageDraw

from module.my_error.my_error import cannotOperateGameError
from tasks.event import skill_check

battle = import_module("tasks.battle.battle")
mirror = import_module("tasks.mirror.mirror")
CHECK = "event/perform_the_check_feature_assets.png"
LEGEND = "mirror/road_in_mir/legend_assets.png"
COMMENCE = "event/commence_assets.png"


@pytest.mark.parametrize("height", [720, 1080])
def test_skill_check_retries_visible_portraits_only_after_fresh_capture(monkeypatch, height):
    scale = height / 1440
    width = round(height * 16 / 9)
    selected = Image.new("RGB", (width, height), "black")
    choosing = selected.copy()
    draw = ImageDraw.Draw(choosing)
    draw.point((0, 0), fill="white")  # fixture marker
    slots = [(round(x * scale), round(1310 * scale)) for x in (150, 290, 430, 570)]
    for x, y in slots:
        draw.rectangle((x - 12 * scale, y - 24 * scale, x + 26 * scale, y + 24 * scale), fill="orange")
    # Narrow row ornament in an empty slot.
    x = round(710 * scale)
    draw.rectangle((x - 3, slots[0][1] - 16, x + 3, slots[0][1] + 16), fill="orange")
    auto = SimpleNamespace(
        screenshot=choosing.convert("L"),
        take_screenshot=Mock(side_effect=[choosing, None, choosing, selected]),
        mouse_action_with_pos=Mock(),
        get_restore_time=lambda: 0,
    )
    auto.find_element = lambda asset, **_: (798, 319) if asset == CHECK and auto.screenshot.getpixel((0, 0)) else None
    ocr_run = Mock(return_value=SimpleNamespace(
        txts=("Hgh", "Veny High", "Very Low"),
        boxes=[np.array([[10, j * 72 + 20], [110, j * 72 + 34]]) for j in (0, 2, 3)],
    ))
    monkeypatch.setattr(skill_check, "auto", auto)
    monkeypatch.setattr(skill_check, "ocr", SimpleNamespace(run=ocr_run))
    monkeypatch.setattr(skill_check, "sleep", lambda _: None)

    assert skill_check.select_sinner_for_check()

    # First selection ignored; one failed capture causes no stale click. On the
    # next valid frame try a different visible slot, not the row ornament.
    assert auto.mouse_action_with_pos.call_args_list == [call(slots[2], offset=False), call(slots[0], offset=False)]
    ocr_run.assert_called_once()
    assert ocr_run.call_args.args[0].height == 4 * 72


def test_skill_check_stops_when_fresh_frames_do_not_return(monkeypatch):
    now = iter([0, 0, 30])
    auto = Mock()
    auto.get_restore_time.return_value = 0
    auto.take_screenshot.return_value = None
    monkeypatch.setattr(skill_check, "auto", auto)
    monkeypatch.setattr(skill_check, "is_sinner_check", lambda: True)
    monkeypatch.setattr(skill_check, "get_task_stall_timeout", lambda: 30)
    monkeypatch.setattr(skill_check, "time", lambda: next(now))
    monkeypatch.setattr(skill_check, "sleep", lambda _: None)

    with pytest.raises(cannotOperateGameError, match="未完成角色选择"):
        skill_check.select_sinner_for_check()

    auto.mouse_action_with_pos.assert_not_called()


def test_battle_gives_its_skill_check_time_to_confirm_before_fallback(monkeypatch):
    auto = Mock()
    auto.get_restore_time.return_value = 0
    auto.take_screenshot.side_effect = [True, True, True]
    match_round = 0

    def match(asset, **_):
        nonlocal match_round
        if asset == LEGEND:
            match_round += 1
            if match_round == 3:
                return (1232, 101)
        return None

    auto.find_element.side_effect = match
    auto.click_element.side_effect = lambda asset, **_: asset == COMMENCE
    select = Mock(side_effect=[True, False])
    monkeypatch.setattr(battle, "auto", auto)
    monkeypatch.setattr(battle, "select_sinner_for_check", select)

    assert battle.Battle().fight() is False
    auto.mouse_click.assert_not_called()
    auto.click_element.assert_any_call(COMMENCE)


def test_mirror_recovers_a_skill_check_even_when_skip_is_disabled(monkeypatch):
    class ReachedEvent(Exception):
        pass

    dungeon = object.__new__(mirror.Mirror)
    dungeon.LOOP_COUNT = 250
    dungeon.floor = 1
    dungeon.current_floor_start_time = None
    dungeon.defense_for_solo_state = None
    dungeon.event_handling = Mock(side_effect=ReachedEvent)
    auto = Mock()
    auto.find_element.return_value = None
    auto.find_text_element.return_value = False
    auto.click_element.return_value = False
    monkeypatch.setattr(mirror, "auto", auto)
    monkeypatch.setattr(mirror, "cfg", SimpleNamespace(floor_3_exit=False))
    monkeypatch.setattr(mirror, "is_sinner_check", lambda: True)
    monkeypatch.setattr(mirror, "retry", lambda: True)
    monkeypatch.setattr(mirror, "ImageUtils", Mock())

    with pytest.raises(ReachedEvent):
        dungeon.run()

    dungeon.event_handling.assert_called_once()
    assert all(args.args[0] != "event/skip_assets.png" for args in auto.click_element.call_args_list)
    auto.mouse_click_blank.assert_not_called()
