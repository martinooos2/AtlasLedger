"""Use the local catalogue for inventory tests without saving player images."""
import unittest
from pathlib import Path

import cv2
import numpy as np

from atlas.reader import Reader


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless((ROOT / "data/supplement/lavish-wombgift.png").is_file(), "Local templates unavailable")
class WombgiftTests(unittest.TestCase):
    def test_artwork_and_level_are_separate_from_quantity(self):
        reader = Reader(ROOT)
        grid = np.full((350, 840, 3), 12, dtype=np.uint8)
        grid[::70] = 70
        grid[:, ::70] = 70
        keys = ["lavish-wombgift", "banded-wombgift", "signet-wombgift",
                "revelatory-wombgift", "ornate-wombgift"]
        for col, key in enumerate(keys):
            item = reader._catalog.get(key)
            self.assertEqual(item.category, "Breach")
            icon = cv2.imread(str(item.icon_path), cv2.IMREAD_UNCHANGED)
            alpha = icon[:, :, 3:4].astype(np.float32) / 255
            art = icon[:, :, :3] * alpha + (1 - alpha) * [29, 1, 1]
            tile = cv2.resize(art, (70, 70), interpolation=cv2.INTER_AREA).astype(np.uint8)
            cv2.putText(tile, "82", (5, 61), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 255, 255), 1)
            x = col * 70
            grid[1:69, x+1:x+69] = tile[1:69, 1:69]
        result = reader.read(cv2.imencode(".png", grid)[1].tobytes())
        self.assertEqual([(i["id"], i["quantity"]) for i in result["items"]],
                         [(key, 1) for key in keys])
        self.assertEqual(result["ignored"], [])
