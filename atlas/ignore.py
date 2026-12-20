"""Recognize known exclusions among unclassified inventory icons.

These are reversible *review* decisions. They never assign an item ID, stack
quantity, or value. Only use this with the aligned 12 x 5 inventory, after
group_gear. The specialist tab readers have their own distinct layouts.
"""
import cv2
import numpy as np


# Compact visual fingerprints from user-identified examples, independent of
# slot and screen position. Each tuple contains label, 144 gradient signs,
# approximate foreground BGR, foreground area (%) and maximum bit distance.
# Adjacent neutral items can have similar colours, so all checks must pass.
_SINGLES = (
    ("Waystone", 0x53c541206423c0000050e614521286c290c0, (61,79,119), 58, 24),
    ("Waystone", 0xff179cee000000100060b0f0b0c4e4a08060, (63,71,108), 42, 12),
    ("Breach Tablet", 0x440000040100540000e0e8cc88cac8a580e0, (83,79,76), 57, 19),
    # Subpixel grid rounding can shift the narrow vertical glyph by a pixel.
    ("Breach Tablet", 0xac00000001304c000884c0d888d8c4c290e0, (81,77,74), 57, 16),
    ("Precursor Tablet", 0x3c0000100000040010c4e080c0a0848380e0, (90,87,80), 56, 13),
    ("Skill gem", 0x6f407c3fa204801040f2b6343130382028c0, (97,109,112), 60, 20),
    ("Skill gem", 0xcfda7e2ea004258060fa963231b0b828a880, (97,110,113), 61, 13),
    ("Skill gem", 0x7fff3f1a10006621c076feecf0e0c0c0b080, (102,109,109), 68, 15),
    ("Jewellery", 0x61e02637c3c301000070428a8768707080c0, (106,72,62), 48, 14),
    ("Jewellery", 0xc761f0ea3200800008702c0c0eae9eca4008, (48,67,127), 30, 14),
    ("Jewellery", 0x600c0300407008000000c0607030380a0000, (83,88,109), 16, 12),
    ("Jewellery", 0xff8f83aff00000c04040c86a78d8f8326040, (108,129,149), 39, 14),
    ("Jewellery", 0xdf19d0ab8001408000c0b0c6cca8a1905020, (101,82,70), 41, 14),
    ("Jewellery", 0x67e3e2028293911070e0d2af34a852d6a8c0, (108,87,98), 29, 11),
    ("Jewellery", 0xbe4f00d0680003403890d0f0f0d4448280e0, (118,101,84), 40, 12),
    ("Jewellery", 0x13105a2c08343171e038386cc2c2c64c98d0, (81,77,111), 41, 16),
    ("Jewellery", 0x30b027f78b800100003066ceaa397170c8c0, (49,89,61), 57, 16),
    ("Equipment", 0x606c0300c01000000020c0c038383c020000, (100,84,87), 10, 12),
    ("Tablet-like item", 0x33b6581008000400403064f0d8c24ce23010, (77,89,97), 45, 14),
)
# Irregular art can leave a grid line visible across a narrow shaft or belt.
# Require the entire footprint to match in those cases.
_WIDE = {
    4: (
        ("Equipment", 0x0c84048000010101000c1912302000408000, (64,68,82), 7, 7),
        ("Equipment", 0x030706028383030100030618302860c08000, (63,63,65), 19, 10),
    ),
    3: (
        ("Equipment", 0x3380c0020202000180307436362440c00000, (65,90,103), 25, 12),
        ("Equipment", 0x41202cf01631010000e4c4a0a4294ac2c2c0, (55,64,73), 30, 12),
    ),
    1: (
        ("Belt", 0x9fc37c63f000000000903229453171a32820, (75,75,83), 38, 14),
        ("Belt", 0x8268be81f072188000203422466438bc542c, (63,72,88), 43, 14),
    ),
}


def _bits(mask):
    return int.from_bytes(np.packbits(mask).tobytes(), "big")


def _identify(tile, references, *, wide=False):
    # Single icons have a variable tier/usage counter. For wide equipment
    # verify the whole silhouette, including its bottom-right slot.
    normalized = cv2.resize(tile, (70,70), interpolation=cv2.INTER_AREA)
    center = normalized[4:-4, 4:-4].copy()
    if not wide:
        center[45:,39:] = 0
    gray = cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)
    foreground = gray > 36
    coverage = int(foreground.mean() * 100)
    if coverage < 3:
        return None
    color = center[foreground].mean(axis=0)
    small = cv2.resize(gray, (9,9), interpolation=cv2.INTER_AREA).astype(np.int16)
    digest = (_bits(np.diff(small,axis=0) > 4) << 72) | _bits(np.diff(small,axis=1) > 4)
    for label, expected, bgr, area, max_dist in references:
        if ((digest ^ expected).bit_count() > max_dist or abs(coverage-area) > 8
                or np.max(np.abs(color-bgr)) > 18):
            continue
        if label == "Tablet-like item":
            # A second signature checks for the specific use glyph. Other
            # counters and poor matches receive no guessed number.
            glyph = normalized[46:65,53:65].min(axis=2)
            counter = _bits(cv2.resize(glyph, (5,7), interpolation=cv2.INTER_AREA) > 100)
            if (counter ^ 0x7210611980).bit_count() <= 2:
                return "Tablet-like item · 5 uses"
        return label
    return None


def mark_ignored(grid: np.ndarray, items: list[dict]) -> None:
    """Mark known exclusions and coalesce the cells of matched wide equipment."""
    h, w = grid.shape[:2]
    if min(h/5, w/12) < 28:
        return

    def crop(r, c, rows=1, cols=1):
        return grid[round(r*h/5):round((r+rows)*h/5), round(c*w/12):round((c+cols)*w/12)]

    singles = {}
    for item in items:
        if not item.get("pending") or item.get("id") is not None or item.get("quantity") is not None:
            continue
        rows, cols = item.get("span_rows", 1), item.get("span_cols", 1)
        if cols == 2 and rows in (2, 3, 4):
            item.update(ignored=True, pending=False, name="Equipment")
        elif cols == rows == 1:
            singles[item["row"], item["col"]] = item

    covered = set()
    for r, c in sorted(singles):
        if (r, c) in covered:
            continue
        item = singles[r, c]
        for rows, refs in _WIDE.items():
            footprint = {(r+y, c+x) for y in range(rows) for x in range(2)}
            if not footprint.issubset(singles) or not footprint.isdisjoint(covered):
                continue
            label = _identify(crop(r, c, rows, 2), refs, wide=True)
            if label:
                covered.update(footprint - {(r,c)})
                item.update(ignored=True, pending=False, name=label, span_rows=rows, span_cols=2)
                break
        else:
            label = _identify(crop(r, c), _SINGLES)
            if label:
                item.update(ignored=True, pending=False, name=label)
    if covered:
        items[:] = [i for i in items if (i["row"], i["col"]) not in covered]
