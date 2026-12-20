"""End-to-end stack tests with generated grid data, independent of player files."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from atlas.reader import Reader
from atlas.ledger import Ledger, preview
import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
ITEM = "simulacrum-splinter"


def make_inventory(art, stacks):
    grid = np.full((262, 630, 3), 12, np.uint8)
    for row, col, amount in stacks:
        x0, x1 = round(col*630/12), round((col+1)*630/12)
        y0, y1 = round(row*262/5), round((row+1)*262/5)
        tile = grid[y0:y1, x0:x1]
        icon = cv2.resize(art, (x1-x0, y1-y0), interpolation=cv2.INTER_AREA)
        alpha = icon[:, :, 3:4]/255.
        tile[:] = icon[:, :, :3]*alpha + np.array((29, 1, 1))*(1-alpha)
        mask = np.zeros(tile.shape[:2], np.uint8)
        left = 5
        for char in str(amount):
            glyph = cv2.imread(str(ROOT / 'data' / 'digits' / f'{char}.png'), 0)
            h, w = glyph.shape
            mask[16-h:16, left:left+w] = glyph
            left += w+1
        tile[cv2.dilate(mask, np.ones((3, 3), np.uint8)) > 0] = 0
        tile[mask > 0] = 255
    for j in range(1, 12):
        grid[:, round(630*j/12)] = 65
    for j in range(1, 5):
        grid[round(262*j/5)] = 65
    return cv2.imencode('.png', grid)[1].tobytes()


@unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Run setup_data.py for engine tests")
class TestStackMovement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader(ROOT)
        cls.art = cv2.imread(str(cls.reader._catalog.get(ITEM).icon_path), cv2.IMREAD_UNCHANGED)

    def decode(self, stacks):
        rows = self.reader.read(make_inventory(self.art, stacks))["items"]
        self.assertEqual([(i["row"], i["col"], i["quantity"]) for i in rows], stacks)
        self.assertTrue(all(not i["pending"] and i["id"] == ITEM for i in rows))
        return rows

    def test_move_split_merge_and_clear(self):
        full = self.decode([(4, 0, 23)])
        moved = self.decode([(3, 7, 23)])
        split = self.decode([(1, 1, 8), (3, 7, 15)])
        plus_one = self.decode([(1, 1, 12), (3, 7, 12)])
        clear = self.decode([])
        for before, after, delta in [(full, moved, 0), (moved, split, 0),
                                     (split, full, 0), (split, plus_one, 1),
                                     (plus_one, clear, -24)]:
            result = preview(dict(strategy='Regression test', minutes=30, maps=1, cost_div=0,
                                  before=before, after=after, prices={ITEM: 0.02}))
            self.assertEqual(result["items"][0]["delta"], delta)
            self.assertEqual(result["gross_div"], max(0, delta)*0.02)


class TestUnresolved(unittest.TestCase):
    def test_partial_session_remains_flagged_after_reload(self):
        payload = dict(strategy='Test', minutes=30, maps=1, cost_div=0, before=[], after=[], prices={})
        self.assertFalse(preview(payload)["partial"])
        with TemporaryDirectory(dir=ROOT / 'tests') as temp:
            ledger = Ledger(Path(temp) / 'test.jsonl')
            ledger.save(dict(payload, unresolved_before=5, unresolved_after=3))
            session, = ledger.list()
            self.assertTrue(session['partial'])
            self.assertEqual((session['unresolved_before'], session['unresolved_after']), (5, 3))
            self.assertEqual(session['gross_div'], 0)
        with self.assertRaises(ValueError):
            preview(dict(payload, unresolved_after=-1))
