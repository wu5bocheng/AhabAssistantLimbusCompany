"""Read the game lobby's three Weekly Bonuses cells, never the projection cap."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo
import re


@dataclass(frozen=True)
class WeeklyLobby:
    remaining: int
    active: bool
    hard: bool | None
    resume_visible: bool = False


def week_key(now=None):
    kst = ZoneInfo("Asia/Seoul")
    now = datetime.now(kst) if now is None else now.astimezone(kst)
    shifted = now - timedelta(hours=6)
    return (shifted.date() - timedelta(days=(shifted.weekday() - 3) % 7)).isoformat()


def read_weekly_lobby(image, words, *, resume_visible=False):
    """OCR anchors the lobby, then the three bar interiors are sampled.

    Coordinates are calibrated from the 1280x720 English game lobby. A missing
    anchor, changed aspect ratio, or ambiguous cell returns None, never zero.
    """
    w, h = image.size
    if abs(w / h - 16 / 9) > .025:
        return None
    def norm(s):
        return re.sub(r"[^a-z0-9]", "", s.casefold())
    def region(x1, y1, x2, y2):
        return image.convert("L").crop(tuple(round(v * scale) for v, scale in
            zip((x1, y1, x2, y2), (w/1280, h/720, w/1280, h/720))))
    anchors = []
    status = []
    for word, box in words:
        x = sum(p[0] for p in box) / len(box) * 1280 / w
        y = sum(p[1] for p in box) / len(box) * 720 / h
        if 905 < x < 1045 and 245 < y < 280:
            anchors.append(norm(word))
        if 895 < x < 1215 and 125 < y < 225:
            status.append(word)
    if "weeklybonuses" not in anchors:
        return None
    # Projection title is a second layout guard; fuzzy only for the OCR's
    # known Projection/Projeetion spelling, never for the Weekly Bonuses label.
    if not any("weeklypro" in norm(word) and "cap" in norm(word)
               and 1040 < sum(p[0] for p in box)/len(box)*1280/w < 1210
               and 245 < sum(p[1] for p in box)/len(box)*720/h < 280
               for word, box in words):
        return None
    cells = []
    for x in (937, 975, 1012):
        pixels = list(region(x-8, 287, x+8, 295).getdata())
        high = sum(p >= 150 for p in pixels) / len(pixels)
        low = sum(p <= 90 for p in pixels) / len(pixels)
        # A dark patch alone is not a depleted cell. Require its panel outline
        # to be brighter than the surrounding background before trusting zero.
        border = median(region(x-8, 299, x+8, 301).getdata())
        outside = median(region(x-8, 273, x+8, 277).getdata())
        if high >= .9 and median(pixels) >= 170:
            cells.append(True)
        elif low >= .9 and border >= outside + 8:
            cells.append(False)
        else:
            return None
    status = " ".join(status)
    hard = (True if re.search(r"\[\s*HARD\s*\]", status, re.I)
            else False if re.search(r"\[\s*NORMAL\s*\]", status, re.I) else None)
    # "Exploring:" is a static label, including in an idle lobby. A floor,
    # explicit difficulty tag or Resume control is positive evidence of a
    # saved run. Do not carry the previous hard flag into a new dungeon just
    # because the static label remains after claiming all three bonuses.
    active = bool(resume_visible or hard is not None or re.search(
        r"\bF\s*\d+\b|\bfloor\s*\d+\b", status, re.I))
    return WeeklyLobby(sum(cells), active, hard, bool(resume_visible))


def choose_live_difficulty(lobby, previous_hard, *, weekly_only=False, after_clear=False):
    """None means skip; True hard; False normal. A verified clear starts a new run."""
    if weekly_only and lobby.remaining == 0:
        return None
    # After a successful round, an unlabelled stale Exploring field cannot
    # override the live remaining bonus. An explicit resumed difficulty still
    # takes priority over a new-round selection.
    if lobby.active and not (after_clear and lobby.hard is None and not lobby.resume_visible):
        if weekly_only and lobby.hard is not True:
            return None
        return bool(previous_hard) if lobby.hard is None else lobby.hard
    return lobby.remaining > 0
