"""Read fixed sockets on Fragments, Breach, Expedition and the five Augment pages."""
from time import perf_counter

from .reader import Reader
from .augments import AUGMENT_ROWS, IDOL_ROW, LEGACY_IDOL_ROW, SHARED_ART, _row
from .special import _MIN_COUNTER_HEIGHT, _REFERENCE, _counter, _image, _rim, _rune_detail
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

def _catalysts(prefix=""):
    return (
        _row(220, *(prefix + name + "-catalyst" for name in
                    ("flesh", "neural", "adaptive", "uul-netols", "xophs", "tuls"))),
        _row(175, *(prefix + name + "-catalyst" for name in
                    ("eshs", "chayulas", "carapace", "reaver", "sibilant", "skittering", "necrotic"))),
    )


BREACH_ROWS = (
    (388, _row(400, "breach-splinter", "breachstone")),
    (513, ((444, "breachlord-sac"),)),
    *zip((665, 755), _catalysts()),
    *zip((872, 962), _catalysts("refined-")),
)
EXPEDITION_ROWS = (
    (320, _row(264, "expedition-logbook", "medveds-saga", "voranas-saga", "uhtreds-saga", "olroths-saga")),
    (484, ((364, "shattered-triskelion"), (525, "the-triskelion-reforged"))),
    (617, ((309, "verisium"), (399, "exceptional-verisium"), (579, "liquid-verisium"))),
    (707, _row(309, "medveds-crest-of-the-circle", "voranas-crest-of-the-scythe",
               "uhtreds-crest-of-the-chalice", "olroths-crest-of-the-sun")),
    (806, _row(174, "runic-alloy", "adaptive-alloy", "protective-alloy", "expansive-alloy",
               "swift-alloy", "cyclonic-alloy", "prismatic-alloy")),
    (896, _row(219, "mystic-alloy", "sovereign-alloy", "celestial-alloy", "transcendent-alloy",
               "the-runebinders-alloy", "the-runefathers-alloy")),
    (995, _row(309, "blazing-flux", "chilling-flux", "crackling-flux", "void-flux")),
)
SPANS = {"shattered-triskelion": (2, 2), "breachlord-sac": (2, 2), "origin-cradle": (2, 2),
         "the-triskelion-reforged": (2, 2), "head-of-the-king": (2, 1)}
LAYOUTS = {"fragments": ROWS, "breach": BREACH_ROWS, "expedition": EXPEDITION_ROWS, **AUGMENT_ROWS}
# Classify both Idols layouts by the four unchanged rows. Check the variable
# row separately before choosing where to read its icons and quantities.
SQUARES = {kind: tuple((x, y) for y, row in layout if kind != "idols" or y != IDOL_ROW[0]
                       for x, key in row if key not in SPANS)
           for kind, layout in LAYOUTS.items()}


def _layout(panel, kind):
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    centers = SQUARES[kind]
    layout = LAYOUTS[kind]
    # A full row of bright catalysts can mimic a few displaced rims.
    # Compare both shifts and break ties with the bottom stash border.
    edge = gray[:, 25:850].mean(axis=1)
    hits, _, offset = max((sum(_rim(gray, x, y + dy, 36) for x, y in centers),
                           np.ptp(edge[1053 + dy:1065 + dy]), dy) for dy in (0, -47))
    expected = len(centers)
    if kind == "idols":
        def row_hits(row):
            y, slots = row
            return sum(_rim(gray, x, y + offset, 36) for x, _ in slots)

        current, legacy = row_hits(IDOL_ROW), row_hits(LEGACY_IDOL_ROW)
        if current == legacy or max(current, legacy) < 4:
            raise ValueError("The Idols page is not fully visible.")
        if legacy > current:
            layout = (layout[0], LEGACY_IDOL_ROW, *layout[2:])
        hits += max(current, legacy)
        expected += len(layout[1][1])
    if hits >= .85 * expected:
        return offset, layout
    raise ValueError(f"The {kind.capitalize()} page is not fully visible.")


