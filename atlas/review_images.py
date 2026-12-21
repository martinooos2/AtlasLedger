"""Small, disposable pictures of occupied slots, separate from the scan ledger."""
from base64 import b64encode
from contextlib import suppress
import json
import os
import re

import cv2

from .panels import ITEM_PANELS


_EDGE = 64
_CACHE_BYTES = 16 * 1024 * 1024
_SCAN_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_FOLDER = "review-images"


def collect(images, items, crop):
    """Use the original cell, including the digit band, even for an unknown icon."""
    for item in items:
        if item.get("ignored") or item.get("row") is None or item.get("col") is None:
            continue
        # A missing crop or codec failure must never cost the player a reading.
        with suppress(cv2.error, KeyError, ValueError, OSError):
            cell = crop(item)
            h, w = cell.shape[:2]
            if max(h, w) > _EDGE:
                scale = _EDGE / max(h, w)
                cell = cv2.resize(cell, (max(1, round(w * scale)), max(1, round(h * scale))),
                                  interpolation=cv2.INTER_AREA)
            ok, jpeg = cv2.imencode(".jpg", cell, [cv2.IMWRITE_JPEG_QUALITY, 87])
            if ok:
                images[f"{item['row']}:{item['col']}"] = b64encode(jpeg).decode("ascii")


def store(data, capture, retained):
    """Called under the ledger lock only after committing a real reading."""
    folder = data.folder / _FOLDER
    images = getattr(capture, "review_images", None)
    if not images and not folder.exists():
        return
    if folder.is_symlink() or folder.is_junction():
        return
    if images and _SCAN_ID.fullmatch(capture["id"]):
        panel = capture.get("inventory") or capture["tab"]
        with suppress(OSError):
            # Each UUID is written once. A disposable preview can miss a write
            # on shutdown without forcing a second synchronous ledger flush.
            folder.mkdir(exist_ok=True)
            with (folder / (capture["id"] + ".json")).open("x", encoding="ascii") as output:
                json.dump(dict(kind=panel["kind"], slots=images), output, separators=(",", ":"))

    # File names are generated UUIDs. Leave any unrelated files alone.
    with os.scandir(folder) as entries:
        sizes = {e.name[:-5]: e.stat().st_size for e in entries if e.name.endswith(".json")
                 and _SCAN_ID.fullmatch(e.name[:-5]) and e.is_file(follow_symlinks=False)}
    budget = _CACHE_BYTES
    for scan in reversed(retained):
        key = scan["id"]
        if key in sizes and sizes[key] <= budget:
            budget -= sizes.pop(key)
    for key in sizes:
        with suppress(OSError):
            (folder / (key + ".json")).unlink()


def load(data, scan_id, kind):
    """Fetch one reading on demand. Older installations have no image cache."""
    if not _SCAN_ID.fullmatch(scan_id) or kind not in ITEM_PANELS:
        return {}
    with data.lock, suppress(OSError, ValueError, RecursionError):
        folder = data.folder / _FOLDER
        file = folder / (scan_id + ".json")
        if (folder.is_symlink() or folder.is_junction() or file.is_symlink()
                or file.stat().st_size > _CACHE_BYTES):
            return {}
        saved = data.read(f"{_FOLDER}/{scan_id}", {})
        if isinstance(saved, dict) and saved.get("kind") == kind and isinstance(saved.get("slots"), dict):
            # Base64 JPEGs start with /9j/. Ignore malformed cache entries.
            return {k: v for k, v in saved["slots"].items() if isinstance(v, str) and v.startswith("/9j/")}
    return {}
