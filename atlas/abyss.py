"""Read the fixed bone and omen sockets of an Abyss stash tab."""
from time import perf_counter

from .reader import Reader
from .special import _MIN_COUNTER_HEIGHT, _REFERENCE, _counter, _image, _rim
import cv2
import numpy as np
from PIL import Image


# Reference centers at 1440p with two rows of tab labels. A slot constrains
# the possible item, but its position alone never confirms a match.
_ROWS = (
    (328, ((444, "kulemaks-invitation"),)),
    (461, ((444, "preserved-cranium"),)),
    (550, ((356, "gnawed-jawbone"), (444, "preserved-jawbone"), (532, "ancient-jawbone"))),
    (638, ((312, "gnawed-collarbone"), (400, "preserved-collarbone"),
           (488, "ancient-collarbone"), (577, "altered-collarbone"))),
    (726, ((356, "gnawed-rib"), (444, "preserved-rib"), (532, "ancient-rib"))),
    (815, ((444, "preserved-vertebrae"),)),
    (945, ((136, "omen-of-abyssal-echoes"), (224, "omen-of-the-sovereign"),
           (312, "omen-of-the-liege"), (400, "omen-of-the-blackblooded"),
           (488, "omen-of-putrefaction"), (577, "omen-of-light"),
           (665, "omen-of-sinistral-necromancy"), (753, "omen-of-dextral-necromancy"))),
)


def _offset(panel):
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    centers = [(x, y) for y, row in _ROWS for x, _ in row]
    for offset in (0, -47):
        hits = sum(_rim(gray, x, y + offset, 36) for x, y in centers)
        if hits >= 0.85 * len(centers):
            return offset
    raise ValueError("The Abyss stash tab is not fully visible.")


def read_abyss(reader: Reader, raw: bytes | Image.Image) -> dict:
    """Keep ambiguous tiers and missing counters available for review."""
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
        engine = reader._reader
        for row, (base, slots) in enumerate(_ROWS):
            y = base + offset
            for col, (x, expected) in enumerate(slots):
                cell = panel[y-35:y+35, x-35:x+35]
                # Empty sockets retain a dim copy of the exact item art.
                if np.count_nonzero(cell[10:-6, 8:-6].max(axis=2) > 105) < 35:
                    continue
                item, score = engine._match_cell(cell, linear=True)
                if not item or item.id != expected or not 0.90 <= score <= 1.0:
                    item = None
                count = _counter(engine, cell) if h >= _MIN_COUNTER_HEIGHT else None
                items.append({
                    "row": row, "col": col, "id": item.id if item else None,
                    "name": item.name if item else "Unknown", "quantity": count,
                    "confidence": round(float(score), 4) if item else None,
                    "pending": item is None or count is None,
                    "rect": rect(x-35, y-35, 70),
                })
    return {
        "width": w, "height": h, "elapsed_ms": round((perf_counter() - start) * 1000, 2),
        "validated": h == _REFERENCE, "rect": rect(20, 212 + offset, 848), "items": items,
    }
