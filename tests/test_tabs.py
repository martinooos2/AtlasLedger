"""Use synthetic slot layouts only. No private player screenshots required."""

import unittest

import cv2
import numpy as np

from atlas.tabs import scan_tab


def _panel(top):
    a = np.zeros((1440, 2560, 3), np.uint8)
    a[80:110, 302:585] = (120, 185, 210)
    a[top + 842:top + 845, 22:862] = 100
    return a


def _encode(a, height):
    if height != 1440:
        a = cv2.resize(a, None, fx=height / 1440, fy=height / 1440, interpolation=cv2.INTER_AREA)
    return cv2.imencode(".png", a)[1].tobytes()


class TabTests(unittest.TestCase):
    def test_bad_image_and_no_layout(self):
        for raw in (b"", b"not a png", _encode(_panel(168), 720)):
            self.assertEqual(scan_tab(raw)["kind"], "unknown")

    def test_regular_grids(self):
        for top, n, expected in ((168, 12, "standard"), (215, 24, "quad")):
            frame = _panel(top)
            grid = frame[top:top + 840, 22:862]
            stride = 840 // n
            grid[:stride, :stride] = (32, 0, 0)
            grid[::stride] = 55
            grid[:, ::stride] = 55
            for h in (1440, 1080, 720):
                with self.subTest(top=top, height=h):
                    result = scan_tab(_encode(frame, h))
                    self.assertEqual(result["kind"], expected)
                    self.assertEqual(result["rect"]["width"], round(840 * h / 1440))
                    self.assertIn(f"1 of {n*n} cells", result["detail"])
            frame[80:110, 302:585] = 0
            self.assertEqual(scan_tab(_encode(frame, 1080))["kind"], "unknown")

    def test_tablets_are_counted_by_cell(self):
        for top in (168, 215):
            frame = _panel(top)
            y0 = top + 259
            for row in range(9):
                y = y0 + round(64.7 * row)
                frame[y:y+2, 58:835] = 70
            for col in range(13):
                x = 58 + round(64.7 * col)
                frame[y0:y0 + 518, x:x+2] = 70
            frame[y0+10:y0+45, 80:110] = 210
            result = scan_tab(_encode(frame, 1080))
            self.assertEqual(result["kind"], "tablets")
            self.assertIn("1 visible tablet", result["detail"])
