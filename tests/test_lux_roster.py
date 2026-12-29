from types import SimpleNamespace
from unittest.mock import Mock

from tasks.teams import lux_roster, team_formation


def test_roster_mismatch_never_clears_or_selects_portraits(monkeypatch):
    selected = Mock(return_value={1})
    mouse_click = Mock()
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(side_effect=lambda asset, **_: (1000, 100) if asset == "teams/identify_assets.png" else None), mouse_click=mouse_click,
    ))
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", selected)

    assert not lux_roster._apply_mirror_roster([1, 2], (2, 6), Mock(), 0.5)
    mouse_click.assert_not_called()


def test_confirm_click_without_clear_falls_back_in_requested_order(monkeypatch):
    positions = lux_roster._roster_grid((1000, 100), 0.5)
    click = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(side_effect=lambda asset, **_: (1000, 100) if asset == "teams/identify_assets.png" else None), mouse_click=click,
        mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "cfg", SimpleNamespace(mouse_action_interval=0))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "clean_team", Mock(return_value=True))
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(side_effect=[
        {1}, {1}, {1}, {1}, {1}, set(), {3}, {3, 2},
    ]))
    read = Mock(side_effect=[(1, 6)] * 4 + [(0, 6), (1, 6), (2, 6)])

    assert lux_roster._apply_mirror_roster([3, 2], (1, 6), read, 0.5)
    assert [c.args for c in click.call_args_list] == [positions[0], positions[2], positions[1]]


def test_multiple_selected_portraits_are_deselected_before_reselection(monkeypatch):
    positions = lux_roster._roster_grid((1000, 100), 0.5)
    click = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(side_effect=lambda asset, **_: (1000, 100) if asset == "teams/identify_assets.png" else None), mouse_click=click,
        mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "cfg", SimpleNamespace(mouse_action_interval=0))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "clean_team", Mock(return_value=False))
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(side_effect=[
        {1, 3, 4, 6, 8}, *[{1, 3, 4, 6, 8}] * 4, {3, 4, 6, 8}, {4, 6, 8}, {6, 8}, {8}, set(), {3}, {3, 6},
    ]))
    read = Mock(side_effect=[(5, 12)] * 4 + [(4, 12), (3, 12), (2, 12), (1, 12), (0, 12), (1, 12), (2, 12)])

    assert lux_roster._apply_mirror_roster([3, 6], (5, 12), read, 0.5)
    assert [c.args for c in click.call_args_list] == [positions[i - 1] for i in (1, 3, 4, 6, 8, 3, 6)]


def test_unverified_deselection_never_adds_new_portraits(monkeypatch):
    positions = lux_roster._roster_grid((1000, 100), 0.5)
    click = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(side_effect=lambda asset, **_: (1000, 100) if asset == "teams/identify_assets.png" else None), mouse_click=click,
        mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "cfg", SimpleNamespace(mouse_action_interval=0))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "clean_team", Mock(return_value=False))
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(return_value={1, 2}))
    read = Mock(return_value=(2, 6))

    assert not lux_roster._apply_mirror_roster([3], (2, 6), read, 0.5)
    assert [c.args for c in click.call_args_list] == [positions[0], positions[0]]


def test_successful_bulk_clear_skips_individual_deselection(monkeypatch):
    positions = lux_roster._roster_grid((1000, 100), 0.5)
    click = Mock(return_value=True)
    clear = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(side_effect=lambda asset, **_: (1000, 100) if asset == "teams/identify_assets.png" else None), mouse_click=click,
        mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "cfg", SimpleNamespace(mouse_action_interval=0))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "clean_team", clear)
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(side_effect=[
        {1, 4, 6}, set(), {3}, {3, 2},
    ]))
    read = Mock(side_effect=[(0, 6), (1, 6), (2, 6)])
    assert lux_roster._apply_mirror_roster([3, 2], (3, 6), read, 0.5)
    clear.assert_called_once_with(anchor=(1000, 100))
    assert [c.args for c in click.call_args_list] == [positions[2], positions[1]]


def test_modal_hidden_badges_do_not_mean_cleared_or_safe_fallback(monkeypatch):
    click = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(side_effect=lambda asset, **_: (1000, 100) if asset == "teams/identify_assets.png" else None), mouse_click=click,
        mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "clean_team", Mock(return_value=False))
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(side_effect=[
        {1, 4, 6}, *[set()] * 6,
    ]))
    assert not lux_roster._apply_mirror_roster([3], (3, 6), Mock(return_value=(3, 6)), 0.5)
    click.assert_not_called()


def test_bulk_clear_waits_for_stable_confirm_and_clicks_exact_center(monkeypatch):
    # The first frame misses the dialog; the next two positions still slide.
    click = Mock(return_value=True)
    find = Mock(side_effect=[None, (727, 507), (727, 498), (727, 496)])
    monkeypatch.setattr(team_formation, "auto", SimpleNamespace(
        find_element=find, mouse_action_with_pos=click,
        take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(team_formation, "cfg", SimpleNamespace(set_win_size=720, mouse_action_interval=0))
    monkeypatch.setattr(team_formation, "sleep", Mock())
    assert team_formation.clean_team(anchor=(1200, 177))
    assert all(c.kwargs == {"model": "normal"} for c in find.call_args_list)
    assert [(c.args, c.kwargs) for c in click.call_args_list] == [
        (((1200, 477),), {"offset": False}),
        (((727, 496),), {"offset": False}),
    ]


def test_bulk_clear_missing_confirm_is_not_success(monkeypatch):
    click = Mock(return_value=True)
    find = Mock(return_value=None)
    monkeypatch.setattr(team_formation, "auto", SimpleNamespace(
        find_element=find, mouse_action_with_pos=click,
        take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(team_formation, "cfg", SimpleNamespace(set_win_size=720, mouse_action_interval=0))
    monkeypatch.setattr(team_formation, "sleep", Mock())
    assert not team_formation.clean_team(anchor=(1200, 177))
    assert find.call_count == 6
    click.assert_called_once_with((1200, 477), offset=False)


def test_visible_confirm_prevents_individual_fallback(monkeypatch):
    click = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(return_value=(1000, 100)), mouse_click=click,
        mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "clean_team", Mock(return_value=False))
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(return_value={1, 4, 6}))
    assert not lux_roster._apply_mirror_roster([3], (3, 6), Mock(return_value=(3, 6)), 0.5)
    click.assert_not_called()



def test_selected_portrait_and_participant_counter_can_settle_on_different_frames(monkeypatch):
    positions = lux_roster._roster_grid((1000, 100), 0.5)
    click = Mock(return_value=True)
    monkeypatch.setattr(lux_roster, "auto", SimpleNamespace(
        find_element=Mock(side_effect=lambda asset, **_: (1000, 100) if asset == "teams/identify_assets.png" else None),
        mouse_click=click, mouse_to_blank=Mock(), take_screenshot=Mock(return_value=True),
    ))
    monkeypatch.setattr(lux_roster, "cfg", SimpleNamespace(mouse_action_interval=0))
    monkeypatch.setattr(lux_roster, "sleep", Mock())
    monkeypatch.setattr(lux_roster, "_selected_roster_slots", Mock(side_effect=[
        set(), set(), set(), {8}, {8}, {8},
    ]))
    # Exactly the observed failure: the first frame sees count 1 with the
    # badge not yet visible, then the badge appears while OCR misses the 1.
    read = Mock(side_effect=[(0, 6), (1, 6), None, None, (1, 6)])
    assert lux_roster._apply_mirror_roster([8], (0, 6), read, 0.5)
    click.assert_called_once_with(*positions[7])
