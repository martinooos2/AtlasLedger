"""Only persist small cell previews for saved scans, separately from all balances."""
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from atlas import review_images
from atlas.scans import LocalData, Scanner


class ReviewImagesTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.data = LocalData(Path(tmp.name))
        self.folder = self.data.folder / "review-images"
        with patch("atlas.scans.Reader"):
            self.scanner = Scanner(Path("."))

    def stash(self, colour="red"):
        # The supplied rectangle, not the logical slot index, locates a
        # specialist item. The adjacent green panel must never appear.
        item = dict(row=3, col=7, rect=dict(left=104, top=30, width=140, height=70),
                    span_cols=2, id=None, name="Unknown", pending=True, quantity=None)
        with Image.new("RGB", (380, 210), "lime") as frame, \
                patch("atlas.scans.scan_tab", return_value=dict(kind="fragments")), \
                patch("atlas.scans.read_fixed_page", return_value=dict(items=[item])):
            frame.paste(colour, (104, 30, 244, 100))
            return self.scanner.scan_stash(frame)

    def test_only_saved_f8_readings_get_their_own_item_crops(self):
        first, second = self.stash(), self.stash("blue")
        self.assertFalse(self.folder.exists())
        for scan, channel in ((first, 0), (second, 2)):
            scan["method"] = "F8"
            self.data.append(scan)
            previews = review_images.load(self.data, scan["id"], "fragments")
            self.assertEqual(set(previews), {"3:7"})
            with Image.open(BytesIO(b64decode(previews["3:7"]))) as image:
                self.assertEqual(image.size, (64, 32))
                self.assertGreater(image.getextrema()[channel][0], 240)
                self.assertLess(image.getextrema()[1][1], 10)
            self.assertNotIn(previews["3:7"], str(self.data.read("stash/fragments", {})))
        self.assertEqual(self.data.read("scans", []), [first, second])
        self.assertEqual(review_images.load(self.data, first["id"], "fragments"), first.review_images)
        self.assertEqual(review_images.load(self.data, first["id"], "inventory"), {})
        self.scanner.reader.read.assert_not_called()

    def test_failed_or_malformed_cache_does_not_break_scans(self):
        first, second = self.stash(), self.stash()
        with patch("atlas.review_images.cv2.imencode", side_effect=ValueError("codec unavailable")):
            without_codec = self.stash()
        self.assertFalse(without_codec.review_images)
        self.folder.write_text("unavailable")
        self.data.append(first)
        self.assertEqual(review_images.load(self.data, first["id"], "fragments"), {})
        self.folder.unlink()
        self.data.append(second)
        (self.folder / (second["id"] + ".json")).write_text("{")
        self.assertEqual(review_images.load(self.data, second["id"], "fragments"), {})
        self.assertEqual(self.data.read("scans", []), [first, second])
        self.assertEqual(review_images.load(self.data, "../scans", "inventory"), {})

    def test_rotated_scan_loses_preview_but_older_pinned_tab_survives(self):
        first, second = self.stash(), self.stash()
        self.data.append(first)
        self.data.append(second)
        retained = [dict(id=str(uuid4()), inventory=dict(kind="inventory", items=[])) for _ in range(100)]
        self.data.put("scans", [first, second, *retained[:-1]])
        other = self.folder / "notes.json"
        other.write_text("untouched")
        self.data.append(retained[-1])
        self.assertFalse((self.folder / (first["id"] + ".json")).exists())
        self.assertEqual(review_images.load(self.data, second["id"], "fragments"), second.review_images)
        self.assertEqual(other.read_text(), "untouched")

    def test_cache_size_limit_does_not_evict_readings_or_the_newest_crop(self):
        first, second = self.stash(), self.stash()
        self.data.append(first)
        budget = (self.folder / (first["id"] + ".json")).stat().st_size
        with patch.object(review_images, "_CACHE_BYTES", budget):
            self.data.append(second)
        self.assertEqual(review_images.load(self.data, first["id"], "fragments"), {})
        self.assertEqual(review_images.load(self.data, second["id"], "fragments"), second.review_images)
        self.assertEqual(self.data.read("scans", []), [first, second])
