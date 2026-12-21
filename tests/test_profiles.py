"""Migrate only synthetic portable installations, never the player's folders."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from atlas.profiles import Profiles
from atlas.scans import LocalData


def lesson(label, signature="a"):
    return dict(id=str(uuid4()), scan_id=str(uuid4()), kind="inventory", row=2, col=1,
                item_id=label.lower(), name=label, fingerprint=signature * 82)


def contents(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.root = home / "AtlasLedger"
        self.desktop = home / "Desktop"
        self.app = self.desktop / "Atlas-Ledger-0.21-Windows-x64" / "Atlas Ledger"
        self.old = self.desktop / "Atlas-Ledger-0.20-Windows-x64" / "Atlas Ledger" / "local"
        self.other = home / "Archive" / "Other copy" / "local"

    def start(self):
        return Profiles(self.root, self.app, search_roots=[self.desktop])

    def test_default_search_is_limited_to_release_and_portable_folder_layouts(self):
        home = self.root.parent
        app = home / "Tools" / "Atlas-Ledger-0.21" / "Atlas Ledger"
        drive = home / "Cloud"
        locations = [
            self.old, home / "Downloads" / "AtlasLedger" / "local",
            home / "Documents" / "Atlas Ledger 0.18" / "local",
            home / "OneDrive" / "Desktop" / "Atlas Ledger" / "local",
            drive / "Documents" / "AtlasLedger" / "local",
            home / "Tools" / "Atlas-Ledger-0.17" / "Atlas Ledger" / "local",
        ]
        for folder in locations:
            LocalData(folder).put("scans", [])
        LocalData(home / "Documents" / "Unrelated" / "Atlas Ledger" / "local").put("scans", [])
        with patch.object(Path, "home", return_value=home), \
                patch.dict("os.environ", OneDrive=str(drive), OneDriveConsumer="", OneDriveCommercial=""):
            manager = Profiles(self.root, app)
        self.assertCountEqual([Path(c["path"]) for c in manager.state()["candidates"]], locations)

    def test_find_only_nearby_ledgers_and_refresh_explicit_sources(self):
        LocalData(self.app / "local").put("market", {"rates": {}})
        LocalData(self.desktop / "Unrelated" / "local").put("preferences", {})
        LocalData(self.other).put("preferences", {"market": False})
        manager = self.start()
        self.assertFalse(manager.pending)
        self.assertEqual(manager.state()["candidates"], [])
        self.assertEqual(manager.folder, self.root / "profiles" / "default")
        self.assertTrue((manager.folder / "market.json").is_file())

        LocalData(self.old).put("scans", [])
        old, = manager.discover("")["candidates"]
        self.assertEqual(old["path"], str(self.old))
        self.assertIn("0.20", old["name"])
        found = manager.discover(f'"{self.other.parent}"')["found"]
        self.assertEqual(manager.discover(self.other)["found"], found)
        self.assertEqual([x["id"] for x in manager.discover("")["candidates"]], [old["id"], found])
        self.assertFalse(self.start().pending)  # Existing profiles keep running on subsequent launches.
        (self.other / "preferences.json").unlink()
        with self.assertRaises(ValueError):
            manager.apply(dict(active=found, imports=[found]))
        self.assertEqual(manager.discover("")["candidates"], [old])

    def test_first_run_waits_for_choice_and_can_decline_without_losing_source(self):
        LocalData(self.app / "local").put("prices", {"chaos": .5})
        manager = self.start()
        self.assertTrue(manager.pending)
        self.assertTrue(self.start().pending)
        self.assertFalse((manager.folder / "prices.json").exists())
        manager.apply(dict(imports=[], active="default"))
        self.assertFalse(self.start().pending)
        self.assertEqual(len(self.start().state()["candidates"]), 1)

    def test_keep_separate_histories_and_merge_lesson_conflicts_in_selection_order(self):
        first, second = LocalData(self.old), LocalData(self.other)
        first.put("scans", [{"id": "first"}])
        second.put("scans", [{"id": "second"}])
        first.put("learning", [lesson("First"), lesson("Extra", "b")])
        second.put("learning", [lesson("Second")])
        session, scan = str(uuid4()), str(uuid4())
        first.put(f"sessions/{session}", {"id": session})
        first.put(f"review-images/{scan}", {"kind": "inventory", "slots": {}})
        first.put("stash/fragments", {"items": []})
        first.put("inventory", {"items": []})
        first.put("active_session", None)
        first.put("inventory_history", {})
        first.put("snapshots", {"deleted": None})
        first.put("tracking", {"idle_minutes": 12, "exclude": []})
        first.put("preferences", {"market": False})
        first.put("prices", {"chaos": 0.1})
        first.put("sync", ["fragments"])
        first.put("tabs", {"fragments": "Shards"})
        first.put("tab_colors", {"fragments": "#00ff44"})
        first.put("auto_scan", False)
        first.put("idle", [])
        first.put("map_history", {"maps": {}})
        (self.old / "farming.jsonl").write_bytes(b'{"id":"old"}\n')
        selected = contents(self.old)
        del selected[Path("learning.json")]
        for file in ("private", "sessions/notes", "review-images/private", "stash/unknown", "web/scans"):
            first.put(file, {"other": True})
        (self.old / "screen.png").write_bytes(b"private")
        old_bytes, other_bytes = contents(self.old), contents(self.other)

        manager = self.start()
        a, = manager.state()["candidates"]
        b = manager.discover(self.other)["found"]
        counts = manager.apply(dict(imports=[b, a["id"]], active=a["id"]))
        self.assertEqual(counts, {"added": 2, "skipped": 1, "thumbnails": 0})
        self.assertEqual(contents(manager.folder), selected)
        self.assertEqual({e["name"] for e in manager.library.read("learning", [])}, {"Second", "Extra"})
        LocalData(manager.folder).put("prices", {"chaos": .2})
        manager.apply(dict(active=b))
        self.assertEqual(LocalData(manager.folder).read("scans", []), [{"id": "second"}])
        self.assertFalse((manager.folder / "prices.json").exists())
        restarted = self.start()
        self.assertEqual(restarted.folder, manager.folder)
        self.assertEqual(len(restarted.state()["profiles"]), 3)
        self.assertFalse(restarted.pending)
        self.assertEqual(restarted.state()["candidates"], [])
        with self.assertRaises(ValueError):
            restarted.discover(self.other)
        restarted.apply(dict(active=a["id"]))
        self.assertEqual(LocalData(restarted.folder).read("prices", {}), {"chaos": .2})
        self.assertEqual((contents(self.old), contents(self.other)), (old_bytes, other_bytes))

    def test_seed_public_prices_keep_newer_cache_and_never_overwrite_managed_changes(self):
        public = LocalData(self.app / "local")
        old = LocalData(self.old)
        keys = ("market", "socket_prices", "abyss_prices", "fragment_prices", "expedition_prices", "drop_prices")
        for key in keys:
            public.put(key, dict(as_of="2026-09-10T00:00:00Z", rates={}))
        old.put("prices", {"wisdom": .25})
        old.put("market", dict(as_of="2026-08-01T10:00:00Z", rates={}))
        old.put("fragment_prices", dict(as_of="2026-10-01T11:00:00Z", rates={}))
        manager = self.start()
        key = manager.state()["candidates"][0]["id"]
        manager.apply(dict(active=key, imports=[key]))
        data = LocalData(manager.folder)
        for name in keys:
            best = old if name == "fragment_prices" else public
            self.assertEqual(data.read(name, None), best.read(name, {}))
        self.assertEqual(data.read("prices", None), {"wisdom": .25})
        data.put("market", {"rates": {"chaos": .75}})
        (data.folder / "abyss_prices.json").unlink()
        self.start()
        self.assertEqual(data.read("market", {}), {"rates": {"chaos": .75}})
        self.assertEqual(data.read("abyss_prices", {}), public.read("abyss_prices", None))

    def test_unsafe_inputs_cannot_select_paths_or_import_managed_data(self):
        LocalData(self.old).put("scans", [])
        manager = self.start()
        key = manager.state()["candidates"][0]["id"]
        fake = manager.folder / "local"
        LocalData(fake).put("scans", [])
        for path in (None, {}, "relative/local", r"\\server\share\local", "//host/share/local",
                     self.old / ".." / "local", fake):
            with self.subTest(path=path), self.assertRaises(ValueError):
                manager.discover(path)
        for selection in (None, {}, dict(imports=[key], active="../other"), dict(active=key),
                          dict(imports=[key, key], active=key), dict(imports=[{}], active="default"),
                          dict(imports=[str(self.old)], active="default")):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                manager.apply(selection)
        self.assertTrue(manager.pending)
        self.assertFalse((self.root / "profiles.json").exists())
        manager.library.put("profiles", dict(active="../other",
                                             profiles=[dict(id="../other", name="Unsafe")]))
        with self.assertRaises(ValueError):
            self.start()

    def test_check_links_again_at_import_and_skip_linked_files(self):
        data = LocalData(self.old)
        data.put("scans", [])
        data.put("prices", {"chaos": 1})
        data.put("stash/currency", {"items": []})
        manager = self.start()
        key = manager.state()["candidates"][0]["id"]
        with patch("atlas.profiles._link", side_effect=lambda p: p == self.old.parent), \
                self.assertRaises(ValueError):
            manager.apply(dict(active=key, imports=[key]))
        with patch("atlas.profiles._offline", return_value=True), self.assertRaisesRegex(ValueError, "offline"):
            manager.apply(dict(active=key, imports=[key]))
        links = {self.old / "prices.json", self.old / "stash"}
        with patch("atlas.profiles._link", side_effect=lambda p: p in links):
            manager.apply(dict(active=key, imports=[key]))
        self.assertEqual(contents(manager.folder), {Path("scans.json"): b"[]"})

    def test_invalid_later_source_or_index_write_failure_leaves_everything_unpublished(self):
        LocalData(self.old).put("learning", [lesson("First")])
        manager = self.start()
        manager.library.put("learning", [lesson("Prior", "c")])
        first = manager.state()["candidates"][0]["id"]
        for filename, value in (("auto_scan", "false"), ("sync", {}), ("tabs", []),
                                ("scans", {}), ("tracking", {"exclude": None})):
            path = self.other / (filename + ".json")
            LocalData(self.other).put(filename, value)
            second = manager.discover(self.other)["found"]
            before = contents(self.root)
            with self.subTest(file=filename), self.assertRaisesRegex(ValueError, filename):
                manager.apply(dict(active=first, imports=[first, second]))
            self.assertEqual(contents(self.root), before)
            path.unlink()
        (self.other / "tabs.json").write_text("{")
        with self.assertRaisesRegex(ValueError, "tabs.json"):
            manager.apply(dict(active=first, imports=[first, second]))
        with patch.object(manager.library, "put", side_effect=OSError("disk full")), self.assertRaises(OSError):
            manager.apply(dict(active=first, imports=[first]))
        self.assertTrue(manager.pending)
        self.assertEqual(contents(self.root), before)
        self.assertEqual(list((self.root / "profiles").iterdir()), [manager.folder])
        manager.apply(dict(active=first, imports=[first]))
        self.assertEqual(len(manager.library.read("learning", [])), 2)
