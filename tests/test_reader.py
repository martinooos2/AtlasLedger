"""Synthetic frames only. Also test the actual downloaded OCR templates when present."""
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from atlas.reader import Reader, _decode
from atlas.scans import LocalData
from vendor.truediv.layout import grid_rect_for

ROOT = Path(__file__).resolve().parents[1]


def grid(width, height, image_format="PNG", show_grid=True):
    frame = Image.new("RGB", (width, height), (12, 12, 12))
    rect = grid_rect_for(width, height)
    draw = ImageDraw.Draw(frame)
    if show_grid:
        for index in range(1, 12):
            x = rect.left + round(index * rect.width / 12)
            draw.line((x, rect.top, x, rect.top+rect.height), fill=(80, 80, 80))
        for index in range(1, 5):
            y = rect.top + round(index * rect.height / 5)
            draw.line((rect.left, y, rect.left+rect.width, y), fill=(80, 80, 80))
    buffer = io.BytesIO()
    frame.save(buffer, format=image_format, quality=94)
    return buffer.getvalue()


class GridTests(unittest.TestCase):
    def test_inventory_crop_with_asymmetric_border(self):
        for size in [(1280, 720), (1920, 1080), (2560, 1440), (3840, 2160)]:
            rect = grid_rect_for(*size)
            with Image.open(io.BytesIO(grid(*size))) as frame:
                crop = frame.crop((rect.left - 12, rect.top - 12,
                                   rect.left + rect.width + 10, rect.top + rect.height + 5))
            for fmt in ("PNG", "JPEG"):
                with self.subTest(size=size, fmt=fmt):
                    buf = io.BytesIO()
                    crop.save(buf, format=fmt, quality=94)
                    _, _, actual, _ = _decode(buf.getvalue())
                    self.assertLessEqual(abs(actual.left - 12), 1)
                    self.assertLessEqual(abs(actual.top - 12), 1)
                    self.assertEqual((actual.width, actual.height), (rect.width, rect.height))

    def test_small_border_with_nearly_exact_aspect_ratio(self):
        size = (1920, 1080)
        rect = grid_rect_for(*size)
        with Image.open(io.BytesIO(grid(*size))) as frame:
            crop = frame.crop((rect.left - 4, rect.top - 2,
                               rect.left + rect.width + 4, rect.top + rect.height + 2))
            buf = io.BytesIO()
            crop.save(buf, format="PNG")
        _, _, actual, _ = _decode(buf.getvalue())
        self.assertEqual((actual.left, actual.top, actual.width, actual.height), (4, 2, 630, 262))

    def test_border_alone_or_one_axis_is_not_a_grid(self):
        frame = Image.new("RGB", (652, 279), (12, 12, 12))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((12, 12, 642, 274), outline=(80, 80, 80))
        for vertical in (False, True):
            with self.subTest(vertical=vertical):
                if vertical:
                    for index in range(1, 12):
                        x = 12 + round(index * 630 / 12)
                        draw.line((x, 12, x, 274), fill=(80, 80, 80))
                buf = io.BytesIO()
                frame.save(buf, format="PNG")
                with self.assertRaises(ValueError):
                    _decode(buf.getvalue())

    def test_inventory_at_right_edge(self):
        for size in [(1280,720), (1920,1080), (2560,1440), (3440,1440), (3840,2160)]:
            for fmt in ("PNG","JPEG"):
                with self.subTest(size=size, fmt=fmt):
                    _, _, actual, _ = _decode(grid(*size, fmt))
                    expected = grid_rect_for(*size)
                    self.assertLessEqual(abs(actual.left-expected.left), 1)
                    self.assertEqual(actual.top, expected.top)
                    self.assertEqual(actual.width, expected.width)

    def test_missing_inventory_and_invalid_input(self):
        for raw in (b"not an image", grid(1280, 720, show_grid=False)):
            with self.assertRaises(ValueError):
                _decode(raw)

    @unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Run setup_data.py for engine tests")
    def test_real_engine_on_blank_and_known_icon(self):
        reader = Reader(ROOT)
        raw = grid(1920,1080)
        self.assertEqual(reader.read(raw)["items"], [])
        rect = grid_rect_for(1920,1080)
        with Image.open(io.BytesIO(raw)) as frame, Image.open(reader._catalog.get("chaos").icon_path) as icon:
            tile = Image.new("RGB", (52,52), (1,1,29))
            resized = icon.convert("RGBA").resize(tile.size)
            tile.paste(resized, mask=resized.getchannel("A"))
            frame.paste(tile, (rect.left+263, rect.top+105))
            buf = io.BytesIO()
            frame.save(buf, format="PNG")
        first = reader.read(buf.getvalue())["items"]
        self.assertEqual(first,reader.read(buf.getvalue())["items"])
        self.assertEqual([(i["row"],i["col"],i["id"]) for i in first],[(2,5,"chaos")])
        self.assertEqual(reader.read(raw)["items"], [])


class StorageTests(unittest.TestCase):
    def test_correction_is_private_and_does_not_create_income(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as folder:
            store=LocalData(Path(folder))
            store.append({"id":"1","inventory":{"kind":"inventory","items":[]},"tab":None})
            row={"id":"chaos","name":"Chaos Orb","quantity":20,"extra":"private"}
            payload={"scanId":"1","kind":"inventory","items":[row]}
            store.update_capture(payload)
            updated=store.read("scans",[])[0]["inventory"]["items"][0]
            self.assertEqual(updated["quantity"],20)
            self.assertNotIn("extra",updated)
            self.assertFalse((Path(folder)/"farming.jsonl").exists())
            with self.assertRaises(ValueError):
                store.update_capture(dict(payload,scanId="other"))
            with self.assertRaises(ValueError):
                store.update_capture(dict(payload,items=[dict(row,quantity=-1)]))
