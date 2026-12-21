"""Synthetic currency panel tests. No game screenshots are required."""

from io import BytesIO
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from atlas.currency import _SLOTS, read_currency
from atlas.reader import Reader


ROOT = Path(__file__).resolve().parents[1]


def _frame(height=1440, with_rims=True, occupied=True, offset=0):
    image = Image.new("RGB", (1920, 1440), (12, 12, 12))
    draw = ImageDraw.Draw(image)
    if with_rims:
        for x, y, _ in _SLOTS:
            y += offset
            draw.rectangle((x - 36, y - 36, x + 36, y + 36), outline="white", width=3)
    if occupied:
        x, y, _ = next(slot for slot in _SLOTS if slot[2] == "chaos")
        y += offset
        draw.rectangle((x - 27, y - 27, x - 20, y - 15), fill="white")
    if height != 1440:
        image = image.resize((round(height * 4 / 3), height))
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


class CurrencyTest(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine._read_occupied_cell.return_value = (
            SimpleNamespace(id="chaos", name="Chaos Orb"), 0.94, 1
        )
        self.engine.read_quantity.return_value = 1234
        self.reader = SimpleNamespace(_lock=Lock(), _reader=self.engine, _catalog={})

    def test_scaling_and_counter(self):
        for height in (1440, 1080, 2160):
            with self.subTest(height=height):
                result = read_currency(self.reader, _frame(height))
                self.assertEqual(result["validated"], height == 1440)
                item, = result["items"]
                self.assertEqual(item["id"], "chaos")
                self.assertEqual(item["quantity"], 1234)
                self.assertFalse(item["pending"])
                self.assertAlmostEqual(item["rect"]["width"], 70 * height / 1440, delta=1)

    def test_empty_stash(self):
        self.assertEqual(read_currency(self.reader, _frame(occupied=False))["items"], [])
        self.engine._read_occupied_cell.assert_not_called()

    def test_one_row_of_tab_labels(self):
        for height in (1080, 1440):
            with self.subTest(height=height):
                result = read_currency(self.reader, _frame(height, offset=-47))
                item, = result["items"]
                self.assertEqual((item["id"], item["quantity"]), ("chaos", 1234))
                self.assertEqual(item["rect"]["top"], round((646 - 47 - 35) * height / 1440))
                self.assertEqual(result["rect"]["top"], round((212 - 47) * height / 1440))

    def test_unknown_flexible_art_keeps_count_for_review_only(self):
        x, y, _ = _SLOTS[-7]
        buf = BytesIO()
        with Image.open(BytesIO(_frame(occupied=False))) as frame:
            ImageDraw.Draw(frame).rectangle((x-25, y-25, x-20, y-14), fill="white")
            frame.save(buf, format="PNG")
        self.engine._read_occupied_cell.return_value = (None, 0.71, None)
        self.engine.read_quantity.return_value = 7
        item, = read_currency(self.reader, buf.getvalue())["items"]
        self.assertIsNone(item["id"])
        self.assertEqual(item["quantity"], 7)
        self.assertTrue(item["pending"])
        self.assertEqual(item["review_reason"], "Flexible row 2, slot 1")

    def test_non_currency_layout(self):
        with self.assertRaisesRegex(ValueError, "currency stash"):
            read_currency(self.reader, _frame(with_rims=False))
        self.engine._read_occupied_cell.assert_not_called()

    def test_counter_disagreement(self):
        self.engine.read_quantity.side_effect = [10, 10, 1]
        item, = read_currency(self.reader, _frame())["items"]
        self.assertTrue(item["pending"])
        self.assertIsNone(item["quantity"])
        self.assertEqual(item["id"], "chaos")

    def test_scaled_fixed_stack_needs_agreeing_digit_masks(self):
        self.engine.read_quantity.return_value = None
        raw = _frame(1080)
        for readings, expected in (((103, 103, 103), 103), ((34, 345, 345), 345),
                                   ((103, 103, 108), None), ((103, 108, 108), None),
                                   ((103, None, 103), None), ((1, 1, 1), None)):
            with self.subTest(readings=readings), patch("atlas.fragments._counter", side_effect=readings):
                item, = read_currency(self.reader, raw)["items"]
                self.assertEqual(item["quantity"], expected)
                self.assertEqual(item["pending"], expected is None)

    def test_unexpected_art(self):
        self.engine._read_occupied_cell.return_value = (
            SimpleNamespace(id="divine", name="Divine Orb"), 0.99, 1
        )
        item, = read_currency(self.reader, _frame())["items"]
        self.assertTrue(item["pending"])
        self.assertIsNone(item["id"])
        self.assertIsNone(item["quantity"])


@unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
class CurrencyTierTests(unittest.TestCase):
    """Draw the shared orb artwork with separate numeral and quantity layers."""

    @classmethod
    def setUpClass(cls):
        cls.reader = Reader(ROOT)

    def read_slot(self, key, strokes, count, art="transmute"):
        x, y, _ = next(slot for slot in _SLOTS if slot[2] == key)
        tile = Image.new("RGB", (70, 70), (1, 1, 29))
        with Image.open(self.reader._catalog.get(art).icon_path) as source:
            orb = source.convert("RGBA").resize(tile.size)
            tile.paste(orb, mask=orb.getchannel("A"))
        draw = ImageDraw.Draw(tile)
        draw.rectangle((46, 47, 63, 64), fill="black")
        for n in range(strokes):
            draw.rectangle((48 + 5*n, 49, 49 + 5*n, 62), fill="white")
        left = 7
        for char in str(count):
            with Image.open(ROOT / "data/digits" / f"{char}.png") as glyph:
                mask = glyph.convert("L")
                tile.paste("white", (left, 20-mask.height, left+mask.width, 20), mask)
                left += mask.width + 1
        buf = BytesIO()
        with Image.open(BytesIO(_frame(occupied=False))) as frame:
            frame.paste(tile, (x - 35, y - 35))
            frame.save(buf, format="PNG")
        item, = read_currency(self.reader, buf.getvalue())["items"]
        return item

    def test_tiers_and_distinct_stack_counts(self):
        for key, strokes, count in (("transmute", 0, 15),
                                    ("greater-orb-of-transmutation", 2, 134),
                                    ("greater-orb-of-transmutation", 2, 1234),
                                    ("perfect-orb-of-transmutation", 3, 2)):
            with self.subTest(key=key, count=count):
                item = self.read_slot(key, strokes, count)
                self.assertEqual((item["id"], item["quantity"]), (key, count))
                self.assertFalse(item["pending"])

    def test_wrong_tier_or_family_in_greater_slot_requires_review(self):
        for art, strokes in (("transmute", 0), ("transmute", 3), ("aug", 2)):
            with self.subTest(art=art, strokes=strokes):
                item = self.read_slot("greater-orb-of-transmutation", strokes, 134, art)
                self.assertTrue(item["pending"])
                self.assertIsNone(item["id"])
                self.assertIsNone(item["quantity"])
