"""Experimental reader for the left-hand currency stash in a game screenshot."""

import math
from time import perf_counter

from .conquerors import BLOODVIALS, verify_vial
from .fragments import _stack
from .reader import GEM_IDS, Reader, _bgr, _gem_match, open_frame
from .special import _MIN_COUNTER_HEIGHT, _slot_layout
from vendor.truediv.roman import read_level
import cv2
import numpy as np
from PIL import Image


# The currency panel is anchored to the left edge. Measurements in the
# reference coordinate system scale with the client height, not its width.
_HEIGHT = 1440
_WIDTH = 886
_MISSING = (
    "Could not locate the currency stash. Open the currency tab on the left, "
    "move the cursor away and capture the entire game window at its original size."
)

# x and y denote slot centers. The slot identity is an additional check on
# the art match. Never assign an item by position alone. None denotes a
# flexible slot or one whose contents have not yet been verified.
_SLOTS = (
    (85, 287, "transmute"), (166, 287, "greater-orb-of-transmutation"),
    (247, 287, "perfect-orb-of-transmutation"),
    (85, 376, "aug"), (166, 376, "greater-orb-of-augmentation"),
    (247, 376, "perfect-orb-of-augmentation"),
    (85, 466, "regal"), (166, 466, "greater-regal-orb"), (247, 466, "perfect-regal-orb"),
    (85, 556, "exalted"), (166, 556, "greater-exalted-orb"), (247, 556, "perfect-exalted-orb"),
    (85, 646, "chaos"), (166, 646, "greater-chaos-orb"), (247, 646, "perfect-chaos-orb"),
    (355, 287, "alch"), (445, 287, "vaal"), (534, 287, "annul"),
    (355, 376, "chance"), (445, 376, "fracturing-orb"), (534, 376, "divine"),
    (642, 287, "lesser-jewellers-orb"), (723, 287, "greater-jewellers-orb"),
    (804, 287, "perfect-jewellers-orb"), (805, 376, "artificers"),
    (625, 493, "etcher"), (715, 493, "scrap"), (804, 493, "whetstone"),
    (715, 583, "bauble"), (804, 583, "gcp"), (805, 700, "wisdom"),
    (310, 817, None), (400, 817, None), (490, 817, "chance-shard"), (580, 817, None),
    (400, 467, None), (489, 467, None),
    *((x, y, None) for y in (917, 998) for x in (202, 283, 364, 445, 526, 606, 688)),
)


def _rect(left, top, width, height, scale):
    x, y = round(left * scale), round(top * scale)
    return {
        "left": x, "top": y,
        "width": round((left + width) * scale) - x,
        "height": round((top + height) * scale) - y,
    }


def _panel(raw):
    with open_frame(raw) as img:
        w, h = img.size
        if h < 720 or w < h:
            raise ValueError(_MISSING)
        scale = h / _HEIGHT
        panel = _bgr(img.crop((0, 0, round(_WIDTH * scale), h)))
    if h != _HEIGHT:
        method = cv2.INTER_AREA if h > _HEIGHT else cv2.INTER_LINEAR
        panel = cv2.resize(panel, (_WIDTH, _HEIGHT), interpolation=method)
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    offset, rims = _slot_layout(gray, [(x, y, 36) for x, y, _ in _SLOTS], _MISSING, contrast=25)
    return panel, w, h, offset, rims


def _counter(engine, tile, scale):
    """Cross-check a normal read against isolated light digits on a dark field.

    The stash can show a four-digit total over the icon. TrueDiv's special
    treatment of Exalted Orbs assumes the smaller inventory stack limit.
    """
    count = engine.read_quantity(tile, exalted=False)
    if count is None or scale < 0.70:
        return None
    gray = tile.min(axis=2)
    neutral = np.ptp(tile, axis=2) < 55
    isolated = np.zeros_like(tile)
    for threshold in ((140, 175) if scale >= 1 else (110, 140)):
        mask = neutral & (gray >= threshold)
        mask[23:] = False
        mask[:, 59:] = False
        isolated.fill(0)
        isolated[mask] = 255
        if engine.read_quantity(isolated, exalted=False) != count:
            return None
    return int(count)


