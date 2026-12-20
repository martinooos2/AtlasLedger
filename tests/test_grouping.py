"""Synthetic gear layouts exercise only the grouping step."""
from copy import deepcopy
import unittest

import numpy as np

from atlas.grouping import group_gear


def fixture(row=1, col=4, height=2, width=2, size=70):
    h, w = size * 5, size * 12
    grid = np.zeros((h, w, 3), dtype=np.uint8)
    grid[:] = (1, 1, 42)
    grid[::size] = 60
    grid[:, ::size] = 60
    items = [dict(pending=True, id=None, quantity=None, name="Unknown", row=r, col=c)
             for r in range(row, row + height) for c in range(col, col + width)]
    area = grid[row*size:(row+height)*size, col*size:(col+width)*size]
    return grid, area, items


class GroupTests(unittest.TestCase):
    def test_adjacent_unknowns_with_dividers_are_preserved(self):
        grid, area, items = fixture()
        self.assertEqual(group_gear(grid, items), items)
        # Glowing artwork on either side of an unbroken divider.
        area[:] = 65
        area[70] = 140
        area[:, 70] = 140
        self.assertEqual(group_gear(grid, items), items)

    def test_footprint_and_scale(self):
        for size in (35, 52, 70, 105):
            for height in (2, 3, 4):
                with self.subTest(size=size, height=height):
                    grid, area, items = fixture(size=size, height=height)
                    area[size//4:-size//4, size//4:-size//4] = (62, 90, 60)
                    original = deepcopy(items)
                    result = group_gear(grid, items)
                    self.assertEqual(items, original)
                    self.assertEqual(len(result), 1)
                    self.assertEqual((result[0]["row"], result[0]["col"]), (1, 4))
                    self.assertEqual((result[0]["span_rows"], result[0]["span_cols"]), (height, 2))
                    self.assertTrue(result[0]["pending"])
                    self.assertIsNone(result[0]["id"])
                    self.assertIsNone(result[0]["quantity"])

    def test_unmatched_only(self):
        grid, area, items = fixture()
        area[:] = 70
        for changes in (dict(id="chaos", pending=False, quantity=1),
                        dict(id="chaos"), dict(quantity=5)):
            mixed = [*items[:-1], dict(items[-1], **changes)]
            self.assertEqual(group_gear(grid, mixed), mixed)

    def test_partial_or_unsupported_shape(self):
        grid, area, items = fixture(width=3)
        area[:] = 70
        self.assertEqual(group_gear(grid, items), items)
        self.assertEqual(group_gear(grid, items[1:]), items[1:])

    def test_thin_internal_gap_and_two_adjacent_groups(self):
        grid, area, items = fixture(width=4)
        area[10:-10, 10:130] = 61
        area[10:-10, 150:270] = 80
        area[70:, 65:75] = 5
        result = group_gear(grid, items)
        self.assertEqual([(i["row"],i["col"],i["span_cols"]) for i in result],
                         [(1, 4, 2), (1, 6, 2)])
