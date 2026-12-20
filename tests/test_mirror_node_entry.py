from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from tasks.mirror import node_entry

mirror = import_module("tasks.mirror.mirror")

ENTER = "mirror/road_in_mir/enter_assets.png"
LEGEND = "mirror/road_in_mir/legend_assets.png"
CENTER = (1100, 542)
NEW_CENTER = (1102, 542)


@pytest.mark.parametrize(
    ("frames", "positions", "expected_clicks", "dismissed"),
    [
        ([True, True], [NEW_CENTER, None], [CENTER, NEW_CENTER], True),
        ([True], [None], [CENTER], True),
        ([None], [NEW_CENTER], [CENTER], False),
        ([True, True], [CENTER, CENTER], [CENTER, CENTER], False),
    ],
)
def test_enter_retries_only_from_a_fresh_match(monkeypatch, frames, positions, expected_clicks, dismissed):
    auto = Mock()
    auto.take_screenshot.side_effect = frames
    auto.find_element.side_effect = positions
    monkeypatch.setattr(node_entry, "auto", auto)
    monkeypatch.setattr(node_entry, "sleep", lambda _: None)

    assert node_entry.confirm_node_entry(CENTER) is dismissed
    assert auto.mouse_action_with_pos.call_args_list == [call(position, offset=False) for position in expected_clicks]
    if frames[0] is None:
        auto.find_element.assert_not_called()


@pytest.mark.parametrize("stays_open", [False, True], ids=["dismissed", "stalled"])
def test_mirror_prioritizes_enter_over_legend(monkeypatch, stays_open):
    dungeon = object.__new__(mirror.Mirror)
    dungeon.LOOP_COUNT = 250
    dungeon.floor = 1
    dungeon.current_floor_start_time = None
    dungeon.select_next_node = Mock()

    selected = {LEGEND: (1232, 101), ENTER: CENTER}
    frames = iter([selected, selected, selected if stays_open else {}])
    current = {}

    def capture():
        current.clear()
        current.update(next(frames))
        return True

    auto = Mock()
    auto.take_screenshot.side_effect = capture
    auto.find_element.side_effect = lambda asset, **_: current.get(asset)
    auto.click_element.return_value = False
    auto.get_restore_time.return_value = 0
    recover_if_stalled = Mock(return_value=True)
    monkeypatch.setattr(mirror, "auto", auto)
    monkeypatch.setattr(mirror, "cfg", SimpleNamespace(floor_3_exit=False))
    monkeypatch.setattr(mirror, "check_times", recover_if_stalled)
    monkeypatch.setattr(mirror, "retry", lambda: True)
    monkeypatch.setattr(mirror, "ImageUtils", Mock())
    monkeypatch.setattr(node_entry, "auto", auto)
    monkeypatch.setattr(node_entry, "sleep", lambda _: None)

    with pytest.raises(StopIteration):
        dungeon.run()

    dungeon.select_next_node.assert_not_called()
    assert auto.mouse_action_with_pos.call_args_list == [call(CENTER, offset=False)] * 2
    assert recover_if_stalled.call_count == int(stays_open)
