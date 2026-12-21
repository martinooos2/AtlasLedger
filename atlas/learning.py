"""Opt-in icon labels, visual signatures and optional slot thumbnails."""
from datetime import datetime, timezone
from uuid import uuid4

from vendor.truediv.roman import read_level
import cv2
import numpy as np

from . import library
from .panels import ITEM_PANELS


def _shape(gray):
    small = cv2.resize(gray, (13, 9), interpolation=cv2.INTER_AREA).astype(np.int16)
    gradients = np.concatenate((np.diff(small, axis=0).ravel(), np.diff(small, axis=1).ravel()))
    return np.packbits(gradients > 4).tobytes()


def _fingerprint(cell):
    """Keep gradient signs, colour distribution, coverage and the Roman tier.

    Omit the variable digit band entirely. The bottom-right numeral *is* part
    of the identity for otherwise identical currency tiers and gem levels.
    """
    if min(cell.shape[:2]) < 28:
        return None
    art = cv2.resize(cell, (70, 70), interpolation=cv2.INTER_AREA)[24:66, 4:66]
    gray = cv2.cvtColor(art, cv2.COLOR_BGR2GRAY)
    foreground = gray > 36
    if foreground.mean() < .04 or gray.std() < 9:
        return None
    hsv = cv2.cvtColor(art, cv2.COLOR_BGR2HSV)[foreground]
    # Saturation weights emphasise the liquid over the similar glass bottles.
    hues = np.bincount(hsv[:, 0] // 15, weights=hsv[:, 1], minlength=12)
    colours = np.rint(hues / len(hsv)).astype(np.uint8)
    tier = read_level(cell, strict=True, intact=True) or 0
    metadata = bytes((tier, round(100 * foreground.mean())))
    return metadata + _shape(gray) + colours.tobytes()


def _shapes(cell):
    # A moved icon may shift by one pixel inside the rounded grid edges.
    # Compute offsets only for plausible candidates, never persist them.
    gray = cv2.cvtColor(cv2.resize(cell, (70, 70), interpolation=cv2.INTER_AREA),
                        cv2.COLOR_BGR2GRAY)
    return [int.from_bytes(_shape(gray[y:y+42, x:x+62]), "big")
            for x in (3, 4, 5) for y in (23, 24, 25)]


def _match(item, cell, signature, entries, kind):
    best = {}
    shapes = None
    for entry, reference in entries:
        # Stash slots often have lookalike or tier-specific art. Require both
        # the same slot and a visual match there. Inventory stacks can move.
        if kind != "inventory" and (entry["row"], entry["col"]) != (item["row"], item["col"]):
            continue
        # 2 metadata bytes, 212 gradient bits and 12 saturation-weighted hue bins.
        if signature[0] != reference[0] or abs(signature[1] - reference[1]) > 9:
            continue
        hue = sum(abs(a - b) for a, b in zip(signature[29:], reference[29:]))
        if hue > 42:
            continue
        if shapes is None:
            shapes = _shapes(cell)
        expected = int.from_bytes(reference[2:29], "big")
        distance = min((shape ^ expected).bit_count() for shape in shapes)
        score = 1 - distance / 212 - hue / 1020
        key = entry["item_id"]
        if score > best.get(key, (0,))[0]:
            best[key] = (score, entry)
    ranked = sorted(best.values(), key=lambda pair: pair[0], reverse=True)
    if not ranked:
        return None
    score, entry = ranked[0]
    # Rune variants share almost the entire glowing border and silhouette.
    minimum = .97 if kind == "inventory" and "rune" in entry["name"].casefold() else .92
    if score < minimum or (len(ranked) > 1 and score - ranked[1][0] < .05):
        return None
    # Overrule an existing ID only for a very close repeat of the specific
    # mistake that the user corrected. An unknown example cannot override it.
    if item.get("id") and item["id"] != entry["item_id"]:
        if score < .94 or entry.get("replaces") != item["id"]:
            return None
    return score, entry


def _inventory_count(engine, cell, item_id):
    # read_quantity can return one when no counter is visible. Require actual
    # glyph evidence as well, so unreadable digits stay out of the subtotal.
    count = engine.read_quantity(cell, exalted=item_id == "exalted")
    if not count:
        return None
    value, seen = engine._read_stack(cell, retry=True, min_score=engine.config.quantity_min_score)
    return int(count) if seen and value == count else None


class ItemLearning:
    def __init__(self, data, library=None, *, starter=()):
        self.data = data
        self.library = data if library is None else library
        # Release examples are a read-only fallback, never imported into the
        # user's library. Personal labels keep priority even across upgrades.
        self.starter = starter

    def included(self):
        return self.starter if self.starter and self.library.read("starter_enabled", True) is True else ()

    def set_starter(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Choose whether to use the included examples.")
        self.library.put("starter_enabled", enabled)
        return self.state()

    def state(self):
        keys = ("id", "item_id", "name", "kind", "row", "col", "scan_id", "when", "thumbnail")
        def display(entries):
            return [{key: entry[key] for key in keys if key in entry} for entry in entries]
        result = {"entries": display(self.library.read("learning", []))}
        if self.starter:
            result.update(starter=display(self.starter), starter_enabled=bool(self.included()))
        return result

    def export_library(self):
        return library.export_library(self.library)

    def import_library(self, payload):
        return library.import_library(self.library, payload)

    def action(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Invalid learning request.")
        with self.data.lock, self.library.lock:
            entries = self.library.read("learning", [])
            if payload.get("action") == "forget":
                kept = [entry for entry in entries if entry["id"] != payload.get("id")]
                if len(kept) == len(entries):
                    raise ValueError("This example is no longer saved.")
            elif payload.get("action") == "teach":
                taught = self._example(payload)
                # Teaching the same example again corrects its label.
                key = library.lesson_key(taught)
                kept = []
                for entry in entries:
                    if library.lesson_key(entry) != key:
                        kept.append(entry)
                    elif entry.get("thumbnail"):
                        taught.setdefault("thumbnail", entry["thumbnail"])
                kept.insert(0, taught)
            else:
                raise ValueError("Choose Teach or Forget.")
            self.library.put("learning", kept)
            return self.state()

    def _example(self, payload):
        kind, row, col = (payload.get(key) for key in ("kind", "row", "col"))
        if (kind not in ITEM_PANELS or type(row) is not int or type(col) is not int
                or row < 0 or col < 0):
            raise ValueError("Choose a scanned item slot.")
        for key in ("scan_id", "item_id", "name"):
            text = payload.get(key)
            if not isinstance(text, str) or not text.isprintable() or not text.strip() or len(text) > 200:
                raise ValueError("Choose a saved scan and an item name.")
        # Trust only the descriptor stored on the original reading. An edit
        # or a fabricated client payload cannot supply an image signature.
        scan = next((s for s in self.data.read("scans", []) if s["id"] == payload["scan_id"]), {})
        panel = scan.get("inventory" if kind == "inventory" else "tab") or {}
        item = next((i for i in panel.get("items", [])
                     if i.get("row") == row and i.get("col") == col), {})
        signature = item.get("fingerprint")
        if (panel.get("kind") != kind or item.get("ignored")
                or not isinstance(signature, str) or not library.SIGNATURE.fullmatch(signature)
                or item.get("span_rows", 1) != 1 or item.get("span_cols", 1) != 1):
            raise ValueError("No icon fingerprint for this slot. Teach from a new scan.")
        entry = dict(id=str(uuid4()), scan_id=scan["id"], kind=kind, row=row, col=col,
                     item_id=payload["item_id"].strip(), name=payload["name"].strip(),
                     replaces=item.get("detected_id", item.get("id")), fingerprint=signature,
                     when=datetime.now(timezone.utc).isoformat())
        library.attach_thumbnail(self.data, entry)
        return entry

    def annotate(self, kind, items, crop, engine=None):
        """Attach teachable signatures and apply only explicit saved labels."""
        entries = [(e, bytes.fromhex(e["fingerprint"])) for e in self.library.read("learning", [])
                   if e["kind"] == kind and library.SIGNATURE.fullmatch(e.get("fingerprint", ""))]
        personal = {library.lesson_key(e) for e, _ in entries}
        starter = [(e, bytes.fromhex(e["fingerprint"])) for e in self.included()
                   if e["kind"] == kind and library.lesson_key(e) not in personal]
        for item in items:
            if item.get("ignored") or item.get("span_rows", 1) != 1 or item.get("span_cols", 1) != 1:
                continue
            cell = crop(item)
            signature = _fingerprint(cell)
            if signature:
                item["fingerprint"] = signature.hex()
                match = _match(item, cell, signature, entries, kind)
                if not match and starter:
                    match = _match(item, cell, signature, starter, kind)
                if match:
                    score, entry = match
                    # Preserve counts confirmed independently on this frame.
                    # Specialist readers already perform their own digit checks.
                    count = item.get("quantity")
                    if kind == "inventory" and count is None and not item.get("id") and engine is not None:
                        count = _inventory_count(engine, cell, entry["item_id"])
                    item.update(detected_id=item.get("id"), id=entry["item_id"], name=entry["name"], learned=True,
                                quantity=count, confidence=round(score, 4), pending=count is None)
                    item.pop("review_reason", None)
            if item.get("pending"):
                item.setdefault("review_reason", "Check stack count" if item.get("id")
                                else "Check item identity" if item.get("quantity") else "Check item and count")
            elif engine is not None and item.get("quantity") and hasattr(engine, "_read_stack"):
                # Check the corner independently of the icon. Some items
                # have no counter, so absent glyphs are not a disagreement.
                digits, visible, strength = engine._read_stack(cell, retry=False, scored=True)
                if visible and digits and (digits != item["quantity"] or strength < .76):
                    item["count_uncertain"] = True
