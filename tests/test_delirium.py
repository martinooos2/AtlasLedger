import unittest
from io import BytesIO
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from atlas.delirium import _ROWS, read_delirium


def frame(*occupied, offset=0, height=1440, borders=True):
    image = Image.new("RGB", (1920, 1440))
    draw = ImageDraw.Draw(image)
    if borders:
        for base, slots in _ROWS:
            for x, _ in slots:
                y = base + offset
                draw.rectangle((x-36, y-36, x+36, y+36), outline="white", width=2)
    for x, base in occupied:
        y = base + offset
        draw.rectangle((x-8, y-8, x+8, y+8), fill="red")
    buf = BytesIO()
    image.resize((round(height * 4 / 3), height)).save(buf, "PNG")
    return buf.getvalue()


class DeliriumTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine._read_stack.return_value = (2, True, 0.96)
        self.item = SimpleNamespace(id="liquid-envy", name="Liquid Envy",
                                    category="Delirium", icon_path=Mock())
        self.ancient = SimpleNamespace(id="ancient-liquid-envy", name="Ancient Liquid Envy",
                                       category="Delirium", icon_path=Mock())
        self.engine._match_cell.return_value = (self.item, .98)
        self.reader = SimpleNamespace(_reader=self.engine, _lock=Lock(),
                                      _catalog=SimpleNamespace(items=lambda: [self.item, self.ancient]))
        template = patch("atlas.delirium._template")
        template.start()
        self.addCleanup(template.stop)

    @patch("atlas.delirium.verify_colour", return_value=True)
    def test_keep_both_envy_stacks_separate(self, colour):
        self.engine._read_stack.side_effect = [(13, True, .95), (2, True, .96)]
        self.engine._match_cell.side_effect = [(self.item, .98), (self.ancient, .97)]
        result = read_delirium(self.reader, frame((283, 607), (283, 809)))
        regular, special = result["items"]
        self.assertEqual((regular["id"], regular["quantity"]), ("liquid-envy", 13))
        self.assertEqual((special["id"], special["quantity"]), ("ancient-liquid-envy", 2))
        self.assertFalse(regular["pending"] or special["pending"])
        self.assertEqual(colour.call_args.args[0].shape, (70, 70, 3))
        self.assertEqual(colour.call_count, 2)

    @patch("atlas.delirium.verify_colour", return_value=False)
    def test_missing_icons_and_failed_colour_checks_retain_only_count(self, colour):
        result = read_delirium(self.reader, frame((283, 607), (148, 719), (283, 809)))
        self.assertEqual(len(result["items"]), 3)
        for row in result["items"]:
            self.assertIsNone(row["id"])
            self.assertTrue(row["pending"])
            self.assertEqual(row["quantity"], 2)
        colour.assert_called_once()

    @patch("atlas.delirium.verify_colour", return_value=True)
    def test_ordinary_match_at_ancient_location_is_rejected(self, colour):
        row, = read_delirium(self.reader, frame((283, 809)))["items"]
        self.assertIsNone(row["id"])
        self.assertTrue(row["pending"])
        colour.assert_not_called()

    def test_empty_storage_ignores_crafting_sockets(self):
        self.assertEqual(read_delirium(self.reader, frame((445, 565)))["items"], [])
        self.engine._read_stack.assert_not_called()

    @patch("atlas.delirium.verify_colour", return_value=True)
    def test_artwork_alone_never_confirms_a_quantity(self, colour):
        self.engine._read_stack.return_value = (1, False, 0)
        row, = read_delirium(self.reader, frame((283, 607)))["items"]
        self.assertEqual(row["id"], "liquid-envy")
        self.assertTrue(row["pending"])
        self.assertIsNone(row["quantity"])

    def test_unrelated_frame_rejected(self):
        with self.assertRaises(ValueError):
            read_delirium(self.reader, frame((283, 607), borders=False))

    @patch("atlas.delirium.verify_colour", return_value=True)
    def test_short_tab_selector_and_small_resolution(self, colour):
        self.engine._match_cell.return_value = (self.ancient, .97)
        raw = frame((283, 809), offset=-47, height=900)
        result = read_delirium(self.reader, raw)
        row, = result["items"]
        self.assertEqual(row["rect"]["top"], round((809 - 47 - 35) * 900 / 1440))
        self.assertEqual(row["id"], "ancient-liquid-envy")
        self.assertTrue(row["pending"])
        self.assertIsNone(row["quantity"])
        self.assertFalse(result["validated"])
        self.engine._read_stack.assert_not_called()
