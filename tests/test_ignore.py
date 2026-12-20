"""Synthetic tests for review exclusions. No personal captures required."""
from pathlib import Path
import unittest
from unittest.mock import patch

from atlas.ignore import _SINGLES, _identify, mark_ignored
from atlas.reader import Reader
import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]


def unknown(row, col, **fields):
    item = dict(row=row, col=col, id=None, name="Unknown", quantity=None, pending=True)
    item.update(fields)
    return item


class IgnoreTests(unittest.TestCase):
    def setUp(self):
        self.grid = np.zeros((350,840,3), dtype=np.uint8)

    def test_only_empty_unconfirmed_entries_are_eligible(self):
        items = [unknown(1,1, id="chaos", name="Chaos Orb", pending=False, quantity=20),
                 unknown(1,2, id="chaos"), unknown(1,3, quantity=1),
                 unknown(1,4, pending=False), unknown(1,5, span_cols=2, span_rows=3)]
        with patch("atlas.ignore._identify", side_effect=AssertionError):
            mark_ignored(self.grid, items)
        self.assertEqual(len(items), 5)
        self.assertFalse(any(i.get("ignored") for i in items[:4]))
        self.assertTrue(items[-1]["ignored"])
        self.assertFalse(items[-1]["pending"])
        self.assertIsNone(items[-1]["quantity"])
        self.assertIsNone(items[-1]["id"])

    def test_preserve_non_matching_unknowns(self):
        items = [unknown(0,0), unknown(0,1), unknown(4,11)]
        self.grid[:70,:70] = (120, 66, 122)
        self.grid[:70,70:140] = (29, 1, 1)
        mark_ignored(self.grid, items)
        self.assertTrue(all(i["pending"] for i in items))
        self.assertEqual(len(items), 3)

    def test_repeated_wide_exclusions_and_idempotence(self):
        for height in (1,3,4):
            with self.subTest(height=height):
                items = [unknown(y, 2+x) for y in range(height) for x in range(2)]
                items += [unknown(4, 10), unknown(4, 11)]
                with patch("atlas.ignore._identify",return_value="Equipment"):
                    mark_ignored(self.grid, items)
                    mark_ignored(self.grid, items)
                self.assertEqual(len(items), 2)
                self.assertEqual([i["span_rows"] for i in items],[height,1])
                self.assertTrue(all(i["ignored"] and not i["pending"] for i in items))
                self.assertTrue(all(i["quantity"] is None for i in items))

    def test_partial_weapon_footprint_with_unknown_currency_stays_reviewable(self):
        items = [unknown(y, 2+x) for y in range(4) for x in range(2)]
        items[-1].update(quantity=3)
        with patch("atlas.ignore._identify", return_value=None) as verify:
            mark_ignored(self.grid, items)
        self.assertTrue(all(i["pending"] for i in items))
        self.assertEqual(len(items), 8)
        self.assertFalse(any(call.args[0].shape[:2] == (280, 140) for call in verify.call_args_list))

    def test_known_cell_blocks_a_wide_match(self):
        items = [unknown(0,0), unknown(0,1, id="chaos", name="Chaos Orb", pending=False, quantity=1)]
        with patch("atlas.ignore._identify",return_value=None) as verify:
            mark_ignored(self.grid, items)
        verify.assert_called_once()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1]["id"], "chaos")
        self.assertTrue(items[0]["pending"])

    @unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
    def test_inventory_separates_equipment_from_unidentified_slots(self):
        self.grid[:] = 12
        self.grid[::70] = 70
        self.grid[:, ::70] = 70
        self.grid[6:134, 6:134] = (62, 90, 60)
        self.grid[8:58, 220:260] = (55, 120, 128)
        image = cv2.imencode(".png", self.grid)[1].tobytes()
        reader = Reader(ROOT)
        for _ in range(2):
            report = reader.read(image)
            gear, = report["ignored"]
            pending, = report["items"]
            self.assertEqual((gear["span_cols"], gear["span_rows"]), (2, 2))
            self.assertEqual((gear["row"], gear["col"]), (0, 0))
            self.assertTrue(gear["ignored"])
            self.assertTrue(pending["pending"])
            self.assertEqual((pending["row"], pending["col"]), (0, 3))

    @unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
    def test_catalogue_icons_do_not_match_exclusions(self):
        reader = Reader(ROOT)
        checked = 0
        for item in reader._catalog.items():
            icon = cv2.imread(str(item.icon_path), cv2.IMREAD_UNCHANGED)
            if icon is None or icon.ndim != 3 or icon.shape[2] != 4:
                continue
            alpha = icon[:,:,3:4].astype(np.float32)/255
            tile = (icon[:,:,:3]*alpha + (1-alpha)*[29,1,1]).astype(np.uint8)
            # The level-20 icon is also used for unpriced lower levels.
            # Plain art and II should both match that exclusion. The reader
            # must recognize XX before this pass (see test_skill_gem.py).
            expected = "Skill gem" if item.id == "uncut-skill-gem-20" else None
            self.assertEqual(_identify(tile,_SINGLES), expected, item.name)
            # Tier II currency has a lower-right Roman numeral, like the
            # level on a gem or a Waystone. It must remain eligible for review.
            tiered = cv2.resize(tile, (70,70), interpolation=cv2.INTER_AREA)
            cv2.putText(tiered, "II", (50,66), cv2.FONT_HERSHEY_SIMPLEX, .7, (255,255,255), 2)
            self.assertEqual(_identify(tiered,_SINGLES), expected, item.name)
            if "Wombgift" in item.name:
                # The lower-left number on a Wombgift must not trigger the
                # exclusions for round jewellery, skill gems or map tiers.
                gift = cv2.resize(tile, (52,52), interpolation=cv2.INTER_AREA)
                cv2.putText(gift, "81", (5,47), cv2.FONT_HERSHEY_SIMPLEX, .46, (255,255,255), 1)
                self.assertIsNone(_identify(gift, _SINGLES), item.name)
            checked += 1
        self.assertGreater(checked, 300)
