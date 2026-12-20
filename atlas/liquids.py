"""Verify the liquid inside similar-looking Delirium bottles independently."""
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image


def _chroma(tile):
    # Subtract per-pixel brightness. Otherwise, almost identical bottle
    # silhouettes can outweigh a discrepancy in the colour of the contents.
    bgr = cv2.resize(tile, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    blurred = cv2.GaussianBlur(bgr, (5, 5), 0.9)
    return blurred - blurred.mean(axis=2, keepdims=True)


@lru_cache(maxsize=48)
def _icon(path):
    with Image.open(path) as image:
        rgba = np.asarray(image.convert("RGBA"), dtype=np.float32)
    alpha = rgba[:, :, 3:4] / 255
    return rgba[:, :, 2::-1] * alpha + np.array([29, 1, 1], np.float32) * (1 - alpha)


@lru_cache(maxsize=48)
def _template(path):
    # Bottom of the vial, clear of the counter, glass neck and tier text.
    return _chroma(_icon(path))[30:55, 15:45].copy()


def _gray(tile):
    bgr = cv2.resize(tile, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    return cv2.GaussianBlur(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (5, 5), 0.9)


def _shape_support(cell, path):
    # The bottle can move a few pixels during scaling. Exclude the stack
    # counter and independently check the contours in the rest of the art.
    patch = _gray(cell)[18:60, 4:58]
    shape = _gray(_icon(path))[22:56, 8:54]
    return float(cv2.matchTemplate(patch, shape, cv2.TM_CCOEFF_NORMED).max())


def _colour_scores(cell, templates):
    patch = _chroma(cell)[26:59, 11:49]
    return {
        key: float(cv2.matchTemplate(patch, ref, cv2.TM_CCORR_NORMED).max())
        for key, ref in templates.items()
    }


def _supported(scores, candidate_id, minimum=0.90, lead=0.03):
    support = scores.get(candidate_id, -1.0)
    runner_up = max((v for k, v in scores.items() if k != candidate_id), default=0.0)
    return support >= minimum and support >= runner_up + lead


def verify_colour(cell, candidate_id, templates):
    """Check a liquid ID against a keyed set of local chroma templates."""
    return _supported(_colour_scores(cell, templates), candidate_id)


def verify_liquids(reader, grid, items):
    """Check bottle variants in place, keeping the independently read count."""
    candidates = [i for i in items if not i["pending"] and "Liquid " in i["name"]]
    if not candidates:
        return
    liquids = {i.id: i for i in reader._catalog.items()
               if i.category == "Delirium" and "Liquid " in i.name}
    candidates = [i for i in candidates if i["id"] in liquids]
    if not candidates:
        return
    templates = {key: _template(i.icon_path) for key, i in liquids.items()
                 if i.icon_path.is_file()}
    h, w = grid.shape[:2]
    for item in candidates:
        r, c = item["row"], item["col"]
        cell = grid[round(r*h/5):round((r+1)*h/5), round(c*w/12):round((c+1)*w/12)]
        scores = _colour_scores(cell, templates)
        if _supported(scores, item["id"]):
            continue
        # The initial match can be a near-identical bottle with different
        # contents. Switching requires stronger evidence than confirmation.
        winner = max(scores, key=scores.get, default=None)
        if winner and _supported(scores, winner, minimum=0.96, lead=0.06):
            candidate = liquids[winner]
            shape = _shape_support(cell, candidate.icon_path)
            if shape >= 0.94:
                item.update(id=winner, name=candidate.name, confidence=round(min(shape, scores[winner]), 4))
                continue
        # Keep unsupported or ambiguous variants out of the subtotal.
        item.update(id=None, name="Unknown", confidence=None, pending=True,
                    review_reason="Unconfirmed liquid colour")
