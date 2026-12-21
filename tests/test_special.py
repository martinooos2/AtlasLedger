import unittest
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

from atlas.scans import Scanner
from atlas.special import _counter, _identify, _slots, read_special


def panel(kind, height=1440, occupied=False, offset=0):
    """Artificial borders and one optional token, with no game assets."""
    frame = Image.new("RGB", (1920, 1440))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((302, 80, 584, 109), fill=(210, 185, 120))
    draw.rectangle((22, 1057 + offset, 861, 1059 + offset), fill="white")
    for index, (x, y, d, _) in enumerate(_slots(kind)):
        y += offset
        draw.rectangle((x-d-1, y-d-1, x+d+1, y+d+1), outline="white", width=2)
        if occupied and index == 0:
            draw.rectangle((x-8, y-8, x+8, y+8), fill="red")
    buf = BytesIO()
    frame.resize((round(height * 4 / 3), height)).save(buf, "PNG")
    return buf.getvalue()


class SpecialTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine._read_stack.return_value = (4, True, 0.95)
        self.engine._read_occupied_cell.return_value = (None, 0.0, None)
        self.reader = SimpleNamespace(_reader=self.engine, _lock=Lock())
        self.cell = np.zeros((70, 70, 3), dtype=np.uint8)

    def test_empty_slots_are_not_counted(self):
        for kind in ("ritual", "essence"):
            with self.subTest(kind=kind):
                result = read_special(self.reader, panel(kind), kind)
                self.assertEqual(result["items"], [])
        self.engine._read_stack.assert_not_called()

    def test_rect_and_pending_scale_to_source(self):
        for height in (1440, 1080):
            with self.subTest(height=height):
                result = read_special(self.reader, panel("ritual", height, True), "ritual")
                item, = result["items"]
                self.assertTrue(item["pending"])
                self.assertIsNone(item["id"])
                self.assertEqual(item["quantity"], 4)
                self.assertEqual(item["rect"]["left"], round(275 * height / 1440))
                self.assertEqual(item["rect"]["top"], round(252 * height / 1440))
                self.assertEqual(result["validated"], height == 1440)

    def test_wrong_grid_and_bad_input_rejected(self):
        raw = panel("essence")
        for kind, data in (("normal", raw), ("ritual", raw), ("essence", b"xx")):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                read_special(self.reader, data, kind)

    def test_f8_reads_one_and_two_tab_rows_with_correct_preview(self):
        self.engine._match_cell.return_value = (None, 0.0)
        with patch("atlas.scans.Reader", return_value=self.reader):
            scanner = Scanner(Path("."))
        for kind, first_top in (("ritual", 252), ("essence", 243)):
            for height in (1080, 1440):
                for dy in (-47, 0):
                    with self.subTest(kind=kind, height=height, dy=dy):
                        scan = scanner.scan_stash(panel(kind, height, True, dy))
                        tab = scan["tab"]
                        self.assertEqual(tab["kind"], kind)
                        self.assertEqual(tab["rect"]["top"], round((212 + dy) * height / 1440))
                        item, = tab["items"]
                        self.assertEqual(item["quantity"], 4)
                        self.assertEqual(item["rect"]["top"], round((first_top + dy) * height / 1440))
                        with Image.open(BytesIO(b64decode(scan.review_images["0:0"]))) as preview:
                            center = (preview.width // 2, preview.height // 2)
                            self.assertGreater(preview.getpixel(center)[0], 200)
                        self.assertNotIn("inventory", scan)

    def test_arbitrary_displacement_still_rejected(self):
        with self.assertRaises(ValueError):
            read_special(self.reader, panel("ritual", offset=-23), "ritual")
        self.engine._read_occupied_cell.assert_not_called()

    def test_tiny_digits_require_manual_count_even_with_known_id(self):
        item = SimpleNamespace(id="omen", category="Ritual", name="Omen")
        self.engine._read_occupied_cell.return_value = (item, .99, 123)
        result = read_special(self.reader, panel("ritual", 720, True), "ritual")
        entry, = result["items"]
        self.assertEqual(entry["id"], "omen")
        self.assertIsNone(entry["quantity"])
        self.assertTrue(entry["pending"])
        self.engine._read_stack.assert_not_called()

    def test_wrong_tier_is_not_identified(self):
        item = SimpleNamespace(id="essence-of-the-body", category="Essences")
        self.engine._read_occupied_cell.return_value = (item, 0.99, 1)
        self.engine._match_cell.return_value = (item, 0.99)
        self.assertEqual(_identify(self.engine, self.cell, "essence",
                                   "greater-essence-of-the-body"), (None, None))
        self.assertEqual(_identify(self.engine, self.cell, "essence",
                                   item.id), (item, 0.99))

    def test_haste_and_alacrity_require_matching_family_and_tier(self):
        by_center = {(x, y): key for x, y, _, key in _slots("essence")}
        for y, family in ((517, "haste"), (598, "alacrity")):
            for col, tier in enumerate(("lesser-", "", "greater-", "perfect-")):
                key = by_center[574 + 73 * col, y]
                self.assertEqual(key, tier + "essence-of-" + family)
                item = SimpleNamespace(id=key, category="Essences")
                self.engine._read_occupied_cell.return_value = (item, .98, 1)
                self.assertEqual(_identify(self.engine, self.cell, "essence", key), (item, .98))

    def test_missing_digits_do_not_become_a_single_item(self):
        self.engine._read_stack.return_value = (1, False, 1.0)
        self.assertIsNone(_counter(self.engine, self.cell))
        self.engine._read_stack.side_effect = [(1, False, 0), (12, True, .95), (12, True, .9)]
        self.assertEqual(_counter(self.engine, self.cell), 12)
