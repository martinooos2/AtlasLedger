"""Use generated inventory tiles only, without private screenshots."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from atlas.essence_colour import verify_essences
from atlas.liquids import _icon
from atlas.reader import AtlasCatalog


ROOT = Path(__file__).resolve().parents[1]


def reading(entry):
    return dict(row=4, col=2, id=entry.id, name=entry.name, pending=False,
                confidence=.93, quantity=7)


class EssenceTests(unittest.TestCase):
    def setUp(self):
        self.grid = np.zeros((262, 630, 3), np.uint8)
        self.tile = self.grid[210:262, 105:158]

    def test_skip_pending_and_unrelated(self):
        items = [dict(pending=True, name="Perfect Essence of Ice"),
                 dict(pending=False, name="Exalted Orb")]
        verify_essences(None, self.grid, items)

    def test_equal_colours_require_review_and_preserve_count(self):
        entries = [SimpleNamespace(id=k, name="Perfect Essence of " + k,
                                   category="Essences", icon_path=Path(__file__))
                   for k in ("Sorcery", "Alacrity")]
        reader = SimpleNamespace(_catalog=SimpleNamespace(items=lambda: entries))
        item = reading(entries[0])
        self.tile[:] = [100, 140, 180]
        with patch("atlas.essence_colour._template", return_value=np.full(
                (37, 52, 3), [-40, 0, 40], dtype=np.float32)):
            verify_essences(reader, self.grid, [item])
        self.assertTrue(item["pending"])
        self.assertIsNone(item["id"])
        self.assertEqual(item["quantity"], 7)

    def render(self, entry):
        self.tile[:] = cv2.resize(_icon(entry.icon_path), (53, 52), interpolation=cv2.INTER_AREA)
        self.tile[5:15, 5:14] = 255

    @unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
    def test_local_essence_icons_keep_their_ids(self):
        reader = SimpleNamespace(_catalog=AtlasCatalog(ROOT / "data"))
        count = 0
        for entry in reader._catalog.items():
            if entry.category != "Essences" or "Essence of " not in entry.name:
                continue
            with self.subTest(key=entry.id):
                count += 1
                self.render(entry)
                item = reading(entry)
                verify_essences(reader, self.grid, [item])
                self.assertEqual(item, reading(entry))
        self.assertGreater(count, 20)

    @unittest.skipUnless((ROOT / "data/supplement/perfect-essence-of-alacrity.png").is_file()
                         and (ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
    def test_switch_needs_same_tier_and_shape(self):
        catalog = AtlasCatalog(ROOT / "data")
        reader = SimpleNamespace(_catalog=catalog)
        source = catalog.get("perfect-essence-of-sorcery")
        target = catalog.get("perfect-essence-of-alacrity")
        self.render(target)
        item = reading(source)
        verify_essences(reader, self.grid, [item])
        self.assertEqual(item["id"], target.id)
        self.assertEqual(item["quantity"], 7)
        item = reading(source)
        with patch("atlas.essence_colour._shape_support", return_value=.6):
            verify_essences(reader, self.grid, [item])
        self.assertTrue(item["pending"])
        self.assertIsNone(item["id"])
        item = reading(catalog.get("greater-essence-of-sorcery"))
        verify_essences(reader, self.grid, [item])
        self.assertTrue(item["pending"])
        self.assertIsNone(item["id"])
