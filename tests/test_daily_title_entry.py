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



def test_level_cap_redesigned_confirm_uses_title_and_button_ocr(monkeypatch):
    click = Mock(return_value=True)
    find = Mock(side_effect=[None, (315, 641)])
    confirm = Mock(return_value=(200, 36))
    monkeypatch.setattr(retry, "auto", SimpleNamespace(
        screenshot=SimpleNamespace(size=(1280, 720)),
        find_element=find,
        get_text_from_screenshot=Mock(return_value=["Identity Max Lv. Expanded"]),
        find_text_element=confirm,
        mouse_click=click,
    ))
    monkeypatch.setattr(retry, "sleep", lambda _: None)
    assert retry.dismiss_level_cap_popup() is True
    confirm.assert_called_once_with("Confirm", my_crop=(448, 504, 832, 576))
    click.assert_called_once_with(648, 540)


def test_level_cap_does_not_click_unrelated_confirm(monkeypatch):
    click = Mock()
    confirm = Mock()
    monkeypatch.setattr(retry, "auto", SimpleNamespace(
        screenshot=SimpleNamespace(size=(1280, 720)),
        find_element=Mock(side_effect=[None, (315, 641)]),
        get_text_from_screenshot=Mock(return_value=["Charge Enkephalin"]),
        find_text_element=confirm,
        mouse_click=click,
    ))
    assert retry.dismiss_level_cap_popup() is False
    confirm.assert_not_called()
    click.assert_not_called()


def test_level_cap_does_not_click_home_when_confirm_label_is_missing(monkeypatch):
    click = Mock()
    monkeypatch.setattr(retry, "auto", SimpleNamespace(
        screenshot=SimpleNamespace(size=(1280, 720)),
        find_element=Mock(side_effect=[None, (315, 641)]),
        get_text_from_screenshot=Mock(return_value=["Identity Max Lv. Expanded"]),
        find_text_element=Mock(return_value=False),
        mouse_click=click,
    ))
    assert retry.dismiss_level_cap_popup() is True
    click.assert_not_called()


def test_level_cap_recorded_ocr_typo_uses_fixed_confirm(monkeypatch):
    click = Mock()
    monkeypatch.setattr(retry, "auto", SimpleNamespace(
        screenshot=SimpleNamespace(size=(1280, 720)),
        find_element=Mock(side_effect=[None, (315, 641)]),
        get_text_from_screenshot=Mock(return_value=["60-65", "Identity max Lu.Expanded"]),
        find_text_element=Mock(return_value=False),  # RapidOCR returned Contirm.
        mouse_click=click,
    ))
    monkeypatch.setattr(retry, "sleep", lambda _: None)
    assert retry.dismiss_level_cap_popup() is True
    click.assert_called_once_with(640, 540)