def read_currency(reader: Reader, raw: bytes | Image.Image) -> dict:
    """Return one offline currency snapshot with original-image slot rectangles.

    row and col are stable, zero-based indices for the ledger. The slots
    here are irregular, so use each item's rect to draw its crop.
    """
    start = perf_counter()
    items = []
    with reader._lock:
        panel, w, h, offset, rims = _panel(raw)
        scale = h / _HEIGHT
        engine = reader._reader
        for index, (x, base, expected) in enumerate(_SLOTS):
            y = base + offset
            tile = panel[y - 35:y + 35, x - 35:x + 35]
            # Empty slots may show a dark, ghosted icon. Occupied slots
            # display a light counter even when there is just one item.
            corner = tile[3:24, 2:59]
            ink = (corner.min(axis=2) >= 170) & (np.ptp(corner, axis=2) < 60)
            has_counter = np.count_nonzero(ink) >= 5
            if rims[index] and not has_counter and tile[3:-3, 3:-3].max() < 130:
                continue
            item, score, _ = engine._read_occupied_cell(tile, False)
            flex = index - (len(_SLOTS) - 14)
            if flex >= 0 and (item is None or item.id in GEM_IDS):
                # The counter and level can obscure too much of a gem for
                # a full icon match. Require both the upper art and XX.
                level = read_level(tile, strict=True, intact=True)
                gem, confidence = _gem_match(reader, tile) if level else (None, None)
                if gem is not None and level == 20:
                    item, score = gem, confidence
                elif item is not None or gem is not None:
                    continue
            elif flex >= 0 and item is not None and item.id in BLOODVIALS:
                vial, confidence = verify_vial(engine, tile)
                if vial is not None:
                    item, score = vial, confidence
            confident = (
                rims[index] and has_counter and item is not None
                and (expected is None or item.id == expected)
                and score >= (0.90 if expected is None else 0.83)
            )
            # The last two rows accept arbitrary items. We can often read
            # the count even if the art is absent from the local catalogue.
            read_count = confident or (flex >= 0 and rims[index] and has_counter)
            quantity = _counter(engine, tile, scale) if read_count else None
            if (quantity is None and confident and expected and score >= .90
                    and _MIN_COUNTER_HEIGHT <= h < _HEIGHT):
                # Thin strokes on scaled fixed slots can disappear under the
                # standard masks. Require the raw digits and two lighter masks.
                retry = _stack(engine, tile, h, require_agreement=True)
                if retry is not None and 1 < retry <= 9999:
                    quantity = retry
            if flex >= 0 and confident and quantity is None and h < _HEIGHT:
                # Downsampling can erase thin strokes. Retry short counts
                # with contrast-adjusted masks. Split strokes can add a
                # spurious third digit, so keep longer disagreements pending.
                retry = _stack(engine, tile, h)
                if retry is not None and 0 < retry < 100:
                    quantity = retry
            fallback = reader._catalog.get(expected) if expected is not None else None
            label = fallback.name if fallback else "Unknown"
            row, col = divmod(index, 12)
            items.append({
                "row": row, "col": col,
                "id": item.id if confident else None,
                "name": item.name if confident else label,
                "quantity": quantity,
                "confidence": round(float(score), 4) if math.isfinite(score) else None,
                "pending": not confident or quantity is None,
                "rect": _rect(x - 35, y - 35, 70, 70, scale),
            })
            if flex >= 0 and not confident:
                items[-1]["review_reason"] = f"Flexible row {flex // 7 + 1}, slot {flex % 7 + 1}"
    return {
        "width": w, "height": h, "elapsed_ms": round((perf_counter() - start) * 1000, 2),
        "validated": h == _HEIGHT, "rect": _rect(20, 212 + offset, 848, 848, scale), "items": items,
    }
