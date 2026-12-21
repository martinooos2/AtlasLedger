"""Position-aware inventory review and stash-only scans, using synthetic readings."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from atlas.scans import LocalData, Scanner


class InventoryReviewTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        self.data = LocalData(Path(folder.name))
        self.stack = dict(id="chaos", name="Chaos Orb", quantity=3, pending=False)
        self.data.append(dict(
            id="scan",
            inventory=dict(kind="inventory", items=[
                dict(self.stack, row=0, col=0),
                dict(id=None, name="Unknown", quantity=None, pending=True, row=4, col=11),
                dict(self.stack, row=2, col=5),
            ]),
            tab=dict(kind="currency", items=[dict(self.stack, row=7, col=12)]),
        ))

    def test_skip_identify_edit_and_add_keep_only_actual_inventory_slots(self):
        items = [dict(self.stack, row=2, col=5, quantity=8),
                 dict(self.stack, row=4, col=11), self.stack]
        for _ in range(2):
            self.data.update_capture(dict(scanId="scan", kind="inventory", items=items))
            self.assertEqual(self.data.read("scans", [])[0]["inventory"]["items"], items)
            self.assertEqual(self.data.read("inventory", {})["items"], items)

    def test_reject_stale_duplicate_and_invalid_slots_without_changing_history(self):
        before = self.data.read("scans", [])
        first = dict(self.stack, row=0, col=0)
        for invalid in [first, dict(self.stack, row=0), dict(self.stack, row=1, col=1),
                        dict(self.stack, row=True, col=1), dict(self.stack, row=2, col=5.0)]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.data.update_capture(dict(scanId="scan", kind="inventory", items=[first, invalid]))
            self.assertEqual(self.data.read("scans", []), before)

    def test_stash_review_is_independent_of_inventory_coordinates(self):
        self.data.update_capture(dict(scanId="scan", kind="currency",
                                      items=[dict(self.stack, row=7, col=12)]))
        self.assertEqual(self.data.read("stash/currency", {})["items"], [self.stack])

    def test_inventory_review_after_stash_only_updates_correct_mirror(self):
        self.data.append(dict(id="stash", method="F8", tab=dict(kind="currency", items=[])))
        self.assertEqual(self.data.read("inventory", {})["scan_id"], "scan")
        self.assertEqual(self.data.read("stash/currency", {})["scan_id"], "stash")
        with self.assertRaises(ValueError):
            self.data.update_capture(dict(scanId="stash", kind="inventory", items=[]))
        revised = [dict(self.stack, row=0, col=0, quantity=9)]
        self.data.update_capture(dict(scanId="scan", kind="inventory", items=revised))
        self.assertEqual(self.data.read("inventory", {})["items"], revised)
        self.assertNotIn("inventory", self.data.read("scans", [])[-1])

    def test_stash_traffic_preserves_inventory_window_and_previous_slots(self):
        def inventory(i):
            items = [dict(self.stack, row=1, col=4, quantity=i)]
            return dict(id=i, inventory=dict(kind="inventory", items=items), tab=None)

        def stash(i):
            return dict(id=i, tab=dict(kind="currency", items=[]))

        initial = [inventory(i) for i in range(1, 101)]
        initial[0]["tab"] = dict(kind="runes", items=[])
        self.data.put("scans", initial + [stash(i) for i in range(101, 201)])
        self.data.append(stash(201))
        history = self.data.read("scans", [])
        self.assertEqual(len(history), 200)
        self.assertEqual(history[:100], initial)
        self.assertEqual(history[100]["id"], 102)
        self.data.append(inventory(202))
        self.data.append(stash(203))
        self.data.append(inventory(204))
        self.data.append(stash(205))
        history = self.data.read("scans", [])
        self.assertEqual(history[0]["tab"]["kind"], "runes")
        self.assertEqual(history[1]["id"], 3)
        self.assertEqual(history[1]["previous_slots"], [dict(row=1, col=4, id="chaos", quantity=2)])
        self.assertEqual(sum("previous_slots" in s for s in history), 1)
        self.assertEqual(self.data.read("inventory", {})["scan_id"], 204)


class SinglePanelTests(unittest.TestCase):
    def setUp(self):
        with patch("atlas.scans.Reader"):
            self.scanner = Scanner(Path("."))

    def test_inventory_path_skips_stash_detection_even_on_a_full_screenshot(self):
        self.scanner.reader.read.return_value = dict(rect=dict(width=840), width=3440, items=[])
        with patch("atlas.scans.scan_tab", side_effect=AssertionError("unexpected tab read")):
            result = self.scanner.scan_inventory(b"full screenshot")
        self.assertEqual(result["inventory"]["kind"], "inventory")
        self.assertIsNone(result["tab"])
        self.assertEqual(set(result), {"id", "when", "inventory", "tab", "elapsed_ms"})

    def test_black_inventory_area_supports_layout_only_and_rejects_missing_stash(self):
        with Image.new("RGB", (2560, 1440)) as frame:
            with self.assertRaises(ValueError):
                self.scanner.scan_stash(frame)
            draw = ImageDraw.Draw(frame)
            draw.rectangle((302, 80, 584, 109), fill=(210, 185, 120))
            draw.rectangle((22, 1057, 861, 1059), fill="white")
            for n in range(1, 12):
                x, y = 22 + n * 70, 215 + n * 70
                draw.line((x, 215, x, 1055), fill="gray")
                draw.line((22, y, 862, y), fill="gray")
            scan = self.scanner.scan_stash(frame)
        self.scanner.reader.read.assert_not_called()
        self.assertEqual(set(scan), {"id", "when", "tab", "elapsed_ms"})
        self.assertEqual(scan["tab"]["kind"], "standard")
        self.assertNotIn("items", scan["tab"])

    def test_specialist_uses_stash_reader_even_when_inventory_is_visible(self):
        for kind, reader in (("currency", "read_currency"), ("delirium", "read_delirium"),
                             ("ritual", "read_special"), ("runes", "read_fixed_page"),
                             ("kalguuran", "read_fixed_page"), ("soulcores", "read_fixed_page"),
                             ("idols", "read_fixed_page"), ("ancient", "read_fixed_page"),
                             ("essence", "read_special"), ("abyss", "read_abyss"),
                             ("fragments", "read_fixed_page"), ("breach", "read_fixed_page"),
                             ("expedition", "read_fixed_page")):
            with self.subTest(kind=kind), patch("atlas.scans.scan_tab", return_value={"kind": kind}), \
                    patch("atlas.scans." + reader, return_value={"items": []}) as read:
                scan = self.scanner.scan_stash(b"frame")
                self.assertEqual(scan["tab"]["kind"], kind)
                self.assertEqual(scan["tab"]["items"], [])
                read.assert_called_once()
                read.side_effect = ValueError("Incomplete tab")
                with self.assertRaisesRegex(ValueError, "Incomplete tab"):
                    self.scanner.scan_stash(b"frame")
        self.scanner.reader.read.assert_not_called()
