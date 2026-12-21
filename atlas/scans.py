"""Read visible panels. Keep optional slot previews separate from structured readings."""
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import json
import os
from threading import RLock
from time import perf_counter

from PIL import Image

from .reader import Reader, _bgr, open_frame
from .tabs import scan_tab
from .abyss import read_abyss
from .fragments import LAYOUTS, read_fixed_page
from .panels import TAB_ORDER
from .currency import read_currency
from .gems import read_gems
from .delirium import read_delirium
from .special import read_special
from . import review_images


_STASH_KINDS = frozenset(TAB_ORDER)


def _latest_tabs(scans):
    """Same selection as latestCaptures in the UI, including explicitly empty tabs."""
    latest = {}
    for index, scan in enumerate(scans):
        tab = scan.get("tab")
        if not tab or tab.get("kind") in (None, "unknown", "inventory"):
            continue
        kind = tab["kind"]
        if kind not in latest or "items" in tab or "items" not in scans[latest[kind]]["tab"]:
            latest[kind] = index
    return latest


def _write_json(dest, value):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix("." + str(uuid4()) + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, allow_nan=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, dest)
    except Exception:
        with suppress(OSError):
            tmp.unlink()
        raise


class _Capture(dict):
    """Keep transient slot images out of JSON responses, mirrors and history."""
    def __init__(self, started, previews, **panels):
        super().__init__(id=str(uuid4()), when=datetime.now(timezone.utc).isoformat(),
                         elapsed_ms=round((perf_counter()-started)*1000, 2), **panels)
        self.review_images = previews


class Scanner:
    def __init__(self, root: Path):
        self.reader = Reader(root)
        self.learning = None
        self.lock = RLock()

    def _read_tab_items(self, raw, tab, previews=None):
        kind = tab["kind"]
        if kind == "currency":
            tab.update(read_currency(self.reader, raw))
        elif kind == "gems":
            tab.update(read_gems(self.reader, raw))
        elif kind == "abyss":
            tab.update(read_abyss(self.reader, raw))
        elif kind in LAYOUTS:
            tab.update(read_fixed_page(self.reader, raw, kind))
            count = len(tab["items"])
            tab["detail"] = f"{count} occupied slot{'s' if count != 1 else ''} detected."
        elif kind == "delirium":
            tab.update(read_delirium(self.reader, raw))
        elif kind in {"ritual", "essence"}:
            tab.update(read_special(self.reader, raw, kind))
        if (self.learning or previews is not None) and tab.get("items"):
            with open_frame(raw) as image:
                def crop(item):
                    rect = item["rect"]
                    x, y = rect["left"], rect["top"]
                    return _bgr(image.crop((x, y, x + rect["width"], y + rect["height"])))

                if previews is not None:
                    review_images.collect(previews, tab["items"], crop)
                if self.learning:
                    self.learning.annotate(kind, tab["items"], crop, getattr(self.reader, "_reader", None))

    def scan_stash(self, raw: bytes | Image.Image):
        """Read only the stash, even if a full frame contains inventory pixels."""
        with self.lock:
            started = perf_counter()
            tab = scan_tab(raw)
            if not tab or tab.get("kind") not in _STASH_KINDS:
                raise ValueError("Open a supported stash tab and move the cursor off the items.")
            previews = {}
            self._read_tab_items(raw, tab, previews)
            return _Capture(started, previews, tab=tab)

    def _inventory(self, raw, previews=None):
        inv = self.reader.read(raw, learning=self.learning, previews=previews)
        inv.update(kind="inventory", name="Inventory", detail="Character inventory")
        return inv

    def scan_inventory(self, raw: bytes | Image.Image):
        """Record inventory without detecting or reading any visible stash tab."""
        with self.lock:
            started = perf_counter()
            previews = {}
            inv = self._inventory(raw, previews)
            return _Capture(started, previews, inventory=inv, tab=None)

    def scan(self, raw: bytes | Image.Image, source=None):
        """Read a chosen Farming panel or prepare an offline calibration example."""
        with self.lock:
            started = perf_counter()
            inv = self._inventory(raw)
            if source == "inventory":
                return inv
            # A border around a cropped inventory is not a second panel.
            tab = scan_tab(raw) if inv["rect"]["width"] <= inv["width"] / 2 else None
            if tab and tab["kind"] == "unknown":
                tab = None
            if source and (not tab or tab["kind"] != source):
                raise ValueError("The selected stash layout is not visible. Use a full game screenshot with the same tab open.")
            if tab:
                try:
                    self._read_tab_items(raw, tab)
                except ValueError as exc:
                    if source:
                        raise
                    tab["detail"] = str(exc)
            if source:
                if "items" not in tab:
                    raise ValueError("Only the layout can be read for this stash tab.")
                return tab
            return dict(id=str(uuid4()), when=datetime.now(timezone.utc).isoformat(),
                        inventory=inv, tab=tab, elapsed_ms=round((perf_counter()-started)*1000, 2))


