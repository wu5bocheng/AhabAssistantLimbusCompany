"""Read the game home HUD. The parser never opens menus or sends input."""
import re
import unicodedata
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wallet_report import BALANCES

ANCHOR = Path("assets/images/default/share/home/enkephalin_box_assets.png")
# Crops relative to the existing Enkephalin Box icon, in its 1440p source units.
FIELDS = {
    "boxes": (80, 4, 184, 54),
    "modules": (244, 4, 355, 54),
    "enkephalin": (92, 65, 263, 122),
    "lunacy": (440, 54, 600, 121),
}


def parse_number(field, text):
    value = "".join(unicodedata.normalize("NFKC", text).split())
    if field == "enkephalin":
        match = re.fullmatch(r"([0-9]{1,5})/([0-9]{1,4})", value)
        if match and int(match[2]) > 0:
            return int(match[1]), int(match[2])
        return None
    if re.fullmatch(r"(?:[0-9]{1,8}|[0-9]{1,3}(?:,[0-9]{3}){1,2})", value):
        return int(value.replace(",", ""))
    return None


def agreed_samples(first, second):
    """Return only values read consistently in both frames."""
    return {k: first[k] for k in BALANCES if k in first and k in second and first[k] == second[k]}


def _tight_crop(gray, cutoff):
    mask = (gray >= cutoff).astype(np.uint8) * 255
    h, w = mask.shape
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    keep = np.zeros_like(mask)
    for idx, (_, _, dw, dh, area) in enumerate(stats[1:], 1):
        if area >= 3 and dh >= max(3, round(h * 0.22)) and dw <= w * 0.55:
            keep[labels == idx] = 255
    x, y, w, h = cv2.boundingRect(keep)
    if not w or not h:
        return None
    return keep[y:y+h, x:x+w], gray[y:y+h, x:x+w]


def _adaptive_digit_variants(gray, cutoff):
    """Extract dim HUD glyphs without requiring an absolute brightness."""
    mask = (gray > cutoff).astype(np.uint8) * 255
    h, w = mask.shape
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    keep = np.zeros_like(mask)
    for idx, (_, _, dw, dh, area) in enumerate(stats[1:], 1):
        if area >= max(3, round(h * .2)) and h * .25 <= dh <= h * .9 and dw <= w * .8:
            keep[labels == idx] = 255
    x, y, bw, bh = cv2.boundingRect(keep)
    if not bw or not bh:
        return ()
    # Binary and contrast-normalized samples retain both sharp and antialiased strokes.
    return (keep[y:y+bh, x:x+bw],
            cv2.normalize(gray[y:y+bh, x:x+bw], None, 0, 255, cv2.NORM_MINMAX))


class HudReader:
    def __init__(self, recognition_engine, anchor_path=ANCHOR):
        with Image.open(anchor_path) as image:
            asset = image.convert("RGB")
            self.h = asset.height
            self.anchor = cv2.cvtColor(np.asarray(asset.crop(asset.getbbox())), cv2.COLOR_RGB2GRAY)
        self.engine = recognition_engine

    def locate(self, frame):
        height, width = frame.shape[:2]
        if height < 480 or not 1.68 <= width / height <= 1.88:
            return None
        scale = height / self.h
        cropped = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
        left, top = int(width * .18), int(height * .78)
        area = cropped[top:, left:int(width * .43)]
        tpl = cv2.resize(self.anchor, (round(self.anchor.shape[1] * scale), round(self.anchor.shape[0] * scale)),
                         interpolation=cv2.INTER_AREA)
        if any(a < b for a, b in zip(area.shape, tpl.shape)):
            return None
        _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))
        if score >= .86:
            return left + dx, top + dy, scale
        return None

    def _recognize_dim_digits(self, field, gray):
        threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        cutoffs = sorted({max(1, round(threshold * scale)) for scale in (.8, 1, 1.2)})
        votes = Counter()
        for cutoff in cutoffs:
            candidates = set()
            for im in _adaptive_digit_variants(gray, cutoff):
                enlarged = cv2.resize(im, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
                padded = cv2.copyMakeBorder(enlarged, 8, 8, 16, 16, cv2.BORDER_CONSTANT, value=0)
                result = self.engine(padded, use_det=False, use_cls=False, use_rec=True)
                texts, scores = getattr(result, "txts", None), getattr(result, "scores", None)
                if not texts or scores is None or not len(scores) or float(scores[0]) < .65:
                    continue
                value = parse_number(field, texts[0])
                if value is not None:
                    candidates.add(value)
            if len(candidates) == 1:
                votes[next(iter(candidates))] += 1
        ranked = votes.most_common(2)
        return ranked[0][0] if ranked and ranked[0][1] >= 2 and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]) else None

    def _recognize(self, field, raw):
        gray = cv2.cvtColor(raw, cv2.COLOR_RGB2GRAY)
        if field in ("boxes", "modules"):
            val = self._recognize_dim_digits(field, gray)
            if val is not None:
                return val
        if field == "lunacy":
            gray = np.maximum(0, raw[:, :, 0].astype(np.int16) - raw[:, :, 1].astype(np.int16)).astype(np.uint8)
        elif field == "enkephalin":
            # Red retains the darker orange maximum and slash on the home bar.
            gray = raw[:, :, 0]
        variants = [gray]
        for c in {"boxes": (110, 150, 185), "modules": (110, 150),
                  "enkephalin": (71, 94, 116), "lunacy": (38, 85)}[field]:
            tight = _tight_crop(gray, c)
            if tight:
                variants.extend(tight)
        votes = Counter()
        for im in variants:
            enlarged = cv2.resize(im, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            padded = cv2.copyMakeBorder(enlarged, 4, 4, 6, 6, cv2.BORDER_CONSTANT, value=0)
            result = self.engine(padded, use_det=False, use_cls=False, use_rec=True)
            text = getattr(result, "txts", None)
            confidence = getattr(result, "scores", None)
            if not text or confidence is None or not len(confidence) or float(confidence[0]) < (.50 if field == "boxes" else .62):
                continue
            parsed = parse_number(field, text[0])
            if parsed is not None:
                votes[parsed] += 1
        ranked = votes.most_common(2)
        return ranked[0][0] if ranked and ranked[0][1] >= 2 and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]) else None

    def read(self, image):
        frame = np.asarray(image.convert("RGB"))
        anchor = self.locate(frame)
        if anchor is None:
            return {}
        x, y, s = anchor
        values = {}
        for key, (left, top, right, bottom) in FIELDS.items():
            x0, y0, x1, y1 = round(x + left*s), round(y + top*s), round(x + right*s), round(y + bottom*s)
            if not (0 <= x0 < x1 <= frame.shape[1] and 0 <= y0 < y1 <= frame.shape[0]):
                continue
            val = self._recognize(key, frame[y0:y1, x0:x1])
            if key == "enkephalin" and val is not None:
                values[key], values["enkephalin_cap"] = val
            elif val is not None:
                values[key] = val
        return values if len(values.keys() - {"enkephalin_cap"}) >= 2 else {}

