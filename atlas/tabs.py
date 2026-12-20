"""Offline PoE 2 stash geometry diagnostics. No item or value inference.

Work in coordinates normalized to 1440 pixels of game-window height. Detect
the number of rows of tab labels from the lower frame edge. A match requires
the stash header plus either repeated grid dividers or a distinctive pattern
of individual slot frames. The estimates never enter the profit ledger.
"""

from itertools import product

import cv2
import numpy as np
from PIL import Image

from .reader import open_frame
from .panels import RUNE_NAMES
from .abyss import _ROWS as _ABYSS_ROWS
from .delirium import _ROWS as _DELIRIUM_ROWS
from .fragments import SQUARES as _FIXED_PAGES
from .gems import gem_offset


_WIDTH, _HEIGHT = 890, 1100
_SIDE = 840


def _centers(*blocks):
    return np.array([xy for xs, ys in blocks for xy in product(xs, ys)]).round().astype(int)


# Coordinates are centers of visible sockets. The empty crafting box and
# large equipment slots aren't stack sockets and don't contribute to counts.
_SPECIAL = {
    **{kind: np.array(centers) for kind, centers in _FIXED_PAGES.items()},
    "abyss": np.array([(x, y) for y, row in _ABYSS_ROWS for x, _ in row]),
    "delirium": np.array([(x, y) for y, row in _DELIRIUM_ROWS for x, _ in row]),
    "currency": _centers(
        ((84, 165, 246), range(286, 647, 90)),
        ((355, 445, 535), (286, 376)),
        ((644, 724, 805), (286,)),
        ((805,), (376, 701)),
        ((625, 715, 805), (494,)),
        ((715, 805), (584,)),
        ((309, 399, 489, 579), (817,)),
        (range(202, 689, 81), (915, 997)),
    ),
    "essence": _centers(
        ((95, 168, 241, 314, 575, 648, 721, 794), range(274, 923, 81)),
        ((408, 481), (839, 920, 1004)),
        ((95, 168, 241, 314), (1004,)),
    ),
    "ritual": _centers(
        ((309, 579), (287,)),
        ((309, 503, 584), (422,)),
        ((184, 265, 346, 462, 543, 624), (539,)),
        ((224, 305, 462, 543, 624, 705), (620,)),
        ((205, 286, 404, 485, 602, 683), (737,)),
        ((205, 286), (854,)),
        ((184, 265, 346, 462, 543, 624, 705), (989,)),
    ),
    "tablets": _centers(
        ((90 + 64.7 * i for i in range(12)), (506 + 64.7 * i for i in range(8))),
    ),
}


def _unknown():
    return {
        "kind": "unknown", "name": "Unknown",
        "rect": {"left": 0, "top": 0, "width": 0, "height": 0},
        "detail": "No supported stash layout detected.",
    }


def _border_score(gray, name, centers):
    # Contrast across a thin strip around each expected frame edge. Use
    # the lower quartile so a handful of bright icons cannot fake a match.
    radius = {"essence": 34, "tablets": 32}.get(name, 38)
    scores = []
    for plane, (xx, yy) in ((gray, centers.T), (gray.T, centers.T[::-1])):
        for side in (-1, 1):
            x = xx[:, None, None] + side * radius + np.arange(-6, 7)
            y = yy[:, None, None] + np.arange(-22, 23)[None, :, None]
            scores.extend(np.ptp(plane[y, x].mean(axis=1), axis=1))
    return float(np.percentile(scores, 25))


def _regular_grid(gray):
    # A standard tab only has dividers at even multiples of one quad
    # cell. A quad tab has them at odd multiples too, on both axes.
    stripes = np.arange(35, _SIDE, 35)[:, None] + np.arange(-5, 6)
    contrasts = []
    for axis in (0, 1):
        stripes_on_axis = gray.mean(axis=axis)[stripes]
        even = np.ptp(stripes_on_axis[1::2].mean(axis=0))
        odd = np.ptp(stripes_on_axis[::2].mean(axis=0))
        if even < 6:
            return None
        contrasts.append(odd >= max(6, even * 0.45))
    if all(contrasts):
        return 24
    return 12 if not any(contrasts) else None


