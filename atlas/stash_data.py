"""Reconcile per-layout readings and clear current stash data for one profile."""
from contextlib import ExitStack, suppress
from datetime import datetime
import json
import stat
from uuid import uuid4

from . import review_images
from .panels import TAB_ORDER


def latest_tabs(scans):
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


def check_path(path, *, directory=False):
    """Return file information or None for a missing path. Never follow links."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    regular = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not regular or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError(f"Check {path.name} in your profile folder. Links are not supported.")
    return info


def _ledger(data):
    check_path(data.folder, directory=True)
    check_path(data.folder / "scans.json")
    scans = data.read("scans", [])
    if not isinstance(scans, list) or not all(isinstance(s, dict) for s in scans):
        raise ValueError("Check scans.json in your profile folder.")
    for scan in scans:
        tab = scan.get("tab")
        if tab and (not isinstance(tab, dict) or not isinstance(tab.get("kind"), str)):
            raise ValueError("Check the saved stash tabs in scans.json.")
    return scans


def snapshot(scan, panel):
    saved = dict(scan_id=scan.get("id"), when=scan.get("when"))
    for key in ("method", "file_modified"):
        if key in scan:
            saved[key] = scan[key]
    saved.update(panel)
    return saved


def _valid_stack(item):
    if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
        return False
    key, quantity = item.get("id"), item.get("quantity")
    # A pending stack can have a count without a match or a match without a count.
    if key is not None and (not isinstance(key, str) or not key.strip()):
        return False
    if quantity is not None and (type(quantity) is not int or not 1 <= quantity <= 2**53 - 1):
        return False
    return item.get("pending") is True or (key is not None and quantity is not None)


def _read_sidecar(path, limit=16 * 1024 * 1024):
    info = check_path(path)
    if info and info.st_size <= limit:
        with suppress(ValueError, RecursionError):
            saved = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                return saved
    return None


def _capture(saved, kind):
    """Unpack only a matching layout. Never promote other fields into an inventory."""
    if not saved or saved.get("kind") != kind or "inventory" in saved or "tab" in saved:
        return None
    with suppress(TypeError, ValueError, RecursionError, OverflowError):
        panel = saved.copy()
        key, when = panel.pop("scan_id", None), panel.pop("when", None)
        if not isinstance(key, str) or not key.strip() or not key.isprintable() or len(key) > 200:
            return None
        datetime.fromisoformat(when)
        items = panel.get("items", [])
        if not isinstance(items, list) or len(items) > 600 or not all(map(_valid_stack, items)):
            return None
        # A foreign mirror must not break JSON responses or future ledger writes.
        json.dumps(saved, allow_nan=False, ensure_ascii=False).encode("utf-8")
        scan = dict(id=key, when=when, tab=panel)
        for field in ("method", "file_modified"):
            if field in panel:
                scan[field] = panel.pop(field)
        return scan
    return None


def restore(data):
    scans = _ledger(data)
    folder = data.folder / "stash"
    try:
        check_path(folder, directory=True)
    except OSError:
        return 0
    latest = {kind: scans[i] for kind, i in latest_tabs(scans).items()}
    restored = 0
    for kind in TAB_ORDER:
        path = folder / (kind + ".json")
        try:
            saved = _read_sidecar(path)
        except OSError:
            continue
        current = latest.get(kind)
        # The ledger is committed before the mirror. Even a newer-looking
        # mirror cannot override a corrected reading or an explicit empty tab.
        if current and saved == snapshot(current, current["tab"]):
            continue
        scan = _capture(saved, kind)
        if current and ("items" in current["tab"] or not scan or "items" not in scan["tab"]):
            data._mirror(current, kind)
            continue
        if not scan:
            continue
        previous = next((s for s in scans if s.get("id") == scan["id"]), None)
        if previous is not None:
            # A legacy mixed scan may still own the inventory and the same ID.
            if (previous.get("when") != scan["when"]
                    or (previous.get("tab") and previous["tab"].get("kind") != kind)):
                continue
            previous["tab"] = scan["tab"]
        else:
            index = next((i for i, s in enumerate(scans) if str(s.get("when", "")) > scan["when"]), len(scans))
            scans.insert(index, scan)
        restored += 1
    if restored:
        # Bypass append: a recovered tab is not a new scan or inventory baseline.
        data.put("scans", scans)
    return restored


def _stash_previews(folder):
    if check_path(folder, directory=True):
        for path in folder.iterdir():
            if path.suffix == ".json" and review_images._SCAN_ID.fullmatch(path.stem):
                saved = _read_sidecar(path, review_images._CACHE_BYTES)
                if saved and saved.get("kind") in TAB_ORDER and isinstance(saved.get("slots"), dict):
                    yield path


def clear(data):
    scans = _ledger(data)
    retained, kinds = [], set()
    for scan in scans:
        tab = scan.get("tab")
        if not tab or tab.get("kind") in (None, "unknown", "inventory"):
            retained.append(scan)
            continue
        kinds.add(tab["kind"])
        if scan.get("inventory") is not None:
            retained.append(dict(scan, tab=None))

    files = []
    folder = data.folder / "stash"
    if check_path(folder, directory=True):
        for kind in TAB_ORDER:
            path = folder / (kind + ".json")
            if check_path(path):
                files.append(path)
                kinds.add(kind)
    files.extend(_stash_previews(data.folder / review_images._FOLDER))

    # Remove every recovery source from its recognized name BEFORE committing
    # the ledger. A locked file or failed atomic ledger write rolls back all moves.
    staged = []
    with ExitStack() as rollback:
        for path in files:
            temp = path.with_suffix("." + str(uuid4()) + ".tmp")
            path.rename(temp)
            rollback.callback(temp.rename, path)
            staged.append(temp)
        if retained != scans:
            data.put("scans", retained)
        rollback.pop_all()
    for temp in staged:
        with suppress(OSError):
            temp.unlink()
    return {"cleared": len(kinds)}
