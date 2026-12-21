"""Read-only discovery of old portable ledgers and per-user profile storage."""
from contextlib import ExitStack, suppress
from datetime import datetime
from itertools import chain
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from uuid import uuid4

from .ledger import Ledger
from .library import migrate_learning
from .panels import TAB_ORDER
from .scans import LocalData
from .socket_prices import market_data


_ATLAS = re.compile(r"atlas[ _-]*ledger", re.I)
_UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
_PUBLIC = ("market", "socket_prices", "abyss_prices", "fragment_prices",
           "expedition_prices", "drop_prices", "essence_prices")
_PERSONAL = {
    "scans": list, "auto_scan": bool, "tracking": dict, "learning": list,
    "map_history": dict, "idle": list, "inventory_history": dict, "inventory": dict,
    "tabs": dict, "tab_colors": dict, "snapshots": dict, "sync": list,
    "active_session": (dict, type(None)), "prices": dict, "preferences": dict,
}
_EXAMPLES = ("calibration", "loot_test", "grotto_test", "fortress_test", "mire_test", "crop_test")


def _link(path):
    return path.is_symlink() or (os.name == "nt" and path.is_junction())


def _local(path):
    """Reject UNC/device names and mapped drives before probing any directories."""
    if not path.is_absolute() or ".." in path.parts or path.anchor.startswith(("\\", "//")):
        return False
    if os.name == "nt":
        import ctypes
        if (not re.fullmatch("[a-zA-Z]:", path.drive)
                or any(":" in p or p.endswith((" ", ".")) or Path(p).is_reserved() for p in path.parts[1:])
                or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6)):
            return False
    # Test from the drive down so a link can't redirect the next check.
    return not any(_link(p) for p in (*reversed(path.parents), path))


def _file(path):
    return not _link(path) and path.is_file() and path.stat().st_nlink == 1


def _offline(path):
    # OneDrive can list files whose contents have not been downloaded.
    return os.name == "nt" and path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_OFFLINE


def _personal_files(folder):
    for name in (*_PERSONAL, "farming"):
        path = folder / ("farming.jsonl" if name == "farming" else name + ".json")
        if _file(path):
            yield path
    for name in ("stash", "sessions", "review-images"):
        sub = folder / name
        if _link(sub) or not sub.is_dir():
            continue
        for path in sub.iterdir():
            known = path.stem in TAB_ORDER if name == "stash" else _UUID.fullmatch(path.stem)
            if known and path.suffix == ".json" and _file(path):
                yield path


def _locations(app_dir):
    yield app_dir.parent
    if _ATLAS.match(app_dir.parent.name):
        yield app_dir.parent.parent
    home = Path.home()
    bases = [home, home / "OneDrive"]
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key):
            bases.append(Path(os.environ[key]))
    for base in bases:
        if base != home:
            yield base
        for name in ("Desktop", "Downloads", "Documents"):
            yield base / name


def _nearby(base):
    if not _local(base) or not base.is_dir():
        return
    if _ATLAS.match(base.name):
        yield base / "local"
    for entry in sorted(p for p in base.iterdir() if _ATLAS.match(p.name)):
        yield entry / "local"
        yield entry / "Atlas Ledger" / "local"


def _price_date(value):
    with suppress(ValueError, TypeError, OSError, OverflowError):
        return datetime.fromisoformat(value.get("as_of")).timestamp()
    return float("-inf")


def _validate(path):
    """Reject bad startup files before publishing the profile or its lessons."""
    try:
        if path.name == "farming.jsonl":
            # Use the ledger's normal tolerance for interrupted final appends.
            Ledger(path).list()
            return
        value = json.loads(path.read_text(encoding="utf-8"))
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
        name = path.stem
        if not isinstance(value, _PERSONAL.get(name, list)):
            raise ValueError
        if name == "sync" and not all(isinstance(k, str) for k in value):
            raise ValueError
        if name == "scans" and not all(isinstance(row, dict) for row in value):
            raise ValueError
        if name == "tracking" and (type(value.get("idle_minutes")) is not int
                                   or not isinstance(value.get("exclude"), list)
                                   or not all(isinstance(k, str) for k in value["exclude"])):
            raise ValueError
        if name in ("tabs", "tab_colors") and not all(isinstance(v, str) for v in value.values()):
            raise ValueError
        if name == "prices" and not all(type(v) in (float, int) and 0 <= v <= 1e12 for v in value.values()):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError(f"Could not import {path.name}. Check the file in the old local folder.") from exc


