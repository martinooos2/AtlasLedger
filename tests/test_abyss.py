"""Verify the staggered bone sockets and the row of eight Abyss omens."""
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from PIL import Image, ImageDraw

from atlas.abyss import _ROWS, read_abyss
from atlas.reader import Reader
from atlas.tabs import scan_tab


ROOT = Path(__file__).resolve().parents[1]


def frame(offset=0):
    image = Image.new("RGB", (1920, 1440))
    draw = ImageDraw.Draw(image)
    draw.rectangle((302, 80, 584, 109), fill=(210, 185, 120))
    draw.rectangle((22, 1057 + offset, 861, 1059 + offset), fill="white")
    for base, row in _ROWS:
        for x, _ in row:
            y = base + offset
            draw.rectangle((x-36, y-36, x+36, y+36), outline="white", width=2)
            draw.rectangle((x-17, y-17, x+17, y+17), fill=(36, 34, 30))
    return image


class AbyssTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine._read_stack.return_value = (4, True, 0.96)
        self.engine._match_cell.return_value = (SimpleNamespace(id="preserved-rib", name="Preserved Rib"), .96)
        self.reader = SimpleNamespace(_reader=self.engine, _lock=Lock())

    def test_dim_placeholders_and_both_tab_label_heights(self):
        for offset in (-47, 0):
            image = frame(offset)
            with self.subTest(offset=offset):
                result = scan_tab(image)
                self.assertEqual(result["kind"], "abyss")
                self.assertEqual(result["rect"]["top"], 215 + offset)
                self.assertEqual(read_abyss(self.reader, image)["items"], [])
        self.engine._match_cell.assert_not_called()
        self.engine._read_stack.assert_not_called()

    def test_incomplete_grid_rejected(self):
        image = frame()
        ImageDraw.Draw(image).rectangle((0, 900, 850, 1000), fill="black")
        with self.assertRaises(ValueError):
            read_abyss(self.reader, image)

    def test_gnawed_slot_cannot_confirm_preserved_lookalike(self):
        image = frame()
        ImageDraw.Draw(image).rectangle((345, 715, 365, 735), fill="white")
        item, = read_abyss(self.reader, image)["items"]
        self.assertIsNone(item["id"])
        self.assertEqual(item["quantity"], 4)
        self.assertTrue(item["pending"])

    def test_small_digits_and_missing_counter_are_pending(self):
        image = frame(-47)
        ImageDraw.Draw(image).rectangle((434, 669, 454, 689), fill="white")
        self.engine._read_stack.return_value = (1, False, 0)
        for h in (720, 1440):
            with self.subTest(height=h):
                scaled = image.resize((round(h * 4 / 3), h))
                self.assertEqual(scan_tab(scaled)["kind"], "abyss")
                item, = read_abyss(self.reader, scaled)["items"]
                self.assertEqual(item["id"], "preserved-rib")
                self.assertEqual(item["rect"]["top"], round((726 - 47 - 35) * h / 1440))
                self.assertIsNone(item["quantity"])
                self.assertTrue(item["pending"])
                if h == 720:
                    self.engine._read_stack.assert_not_called()

    @unittest.skipUnless((ROOT / "data/supplement/gnawed-rib.png").is_file()
                         and (ROOT / "data/cache/catalog.json").is_file(),
                         "Local Abyss templates unavailable")
    def test_all_slots_with_catalogue_icons_and_counters(self):
        reader = Reader(ROOT)
        image = frame(-47)
        counts = {"preserved-jawbone": 24, "preserved-rib": 51, "omen-of-the-liege": 45}
        expected = {}
        for base, row in _ROWS:
            for x, key in row:
                with Image.open(reader._catalog.get(key).icon_path) as source:
                    icon = source.convert("RGBA").resize((70, 70))
                tile = Image.new("RGB", icon.size, (1, 1, 29))
                tile.paste(icon, mask=icon.getchannel("A"))
                expected[key] = counts.get(key, 1)
                left = 7
                for char in str(expected[key]):
                    with Image.open(ROOT / "data/digits" / f"{char}.png") as glyph:
                        mask = glyph.convert("L")
                        tile.paste("white", (left, 20-mask.height, left+mask.width, 20), mask)
                        left += mask.width + 1
                image.paste(tile, (x-35, base-47-35))
        items = read_abyss(reader, image)["items"]
        self.assertEqual(len(items), 21)
        self.assertFalse(any(i["pending"] for i in items))
        self.assertEqual({i["id"]: i["quantity"] for i in items}, expected)
