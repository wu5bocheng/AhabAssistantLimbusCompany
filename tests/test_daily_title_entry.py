from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from module import platform_compat

retry = import_module("tasks.base.retry")


@pytest.mark.parametrize(("width", "height", "expected"), [(1280, 720, (640, 554)), (1920, 1080, (960, 832))])
def test_x11_title_entry_targets_the_game_control_and_avoids_repeated_clicks(monkeypatch, width, height, expected):
    click, click_blank = Mock(), Mock()
    monkeypatch.setattr(retry, "IS_LINUX", True)
    monkeypatch.setattr(platform_compat, "IS_LINUX", True)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setattr(retry, "cfg", SimpleNamespace(simulator=False, win_input_type="x11_background"))
    monkeypatch.setattr(retry, "_last_title_screen_tap_time", 0)
    monkeypatch.setattr(retry, "time", SimpleNamespace(monotonic=lambda: 30))
    monkeypatch.setattr(
        retry,
        "auto",
        SimpleNamespace(
            screenshot=SimpleNamespace(width=width, height=height),
            mouse_click=click,
            mouse_click_blank=click_blank,
        ),
    )

    retry.click_title_screen_safely()
    retry.click_title_screen_safely()

    click.assert_called_once_with(*expected)
    click_blank.assert_not_called()
