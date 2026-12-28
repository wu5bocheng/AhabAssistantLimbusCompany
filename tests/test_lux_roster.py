from types import SimpleNamespace
from unittest.mock import Mock

from tasks.teams import lux_roster


def test_roster_mismatch_never_clears_or_selects_portraits(monkeypatch):
    selected = Mock(return_value={1})
    mouse_click = Mock()
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(return_value=(1000, 100)), mouse_click=mouse_click,
    ))
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", selected)
    clean = Mock()
    monkeypatch.setattr(lux_roster, "clean_team", clean)

    assert not lux_roster._apply_mirror_roster([1, 2], (2, 6), Mock(), 0.5)
    clean.assert_not_called()
    mouse_click.assert_not_called()


def test_roster_additions_follow_requested_order(monkeypatch):
    positions = lux_roster._roster_grid((1000, 100), 0.5)
    click = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(return_value=(1000, 100)), mouse_click=click,
        mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "cfg", SimpleNamespace(mouse_action_interval=0))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(side_effect=[
        {1}, set(), {3}, {3, 2},
    ]))
    clean = Mock()
    monkeypatch.setattr(lux_roster, "clean_team", clean)
    read = Mock(side_effect=[(0, 6), (1, 6), (2, 6)])

    assert lux_roster._apply_mirror_roster([3, 2], (1, 6), read, 0.5)
    clean.assert_called_once()
    assert [c.args for c in click.call_args_list] == [positions[2], positions[1]]
