import unittest
from io import BytesIO
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

from atlas.special import _counter, _identify, _slots, read_special


def panel(kind, height=1440, occupied=False):
    """Artificial borders and one optional token, with no game assets."""
    frame = Image.new("RGB", (1920, 1440))
    draw = ImageDraw.Draw(frame)
    for index, (x, y, d, _) in enumerate(_slots(kind)):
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
        for kind in ("runes", "ritual", "essence"):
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
        raw = panel("runes")
        for kind, data in (("normal", raw), ("ritual", raw), ("runes", b"xx")):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                read_special(self.reader, data, kind)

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
                                   "greater-essence-of-the-body", 274), (None, None))
        self.assertEqual(_identify(self.engine, self.cell, "essence",
                                   item.id, 274), (item, 0.99))

    def test_special_runes_require_matching_inscription(self):
        item = SimpleNamespace(id="example", category="Runes")
        self.engine._read_occupied_cell.return_value = (item, 0.99, 1)
        with patch("atlas.special._rune_detail", return_value=0.96):
            self.assertEqual(_identify(self.engine, self.cell, "runes", None, 909),
                             (None, None))

    def test_missing_digits_do_not_become_a_single_item(self):
        self.engine._read_stack.return_value = (1, False, 1.0)
        self.assertIsNone(_counter(self.engine, self.cell))
        self.engine._read_stack.side_effect = [(1, False, 0), (12, True, .95), (12, True, .9)]
        self.assertEqual(_counter(self.engine, self.cell), 12)
