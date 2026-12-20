"""Latest per-layout text snapshots are disposable views of scans.json."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.scans import LocalData


ROOT = Path(__file__).resolve().parents[1]


def stack(quantity):
    return {"id": "divine", "name": "Divine Orb", "quantity": quantity, "pending": False}


def capture(key, kind=None, quantity=5):
    tab = {"kind": kind, "name": "A custom label", "items": [stack(quantity)]} if kind else None
    return {"id": key, "when": "2026-12-20T14:00:00+00:00", "method": "F8",
            "inventory": {"kind": "inventory", "name": "Inventory", "items": [stack(1)]},
            "tab": tab}


class TabFileTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = LocalData(self.folder)

    def read(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def correct(self, key, kind, quantity):
        return self.store.update_capture({"scanId": key, "kind": kind, "items": [stack(quantity)]})

    def test_scans_and_single_panel_files_are_separate(self):
        first = capture("a", "currency")
        first["file_modified"] = "2026-12-20T13:59:54+00:00"
        self.store.append(first)
        self.assertEqual(self.read("scans.json"), [first])
        currency = self.read("stash/currency.json")
        self.assertEqual(currency, dict(scan_id="a", when=first["when"], method="F8",
                                        file_modified=first["file_modified"], **first["tab"]))
        self.assertEqual(self.read("inventory.json")["items"], [stack(1)])
        with patch("atlas.scans.os.replace", wraps=os.replace) as replace:
            self.store.append(capture("b", "runes", 3))
            self.store.append(capture("c"))
        self.assertEqual([call.args[1].name for call in replace.call_args_list],
                         ["scans.json", "inventory.json", "runes.json", "scans.json", "inventory.json"])
        self.assertEqual(self.read("stash/currency.json"), currency)
        self.assertEqual(self.read("stash/runes.json")["items"], [stack(3)])
        self.assertEqual(self.read("inventory.json")["scan_id"], "c")

    def test_failed_layout_then_corrections_and_explicit_empty(self):
        self.store.append(capture("old", "currency"))
        failed = capture("bad", "currency")
        del failed["tab"]["items"]
        self.store.append(failed)
        self.assertEqual(self.read("stash/currency.json")["scan_id"], "old")
        self.correct("old", "currency", 8)
        active = self.read("stash/currency.json")
        self.assertTrue(active["checked"])
        self.assertEqual(active["items"], [stack(8)])
        self.assertEqual(self.read("inventory.json")["scan_id"], "bad")
        self.correct("bad", "inventory", 2)
        self.assertEqual(self.read("inventory.json")["items"], [stack(2)])
        empty = capture("empty", "currency")
        empty["tab"]["items"] = []
        self.store.append(empty)
        self.correct("old", "currency", 4)
        self.correct("bad", "inventory", 7)
        self.assertEqual(self.read("stash/currency.json")["items"], [])
        self.assertEqual(self.read("inventory.json")["items"], [stack(1)])
        self.assertEqual(self.read("scans.json")[0]["tab"]["items"], [stack(4)])

    def test_no_writes_on_boot_and_backfill_on_first_capture(self):
        quad = capture("quad", "quad")
        del quad["tab"]["items"]
        quad["tab"]["detail"] = "Layout only"
        self.store.put("scans", [quad])
        reopened = LocalData(self.folder)
        self.assertEqual(reopened.read("scans", []), [quad])
        self.assertEqual(reopened.read("calibration", []), [])
        self.assertEqual([p.name for p in self.folder.iterdir()], ["scans.json"])
        reopened.append(capture("inv"))
        self.assertEqual(self.read("stash/quad.json")["detail"], "Layout only")
        self.assertNotIn("items", self.read("stash/quad.json"))

    def test_mirror_failure_preserves_previous_file_and_original_history(self):
        self.store.append(capture("a", "ritual"))
        original = os.replace

        def lock_ritual(source, dest):
            if dest.name == "ritual.json":
                raise PermissionError("locked")
            return original(source, dest)

        with patch("atlas.scans.os.replace", side_effect=lock_ritual):
            self.store.append(capture("b", "ritual", 7))
            self.correct("b", "ritual", 9)
        self.assertEqual(self.read("scans.json")[-1]["tab"]["items"], [stack(9)])
        self.assertEqual(self.read("inventory.json")["scan_id"], "b")
        self.assertEqual(self.read("stash/ritual.json")["scan_id"], "a")
        self.assertFalse(list(self.folder.rglob("*.tmp")))
        self.store.append(capture("c", "ritual", 11))
        self.assertEqual(self.read("stash/ritual.json")["items"], [stack(11)])

    def test_unrecognized_layout_cannot_choose_a_filename(self):
        for kind in ("../renamed", "unknown", "inventory", "fake", "CURRENCY"):
            self.store.append(capture(kind, kind))
        self.assertEqual({p.name for p in self.folder.iterdir()}, {"inventory.json", "scans.json"})
