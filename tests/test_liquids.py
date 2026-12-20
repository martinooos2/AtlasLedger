"""Delirium vial colour checks independent of a player's screenshots."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from atlas.liquids import _chroma, verify_liquids
from atlas.reader import AtlasCatalog


ROOT = Path(__file__).resolve().parents[1]


def reading(name="Ancient Liquid Paranoia", key="ancient-liquid-paranoia"):
    return dict(name=name, id=key, row=1, col=4, quantity=2, confidence=0.95, pending=False)


class LiquidTests(unittest.TestCase):
    def setUp(self):
        self.grid = np.zeros((320, 768, 3), np.uint8)
        self.cell = self.grid[64:128, 256:320]
        self.cell[33:51, 18:47] = (48, 132, 150)
        self.reference = _chroma(self.cell)[30:55, 15:45]
        self.item = reading()
        self.icons = [SimpleNamespace(**self.item, category="Delirium", icon_path=Path(__file__))]
        self.reader = SimpleNamespace(_catalog=SimpleNamespace(items=lambda: self.icons))

    def check_colour(self):
        with patch("atlas.liquids._template", return_value=self.reference):
            verify_liquids(self.reader, self.grid, [self.item])

    def test_correct_vial_with_bright_stack_text_is_unchanged(self):
        self.cell[7:18, 8:22] = 255
        self.check_colour()
        self.assertEqual(self.item, reading())

    def test_teal_vial_in_same_bottle_is_not_counted_as_yellow(self):
        self.cell[33:51, 18:47] = (112, 137, 46)
        self.check_colour()
        self.assertTrue(self.item["pending"])
        self.assertIsNone(self.item["id"])
        self.assertEqual(self.item["quantity"], 2)

    def test_equal_colours_in_two_templates_require_review(self):
        self.icons.append(SimpleNamespace(id="other", name="Liquid Other",
                                          category="Delirium", icon_path=Path(__file__)))
        self.check_colour()
        self.assertTrue(self.item["pending"])

    def test_strong_colour_alone_cannot_switch_bottles(self):
        alt = Path(__file__).parent / "test_reader.py"
        self.icons.append(SimpleNamespace(id="other", name="Liquid Other",
                                          category="Delirium", icon_path=alt))
        self.cell[33:51, 18:47] = (112, 137, 46)
        templates = {Path(__file__): self.reference, alt: _chroma(self.cell)[30:55, 15:45]}
        with patch("atlas.liquids._template", side_effect=templates.get), \
                patch("atlas.liquids._shape_support", return_value=0.76):
            verify_liquids(self.reader, self.grid, [self.item])
        self.assertTrue(self.item["pending"])
        self.assertIsNone(self.item["id"])

    def test_non_delirium_and_pending_items_remain_unchanged(self):
        items = [reading("Liquid Verisium", "liquid-verisium"),
                 reading("Simulacrum Splinter", "simulacrum-splinter"),
                 dict(reading(), pending=True)]
        copy = [dict(i) for i in items]
        verify_liquids(self.reader, self.grid, items)
        self.assertEqual(items, copy)

    @unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
    def test_local_liquid_icons_pass_at_native_size(self):
        reader = SimpleNamespace(_catalog=AtlasCatalog(ROOT / "data"))
        for icon in reader._catalog.items():
            if icon.category != "Delirium" or "Liquid " not in icon.name:
                continue
            with self.subTest(icon=icon.id), Image.open(icon.icon_path) as source:
                tile = Image.new("RGB", (64, 64), (1, 1, 29))
                rgba = source.convert("RGBA").resize(tile.size)
                tile.paste(rgba, mask=rgba.getchannel("A"))
                self.cell[:] = np.asarray(tile)[:, :, ::-1]
                item = reading(icon.name, icon.id)
                verify_liquids(reader, self.grid, [item])
                self.assertFalse(item["pending"])
                self.assertEqual(item["id"], icon.id)

    @unittest.skipUnless((ROOT / "data/supplement/ancient-liquid-envy.png").is_file(),
                         "Supplemental liquid templates unavailable")
    def test_real_ancient_envy_replaces_paranoia_only_with_matching_colour_and_shape(self):
        catalog = AtlasCatalog(ROOT / "data")
        original = [i for i in catalog.items() if i.id != "ancient-liquid-envy"]
        envy = catalog.get("ancient-liquid-envy")
        complete = SimpleNamespace(_catalog=catalog)
        incomplete = SimpleNamespace(_catalog=SimpleNamespace(items=lambda: original))
        for icon in (envy, catalog.get("liquid-envy"), catalog.get("ancient-liquid-paranoia")):
            with self.subTest(icon=icon.id), Image.open(icon.icon_path) as source:
                tile = Image.new("RGB", (64, 64), (1, 1, 29))
                rgba = source.convert("RGBA").resize(tile.size)
                tile.paste(rgba, mask=rgba.getchannel("A"))
                self.cell[:] = np.asarray(tile)[:, :, ::-1]
                self.cell[6:17, 7:18] = 255
                for count in (1, 2, 10):
                    item = dict(reading(), quantity=count)
                    verify_liquids(complete, self.grid, [item])
                    self.assertEqual(item["id"], icon.id)
                    self.assertFalse(item["pending"])
                    self.assertEqual(item["quantity"], count)
                if icon is envy:
                    item = reading()
                    verify_liquids(incomplete, self.grid, [item])
                    self.assertTrue(item["pending"])
                    self.assertIsNone(item["id"])
