"""Only synthetic title strips. No game window or screenshot files needed."""
from types import SimpleNamespace
import unittest

from PIL import Image, ImageDraw

from atlas.stash_probe import header_box, is_open


def strip(colour=(240, 218, 147)):
    image = Image.new("RGB", (146, 48), (22, 21, 19))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 5, 145, 38), fill=colour)
    for x in (35, 53, 69, 89, 98, 111):
        draw.rectangle((x, 14, x+3, 30), fill="black")
    return image


class StashProbeTests(unittest.TestCase):
    def test_scales_with_client_height_even_on_ultrawide(self):
        self.assertEqual(header_box(SimpleNamespace(width=3440, height=1440)), (370, 72, 516, 120))
        self.assertEqual(header_box(SimpleNamespace(width=1280, height=720)), (185, 36, 258, 60))
        for h in (720, 768, 900, 1080, 1440, 2160):
            x, y, right, bottom = header_box(SimpleNamespace(width=h*2, height=h))
            for colour in ((240, 218, 147), (209, 179, 120)):
                with self.subTest(height=h, colour=colour):
                    self.assertTrue(is_open(strip(colour).resize((right-x, bottom-y))))

    def test_rejects_non_stash_panels_and_uniform_frames(self):
        for colour in ("black", "white", (240, 218, 147)):
            self.assertFalse(is_open(Image.new("RGB", (146, 48), colour)))
        self.assertFalse(is_open(strip((125, 190, 225))))
        for box, fill in (((104, 8, 118, 36), (240, 218, 147)),  # missing right stroke
                          ((10, 14, 14, 30), "black"),            # wider title
                          ((0, 38, 145, 47), (240, 218, 147))):  # missing dark rim
            with self.subTest(box=box):
                image = strip()
                ImageDraw.Draw(image).rectangle(box, fill=fill)
                self.assertFalse(is_open(image))