class Profiles:
    """The index owns profile IDs. Clients can only select IDs previously offered."""

    def __init__(self, root, app_dir, search_roots=None):
        self.root = Path(root)
        self.app = Path(app_dir)
        self.search_roots = list(_locations(self.app) if search_roots is None else map(Path, search_roots))
        self.base = self.root / "profiles"
        if not _local(self.base) or any(_link(self.root / f) for f in ("profiles.json", "learning.json")):
            raise ValueError("Choose local Atlas Ledger storage without links.")
        self.library = LocalData(self.root)
        index = self.library.read("profiles", None)
        if index is None and not (self.root / "profiles.json").exists():
            self.active = "default"
            self.profiles = [{"id": self.active, "name": "Default"}]
        else:
            self._load(index)
        self.candidates = {}
        self._refresh()
        self.pending = index is None and bool(self.candidates)
        self._seed(self.folder)
        if index is None and not self.pending:
            self.library.put("profiles", dict(active=self.active, profiles=self.profiles))

    def _load(self, index):
        try:
            self.active = index["active"]
            self.profiles = index["profiles"]
            ids = set()
            for row in self.profiles:
                key = row["id"]
                if ((key != "default" and not _UUID.fullmatch(key)) or key in ids
                        or not isinstance(row["name"], str) or not isinstance(row.get("source", ""), str)
                        or _link(self.base / key)):
                    raise ValueError
                ids.add(key)
            if "default" not in ids or self.active not in ids:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Check profiles.json in your Atlas Ledger data folder.") from exc

    @property
    def folder(self):
        return self.base / self.active

    def state(self):
        return dict(active=self.active, pending=self.pending, profiles=[p.copy() for p in self.profiles],
                    candidates=[c.copy() for c in self.candidates.values()], root=str(self.root))

    def _source(self, path):
        if _local(path) and path.is_dir():
            path = path.resolve(strict=True)
            if (not path.is_relative_to(self.root) and not self.root.is_relative_to(path)
                    and next(_personal_files(path), None)):
                return path
        raise ValueError("Choose a local Atlas Ledger folder with personal data, without links.")

    def _offer(self, path):
        path = self._source(path)
        if any(Path(p["source"]) == path for p in self.profiles if p.get("source")):
            raise ValueError("This folder is already imported. Select its existing profile.")
        for row in self.candidates.values():
            if Path(row["path"]) == path:
                return row["id"]
        key = str(uuid4())
        parent = path.parent
        name = parent.name
        if name.lower() == "atlas ledger" and _ATLAS.match(parent.parent.name):
            name = parent.parent.name
        self.candidates[key] = dict(id=key, name=name, path=str(path))
        return key

    def _refresh(self):
        paths = [Path(c["path"]) for c in self.candidates.values()] + [self.app / "local"]
        for base in dict.fromkeys(self.search_roots):
            with suppress(OSError, ValueError):
                paths.extend(_nearby(base))
        valid = set()
        for folder in dict.fromkeys(paths):
            with suppress(OSError, ValueError):
                valid.add(self._offer(folder))
        self.candidates = {k: v for k, v in self.candidates.items() if k in valid}

    def discover(self, path):
        if not isinstance(path, (str, Path)):
            raise ValueError("Enter the full path to your old Atlas Ledger folder.")
        if not path:
            self._refresh()
            return self.state()
        folder = Path(str(path).strip().strip('"'))
        if folder.name.lower() != "local":
            folder = folder / "local"
        found = self._offer(folder)
        return dict(self.state(), found=found)

    def _seed(self, folder, legacy=None):
        if _link(folder):
            raise ValueError("Profile folders must not be links.")
        folder.mkdir(parents=True, exist_ok=True)
        public = self.app / "local"
        sources = [public] if _local(public) and public.is_dir() else []
        if legacy:
            sources.append(legacy)
        data = LocalData(folder)
        for name in _PUBLIC:
            target = folder / (name + ".json")
            if _link(target) or target.exists():
                continue
            choices = []
            for source in sources:
                with suppress(OSError, ValueError, RecursionError):
                    if _file(source / target.name) and not _offline(source / target.name):
                        value = LocalData(source).read(name, None)
                        if isinstance(value, dict):
                            choices.append(value)
            if choices:
                data.put(name, max(choices, key=_price_date))

    def _stage(self, candidate, folder, library):
        source = self._source(Path(candidate["path"]))
        self._seed(folder, source)
        examples = (source / (name + ".json") for name in _EXAMPLES)
        for old in chain(_personal_files(source), filter(_file, examples)):
            if _offline(old):
                raise ValueError(f"Make {old.name} available offline in the old folder before importing.")
            dest = folder / old.relative_to(source)
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(old, dest)
            if dest.parent == folder and dest.name != "learning.json":
                _validate(dest)
        data = LocalData(folder)
        try:
            market_data(data)
        except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
            raise ValueError("Check the saved prices in your old local folder.") from exc
        result = migrate_learning(library, data)
        (folder / "learning.json").unlink(missing_ok=True)
        return result

    def apply(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Choose a profile.")
        imports, active = payload.get("imports", []), payload.get("active")
        if (not isinstance(imports, list)
                or any(not isinstance(key, str) or key not in self.candidates for key in imports)
                or len(set(imports)) != len(imports)
                or active not in [p["id"] for p in self.profiles] + imports):
            raise ValueError("Select each folder once and choose a profile to open.")
        profiles = self.profiles.copy()
        counts = dict(added=0, skipped=0, thumbnails=0)
        if active not in imports:
            self._seed(self.base / active)
        with self.library.lock, TemporaryDirectory(dir=self.base) as temp, ExitStack() as rollback:
            stage = Path(temp)
            library = LocalData(stage)
            shared, updated = self.root / "learning.json", stage / "learning.json"
            if imports and shared.exists():
                shutil.copyfile(shared, updated)
            for key in imports:
                candidate = self.candidates[key]
                result = self._stage(candidate, stage / key, library)
                for label in counts:
                    counts[label] += result[label]
                profiles.append(dict(id=key, name=candidate["name"], source=candidate["path"]))

            # No change becomes selectable until every import has succeeded.
            for key in imports:
                dest = self.base / key
                (stage / key).rename(dest)
                rollback.callback(dest.rename, stage / key)
            if counts["added"] or counts["thumbnails"]:
                backup = stage / "previous.json"
                if shared.exists():
                    shutil.copyfile(shared, backup)
                os.replace(updated, shared)
                if backup.exists():
                    rollback.callback(os.replace, backup, shared)
                else:
                    rollback.callback(shared.unlink, missing_ok=True)
            self.library.put("profiles", dict(active=active, profiles=profiles))
            rollback.pop_all()

        self.active, self.profiles, self.pending = active, profiles, False
        for key in imports:
            del self.candidates[key]
        return counts
