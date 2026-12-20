"""Use the shared gem artwork and draw different Roman numerals in memory."""
import unittest
from pathlib import Path

import cv2
import numpy as np

from atlas.reader import Reader


ROOT = Path(__file__).resolve().parents[1]
GEM = "uncut-skill-gem-20"
SPIRIT = "uncut-spirit-gem-20"


def gem_tile(icon, level):
    cell = icon.copy()
    cell[45:63, 24:65] = 0
    right = 62
    for glyph in reversed(level):
        left = right - (1 if glyph == "I" else 8)
        if glyph == "I":
            cell[46:60, left:right+1] = 255
        elif glyph == "V":
            cv2.line(cell, (left, 46), (left+4, 59), (255,)*3, 1)
            cv2.line(cell, (right, 46), (left+4, 59), (255,)*3, 1)
        else:
            cv2.line(cell, (left, 46), (right, 59), (255,)*3, 1)
            cv2.line(cell, (right, 46), (left, 59), (255,)*3, 1)
        right = left - 4
    return cell


@unittest.skipUnless((ROOT / "data/supplement/uncut-skill-gem-20.png").is_file(), "Local templates unavailable")
class SkillGemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader(ROOT)

    def scan(self, keys_and_levels):
        grid = np.full((350, 840, 3), 12, dtype=np.uint8)
        grid[::70] = 70
        grid[:, ::70] = 70
        for col, (key, level) in enumerate(keys_and_levels):
            item = self.reader._catalog.get(key)
            icon = cv2.imread(str(item.icon_path), cv2.IMREAD_UNCHANGED)
            alpha = icon[:, :, 3:4].astype(np.float32) / 255
            art = icon[:, :, :3] * alpha + (1 - alpha) * [29, 1, 1]
            tile = cv2.resize(art, (70, 70), interpolation=cv2.INTER_AREA).astype(np.uint8)
            x = col * 70
            grid[1:69, x+1:x+69] = gem_tile(tile, level)[1:69, 1:69]
        return self.reader.read(cv2.imencode(".png", grid)[1].tobytes())

    def test_only_xx_is_counted_once_per_icon(self):
        report = self.scan([(GEM, level) for level in ("XX", "XIX", "XVII", "XV", "X", "XX")])
        self.assertEqual([(i["col"], i["id"], i["name"], i["quantity"]) for i in report["items"]],
                         [(col, GEM, "Uncut Skill Gem (Level 20)", 1) for col in (0, 5)])
        self.assertFalse(any(i["pending"] for i in report["items"]))
        self.assertEqual([(i["col"], i["name"]) for i in report["ignored"]],
                         [(col, "Skill gem") for col in (1, 2, 3, 4)])

    def test_both_artwork_and_level_are_required(self):
        report = self.scan([(GEM, ""), ("lavish-wombgift", "XX"), ("chaos", "XX")])
        all_cells = report["items"] + report["ignored"]
        self.assertEqual({i["col"] for i in all_cells}, {0, 1, 2})
        self.assertFalse(any(i["id"] == GEM for i in all_cells))

    def test_inventory_recognizes_each_type_only_at_xx(self):
        report = self.scan([(SPIRIT, "XX"), (GEM, "XIX"), (SPIRIT, "XIX"), (GEM, "XX")])
        self.assertEqual([(i["col"], i["id"], i["quantity"]) for i in report["items"]],
                         [(0, SPIRIT, 1), (3, GEM, 1)])
