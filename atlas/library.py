"""Merge local icon lessons and exchange only the fields needed for recognition."""
from base64 import b64decode, b64encode
from contextlib import suppress
from datetime import datetime, timezone
from io import BytesIO
import json
import re
from uuid import uuid4

from PIL import Image

from . import review_images
from .panels import ITEM_PANELS


MAX_LIBRARY_BYTES = 32 * 1024 * 1024
SIGNATURE = re.compile(r"[a-f0-9]{82}")
_FORMAT = "atlas-ledger-learning"
_SIZE_ERROR = "Choose a learning library up to 32 MiB."
_FIELDS = ("kind", "row", "col", "item_id", "name", "fingerprint", "replaces")
_ALLOWED = {*_FIELDS, "thumbnail"}


def lesson_key(entry):
    """Inventory examples can move. A stash example belongs to one socket."""
    key = entry["kind"], entry["fingerprint"]
    return key if entry["kind"] == "inventory" else (*key, entry["row"], entry["col"])


def _text(value):
    return isinstance(value, str) and 0 < len(value) <= 200 and value.isprintable() and value.strip() == value


def _fields(entry):
    if not isinstance(entry, dict):
        raise ValueError("Invalid learned item.")
    kind, row, col = (entry.get(k) for k in ("kind", "row", "col"))
    # Specialist readers use either fixed sockets or rows of 12 logical slots.
    if (kind not in ITEM_PANELS or type(row) is not int or type(col) is not int
            or not 0 <= row < (5 if kind == "inventory" else 12) or not 0 <= col < 12
            or not _text(entry.get("item_id")) or not _text(entry.get("name"))
            or (entry.get("replaces") is not None and not _text(entry["replaces"]))
            or not isinstance(entry.get("fingerprint"), str) or not SIGNATURE.fullmatch(entry["fingerprint"])):
        raise ValueError("Check the learned item's panel, slot, name and icon signature.")
    return {key: entry.get(key) for key in _FIELDS}


def _thumbnail(value, *, share=False):
    """Validate before decoding pixels. Never propagate JPEG metadata on exchange."""
    try:
        if not isinstance(value, str) or len(value) > 64 * 1024:
            raise ValueError
        with Image.open(BytesIO(b64decode(value, validate=True)), formats=("JPEG",)) as image:
            if image.format != "JPEG" or max(image.size) > 64:
                raise ValueError
            if not share:
                image.load()
                return value  # Preserve the original quality for a local review crop.
            # Keep JPEG's native colour space and full chroma resolution so
            # repeated imports avoid colour drift and loss of fine features.
            image.draft("YCbCr", image.size)
            pixels = image.convert("YCbCr")
        # Cover the same digit band omitted from the fingerprint. Keep the tier.
        pixels.paste((0, 128, 128), (0, 0, pixels.width, (24 * pixels.height + 69) // 70))
        pixels.info.clear()
        output = BytesIO()
        pixels.save(output, "JPEG", qtables=[[4] * 64], subsampling=0, optimize=True)
        return b64encode(output.getvalue()).decode("ascii")
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Each thumbnail must be a readable JPEG up to 64 × 64 pixels.") from exc


def attach_thumbnail(data, entry):
    """A missing or corrupt disposable preview must never prevent teaching."""
    scan_id = entry.get("scan_id")
    if not isinstance(scan_id, str):
        return
    images = review_images.load(data, scan_id, entry["kind"])
    value = images.get(f"{entry['row']}:{entry['col']}")
    if value:
        with suppress(ValueError):
            entry["thumbnail"] = _thumbnail(value)


def _merge(destination, incoming):
    """Under the destination lock, commit all valid additions in one replacement."""
    saved = destination.read("learning", [])
    if not isinstance(saved, list):
        raise ValueError("Expected a list in learning.json.")
    known = {lesson_key(entry): entry for entry in saved}
    ids = {entry["id"] for entry in saved}
    added = []
    thumbnails = 0
    now = datetime.now(timezone.utc).isoformat()
    for entry in incoming:
        key = lesson_key(entry)
        if key not in known:
            if not entry.get("id") or entry["id"] in ids:
                entry["id"] = str(uuid4())
            ids.add(entry["id"])
            entry.setdefault("scan_id", None)
            entry.setdefault("when", now)
            known[key] = entry
            added.append(entry)
            thumbnails += int("thumbnail" in entry)
        else:
            current = known[key]
            if (not current.get("thumbnail") and entry.get("thumbnail")
                    and current["item_id"] == entry["item_id"] and current["name"] == entry["name"]):
                current["thumbnail"] = entry["thumbnail"]
                thumbnails += 1
    if added or thumbnails:
        destination.put("learning", added + saved)
    return dict(added=len(added), skipped=len(incoming) - len(added), thumbnails=thumbnails)


def migrate_learning(destination, source):
    """Copy native lessons, including any previews still in the old scan cache."""
    with source.lock, destination.lock:
        native = source.read("learning", [])
        if not isinstance(native, list):
            raise ValueError("Expected a list in learning.json.")
        incoming = []
        for original in native:
            try:
                entry = _fields(original)
            except ValueError:
                continue
            for key in ("id", "scan_id", "when"):
                if _text(original.get(key)):
                    entry[key] = original[key]
            if original.get("thumbnail"):
                with suppress(ValueError):
                    entry["thumbnail"] = _thumbnail(original["thumbnail"])
            if "thumbnail" not in entry:
                attach_thumbnail(source, entry)
            incoming.append(entry)
        result = _merge(destination, incoming)
        result["skipped"] += len(native) - len(incoming)
        return result


def _check_size(payload):
    size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if size > MAX_LIBRARY_BYTES:
        raise ValueError(_SIZE_ERROR)
    return size


def export_library(library):
    entries = []
    for original in library.read("learning", []):
        entry = _fields(original)
        if original.get("thumbnail"):
            entry["thumbnail"] = _thumbnail(original["thumbnail"], share=True)
        entries.append(entry)
    payload = dict(format=_FORMAT, version=1, entries=entries)
    _check_size(payload)
    return payload


def import_library(library, payload):
    if (not isinstance(payload, dict) or set(payload) != {"format", "version", "entries"}
            or payload["format"] != _FORMAT or type(payload["version"]) is not int or payload["version"] != 1
            or not isinstance(payload["entries"], list)):
        raise ValueError("Choose an Atlas Ledger learning library (version 1).")
    size = _check_size(payload)
    incoming = []
    images = {}
    image_bytes = 0
    for original in payload["entries"]:
        entry = _fields(original)
        if set(original) - _ALLOWED:
            raise ValueError("Unexpected fields in a learned item.")
        if "thumbnail" in original:
            value = original["thumbnail"]
            if not isinstance(value, str):
                raise ValueError("Invalid learned item thumbnail.")
            if value not in images:
                images[value] = _thumbnail(value, share=True)
            entry["thumbnail"] = images[value]
            # A tiny, highly compressed input can expand on re-encoding.
            # Count every copy that would be written, even for repeated art.
            size -= len(value)
            image_bytes += len(entry["thumbnail"])
            if image_bytes > MAX_LIBRARY_BYTES:
                raise ValueError(_SIZE_ERROR)
        incoming.append(entry)
    if size + image_bytes > MAX_LIBRARY_BYTES:
        raise ValueError(_SIZE_ERROR)
    with library.lock:
        return _merge(library, incoming)
