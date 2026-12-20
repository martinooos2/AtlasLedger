"""Verify inventory essences independently of the initial icon match."""
from functools import lru_cache

import cv2

from .liquids import _chroma, _icon, _shape_support, _supported


@lru_cache(maxsize=128)
def _template(path):
    # Keep the crystal and its coloured centre, clear of the stack digits.
    return _chroma(_icon(path))[21:58, 6:58].copy()


def verify_essences(reader, grid, items):
    """Keep the original stack count, but never infer a tier from colour."""
    candidates = [i for i in items if not i["pending"] and "Essence of " in i["name"]]
    if not candidates:
        return
    families = {}
    for entry in reader._catalog.items():
        tier, marker, _ = entry.name.partition("Essence of ")
        if entry.category == "Essences" and marker and entry.icon_path.is_file():
            families.setdefault(tier, {})[entry.id] = entry

    h, w = grid.shape[:2]
    for item in candidates:
        family = families.get(item["name"].partition("Essence of ")[0], {})
        if item["id"] not in family:
            continue
        r, c = item["row"], item["col"]
        cell = grid[round(r*h/5):round((r+1)*h/5), round(c*w/12):round((c+1)*w/12)]
        patch = _chroma(cell)[17:62, 2:62]
        scores = {
            key: float(cv2.matchTemplate(patch, _template(entry.icon_path),
                                         cv2.TM_CCORR_NORMED).max())
            for key, entry in family.items()
        }
        # Confirmation allows near neighbours. Switching requires a clear
        # colour winner plus independent support from its crystal contours.
        if _supported(scores, item["id"], minimum=.90, lead=.01):
            continue
        best = max(scores, key=scores.get)
        if best != item["id"] and _supported(scores, best, minimum=.96, lead=.05):
            entry = family[best]
            shape = _shape_support(cell, entry.icon_path)
            if shape >= .94:
                item.update(id=best, name=entry.name, confidence=round(min(scores[best], shape), 4))
                continue
        item.update(id=None, name="Unknown", confidence=None, pending=True,
                    review_reason="Unconfirmed essence colour")
