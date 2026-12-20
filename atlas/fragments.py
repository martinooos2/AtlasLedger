"""Read the Fragments page, including its non-square and double-size sockets."""
from time import perf_counter

from .reader import Reader
from .special import _MIN_COUNTER_HEIGHT, _REFERENCE, _counter, _image, _rim
import cv2
import numpy as np
from PIL import Image


# Centres at 1440p with two rows of stash labels. The three Fates have a
# different order here than in the exchange. No Tablets or Trials slots.
ROWS = (
    (395, ((364, "ancient-crisis-fragment"), (445, "weathered-crisis-fragment"),
           (526, "faded-crisis-fragment"))),
    (476, ((695, "shattered-triskelion"),)),
    (513, ((150, "breach-splinter"), (239, "breachstone"), (445, "origin-spark"))),
    (638, ((194, "breachlord-sac"), (444, "origin-cradle"), (695, "the-triskelion-reforged"))),
    (807, ((113, "an-audience-with-the-king"), (238, "head-of-the-king"),
           (364, "call-of-the-shadows"), (480, "simulacrum-splinter"),
           (570, "simulacrum"), (660, "ravens-reflection"), (777, "kulemaks-invitation"))),
    (943, ((364, "deadly-fate"), (445, "cowardly-fate"), (526, "victorious-fate"))),
)
SPANS = {"shattered-triskelion": (2, 2), "breachlord-sac": (2, 2), "origin-cradle": (2, 2),
         "the-triskelion-reforged": (2, 2), "head-of-the-king": (2, 1)}
SQUARES = tuple((x, y) for y, row in ROWS for x, key in row if key not in SPANS)


def _offset(panel):
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    for offset in (0, -47):
        hits = sum(_rim(gray, x, y + offset, 36) for x, y in SQUARES)
        if hits >= .85 * len(SQUARES):
            return offset
    raise ValueError("The Fragments page is not fully visible.")


def _stack(engine, cell, height, expected):
    if height < _MIN_COUNTER_HEIGHT:
        return None
    # Even on the large icons, counters occupy the upper-left 1x1 area.
    corner = cell[:70, :70]
    count = _counter(engine, corner)
    scaled = height < _REFERENCE
    if not scaled and (not expected.endswith("-splinter") or not count or count >= 1000):
        return count
    # Thin strokes can fade when scaled. On native splinter stacks, bright
    # art can join the final digit. Isolate neutral ink above the baseline
    # and require two agreeing readings before extending a short count.
    neutral = np.ptp(corner, axis=2) < (40 if scaled else 24)
    neutral[22:] = False
    light = corner.min(axis=2)
    checks = []
    for threshold in ((128, 145) if scaled else (175, 185)):
        mask = neutral & (light > threshold)
        high = np.zeros_like(corner)
        if scaled:
            high[mask] = np.minimum(255, 150 + 3 * (light[mask].astype(int) - threshold))[:, None]
        else:
            high[mask] = corner[mask]
        checks.append(_counter(engine, high))
    if checks[0] and checks[0] == checks[1]:
        return checks[0] if count is None or str(checks[0]).startswith(str(count)) else None
    if any(value and value != count for value in checks):
        return None
    return count


def read_fragments(reader: Reader, raw: bytes | Image.Image) -> dict:
    start = perf_counter()
    w, h, panel = _image(raw)
    offset = _offset(panel)
    scale = h / _REFERENCE

    def rect(x, y, width, height):
        left, top = round(x * scale), round(y * scale)
        return dict(left=left, top=top, width=round((x + width) * scale) - left,
                    height=round((y + height) * scale) - top)

    items = []
    with reader._lock:
        engine = reader._reader
        for row, (base, slots) in enumerate(ROWS):
            for col, (x, expected) in enumerate(slots):
                cols, rows = SPANS.get(expected, (1, 1))
                left, top = x - 35 * cols, base + offset - 35 * rows
                cell = panel[top:top + rows*70, left:left + cols*70]
                # Empty slots still show an almost exact, dimmed copy of the icon.
                if np.count_nonzero(cell[10:-6, 8:-6].max(axis=2) > 105) < 35:
                    continue
                # The 3:2 artwork is centred inside a 2:1 frame.
                art = cell[:, 17:122] if expected == "head-of-the-king" else cell
                item, score = engine._match_cell(art, linear=True)
                if not item or item.id != expected or not .90 <= score <= 1.0:
                    item = None
                count = _stack(engine, cell, h, expected)
                stack = dict(row=row, col=col, id=item.id if item else None,
                             name=item.name if item else "Unknown", quantity=count,
                             confidence=round(float(score), 4) if item else None,
                             pending=item is None or count is None,
                             rect=rect(left, top, cols*70, rows*70))
                if expected in SPANS:
                    stack.update(span_cols=cols, span_rows=rows)
                items.append(stack)
    return dict(width=w, height=h, elapsed_ms=round((perf_counter() - start)*1000, 2),
                validated=h == _REFERENCE, rect=rect(20, 212 + offset, 848, 848), items=items)
