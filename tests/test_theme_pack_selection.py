from types import SimpleNamespace

from tasks.mirror import select_theme_pack

CARD = (1005, 225)


def _setup(monkeypatch, pages):
    now = 0
    gestures = []

    def sleep(seconds):
        nonlocal now
        now += seconds

    def drag(x, y, *, retry):
        gestures.append(((x, y), retry))
        return True

    def find(target, **kwargs):
        page = pages[len(gestures) - 1]
        if target == select_theme_pack._PACK_FEATURES and page == "pack":
            return [(380, 220), CARD]
        if target == select_theme_pack._PACK_MARKER:
            return page == "pack"
        return page == "map" and target.endswith("legend_assets.png")

    monkeypatch.setattr(select_theme_pack, "cfg", SimpleNamespace(set_win_size=720))
    monkeypatch.setattr(select_theme_pack, "monotonic", lambda: now)
    monkeypatch.setattr(select_theme_pack, "sleep", sleep)
    monkeypatch.setattr(select_theme_pack, "auto", SimpleNamespace(
        find_element=find, mouse_drag_for_selection=drag, take_screenshot=lambda **kwargs: object(),
    ))
    return gestures


def test_retries_only_after_confirming_that_the_original_card_remains(monkeypatch):
    gestures = _setup(monkeypatch, ["pack", "map"])
    assert select_theme_pack._drag_select_pack(CARD, timeout=1, interval=0.2)
    assert gestures == [(CARD, False), (CARD, True)]


def test_unknown_transition_never_triggers_another_drag(monkeypatch):
    gestures = _setup(monkeypatch, ["unknown"])
    assert not select_theme_pack._drag_select_pack(CARD, timeout=1, interval=0.2)
    assert gestures == [(CARD, False)]
