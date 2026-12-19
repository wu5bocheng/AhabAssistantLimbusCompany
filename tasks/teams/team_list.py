"""Select a Steam team using the position the list actually moved to."""

import re
from dataclasses import dataclass
from statistics import median
from time import sleep

import numpy as np


@dataclass(frozen=True)
class TeamRow:
    label: str
    x: float
    y: float


def team_label(text: str) -> str:
    text = "".join(text.casefold().split())
    if match := re.fullmatch(r"(?:teams?|tfams|teans|编队|編隊)[#＃](\d{1,2})", text):
        return f"#{int(match[1])}"
    return text


def observed_scroll(before: list[TeamRow], after: list[TeamRow], tolerance: float) -> float | None:
    """Measure vertical displacement using at least two unambiguous shared rows."""
    def unique_positions(rows):
        points = {}
        for row in rows:
            points[row.label] = row.y if row.label not in points else None
        return points

    old, new = unique_positions(before), unique_positions(after)
    shifts = [
        y - new[label] for label, y in old.items()
        if y is not None and new.get(label) is not None
    ]
    if len(shifts) < 2:
        return None
    shift = median(shifts)
    return shift if all(abs(value - shift) <= tolerance for value in shifts) else None


def reordered(before: list[TeamRow], after: list[TeamRow]) -> bool:
    shared = {row.label for row in before} & {row.label for row in after}
    old = [row.label for row in before if row.label in shared]
    new = [row.label for row in after if row.label in shared]
    return len(old) == len(new) == len(shared) and old != new


class SteamTeamList:
    MAX_REWIND_SWIPES = 20
    MAX_FORWARD_SWIPES = 39

    def __init__(self, automation, anchor, scale):
        self.auto = automation
        self.scale = scale
        x, y = anchor
        self.x = round(x - 2150 * scale)
        # The team list's narrow right edge scrolls independently of the name text.
        self.scroll_x = round(self.x + 122 * scale)
        self.first_y = y + 268 * scale
        self.row_height = 72.5 * scale
        self.area = tuple(map(round, (
            self.x - 107 * scale, self.first_y - 38 * scale,
            self.x + 135 * scale, self.first_y + 448 * scale,
        )))
        self.title_area = tuple(map(round, (
            x - 1990 * scale, y - 136 * scale,
            x - 1500 * scale, y - 78 * scale,
        )))

    def _settled_frame(self):
        previous = None
        for _ in range(6):
            frame = self.auto.take_screenshot()
            if frame is None:
                previous = None
                continue
            if not self.auto.find_element("teams/identify_assets.png", model="clam"):
                return None
            values = np.asarray(frame.crop(self.area), dtype=np.int16)
            if previous is not None and np.abs(values - previous).mean() < 1.5:
                return frame
            previous = values
            sleep(0.12)
        return None

    def _read(self, frame, area):
        from module.ocr import ocr

        crop = frame.crop(area)
        result = ocr.run(crop.resize((crop.width * 2, crop.height * 2)))
        words = sorted((
            (area[0] + sum(float(p[0]) for p in box) / 8,
             area[1] + sum(float(p[1]) for p in box) / 8,
             text)
            for text, box in zip(result.txts or (), result.boxes if result.txts else ())
        ), key=lambda value: value[1])
        grouped = []
        for word in words:
            if grouped and abs(word[1] - grouped[-1][0][1]) < 10 * self.scale:
                grouped[-1].append(word)
            else:
                grouped.append([word])
        return [
            TeamRow(team_label(" ".join(w[2] for w in sorted(line))), line[0][0], line[0][1])
            for line in grouped
        ]

    def _visible_rows(self):
        frame = self._settled_frame()
        return self._read(frame, self.area) if frame is not None else []

    def _swipe_and_read(self, y, dy):
        if self.auto.mouse_wheel_for_team_scroll(
            self.x, round(self.first_y + 178 * self.scale), 5 if dy > 0 else -5
        ):
            return self._visible_rows()
        if self.auto.mouse_swipe_for_team_scroll(self.scroll_x, round(y), dy=round(dy), duration=0.3) is False:
            return []
        return self._visible_rows()

    def _rewind(self, rows):
        stable = 0
        for _ in range(self.MAX_REWIND_SWIPES):
            start = self.first_y + 96 * self.scale
            following = self._swipe_and_read(start, 650 * self.scale)
            if not following or reordered(rows, following):
                return []
            shift = observed_scroll(rows, following, 7 * self.scale)
            stable = stable + 1 if shift is not None and abs(shift) < 5 * self.scale else 0
            rows = following
            if stable >= 2:
                return rows
        return []

    def _choose(self, row, visible):
        if not row.label or sum(item.label == row.label for item in visible) != 1:
            return False
        if self.auto.mouse_click(self.x, round(row.y)) is False:
            return False
        for _ in range(4):
            frame = self.auto.take_screenshot()
            if frame is None:
                continue
            if not self.auto.find_element("teams/identify_assets.png", model="clam"):
                return False
            titles = self._read(frame, self.title_area)
            if len(titles) == 1 and titles[0].label == row.label:
                return True
        return False

    def _clickable_rows(self, rows):
        return [row for row in rows if self.area[1] + 5 <= row.y <= self.area[3] - 5]

    def select(self, number, by_order):
        if not 1 <= number <= 40:
            return False
        rows = self._visible_rows()
        if not by_order:
            visible = self._clickable_rows(rows)
            if target := next((row for row in visible if row.label == f"#{number}"), None):
                return self._choose(target, visible)
        if len(rows) < 2:
            return False
        rows = self._rewind(rows)
        if not rows:
            return False
        # OCR gives the exact row centre on this render. The anchor provides the
        # top row when its text cannot be read.
        first = min(rows, key=lambda row: abs(row.y - self.first_y))
        origin = first.y if abs(first.y - self.first_y) < self.row_height * 0.4 else self.first_y
        target_y = origin + (number - 1) * self.row_height
        for _ in range(self.MAX_FORWARD_SWIPES + 1):
            visible = self._clickable_rows(rows)
            if by_order:
                target = next((row for row in visible if abs(row.y - target_y) < self.row_height * 0.38), None)
                if target is None and self.area[1] + 5 <= target_y <= self.area[3] - 5:
                    # An unreadable row cannot be confirmed by the selected title.
                    return False
            else:
                target = next((row for row in visible if row.label == f"#{number}"), None)
            if target is not None:
                return self._choose(target, visible)

            following = self._swipe_and_read(self.first_y + 390 * self.scale, -400 * self.scale)
            if reordered(rows, following):
                return False
            shift = observed_scroll(rows, following, 7 * self.scale)
            if shift is None or shift <= 5 * self.scale:
                return False
            target_y -= shift
            rows = following
        return False
