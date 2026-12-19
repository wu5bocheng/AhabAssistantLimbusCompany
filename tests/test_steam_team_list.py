from unittest.mock import Mock

from tasks.teams.team_list import SteamTeamList, TeamRow, observed_scroll, reordered, team_label


def rows(start, offset=0):
    return [TeamRow(f"#{number}", 128, 311 + (number - start) * 36.25 + offset)
            for number in range(start, start + 7)]


def test_uses_observed_two_row_drag_instead_of_assuming_five(monkeypatch):
    selector = SteamTeamList(Mock(), (1200, 177), 0.5)
    monkeypatch.setattr(selector, "_visible_rows", lambda: rows(1))
    monkeypatch.setattr(selector, "_rewind", lambda current: current)
    dragged = iter((rows(3), rows(5), rows(7)))
    monkeypatch.setattr(selector, "_swipe_and_read", lambda y, dy: next(dragged))
    choose = Mock(return_value=True)
    monkeypatch.setattr(selector, "_choose", choose)

    assert selector.select(12, by_order=True)
    assert choose.call_args.args[0].label == "#12"
    assert choose.call_args.args[0].y == 492.25


def test_header_must_match_row_label_after_click(monkeypatch):
    auto = Mock()
    selector = SteamTeamList(auto, (1200, 177), 0.5)
    monkeypatch.setattr(selector, "_read", lambda frame, area: rows(30)[:1])
    roster = rows(1)

    assert not selector._choose(roster[2], roster)
    auto.mouse_click.assert_called_once_with(125, 384)


def test_translation_survives_renamed_slots_but_rejects_ambiguous_movement():
    before = [TeamRow("alpha", 130, 347), TeamRow("beta", 130, 383), TeamRow("gamma", 130, 420)]
    after = [TeamRow("beta", 130, 311), TeamRow("gamma", 130, 348)]
    assert observed_scroll(before, after, 4) == 72
    assert observed_scroll(before, after + [TeamRow("beta", 130, 420)], 4) is None
    assert team_label("TEAMS #3") != team_label("TEAMS #30")


def test_reordering_is_not_reported_as_a_scroll():
    before = rows(1)
    after = [before[0], before[3], *before[1:3], *before[4:]]
    assert reordered(before, after)
    assert not reordered(before, rows(3))


def test_name_mode_uses_visible_exact_match_without_resetting_list(monkeypatch):
    selector = SteamTeamList(Mock(), (1200, 177), 0.5)
    visible = [TeamRow("#30", 128, 311), TeamRow("#3", 128, 348)]
    monkeypatch.setattr(selector, "_visible_rows", lambda: visible)
    rewind = Mock()
    choose = Mock(return_value=True)
    monkeypatch.setattr(selector, "_rewind", rewind)
    monkeypatch.setattr(selector, "_choose", choose)

    assert selector.select(3, by_order=False)
    choose.assert_called_once_with(visible[1], visible)
    rewind.assert_not_called()


def test_prefers_wheel_and_uses_edge_drag_only_if_wheel_cannot_target_window(monkeypatch):
    auto = Mock()
    selector = SteamTeamList(auto, (1200, 177), 0.5)
    seen = rows(3)
    monkeypatch.setattr(selector, "_visible_rows", lambda: seen)

    auto.mouse_wheel_for_team_scroll.return_value = True
    assert selector._swipe_and_read(506, -200) == seen
    auto.mouse_wheel_for_team_scroll.assert_called_once_with(125, 400, -5)
    auto.mouse_swipe_for_team_scroll.assert_not_called()

    auto.mouse_wheel_for_team_scroll.return_value = False
    assert selector._swipe_and_read(506, -200) == seen
    auto.mouse_swipe_for_team_scroll.assert_called_once_with(186, 506, dy=-200, duration=0.3)
