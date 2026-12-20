from collections.abc import Callable
from difflib import get_close_matches
from time import sleep, time

import cv2
import numpy as np
from PIL import Image

from module.automation import auto
from module.logger import log
from module.my_error.my_error import cannotOperateGameError
from module.ocr import ocr
from tasks.base.retry import get_task_stall_timeout

_CHECK_ASSET = "event/perform_the_check_feature_assets.png"
_LEVELS = ("veryhigh", "high", "normal", "low", "verylow")
_LEVEL_ASSETS = ("very_high", "high", "normal", "low", "very_low")
_ZH_LEVELS = {"极高": 0, "極高": 0, "高": 1, "一般": 2, "普通": 2, "低": 3, "极低": 4, "極低": 4}
_CLICK_SETTLE = 0.75

Point = tuple[int, int]


def is_sinner_check() -> bool:
    # The empty portrait on the right is visible even when Skip is disabled.
    return bool(auto.find_element(_CHECK_ASSET, model="clam"))


def _visible_portraits(frame: Image.Image) -> list[Point]:
    gray = np.asarray(frame)
    scale = frame.height / 1440
    y = round(1310 * scale)
    dx, dy = max(1, round(32 * scale)), max(1, round(24 * scale))
    slots = []
    for i in range(12):
        x = round((150 + 140 * i) * scale)
        if x + dx >= frame.width:
            break
        # Measure inside the portrait, away from the decorations around the row.
        portrait = gray[y - dy : y + dy, x - dx : x + dx]
        if portrait.size and np.mean(portrait >= 32) >= 0.45:
            slots.append((x, y))
    return slots


def _level_rank(text: str) -> int | None:
    label = "".join(c for c in text.casefold() if c.isalnum())
    if label in _ZH_LEVELS:
        return _ZH_LEVELS[label]
    matches = get_close_matches(label, _LEVELS, n=1, cutoff=0.74)
    return _LEVELS.index(matches[0]) if matches else None


def _ocr_preferred_portrait(gray: Image.Image, slots: list[Point]) -> Point | None:
    scale = gray.height / 1440
    top, bottom = round(1210 * scale), round(1268 * scale)
    # Give each label its own OCR row. At 720p adjacent "Very High" labels
    # otherwise get joined into one box and cannot be mapped back to a portrait.
    batch = Image.new("L", (160, 72 * len(slots)))
    for i, (x, _) in enumerate(slots):
        label = gray.crop((x - round(66 * scale), top, x + round(74 * scale), bottom))
        batch.paste(label.resize((140, 58), Image.Resampling.BICUBIC), (10, i * 72 + 7))
    result = ocr.run(batch)
    if result.txts is None or result.boxes is None:
        return None
    ranked = []
    for text, box in zip(result.txts, result.boxes):
        i = int(np.mean(box, axis=0)[1] // 72)
        rank = _level_rank(text)
        if rank is not None and 0 <= i < len(slots):
            ranked.append((rank, i))
    return slots[min(ranked)[1]] if ranked else None


def _preferred_portrait(color: Image.Image, gray: Image.Image, slots: list[Point]) -> Point | None:
    scale = gray.height / 1440
    left = max(0, slots[0][0] - round(70 * scale))
    right = min(gray.width, slots[-1][0] + round(74 * scale))
    top, bottom = round(1210 * scale), round(1268 * scale)
    crop = (left, top, right, bottom)
    rgb = np.array(color.convert("RGB"))
    region = rgb[top:bottom, left:right]
    hsv = cv2.cvtColor(region, cv2.COLOR_RGB2HSV)
    # Very Low can look like Very High in grayscale. Mask red for positive ranks.
    region[((hsv[:, :, 0] <= 4) | (hsv[:, :, 0] >= 175)) & (hsv[:, :, 1] >= 90)] = 0
    auto.screenshot = Image.fromarray(rgb).convert("L")
    try:
        for rank, asset in enumerate(_LEVEL_ASSETS):
            if rank == 3:
                auto.screenshot = gray
            pos = auto.find_element(f"event/{asset}.png", threshold=0.74, my_crop=crop)
            if pos is not None:
                x = left + pos[0]
                nearest = min(slots, key=lambda slot: abs(slot[0] - x))
                if abs(nearest[0] - x) <= round(70 * scale):
                    return nearest
    finally:
        auto.screenshot = gray
    return _ocr_preferred_portrait(gray, slots)


def select_sinner_for_check(keep_running: Callable[[], bool] | None = None) -> bool:
    """Own the selection modal until a fresh frame shows that it has changed."""
    if not is_sinner_check():
        return False
    started = time()
    timeout = get_task_stall_timeout()
    slots: list[Point] = []
    tried: set[Point] = set()
    preferred = None
    while keep_running is None or keep_running():
        started = max(started, auto.get_restore_time() or 0)
        if time() - started >= timeout:
            raise cannotOperateGameError(f"事件判定在 {timeout} 秒内未完成角色选择")
        color = auto.take_screenshot(gray=False)
        if color is None:
            sleep(0.25)
            continue
        gray = color.convert("L")
        auto.screenshot = gray
        if not is_sinner_check():
            return True
        visible = _visible_portraits(gray)
        if not visible:
            sleep(0.25)
            continue
        if visible != slots:
            slots = visible
            tried.clear()
            preferred = _preferred_portrait(color, gray, slots)
        if len(tried) == len(slots):
            tried.clear()
        target = preferred if preferred is not None and preferred not in tried else next(p for p in slots if p not in tried)
        log.debug(f"事件判定：点击{'识别到成功率的' if target == preferred else '可见的'}角色头像 {target}")
        auto.mouse_action_with_pos(target, offset=False)
        tried.add(target)
        # Do not let generic battle inputs cancel the selection on the old frame.
        sleep(_CLICK_SETTLE)
    return True
