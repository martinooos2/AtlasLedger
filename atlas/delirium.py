"""Offline stack reader for the fixed sockets in a Delirium stash tab."""
from time import perf_counter

from .reader import Reader
from .special import _MIN_COUNTER_HEIGHT, _REFERENCE, _counter, _image, _rim
from .liquids import _template, verify_colour
import cv2
import numpy as np
from PIL import Image


# Centres at reference height, with two rows of stash labels. A slot ID is
# only an eligibility check. It cannot confirm what is in the slot by itself.
# The centre column of three temporary crafting sockets is excluded.
_ROWS = (
    (328, ((392, "simulacrum-splinter"), (501, None))),
    (418, ((445, None),)),
    (517, ((148, "diluted-liquid-ire"), (238, "diluted-liquid-guilt"),
           (328, "diluted-liquid-greed"), (562, "liquid-disgust"),
           (652, "liquid-despair"), (742, "concentrated-liquid-fear"))),
    (607, ((193, "liquid-paranoia"), (283, "liquid-envy"),
           (607, "concentrated-liquid-suffering"), (697, "concentrated-liquid-isolation"))),
    (719, ((148, "ancient-diluted-liquid-ire"), (238, "ancient-diluted-liquid-guilt"),
           (328, "ancient-diluted-liquid-greed"), (562, "ancient-liquid-disgust"),
           (652, "ancient-liquid-despair"), (742, "ancient-concentrated-liquid-fear"))),
    (809, ((193, "ancient-liquid-paranoia"), (283, "ancient-liquid-envy"),
           (607, "ancient-concentrated-liquid-suffering"),
           (697, "ancient-concentrated-liquid-isolation"))),
    (926, ((166, "potent-liquid-melancholy"), (259, "potent-liquid-ferocity"),
           (352, "potent-liquid-contempt"), (535, "ancient-potent-liquid-melancholy"),
           (628, "ancient-potent-liquid-ferocity"), (721, "ancient-potent-liquid-contempt"))),
)


def _offset(panel):
    """Find a one- or two-row tab selector and reject unrelated grids."""
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    centers = [(x, y) for y, row in _ROWS for x, _ in row]
    for offset in (0, -47):
        hits = sum(_rim(gray, x, y + offset, 36) for x, y in centers)
        if hits >= 0.85 * len(centers):
            return offset
    raise ValueError("The Delirium stash tab is not fully visible.")


def _identity(engine, cell, expected, templates):
    unknown = None, "Unknown", None
    vial = expected != "simulacrum-splinter"
    if not expected or (vial and expected not in templates):
        return unknown
    # Match the artwork separately. An unreadable or oversized stack count
    # must not change the selected bottle, and is handled by _counter.
    item, score = engine._match_cell(cell, linear=True)
    if not (item and item.category == "Delirium" and item.id == expected
            and 0.90 <= score <= 1.0):
        return unknown
    if vial and not verify_colour(cell, expected, templates):
        return unknown
    return item.id, item.name, round(float(score), 4)


def read_delirium(reader: Reader, raw: bytes | Image.Image) -> dict:
    """Return original-pixel review rectangles and independent stack counts."""
    start = perf_counter()
    w, h, panel = _image(raw)
    offset = _offset(panel)

    def rect(x, y, size):
        scale = h / _REFERENCE
        left, top = round(x * scale), round(y * scale)
        return {"left": left, "top": top, "width": round((x + size) * scale) - left,
                "height": round((y + size) * scale) - top}

    items = []
    with reader._lock:
        templates = {i.id: _template(i.icon_path) for i in reader._catalog.items()
                     if i.category == "Delirium" and "Liquid " in i.name and i.icon_path.is_file()}
        for row, (base, slots) in enumerate(_ROWS):
            y = base + offset
            for col, (x, expected) in enumerate(slots):
                cell = panel[y-35:y+35, x-35:x+35]
                # Empty sockets contain faint monochrome placeholders.
                if np.count_nonzero(cell[10:-6, 8:-6].max(axis=2) > 105) < 35:
                    continue
                key, name, score = _identity(reader._reader, cell, expected, templates)
                count = _counter(reader._reader, cell) if h >= _MIN_COUNTER_HEIGHT else None
                items.append({
                    "row": row, "col": col, "id": key, "name": name,
                    "quantity": count, "confidence": score,
                    "pending": key is None or count is None,
                    "rect": rect(x-35, y-35, 70),
                })
    return {
        "width": w, "height": h, "elapsed_ms": round((perf_counter() - start) * 1000, 2),
        "validated": h == _REFERENCE, "rect": rect(20, 212 + offset, 848), "items": items,
    }