def _grid_detail(rgb, size):
    tile = _SIDE // size
    pixels = rgb.reshape(size, tile, size, tile, 3)[:, 4:-4, :, 4:-4]
    # Empty cells are almost black. Even a visually dark item occupies
    # a blue or red rectangle that covers its entire footprint.
    filled = (pixels.max(axis=4) > 22) | (np.ptp(pixels, axis=4) > 10)
    count = int((filled.mean(axis=(1, 3)) > 0.2).sum())
    return f"{count} of {size * size} cells occupied (estimated)."


def _slots_detail(rgb, name):
    xy = _SPECIAL[name]
    offsets = np.arange(-27, 27)
    slots = rgb[xy[:, 1, None, None] + offsets[:, None], xy[:, 0, None, None] + offsets]
    # Ignore faint placeholder art in empty sockets.
    count = int(((slots.max(axis=-1) > 74).mean(axis=(1, 2)) > 0.05).sum())
    suffix = "" if count == 1 else "s"
    if name == "tablets":
        return f"{count} visible tablet{suffix} (estimated)."
    return f"{count} occupied slot{suffix} detected (estimated)."


def stash_header(r, g, b):
    return r > 140 and g > 120 and r > g > b and r - b > 35


def scan_tab(raw: bytes | Image.Image) -> dict:
    """Classify a left-hand tab in a game screenshot, or return unknown."""
    try:
        with open_frame(raw) as image:
            w, h = image.size
            if h < 720 or w < h:
                return _unknown()
            scale = h / 1440
            region = image.crop((0, 0, round(_WIDTH * scale), round(_HEIGHT * scale)))
            rgb = cv2.resize(np.asarray(region.convert("RGB")), (_WIDTH, _HEIGHT))
    except ValueError:
        return _unknown()

    r, g, b = rgb[80:110, 302:585].mean(axis=(0, 1))
    if not stash_header(r, g, b):
        return _unknown()
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Rows of identical gems can produce a false quad grid match.
    dy = gem_offset(gray)
    if dy is not None:
        return {
            "kind": "gems", "name": "GEM",
            "detail": "Level 20 Uncut Skill and Spirit Gems only.",
            "rect": {"left": round(22 * scale), "top": round((215 + dy) * scale),
                     "width": round(_SIDE * scale), "height": round(_SIDE * scale)},
        }
    horizontal = gray[:, 25:850].mean(axis=1)
    candidates = [(np.ptp(horizontal[y + 838:y + 850]), y) for y in (168, 215)]
    contrast, top = max(candidates)
    if contrast < 16:
        return _unknown()

    # Align a one-row tab selector with the two-row reference geometry.
    shifted = gray if top == 215 else np.pad(gray, ((215 - top, 0), (0, 0)))
    scores = sorted((_border_score(shifted, k, v), k) for k, v in _SPECIAL.items())
    best, kind = scores[-1]
    if best >= 16 and best > 1.65 * scores[-2][0]:
        panel = rgb if top == 215 else np.pad(rgb, ((215 - top, 0), (0, 0), (0, 0)))
        # Only the small sockets vote on page geometry. The reader also
        # checks large icons before reporting the occupied count.
        name = RUNE_NAMES.get(kind, kind.capitalize())
        detail = f"{name} page." if kind in _FIXED_PAGES else _slots_detail(panel, kind)
    else:
        grid = np.s_[top:top + _SIDE, 22:22 + _SIDE]
        size = _regular_grid(gray[grid])
        if not size:
            return _unknown()
        kind = "quad" if size == 24 else "standard"
        detail = _grid_detail(rgb[grid], size)

    return {
        "kind": kind, "name": RUNE_NAMES.get(kind, kind.capitalize()), "detail": detail,
        "rect": {"left": round(22 * scale), "top": round(top * scale),
                 "width": round(_SIDE * scale), "height": round(_SIDE * scale)},
    }
