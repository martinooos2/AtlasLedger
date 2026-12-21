"""Use synthetic slot art and disposable profiles to exercise lesson exchange."""
from base64 import b64decode, b64encode
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from atlas.learning import ItemLearning
from atlas.library import MAX_LIBRARY_BYTES, migrate_learning
from atlas.reader import _bgr
from atlas.scans import LocalData
from tests.test_learning import icon, unknown


def picture(size=(64, 64), fmt="JPEG"):
    output = BytesIO()
    metadata = Image.Exif()
    metadata[270] = "private metadata"
    icon(2).resize(size).save(output, fmt, exif=metadata, comment=b"private comment")
    return b64encode(output.getvalue()).decode("ascii")


def document(*entries):
    return dict(format="atlas-ledger-learning", version=1, entries=list(entries))


class SharedLearning(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.first = LocalData(root / "first")
        self.other = LocalData(root / "other")
        self.shared = LocalData(root / "shared")
        self.learn = ItemLearning(self.first, self.shared)
        self.teach = dict(action="teach", kind="inventory", scan_id=str(uuid4()),
                          row=2, col=4, item_id="chaos", name="Chaos Orb")
        self.slot = unknown(id="wisdom", quantity=23)
        self.learn.annotate("inventory", [self.slot], lambda i: _bgr(icon()))
        self.first.append(dict(id=self.teach["scan_id"], inventory=dict(kind="inventory", items=[self.slot])))
        self.cache = "review-images/" + self.teach["scan_id"]
        self.first.put(self.cache, dict(kind="inventory", slots={"2:4": picture()}))
        self.entry = dict(kind="inventory", row=2, col=4, name="Chaos Orb", item_id="chaos",
                          fingerprint=self.slot["fingerprint"], replaces="wisdom")

    def test_scans_stay_private_and_lessons_survive_cache_rotation(self):
        other = ItemLearning(self.other, self.shared)
        with self.assertRaises(ValueError):
            other.action(self.teach)
        lesson, = self.learn.action(dict(self.teach, fingerprint="f"*82, thumbnail="fake"))["entries"]
        self.assertNotIn("fingerprint", lesson)
        self.assertNotIn("replaces", lesson)
        self.assertEqual(lesson["thumbnail"], self.first.read(self.cache, {})["slots"]["2:4"])
        self.assertFalse((self.first.folder / "learning.json").exists())
        self.assertNotIn("thumbnail", json.dumps(self.first.read("scans", [])))
        self.first.put(self.cache, {})
        revised, = self.learn.action(self.teach)["entries"]
        self.assertEqual(revised["thumbnail"], lesson["thumbnail"])
        self.first.put("scans", [])
        self.assertEqual(other.state()["entries"], [revised])
        items = [unknown(col=1, id="wisdom", quantity=9), unknown(id="divine", quantity=2)]
        other.annotate("inventory", items, lambda i: _bgr(icon()))
        self.assertEqual([(i["id"], i["quantity"]) for i in items], [("chaos", 9), ("divine", 2)])
        other.action(dict(action="forget", id=revised["id"]))
        self.assertEqual(self.learn.state(), {"entries": []})

    def test_legacy_merge_recovers_previews_once_and_preserves_local_labels(self):
        old = dict(self.entry, id=str(uuid4()), scan_id=self.teach["scan_id"], when="2025-01-01")
        stash = dict(old, kind="currency", scan_id=str(uuid4()))
        self.first.put("learning", [old, stash, None])
        self.shared.put("learning", [dict(old, col=1)])
        result = migrate_learning(self.shared, self.first)
        self.assertEqual(result, dict(added=1, skipped=2, thumbnails=1))
        imported, existing = self.shared.read("learning", [])
        self.assertNotEqual(imported["id"], existing["id"])
        self.assertEqual(existing["col"], 1)
        self.assertIn("thumbnail", existing)
        self.assertNotIn("thumbnail", imported)
        self.assertEqual(self.first.read("learning", []), [old, stash, None])
        self.assertEqual(migrate_learning(self.shared, self.first), dict(added=0, skipped=3, thumbnails=0))
        self.other.put("learning", [dict(stash, name="Divine Orb", item_id="divine", thumbnail=picture()),
                                    dict(stash, col=5, thumbnail=picture())])
        self.assertEqual(migrate_learning(self.shared, self.other), dict(added=1, skipped=1, thumbnails=1))
        added, unchanged, _ = self.shared.read("learning", [])
        self.assertEqual(added["col"], 5)
        self.assertEqual(unchanged, imported)

    def test_in_place_migration_and_teaching_with_a_broken_cache(self):
        legacy = dict(self.entry, id=str(uuid4()), scan_id=self.teach["scan_id"], when="2025-01-01")
        self.first.put("learning", [legacy])
        self.assertEqual(migrate_learning(self.first, self.first), dict(added=0, skipped=1, thumbnails=1))
        self.assertIn("thumbnail", self.first.read("learning", [])[0])
        self.first.put(self.cache, dict(kind="inventory", slots={"2:4": "/9j/bad"}))
        lesson, = self.learn.action(self.teach)["entries"]
        self.assertNotIn("thumbnail", lesson)

    def test_exchange_omits_private_fields_and_stack_digits_but_preserves_matches(self):
        lesson, = self.learn.action(self.teach)["entries"]
        original, = self.shared.read("learning", [])
        self.shared.put("learning", [dict(original, quantity=23, path="private", profile="private")])
        exported = self.learn.export_library()
        item, = exported["entries"]
        self.assertEqual(exported, document(dict(self.entry, thumbnail=item["thumbnail"])))
        clean = b64decode(item["thumbnail"], validate=True)
        self.assertNotIn(b"private", clean)
        with Image.open(BytesIO(clean)) as image:
            self.assertEqual(image.size, (64, 64))
            self.assertLess(image.crop((0, 0, 64, 20)).convert("L").getextrema()[1], 5)
            self.assertGreater(image.convert("L").getextrema()[1], 120)
        receiving = ItemLearning(self.other)
        self.assertEqual(receiving.import_library(exported), dict(added=1, skipped=0, thumbnails=1))
        received, = receiving.state()["entries"]
        self.assertNotEqual(received["id"], lesson["id"])
        self.assertIsNone(received["scan_id"])
        self.assertNotIn("fingerprint", received)
        result = unknown(id="wisdom", quantity=15)
        receiving.annotate("inventory", [result], lambda i: _bgr(icon()))
        self.assertEqual((result["id"], result["quantity"]), ("chaos", 15))
        self.assertEqual(receiving.import_library(exported), dict(added=0, skipped=1, thumbnails=0))
        self.assertFalse((self.other.folder / "scans.json").exists())

    def test_import_only_fills_a_matching_thumbnail_and_strips_jpeg_metadata(self):
        self.learn.import_library(document(self.entry))
        existing, = self.learn.state()["entries"]
        duplicate = dict(self.entry, thumbnail=picture(), col=1)
        conflict = dict(duplicate, item_id="divine", name="Divine Orb")
        self.assertEqual(self.learn.import_library(document(conflict)), dict(added=0, skipped=1, thumbnails=0))
        self.assertEqual(self.learn.state()["entries"], [existing])
        stash = dict(duplicate, kind="currency")
        result = self.learn.import_library(document(duplicate, stash, dict(stash, col=2), duplicate))
        self.assertEqual(result, dict(added=2, skipped=2, thumbnails=3))
        *_, upgraded = self.learn.state()["entries"]
        self.assertNotIn(b"private", b64decode(upgraded.pop("thumbnail")))
        self.assertEqual(upgraded, existing)

    def test_limit_covers_repeated_thumbnails_after_reencoding(self):
        compressed = BytesIO()
        icon(2).resize((64, 64)).save(compressed, "JPEG", quality=10, optimize=True)
        tiny = b64encode(compressed.getvalue()).decode("ascii")
        payload = document(*(dict(self.entry, kind="currency", col=i, thumbnail=tiny) for i in range(10)))
        # The file fits this budget. The expanded JPEGs together would exceed it.
        with patch("atlas.library.MAX_LIBRARY_BYTES", len(json.dumps(payload))), self.assertRaises(ValueError):
            self.learn.import_library(payload)
        self.assertEqual(self.learn.state()["entries"], [])

    def test_rejects_an_entire_invalid_import_before_writing(self):
        good = document(self.entry)
        self.learn.import_library(good)
        before = (self.shared.folder / "learning.json").read_bytes()
        for bad in (None, [], {}, dict(good, version=True), dict(good, version=2), dict(good, entries={}),
                    dict(good, format="foreign"), dict(good, scan_id="unwanted")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.learn.import_library(bad)
        new = dict(self.entry, kind="currency")
        for changes in (dict(kind="other"), dict(row=True), dict(col=12), dict(row=5), dict(col=-1),
                        dict(name="\n"), dict(item_id="a"*201), dict(replaces=False), dict(quantity=5),
                        dict(id="custom"), dict(scan_id="private"), dict(when="now"), dict(path="file"),
                        dict(fingerprint="g"*82), dict(fingerprint="a"*81), dict(thumbnail=False),
                        dict(thumbnail="/9j/invalid"), dict(thumbnail=picture((65, 64))),
                        dict(thumbnail=picture(fmt="PNG"))):
            with self.subTest(fields=list(changes)), self.assertRaises(ValueError):
                self.learn.import_library(document(new, dict(self.entry, **changes)))
        self.assertEqual(MAX_LIBRARY_BYTES, 32 * 1024 * 1024)
        with patch("atlas.library.MAX_LIBRARY_BYTES", 128), self.assertRaises(ValueError):
            self.learn.import_library(document(new))
        self.assertEqual((self.shared.folder / "learning.json").read_bytes(), before)
