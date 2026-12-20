"""Reproduce the GEM layout without storing a player's game screenshots."""
from pathlib import Path
import unittest

from PIL import Image, ImageDraw

from atlas.gems import read_gems
from atlas.reader import Reader
from atlas.tabs import scan_tab


ROOT = Path(__file__).resolve().parents[1]
SKILL = "uncut-skill-gem-20"
SPIRIT = "uncut-spirit-gem-20"


def frame(dy=0):
    image = Image.new("RGB", (1920, 1440))
    draw = ImageDraw.Draw(image)
    draw.rectangle((302, 80, 584, 109), fill=(210, 185, 120))
    for x in (49, 249, 449, 649):
        draw.rectangle((x, 233+dy, x+189, 282+dy), outline="white", width=2)
        draw.ellipse((x+22, 246+dy, x+45, 268+dy), fill="white")
    draw.rectangle((42, 305+dy, 809, 333+dy), outline=(80,)*3, width=2)
    draw.rectangle((51, 314+dy, 96, 325+dy), fill="white")
    draw.rectangle((104, 314+dy, 121, 325+dy), fill="white")
    draw.rectangle((831, 312+dy, 839, 490+dy), fill=(55,)*3)
    return image


class GemLayoutTests(unittest.TestCase):
    def test_scrolled_or_cut_only_views_cannot_clear_a_previous_reading(self):
        for box in ((831, 310, 839, 350), (46, 306, 130, 334), (79, 269, 207, 279)):
            image = frame()
            ImageDraw.Draw(image).rectangle(box, fill="white" if box[1] == 269 else "black")
            self.assertEqual(scan_tab(image)["kind"], "gems")
            with self.assertRaises(ValueError):
                read_gems(None, image)

    def test_missing_selector_is_not_gem(self):
        image = frame()
        ImageDraw.Draw(image).rectangle((640, 230, 850, 285), fill="black")
        self.assertNotEqual(scan_tab(image)["kind"], "gems")
        with self.assertRaises(ValueError):
            read_gems(None, image)


@unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file() and all(
    (ROOT / "data/supplement" / (key + ".png")).is_file() for key in (SKILL, SPIRIT)
), "Local GEM templates unavailable")
class GemReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader(ROOT)

    def tile(self, key, level):
        with Image.open(self.reader._catalog.get(key).icon_path) as source:
            icon = source.convert("RGBA").resize((64, 64))
        tile = Image.new("RGB", (64, 64), (1, 1, 29))
        tile.paste(icon, mask=icon.getchannel("A"))
        draw = ImageDraw.Draw(tile)
        draw.rectangle((30, 38, 61, 57), fill=(0, 0, 9))
        x = 56
        for glyph in reversed(level):
            if glyph == "I":
                draw.line((x, 40, x, 53), fill="white", width=2)
                x -= 5
            else:
                draw.line((x-8, 40, x, 53), fill="white", width=2)
                draw.line((x-8, 53, x, 40), fill="white", width=2)
                x -= 12
        return tile

    def test_only_confirmed_xx_and_correct_art_across_sizes(self):
        for dy in (0, -47):
            image = frame(dy)
            for col, (key, level) in enumerate(((SKILL, "XX"), (SPIRIT, "XX"),
                                                 (SKILL, "XIX"), (SPIRIT, ""), ("chaos", "XX"))):
                image.paste(self.tile(key, level), (40 + 64 * col, 338 + dy))
            for h in (720, 1080, 1440, 2160):
                with self.subTest(dy=dy, height=h):
                    scaled = image.resize((round(h * 4 / 3), h))
                    page = scan_tab(scaled)
                    self.assertEqual((page["kind"], page["name"]), ("gems", "GEM"))
                    self.assertEqual(page["rect"]["top"], round((215 + dy) * h / 1440))
                    items = read_gems(self.reader, scaled)["items"]
                    self.assertEqual([(i["id"], i["col"], i["quantity"]) for i in items],
                                     [(SKILL, 0, 1), (SPIRIT, 1, 1)])
                    self.assertEqual(items[1]["rect"]["left"], round(104 * h / 1440))

    def test_multiple_rows_and_next_level_divider(self):
        image = frame()
        skill = self.tile(SKILL, "XX")
        for col in range(12):
            image.paste(skill, (40 + 64 * col, 338))
        image.paste(skill, (40, 402))
        image.paste(self.tile(SPIRIT, "XX"), (104, 402))
        items = read_gems(self.reader, image)["items"]
        self.assertEqual(len(items), 14)
        self.assertEqual((items[-1]["row"], items[-1]["id"]), (1, SPIRIT))
        image.paste(image.crop((40, 305, 810, 334)), (40, 412))
        self.assertEqual(len(read_gems(self.reader, image)["items"]), 12)

    def test_only_lower_levels_returns_an_empty_count(self):
        image = frame()
        image.paste(self.tile(SPIRIT, "XIX"), (40, 338))
        self.assertEqual(read_gems(self.reader, image)["items"], [])

    def test_level_20_can_follow_a_higher_section(self):
        image = frame()
        image.paste(self.tile(SKILL, "XXI"), (40, 338))
        image.paste(image.crop((40, 305, 810, 334)), (40, 412))
        image.paste(self.tile(SPIRIT, "XX"), (40, 445))
        items = read_gems(self.reader, image)["items"]
        self.assertEqual([(i["row"], i["id"]) for i in items], [(1, SPIRIT)])
