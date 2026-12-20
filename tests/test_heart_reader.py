"""Use the native jewel icon in synthetic inventory slots of both colours."""
from pathlib import Path
import unittest

from PIL import Image, ImageDraw

from atlas.reader import Reader
from vendor.truediv.layout import grid_rect_for


ROOT = Path(__file__).resolve().parents[1]
HEART = "heart-of-the-well-unidentified"
ICON = ROOT / "data/supplement" / (HEART + ".png")
RED, BLUE = (43, 2, 2), (2, 2, 29)


@unittest.skipUnless(ICON.is_file() and (ROOT / "data/cache/catalog.json").is_file(),
                     "Local jewel template unavailable")
class HeartReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader(ROOT)

    def scan(self, size, slots, learning=None):
        rect = grid_rect_for(*size)
        grid = Image.new("RGB", (rect.width, rect.height), (12, 12, 12))
        xs = [round(i * rect.width / 12) for i in range(13)]
        ys = [round(i * rect.height / 5) for i in range(6)]
        for col, (key, bg) in enumerate(slots):
            tile = Image.new("RGB", (xs[col+1]-xs[col], ys[3]-ys[2]), bg)
            with Image.open(self.reader._catalog.get(key).icon_path) as source:
                icon = source.convert("RGBA").resize(tile.size)
            tile.paste(icon, mask=icon.getchannel("A"))
            grid.paste(tile, (xs[col], ys[2]))
        draw = ImageDraw.Draw(grid)
        for x in xs:
            draw.line((x, 0, x, rect.height), fill=(70,)*3)
        for y in ys:
            draw.line((0, y, rect.width, y), fill=(70,)*3)
        with Image.new("RGB", size) as frame:
            frame.paste(grid, (rect.left, rect.top))
            return self.reader.read(frame, learning=learning)["items"]

    def test_only_red_matches_count_one_per_cell(self):
        for size in ((1280, 720), (1920, 1080), (3440, 1440), (3840, 2160)):
            with self.subTest(size=size):
                items = self.scan(size, [(HEART, bg) for bg in (RED, BLUE, (12, 12, 12), RED)])
                self.assertEqual(len(items), 4)
                self.assertEqual([(i["col"], i["id"], i["quantity"]) for i in items if not i["pending"]],
                                 [(0, HEART, 1), (3, HEART, 1)])
                for item in items[1:3]:
                    self.assertIsNone(item["id"])
                    self.assertIsNone(item["quantity"])
                    self.assertIn("identification", item["review_reason"])

    def test_artwork_and_slot_colour_are_required_even_after_learning(self):
        class Learned:
            def annotate(self, kind, items, crop, engine):
                for item in items:
                    item.update(id=HEART, quantity=7, pending=False)

        items = self.scan((1920, 1080), [("chaos", RED), (HEART, BLUE), (HEART, RED)], Learned())
        self.assertEqual([(i["id"], i["quantity"], i["pending"]) for i in items],
                         [(None, None, True), (None, None, True), (HEART, 1, False)])