def _thin_one(engine, corner, *, glowing=False):
    """Verify a faint single 1 after scaling, without accepting a missing digit."""
    glyph = corner[6:22, :28]
    ink = (np.ptp(glyph, axis=2) < 42) & (glyph.min(axis=2) > 115)
    columns = ink.sum(axis=0)
    # Two adjacent tall strokes, a short serif at the upper left and no
    # second digit. A clipped multi-digit count must remain unverified.
    if not any(columns[x:x+2].min() >= 12 and ink[:6, x-3:x].sum() >= 3 for x in range(9, 13)):
        return False
    if glowing:
        # Ignore the coloured halo only after ruling out a second white digit.
        clean = (np.ptp(glyph, axis=2) < 15) & (glyph.min(axis=2) > 160)
        tail = clean[:, 15:]
        if tail.sum() > 10 or tail.sum(axis=0).max() > 3 or clean[:, 9:14].sum(axis=0).max() < 11:
            return False
        corner = corner.copy()
        corner[:, 15:] = 0
    elif columns[15:].max() > 2 or columns[15:].sum() > 8:
        return False
    candidate, seen, score = engine._read_stack(corner, retry=True, scored=True)
    return seen and candidate == 1 and score >= (.68 if glowing else .74)


def _augment_stack(engine, cell, height, count):
    if height < _MIN_COUNTER_HEIGHT or (count and count > 5000):
        return None
    if height == _REFERENCE and (not count or count >= 100):
        # A bright vertical streak in the artwork can look like a trailing
        # digit. Check the white ink alone before accepting a shorter prefix.
        neutral = np.ptp(cell, axis=2)
        light = cell.min(axis=2)
        readings = []
        for tolerance in (4, 5):
            mask = (neutral <= tolerance) & (light >= 130)
            mask[20:] = False
            isolated = np.zeros_like(cell)
            isolated[mask] = cell[mask]
            readings.append(_counter(engine, isolated))
        clean = readings[0]
        if clean and clean == readings[1] and clean <= 5000:
            if not count or str(count).startswith(str(clean)):
                return clean
            return None
    if count:
        return count
    if _thin_one(engine, cell, glowing=True):
        return 1
    if height >= _REFERENCE:
        return None
    # A thin serif on a dark icon may be lost when expanding a 1080p image.
    # Require two independent contrast levels to pass the full glyph check.
    light = cell.min(axis=2)
    neutral = np.ptp(cell, axis=2) < 40
    neutral[22:] = False
    # Scaling can turn the dim lower edge of the artwork beside a 1 into
    # white ink. Only isolate it when the original also reads 1, the upper
    # half of a second digit is blank and there is no bright stroke below.
    tail = light[6:22, 15:28]
    isolate = False
    if tail.max() <= 160 and not (neutral[6:13, 15:28] & (tail[:7] > 90)).any():
        candidate, seen, score = engine._read_stack(cell, retry=True, scored=True)
        isolate = seen and candidate == 1 and score >= .68
    for level in (90, 100):
        mask = neutral & (light > level)
        if isolate:
            mask[:, 15:28] = False
        high = np.zeros_like(cell)
        high[mask] = np.minimum(255, 150 + 3 * (light[mask].astype(int) - level))[:, None]
        if not _thin_one(engine, high):
            return None
    return 1


