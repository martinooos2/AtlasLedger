"""Conqueror drops and mixed stacks in the flexible Currency rows."""
from io import BytesIO
from pathlib import Path
import unittest

import numpy as np
from PIL import Image, ImageDraw

from atlas.conquerors import CONQUEROR_IDS, SIGNETS, verify_conquerors
from atlas.currency import _SLOTS, read_currency
from atlas.reader import GEM_IDS, Reader, _bgr
from tests.test_currency import _frame
from tests.test_fragments import add_stack
from tests.test_skill_gem import gem_tile


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
class ConquerorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader(ROOT)

    def draw(self, image, x, y, key, count):
        item = self.reader._catalog.get(key)
        self.assertIsNotNone(item, key)
        add_stack(image, x, y, key, item.icon_path, count, outline=True)

    def test_inventory_keeps_each_signet_as_a_single_drop(self):
        image = Image.new("RGB", (840, 350), (12, 12, 12))
        expected = []
        for row in range(5):
            for col, key in enumerate(sorted(SIGNETS), 2):
                self.draw(image, col*70+35, row*70+35, key, "")
                expected.append((row, col, key, 1))
        draw = ImageDraw.Draw(image)
        for x in range(0, 840, 70):
            draw.line((x, 0, x, 350), fill=(70,)*3)
        for y in range(0, 350, 70):
            draw.line((0, y, 840, y), fill=(70,)*3)
        for size in ((840, 350), (630, 263)):
            with self.subTest(size=size):
                scan = self.reader.read(image.resize(size))
                self.assertEqual(scan["ignored"], [])
                self.assertEqual([(i["row"], i["col"], i["id"], i["quantity"]) for i in scan["items"]],
                                 expected)

    def test_jewellery_exclusion_requires_a_matching_signet_to_override(self):
        image = Image.new("RGB", (840, 350))
        self.draw(image, 35, 35, "seviras-first-signet", "")
        self.draw(image, 105, 35, "chaos", "")
        rows = [dict(id=None, row=0, col=i, name="Jewellery", ignored=True) for i in range(2)]
        verify_conquerors(self.reader, _bgr(image), rows)
        self.assertEqual(rows[0]["id"], "seviras-first-signet")
        self.assertFalse(rows[0].get("ignored"))
        self.assertTrue(rows[1]["ignored"])
        self.assertIsNone(rows[1]["id"])

    def test_all_21_drops_in_arbitrary_flexible_slots(self):
        keys = sorted(CONQUEROR_IDS)
        self.assertEqual(len(keys), 21)
        for batch in (keys[:14], keys[14:]):
            with Image.open(BytesIO(_frame(occupied=False))) as panel:
                for key, (x, y, _) in zip(batch, _SLOTS[-14:]):
                    self.draw(panel, x, y, key, 3)
                stacks = read_currency(self.reader, panel)["items"]
            self.assertEqual([(i["id"], i["quantity"]) for i in stacks], [(key, 3) for key in batch])

    def test_scaled_bloodvials(self):
        keys = ["bloodvial-of-eldra", "bloodvial-of-komaki", "bloodvial-of-rithva", "bloodvial-of-sevira"]
        with Image.open(BytesIO(_frame(occupied=False))) as panel:
            for key, (x, y, _) in zip(keys, _SLOTS[-14:]):
                self.draw(panel, x, y, key, 22)
            stacks = read_currency(self.reader, panel.resize((1440, 1080)))["items"]
        self.assertEqual([(i["id"], i["quantity"]) for i in stacks], [(key, 22) for key in keys])

    def test_mixed_flexible_rows_require_xx_for_gems_only(self):
        with Image.open(BytesIO(_frame(occupied=False))) as panel:
            for key, level, (x, y, _) in zip(GEM_IDS * 2, ("XX", "XX", "XIX", "XIX"), _SLOTS[-14:]):
                self.draw(panel, x, y, key, 1)
                cell = panel.crop((x-35, y-35, x+35, y+35))
                panel.paste(Image.fromarray(gem_tile(np.asarray(cell), level)), (x-35, y-35))
            x, y, _ = _SLOTS[-7]
            self.draw(panel, x, y, "thaumaturgic-flux-19", 1)
            # Flux also shares one icon across levels. Its numeral is
            # printed on the artwork instead of a solid black background.
            digits = gem_tile(np.zeros((70, 70, 3), np.uint8), "XIX")
            panel.paste("white", (x-35, y-35, x+35, y+35), Image.fromarray(digits[:, :, 0]))
            stacks = read_currency(self.reader, panel)["items"]
        self.assertEqual([(i["id"], i["quantity"]) for i in stacks],
                         [(key, 1) for key in (*GEM_IDS, "thaumaturgic-flux-19")])
