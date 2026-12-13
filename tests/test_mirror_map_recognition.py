from types import SimpleNamespace

import pytest

from tasks.mirror import map_screen


@pytest.mark.parametrize(
    ("size", "legend", "settings", "bus", "expected"),
    [
        ((1280, 720), 0.786, 0.9195, 0.9133, True),  # 720p 云机地图截图
        ((1280, 720), 0.3691, 0.2152, 0.4981, False),  # 同分辨率驾驶席截图
        ((1280, 720), 0.786, 0.9195, 0.79, False),
        ((1280, 720), 0.786, 0.79, 0.9133, False),
        ((1920, 1080), 0.786, 0.9195, 0.9133, False),
        ((1920, 1080), 0.82, 0.0, 0.0, True),
    ],
)
def test_low_resolution_map_requires_concurrent_visual_markers(monkeypatch, size, legend, settings, bus, expected):
    scores = {
        map_screen.LEGEND_ASSET: legend,
        map_screen.MAP_SETTINGS_ASSET: settings,
        map_screen.CURRENT_BUS_ASSET: bus,
    }

    def find_element(target, threshold=0.8, **kwargs):
        return (1, 1) if scores[target] >= threshold else None

    monkeypatch.setattr(
        map_screen, "auto", SimpleNamespace(screenshot=SimpleNamespace(size=size), find_element=find_element)
    )

    assert map_screen.is_mirror_map() is expected
