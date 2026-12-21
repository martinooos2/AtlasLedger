"""Read the stack slots in Ritual and Essence layouts from one image.

The artwork check is independent of the slot family. This matters when an
incomplete exchange catalogue contains a lookalike from another tier.
"""
from time import perf_counter

from .reader import Reader, _bgr, open_frame
import cv2
import numpy as np
from PIL import Image


_REFERENCE = 1440
_MIN_COUNTER_HEIGHT = 1080
_WIDTH = 886
_ERROR = "The selected specialist stash grid is not fully visible."


def _slots(kind):
    """Yield slot centres, half sizes and expected IDs at reference height."""
    if kind == "ritual":
        # Skip the elongated equipment socket at the top.
        for y, centers in (
            (287, (310, 580)), (422, (310, 503, 585)),
            (539, (184, 265, 346, 463, 544, 625)),
            (620, (224, 305, 463, 544, 625, 706)),
            (737, (206, 287, 404, 485, 602, 683)),
            (854, (206, 287)), (989, (184, 265, 346, 463, 544, 625, 706)),
        ):
            for x in centers:
                yield x, y, 35, None
    elif kind == "essence":
        # The two outer banks have four fixed grades per essence. The centre
        # has six special slots that still require a matching icon.
        for bank, families in enumerate((
            ("the-body", "the-mind", "enhancement", "flames", "insulation",
             "ice", "thawing", "electricity", "grounding", "ruin"),
            ("command", "abrasion", "sorcery", "haste", "alacrity", "seeking", "battle",
             "the-infinite", "opulence"),
        )):
            for row, family in enumerate(families):
                for col, tier in enumerate(("lesser-", "", "greater-", "perfect-")):
                    expected = tier + "essence-of-" + family
                    yield 94 + 480 * bank + 73 * col, 274 + 81 * row, 31, expected
        for y in (842, 923, 1004):
            for x in (409, 482):
                yield x, y, 31, None
    else:
        raise ValueError("Unsupported specialist tab.")


def _rim(gray, x, y, d, contrast=23):
    """Count contrasting horizontal and vertical metal borders at a slot."""
    found = 0
    for axis, pos, center in ((gray, y, x), (gray.T, x, y)):
        for edge in (pos - d, pos + d):
            strip = axis[edge - 5:edge + 6, center - 19:center + 19]
            found += int(np.ptp(strip.mean(axis=1)) >= contrast)
    return found >= 3


def _slot_layout(gray, borders, error, *, contrast=23):
    """Find the slot rims with one or two rows of labels, in 1440p coordinates."""
    edge = gray[:, 25:850].mean(axis=1)
    layouts = []
    for dy in (0, -47):
        rims = [_rim(gray, x, y + dy, d, contrast) for x, y, d in borders]
        # Use the bottom stash edge to break ties on densely populated tabs.
        layouts.append((sum(rims), np.ptp(edge[1053 + dy:1065 + dy]), dy, rims))
    hits, _, offset, rims = max(layouts)
    if hits < len(borders) * 0.8:
        raise ValueError(error)
    return offset, rims


def _image(raw):
    with open_frame(raw) as img:
        w, h = img.size
        if h < 720 or w < h:
            raise ValueError(_ERROR)
        panel = _bgr(img.crop((0, 0, round(_WIDTH * h / _REFERENCE), h)))
    if h != _REFERENCE:
        method = cv2.INTER_AREA if h > _REFERENCE else cv2.INTER_LINEAR
        panel = cv2.resize(panel, (_WIDTH, _REFERENCE), interpolation=method)
    return w, h, panel


def _counter(engine, cell):
    """Require actual digit evidence. Never turn a failed read into one."""
    count, seen, score = engine._read_stack(cell, retry=True, scored=True)
    if seen and score >= 0.79 and count:
        return int(count)
    # Bright blue or magenta highlights alongside a digit can confuse OCR.
    # Compare two crops of the same pixels with the coloured art suppressed.
    isolated = cell.copy()
    isolated[(cell.min(2) <= 166) | (np.ptp(cell, axis=2) >= 30)] = 0
    a, ok, quality = engine._read_stack(isolated, retry=True, scored=True)
    b, ok2, quality2 = engine._read_stack(cell[2:-2, 2:-2], retry=True, scored=True)
    if a and a == b and ok and ok2 and min(quality, quality2) >= 0.80:
        return int(a)
    return None


def _identify(engine, cell, kind, expected):
    category = {"ritual": "Ritual", "essence": "Essences"}[kind]
    item, score, _ = engine._read_occupied_cell(cell, False)
    if kind == "essence" and expected and (not item or item.id != expected):
        alt, match = engine._match_cell(cell, linear=True)
        if alt and alt.id == expected:
            item, score = alt, match
    if not item or item.category != category or not 0.90 <= score <= 1.0:
        return None, None
    if expected is not None and expected != item.id:
        return None, None
    return item, round(float(score), 4)


def _rune_detail(item, cell):
    with Image.open(item.icon_path) as icon:
        rgba = np.asarray(icon.convert("RGBA"))
    alpha = rgba[:, :, 3:4].astype(np.float32) / 255
    art = rgba[:, :, 2::-1] * alpha + np.array([29, 1, 1], np.float32) * (1 - alpha)
    # Use the central inscription, avoiding the number and outer glow.
    template = cv2.resize(art, (70, 70), interpolation=cv2.INTER_AREA)[22:53, 14:55]
    window = cell[20:55, 12:57].astype(np.float32)
    return float(cv2.matchTemplate(window, template, cv2.TM_CCORR_NORMED).max())


def read_special(reader: Reader, raw: bytes | Image.Image, kind: str) -> dict:
    """Read an open Ritual or essence tab, leaving ambiguous items pending."""
    start = perf_counter()
    slots = sorted(_slots(kind), key=lambda s: (s[1], s[0]))
    w, h, panel = _image(raw)
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    offset, _ = _slot_layout(gray, [(x, y, d + 1) for x, y, d, _ in slots], _ERROR)

    def rect(x, y, size):
        scale = h / _REFERENCE
        left, top = round(x * scale), round(y * scale)
        return {"left": left, "top": top, "width": round((x + size) * scale) - left,
                "height": round((y + size) * scale) - top}

    items = []
    with reader._lock:
        for index, (x, base, d, expected) in enumerate(slots):
            y = base + offset
            cell = panel[y-d:y+d, x-d:x+d]
            # Empty slots still show a faint silhouette, sometimes with a
            # decorative badge on the upper-left border. Test the interior.
            if np.count_nonzero(cell[10:-6, 8:-6].max(axis=2) > 105) < 35:
                continue
            item, confidence = _identify(reader._reader, cell, kind, expected)
            # At lower resolutions adjacent digits can merge or disappear
            # despite a high OCR score. Keep the ID and ask for the count.
            count = _counter(reader._reader, cell) if h >= _MIN_COUNTER_HEIGHT else None
            row, col = divmod(index, 12)
            items.append({
                "row": row, "col": col,
                "id": item.id if item else None,
                "name": item.name if item else "Unknown",
                "quantity": count, "confidence": confidence,
                "pending": item is None or count is None,
                "rect": rect(x-d, y-d, 2*d),
            })
    return {
        "width": w, "height": h, "elapsed_ms": round((perf_counter() - start) * 1000, 2),
        "validated": h == _REFERENCE, "rect": rect(20, 212 + offset, 848), "items": items,
    }
