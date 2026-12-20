"""Read visible level 20 Uncut Skill and Spirit Gems in a level-sorted GEM tab."""
from time import perf_counter

import cv2
import numpy as np
from PIL import Image

from .currency import _rect
from .reader import Reader, verify_xx_gem
from .special import _REFERENCE, _image


_BUTTONS = (49, 249, 449, 649)
_TILE = 64
_COLUMNS = 12


def gem_offset(gray):
    """The four framed filter buttons distinguish GEM from repeating grids."""
    for dy in (0, -47):
        for x in _BUTTONS:
            button = gray[230+dy:288+dy, x:x+190]
            if (np.ptp(button[:10, 20:173].mean(axis=1)) < 20
                    or np.ptp(button[-11:, 20:173].mean(axis=1)) < 20
                    or np.count_nonzero(button[14:43, 20:47] > 120) < 205):
                break
        else:
            return dy
    return None


def _level_bar(gray, y):
    """Require both horizontal rims so a short row cannot mimic a label."""
    bar = gray[y-27:y-10]
    return (np.count_nonzero(bar[:, 46:98] > 100) >= 100
            and np.count_nonzero(bar[:, 100:126] > 100) >= 24
            and bar[:, 145:793].mean() < 25
            and np.ptp(gray[y-36:y-26, 145:793].mean(axis=1)) >= 20
            and np.ptp(gray[y-11:y-1, 145:793].mean(axis=1)) >= 18)


def read_gems(reader: Reader, raw: bytes | Image.Image) -> dict:
    start = perf_counter()
    w, h, panel = _image(raw)
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    dy = gem_offset(gray)
    if dy is None:
        raise ValueError("The GEM stash tab is not fully visible.")

    # A scrolled or filtered view must not replace the last complete count.
    glow = [gray[269+dy:279+dy, x+30:x+160].mean() for x in _BUTTONS]
    if max(glow[:3]) > glow[3] + 14:
        raise ValueError("Clear the GEM filters or select Uncut.")
    track = gray[312+dy:1037+dy, 831:838].mean(axis=1)
    scrolled = track[:12].mean() < 30 and np.percentile(track, 90) > 35
    first = 338 + dy
    if scrolled or not _level_bar(gray, first):
        raise ValueError("Sort GEM by Gem Level and scroll to the top.")

    scale = h / _REFERENCE
    items = []
    with reader._lock:
        # A higher-level section may precede level 20. Move past each
        # divider until the first verified XX section has been read.
        row, y = 0, first
        last = 1046 + dy - _TILE
        while y <= last:
            empty = False
            for col in range(_COLUMNS):
                x = 40 + col * _TILE
                if gray[y+6:y+58, x+4:x+61].mean() < 15:
                    empty = True
                    continue
                cell = panel[y:y+_TILE, x:x+_TILE]
                if h < 900:
                    # Interpolating a 32 px tile softens the fine XX strokes.
                    cell = cv2.addWeighted(cell, 2, cv2.GaussianBlur(cell, (5, 5), 1), -1, 0)
                gem, score = verify_xx_gem(reader, cell)
                if gem is not None:
                    items.append({
                        "row": row, "col": col, "id": gem.id, "name": gem.name,
                        "quantity": 1, "confidence": round(float(score), 4),
                        "pending": False, "rect": _rect(x, y, _TILE, _TILE, scale),
                    })
            row += 1
            y += _TILE
            if y + 43 <= last and _level_bar(gray, y + 43):
                if items:
                    break
                y += 43
            elif empty:
                break
        else:
            if items:
                raise ValueError("The GEM section may extend off screen. Select Uncut and rescan.")
    return {
        "width": w, "height": h, "elapsed_ms": round((perf_counter() - start) * 1000, 2),
        "validated": h == _REFERENCE, "rect": _rect(20, 212 + dy, 848, 848, scale),
        "items": items, "detail": f"{len(items)} level 20 Uncut Skill and Spirit Gems found.",
    }
