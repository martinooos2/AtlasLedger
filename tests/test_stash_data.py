"""Stash recovery and clearing using isolated synthetic profiles."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.wealth import WealthSessions


def stack(quantity):
    return dict(id="divine", name="Divine Orb", quantity=quantity, row=0, col=1, pending=False)


def reading(minute, kind=None, quantity=1):
    scan = dict(id=str(uuid4()), when=f"2026-12-01T10:{minute:02}:00+00:00")
    if kind:
        scan.update(method="F8", tab=dict(kind=kind, items=[stack(quantity)]))
    else:
        scan.update(method="Import", inventory=dict(kind="inventory", items=[stack(quantity)]), tab=None)
    return scan


def files(home):
    return {p.relative_to(home): p.read_bytes() for p in home.rglob("*") if p.is_file()}


class StashDataTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.folder = self.home / "profiles" / "default"
        self.data = LocalData(self.folder)

    def test_restart_recovers_missing_tabs_once_without_touching_inventory_or_loot(self):
        first, last = reading(1), reading(4, quantity=3)
        first["previous_slots"] = [stack(1)]
        currency = reading(2, "currency", 5)
        currency["file_modified"] = first["when"]
        currency["tab"]["items"].extend([
            dict(id=None, name="Unknown", quantity=4, pending=True),
            dict(id="chaos", name="Chaos Orb", quantity=None, pending=True),
        ])
        quad = reading(3, "quad")
        del quad["tab"]["items"]
        quad["tab"]["detail"] = "Layout only"
        for scan in (first, currency, quad, last):
            self.data.append(scan)
        self.data.put("scans", [first, last])
        before = files(self.folder)
        loot = Snapshots(self.data).state()
        reopened = LocalData(self.folder)
        with patch.object(reopened, "append", side_effect=AssertionError("unexpected new scan")):
            self.assertEqual(reopened.restore_stash(), 2)
        self.assertEqual(reopened.read("scans", []), [first, currency, quad, last])
        self.assertEqual(Snapshots(reopened).state(), loot)
        self.assertEqual(WealthSessions(reopened).state()["available"], ["currency", "inventory"])
        after = files(self.folder)
        self.assertEqual([p for p in after if after[p] != before.get(p)], [Path("scans.json")])
        with patch("atlas.scans._write_json", side_effect=AssertionError("unexpected rewrite")):
            self.assertEqual(LocalData(self.folder).restore_stash(), 0)

    def test_repair_missing_and_stale_mirrors_with_corrected_and_explicit_empty_tabs(self):
        empty, corrected, failed = reading(1, "currency"), reading(2, "runes"), reading(3, "runes")
        empty["tab"]["items"] = []
        corrected["tab"].update(checked=True, items=[stack(7)])
        del failed["tab"]["items"]
        scans = [empty, corrected, failed]
        self.data.append(reading(4, "currency", 90))
        self.data.put("scans", scans)
        self.assertEqual(self.data.restore_stash(), 0)
        self.assertEqual(self.data.read("scans", []), scans)
        self.assertEqual(self.data.read("stash/currency", {})["items"], [])
        self.assertTrue(self.data.read("stash/runes", {})["checked"])
        self.data.put("scans", [failed])
        self.assertEqual(self.data.restore_stash(), 2)
        self.assertEqual(self.data.read("scans", []), scans)

    def test_rejoin_legacy_inventory_without_duplicating_ids_or_overwriting_other_layouts(self):
        mixed = reading(1)
        mixed["tab"] = reading(1, "ritual")["tab"]
        self.data.append(mixed)
        self.data.put("scans", [dict(mixed, tab=None)])
        self.assertEqual(self.data.restore_stash(), 1)
        self.assertEqual(self.data.read("scans", []), [mixed])
        self.data.put("stash/gems", dict(self.data.read("stash/ritual", {}), kind="gems"))
        self.assertEqual(self.data.restore_stash(), 0)
        self.assertEqual(self.data.read("scans", []), [mixed])

    def test_malformed_or_mismatched_mirrors_cannot_add_scans_or_inventory(self):
        valid = reading(1, "currency")
        self.data.append(valid)
        (self.folder / "scans.json").unlink()
        saved = self.data.read("stash/currency", {})
        self.data.put("stash/runes", dict(saved, scan_id=str(uuid4())))
        self.data.put("stash/ritual", dict(kind="ritual", items=[]))
        for kind, changes in (("gems", dict(items=[None])), ("abyss", dict(items=[stack(-1)])),
                              ("ancient", dict(when="bad date")), ("standard", dict(items="not a list")),
                              ("inventory", {}), ("idols", dict(inventory=reading(1)["inventory"]))):
            self.data.put("stash/" + kind, dict(saved, scan_id=str(uuid4()), kind=kind, **changes))
        (self.folder / "stash/essence.json").write_text("{")
        self.assertEqual(self.data.restore_stash(), 1)
        self.assertEqual(self.data.read("scans", []), [valid])
        self.assertEqual(Snapshots(self.data).state()["snapshots"], [])

    def test_no_writes_for_new_profile_and_no_overwrite_of_unreadable_ledger(self):
        self.assertEqual(self.data.restore_stash(), 0)
        self.assertEqual(self.data.clear_stash(), {"cleared": 0})
        self.assertFalse(self.folder.exists())
        self.data.append(reading(1, "currency"))
        (self.folder / "scans.json").write_text("[")
        before = files(self.home)
        for action in (self.data.restore_stash, self.data.clear_stash):
            with self.assertRaises(ValueError):
                action()
            self.assertEqual(files(self.home), before)

    def test_clear_removes_all_stash_versions_and_stash_previews_only_in_active_profile(self):
        mixed, stash, last = reading(1), reading(2, "currency", 90), reading(3, quantity=4)
        mixed["tab"] = reading(1, "currency", 7)["tab"]
        mixed["previous_slots"] = [stack(1)]
        for scan in (mixed, stash, last):
            self.data.append(scan)
        self.data.put("stash/quad", dict(kind="quad", detail="Layout only"))
        self.data.put("stash/notes", {"notes": "private"})
        self.data.put("review-images/notes", dict(kind="currency", slots={}))
        inventory_cache = "review-images/" + mixed["id"]
        stash_cache = "review-images/" + stash["id"]
        orphan = "review-images/" + str(uuid4())
        self.data.put(inventory_cache, dict(kind="inventory", slots={"0:1": "/9j/"}))
        for key in (stash_cache, orphan):
            self.data.put(key, dict(kind="currency", slots={"0:1": "/9j/"}))
        for name in ("prices", "preferences", "tabs", "tab_colors", "tracking", "snapshots",
                     "map_history", "inventory_history", "sync", "learning", "sessions/" + str(uuid4())):
            self.data.put(name, {})
        LocalData(self.home).put("learning", [dict(thumbnail="/9j/")])
        LocalData(self.home / "profiles" / "other").append(reading(1, "currency"))
        wealth = WealthSessions(self.data)
        wealth.action({"action": "start"})
        loot = Snapshots(self.data).state()
        before = files(self.home)
        for filename in ("scans", "stash/currency", "stash/quad", stash_cache, orphan):
            del before[Path("profiles/default") / (filename + ".json")]

        self.assertEqual(self.data.clear_stash(), {"cleared": 2})
        reopened = LocalData(self.folder)
        self.assertEqual(reopened.restore_stash(), 0)
        self.assertEqual(reopened.read("scans", []), [dict(mixed, tab=None), last])
        self.assertEqual(Snapshots(reopened).state(), loot)
        self.assertEqual(WealthSessions(reopened).state()["available"], ["inventory"])
        self.assertEqual(reopened.clear_stash(), {"cleared": 0})
        after = files(self.home)
        del after[Path("profiles/default/scans.json")]
        self.assertEqual(after, before)

    def test_clear_rollback_on_locked_mirror_or_failed_ledger_write(self):
        for scan in (reading(1, "currency"), reading(2, "runes"), reading(3)):
            self.data.append(scan)
        self.data.put("review-images/" + str(uuid4()), dict(kind="runes", slots={}))
        before = files(self.home)
        rename = Path.rename

        def lock_runes(path, target):
            if path.name == "runes.json":
                raise PermissionError("locked")
            return rename(path, target)

        for failure in (patch.object(Path, "rename", lock_runes),
                        patch("atlas.scans.os.replace", side_effect=OSError("disk full"))):
            with failure, self.assertRaises(OSError):
                self.data.clear_stash()
            self.assertEqual(files(self.home), before)
            self.assertEqual(LocalData(self.folder).restore_stash(), 0)
        self.assertEqual(self.data.clear_stash(), {"cleared": 2})
        self.assertEqual(LocalData(self.folder).restore_stash(), 0)

    def test_linked_mirrors_are_neither_read_nor_overwritten(self):
        other = LocalData(self.home / "other")
        other.append(reading(1, "currency"))
        self.data.put("scans", [])
        path = self.folder / "stash/currency.json"
        path.parent.mkdir()
        path.hardlink_to(other.folder / "stash/currency.json")
        before = files(other.folder)
        self.assertEqual(self.data.restore_stash(), 0)
        self.data.append(reading(2, "currency", 8))
        with self.assertRaises(OSError):
            self.data.clear_stash()
        self.assertEqual(files(other.folder), before)
        self.assertTrue(path.samefile(other.folder / "stash/currency.json"))
        self.assertEqual(self.data.read("scans", [])[0]["tab"]["items"], [stack(8)])