def _stack(engine, cell, height, *, require_agreement=False):
    if height < _MIN_COUNTER_HEIGHT:
        return None
    # Even on the large icons, counters occupy the upper-left 1x1 area.
    corner = cell[:70, :70]
    count = _counter(engine, corner)
    scaled = height < _REFERENCE
    if require_agreement and (not scaled or not count):
        return None
    if not scaled and not count:
        if height > _REFERENCE and _thin_one(engine, corner):
            return 1
        return count
    if not scaled and count >= 1000:
        # A bright edge can join a fourth digit or add a spurious fifth.
        # Verify the full reading with the bottom edge of the text masked.
        top = corner.copy()
        top[19:] = 0
        top[(np.ptp(top, axis=2) >= 24) | (top.min(axis=2) <= 165)] = 0
        check = _counter(engine, top)
        return count if check is None or check == count else None
    # Thin strokes can fade when scaled. On native stacks, bright
    # art can join the final digit. Isolate neutral ink above the baseline
    # and require two agreeing readings before extending a short count.
    neutral = np.ptp(corner, axis=2) < (40 if scaled else 24)
    neutral[22:] = False
    light = corner.min(axis=2)
    checks = []
    for threshold in ((120, 135) if scaled else (165, 175)):
        mask = neutral & (light > threshold)
        high = np.zeros_like(corner)
        if scaled:
            high[mask] = np.minimum(255, 150 + 3 * (light[mask].astype(int) - threshold))[:, None]
        else:
            high[mask] = corner[mask]
        checks.append(_counter(engine, high))
    if checks[0] and checks[0] == checks[1]:
        return checks[0] if count is None or str(checks[0]).startswith(str(count)) else None
    if require_agreement:
        return None
    if scaled and count is None and all(v in (1, None) for v in checks) and _thin_one(engine, corner):
        return 1
    if any(value and value != count for value in checks):
        return None
    return count


def read_fixed_page(reader: Reader, raw: bytes | Image.Image, kind: str) -> dict:
    start = perf_counter()
    w, h, panel = _image(raw)
    offset, layout = _layout(panel, kind)
    scale = h / _REFERENCE

    def rect(x, y, width, height):
        left, top = round(x * scale), round(y * scale)
        return dict(left=left, top=top, width=round((x + width) * scale) - left,
                    height=round((y + height) * scale) - top)

    items = []
    with reader._lock:
        engine = reader._reader
        slot_index = 0
        for row, (base, slots) in enumerate(layout):
            for col, (x, expected) in enumerate(slots):
                # Preserve the original Runes slot keys used for learned corrections.
                coords = divmod(slot_index, 12) if kind == "runes" else (row, col)
                slot_index += 1
                cols, rows = SPANS.get(expected, (1, 1))
                left, top = x - 35 * cols, base + offset - 35 * rows
                cell = panel[top:top + rows*70, left:left + cols*70]
                # Empty slots still show an almost exact, dimmed copy of the icon.
                if np.count_nonzero(cell[10:-6, 8:-6].max(axis=2) > 105) < 35:
                    continue
                # The 3:2 artwork is centred inside a 2:1 frame.
                art = cell[:, 17:122] if expected == "head-of-the-king" else cell
                item, score = engine._match_cell(art, linear=True)
                if item and item.id == SHARED_ART.get(expected):
                    item = reader._catalog.get(expected)
                if not item or item.id != expected or not .90 <= score <= 1.0:
                    item = None
                elif kind == "runes" and base >= 819 and _rune_detail(item, cell) < .99:
                    # Check the inscription independently of the purple halo.
                    item = None
                count = _stack(engine, cell, h)
                if item and kind in AUGMENT_ROWS:
                    count = _augment_stack(engine, cell, h, count)
                stack = dict(row=coords[0], col=coords[1], id=item.id if item else None,
                             name=item.name if item else "Unknown", quantity=count,
                             confidence=round(float(score), 4) if item else None,
                             pending=item is None or count is None,
                             rect=rect(left, top, cols*70, rows*70))
                if expected in SPANS:
                    stack.update(span_cols=cols, span_rows=rows)
                items.append(stack)
    return dict(width=w, height=h, elapsed_ms=round((perf_counter() - start)*1000, 2),
                validated=h == _REFERENCE, rect=rect(20, 212 + offset, 848, 848), items=items)


def read_fragments(reader: Reader, raw: bytes | Image.Image) -> dict:
    return read_fixed_page(reader, raw, "fragments")
