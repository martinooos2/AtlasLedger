"""Only recognition data and masked, metadata-free thumbnails ship with the app."""
from base64 import b64decode
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from atlas.learning import ItemLearning, _fingerprint
from atlas.library import SIGNATURE, lesson_key
from atlas.reader import _bgr
from atlas.scans import LocalData
from tests.test_learning import icon, unknown


class StarterTests(unittest.TestCase):
    def test_curated_data_contains_only_public_fields(self):
        source = Path(__file__).resolve().parents[1] / "starter-items.json"
        examples = json.loads(source.read_text(encoding="utf-8"))
        self.assertEqual(len({lesson_key(e) for e in examples}), 14)
        self.assertEqual(sum(e["kind"] == "inventory" for e in examples), 4)
        for e in examples:
            fields = {"name", "kind", "fingerprint", "item_id", "thumbnail"}
            if e["kind"] != "inventory":
                self.assertEqual(e["kind"], "essence")
                fields.update(("row", "col"))
            self.assertEqual(set(e), fields)
            self.assertRegex(e["item_id"], "^(manual-|perfect-essence-|greater-essence-)")
            self.assertTrue(SIGNATURE.fullmatch(e["fingerprint"]))
            with Image.open(BytesIO(b64decode(e["thumbnail"], validate=True))) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertLessEqual(max(image.size), 64)
                self.assertFalse(set(image.info) & {"comment", "exif", "icc_profile"})
                band = image.convert("L").crop((0, 0, image.width, image.height // 4))
                self.assertLess(band.getextrema()[1], 12)

    def test_default_matches_moved_icon_without_shadowing_personal_or_catalogue_matches(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as temp:
            data = LocalData(Path(temp))
            cell = _bgr(icon("2"))
            lesson = dict(item_id="chaos", name="Chaos Orb", kind="inventory", fingerprint=_fingerprint(cell).hex())
            learning = ItemLearning(data, starter=[lesson])

            def recognize(current=None):
                item = unknown(row=1, col=5, id=current, quantity=7)
                learning.annotate("inventory", [item], lambda _: cell)
                return item["id"], item["quantity"]

            self.assertEqual(recognize(), ("chaos", 7))
            self.assertEqual(recognize("wisdom"), ("wisdom", 7))
            self.assertEqual(learning.export_library()["entries"], [])
            learning.set_starter(False)
            self.assertEqual(recognize(), (None, 7))
            learning.set_starter(True)
            data.put("learning", [dict(lesson, row=2, col=4, item_id="divine", name="Divine Orb")])
            self.assertEqual(recognize(), ("divine", 7))
            self.assertEqual(len(learning.export_library()["entries"]), 1)
