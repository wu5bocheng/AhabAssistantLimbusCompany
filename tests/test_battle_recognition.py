from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from PIL import Image

from tasks.battle.battle import Battle
from utils.image_utils import ImageUtils
from utils.utils import find_skill3

battle_module = import_module("tasks.battle.battle")


def test_720p_turn_label_survives_half_pixel_alignment(monkeypatch):
    template_path = Path(__file__).resolve().parents[1] / "assets/images/default/share/battle/turn_assets.png"
    with Image.open(template_path) as asset:
        source = np.asarray(asset.convert("L"))
    downsample = cv2.resize(source, (1280, 720), interpolation=cv2.INTER_AREA)
    bbox = ImageUtils.get_bbox(downsample)
    template = ImageUtils.crop(downsample, bbox)
    auto = SimpleNamespace(screenshot=None)

    def find_element(_, threshold, **kwargs):
        center, score = ImageUtils.match_template(np.asarray(auto.screenshot), template, bbox)
        return center if score >= threshold else None

    def show_shifted_source(dx, dy):
        matrix = np.float32([[1, 0, dx], [0, 1, dy]])
        shifted = cv2.warpAffine(source, matrix, (2560, 1440), flags=cv2.INTER_NEAREST)
        frame = cv2.resize(shifted, (1280, 720), interpolation=cv2.INTER_AREA)
        auto.screenshot = Image.fromarray(frame)

    auto.find_element = find_element
    monkeypatch.setattr(battle_module, "auto", auto)
    monkeypatch.setattr(ImageUtils, "load_image", lambda *_args, **_kwargs: source)
    battle = Battle()

    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1), (-1, -1)):
        show_shifted_source(dx, dy)
        assert battle.has_turn_template(), (dx, dy)

    show_shifted_source(301, 1)
    assert not battle.has_turn_template()
    auto.screenshot = Image.new("L", (1280, 720))
    assert not battle.has_turn_template()


@pytest.mark.parametrize("scale", [0.5, 0.75, 1.0])
def test_thin_skill_three_markers_keep_the_same_slots(scale):
    color = (0, 0, 254)
    strip = np.full((16, 480, 3), 20, dtype=np.uint8)
    for center in (80, 224, 368):
        strip[4:8, center - 4 : center + 4] = (9, 9, 149)
    frame = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    found = sorted(point[0] for point in find_skill3(frame, color, scale=scale))

    assert found == pytest.approx([80 * scale, 224 * scale, 368 * scale], abs=1)
    assert find_skill3(np.full_like(frame, 20), color, scale=scale) == []


def test_a_template_hit_after_many_misses_does_not_depend_on_ocr(monkeypatch):
    finder = Mock(side_effect=lambda target, **kwargs: (100, 200) if target.endswith("win_rate_assets.png") else None)
    monkeypatch.setattr(battle_module, "auto", SimpleNamespace(find_element=finder))
    read_text = Mock(return_value="")
    monkeypatch.setattr(Battle, "_read_turn_text", read_text)

    assert Battle()._is_turn_ready(13)
    read_text.assert_not_called()


def test_successful_key_submit_does_not_click_the_pre_submit_frame(monkeypatch):
    frame_updated = False

    def take_screenshot():
        nonlocal frame_updated
        frame_updated = True
        return Image.new("L", (1280, 720))

    def find_element(target, **kwargs):
        if target.endswith("pause_assets.png") and frame_updated:
            return (1120, 200)
        if target.endswith("win_rate_card.png") and not frame_updated:
            return (1120, 600)
        return None

    mouse_click = Mock()
    key_press = Mock()
    fake_auto = SimpleNamespace(
        mouse_click_blank=Mock(), take_screenshot=take_screenshot, find_element=find_element,
        mouse_click=mouse_click, click_element=Mock(), key_press=key_press,
    )
    monkeypatch.setattr(battle_module, "auto", fake_auto)
    monkeypatch.setattr(battle_module, "sleep", lambda _: None)
    battle = Battle()
    battle.mouse_click_rate = True

    battle._battle_operation(first_turn=False, defense_first_round=False, avoid_skill_3=False)

    assert [call.args for call in key_press.call_args_list] == [("p",), ("enter",)]
    assert frame_updated and not battle.mouse_click_rate
    mouse_click.assert_not_called()
    fake_auto.click_element.assert_not_called()