class LocalData:
    def __init__(self, folder: Path):
        self.folder = folder
        self.lock = RLock()

    def read(self, name, default):
        with self.lock:
            path = self.folder / (name + ".json")
            if not path.exists():
                return default
            return json.loads(path.read_text(encoding="utf-8"))

    def put(self, name, value):
        with self.lock:
            _write_json(self.folder / (name + ".json"), value)

    def _mirror(self, scan, kind, *, missing_only=False):
        # These are disposable views of scans.json. Only known internal keys
        # choose filenames, never a tab label, item name or screenshot path.
        if kind == "inventory":
            panel = scan.get("inventory")
            dest = self.folder / "inventory.json"
        elif kind in _STASH_KINDS:
            panel = scan.get("tab")
            dest = self.folder / "stash" / (kind + ".json")
        else:
            return
        if not panel:
            return
        with suppress(OSError):
            if missing_only and dest.exists():
                return
            snapshot = dict(scan_id=scan.get("id"), when=scan.get("when"))
            for key in ("method", "file_modified"):
                if key in scan:
                    snapshot[key] = scan[key]
            snapshot.update(panel)
            _write_json(dest, snapshot)

    def append(self, capture):
        with self.lock:
            scans = self.read("scans", [])
            scans.append(capture)
            # Keep each layout's latest snapshot even when only inventory
            # has been imported for a while. A failed read must not evict an
            # earlier count, but an explicitly empty stash does supersede it.
            latest = _latest_tabs(scans)
            pinned = set(latest.values())
            # Keep 100 inventory readings independently of the 100 most recent
            # events. Cycling the stash cannot evict a map's inventory history.
            inventories = [i for i, scan in enumerate(scans) if scan.get("inventory") is not None]
            pinned.update(inventories[-100:])
            if capture.get("inventory") is not None and len(inventories) > 100:
                # Only a new inventory advances this baseline. A pinned layout
                # can retain an even older inventory unrelated to this window.
                prior = scans[inventories[-101]]
                # Preserve the minimum input for reproducible map totals. Do
                # not archive the icon descriptor or a stash panel here.
                if getattr(self, "retain_loot", False):
                    history = self.read("inventory_history", {})
                    inv = prior["inventory"]
                    entry = {k: prior[k] for k in ("id", "when", "method") if k in prior}
                    if not history and "previous_slots" in prior:
                        entry["previous_slots"] = prior["previous_slots"]
                    entry["inventory"] = dict(
                        validated=inv.get("validated", True), checked=inv.get("checked", False),
                        items=[{k: i[k] for k in ("id", "name", "quantity", "pending", "row", "col") if k in i}
                               for i in inv["items"]])
                    history[prior["id"]] = entry
                    self.put("inventory_history", history)
                prior.pop("previous_slots", None)
                scans[inventories[-100]]["previous_slots"] = [
                    {k: i[k] for k in ("row", "col", "id", "quantity") if k in i}
                    for i in prior["inventory"]["items"]
                    if i.get("id") and not i.get("pending") and i.get("quantity") is not None
                ]
            retained = [scan for i, scan in enumerate(scans) if i >= len(scans) - 100 or i in pinned]
            self.put("scans", retained)
            with suppress(OSError):
                review_images.store(self, capture, retained)
            self._mirror(capture, "inventory")
            # Backfill missing files after an upgrade on the next real scan.
            for kind, index in latest.items():
                self._mirror(scans[index], kind, missing_only=index != len(scans) - 1)

    def correct_slot(self, payload, learning, catalog):
        """Correct a single reading without discarding other uncertain slots."""
        if not isinstance(payload, dict) or payload.get("action") not in ("teach", "correct"):
            raise ValueError("Select an item to correct or teach.")
        name, qty, kind, row, col = (payload.get(k) for k in ("name", "quantity", "kind", "row", "col"))
        if (type(qty) is not int or not 1 <= qty <= 2**53-1 or type(row) is not int or type(col) is not int
                or not isinstance(name, str) or not name.strip() or len(name) > 160 or not name.isprintable()):
            raise ValueError("Enter an item name and a positive whole quantity.")
        name = name.strip()
        item_id = next((k for k, n in catalog.items() if n.casefold() == name.casefold()),
                       "manual-" + name.casefold())
        name = catalog.get(item_id, name)
        with self.lock:
            scans = self.read("scans", [])
            scan = next((s for s in scans if s["id"] == payload.get("scan_id")), {})
            panel = scan.get("inventory" if kind == "inventory" else "tab") or {}
            item = next((i for i in panel.get("items", []) if (i.get("row"), i.get("col")) == (row, col)), None)
            if not item or not kind or panel.get("kind") != kind or item.get("ignored"):
                raise ValueError("This slot is no longer available. Reload the readings.")
            if payload["action"] == "teach":
                learning.action(dict(payload, item_id=item_id, name=name))
            item.setdefault("detected_id", item.get("id"))
            item.update(name=name, id=item_id, quantity=qty, pending=False, confirmed=True)
            item.pop("review_reason", None)
            panel["reviewed_at"] = datetime.now(timezone.utc).isoformat()
            self.put("scans", scans)
            if kind == "inventory":
                if scan is next(s for s in reversed(scans) if s.get("inventory")):
                    self._mirror(scan, kind)
            elif kind in _STASH_KINDS and scans[_latest_tabs(scans)[kind]] is scan:
                self._mirror(scan, kind)
            return scan

    def update_capture(self, payload):
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            raise ValueError("Invalid corrections.")
        if len(payload["items"]) > 600:
            raise ValueError("Too many stacks for one panel.")
        rows = []
        for item in payload["items"]:
            if (not isinstance(item, dict) or type(item.get("quantity")) is not int
                or not 1 <= item["quantity"] <= 2**53-1
                or any(not isinstance(item.get(k), str) or not item[k].strip()
                       or len(item[k]) > 200 for k in ("name", "id"))):
                raise ValueError("Every stack needs a name and a positive, whole quantity.")
            rows.append(dict(name=item["name"], id=item["id"], quantity=item["quantity"], pending=False))
        with self.lock:
            scans = self.read("scans", [])
            scan = next((s for s in scans if s["id"] == payload.get("scanId")), None)
            if not scan:
                raise ValueError("This scan is no longer available. Reload the page.")
            panel = scan.get("inventory") if payload.get("kind") == "inventory" else scan.get("tab")
            if not panel or panel["kind"] != payload.get("kind") or "items" not in panel:
                raise ValueError("No matching panel in this scan.")
            if panel["kind"] == "inventory":
                # The editor retains each source cell even when other rows are skipped.
                # New manual stacks have no cell. Never infer one from list order.
                slots = {(i["row"], i["col"]) for i in panel["items"]
                         if type(i.get("row")) is int and type(i.get("col")) is int}
                for item, corrected in zip(payload["items"], rows):
                    if "row" not in item and "col" not in item:
                        continue
                    row, col = item.get("row"), item.get("col")
                    if (type(row) is not int or type(col) is not int
                            or not (0 <= row < 5 and 0 <= col < 12)
                            or (row, col) not in slots):
                        raise ValueError("Invalid or repeated inventory slot. Reload the scan.")
                    slots.remove((row, col))
                    original = next(i for i in panel["items"] if (i.get("row"), i.get("col")) == (row, col))
                    corrected.update(row=row, col=col)
                    if original.get("fingerprint"):
                        corrected.update(confirmed=True, detected_id=original.get("detected_id", original.get("id")))
                        corrected["fingerprint"] = original["fingerprint"]
            panel.update(items=rows, checked=True, reviewed_at=datetime.now(timezone.utc).isoformat())
            self.put("scans", scans)
            kind = panel["kind"]
            if kind == "inventory":
                if scan is next(s for s in reversed(scans) if s.get("inventory") is not None):
                    self._mirror(scan, kind)
            elif kind in _STASH_KINDS and scans[_latest_tabs(scans)[kind]] is scan:
                self._mirror(scan, kind)
            return scan
