"""Use synthetic art, real counter templates and a disposable local ledger."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from atlas.learning import ItemLearning
from atlas.reader import _bgr
from atlas.scans import LocalData, Scanner


ROOT = Path(__file__).resolve().parents[1]


def icon(count="", colour="cyan"):
    tile = Image.new("RGB", (70, 70), (1, 1, 29))
    draw = ImageDraw.Draw(tile)
    draw.polygon(((8, 33), (21, 26), (57, 37), (51, 56), (16, 61)), fill=colour)
    draw.ellipse((17, 34, 32, 55), fill="red")
    left = 7
    for char in str(count):
        with Image.open(ROOT / "data/digits" / (char + ".png")) as glyph:
            mask = glyph.convert("L")
            tile.paste("white", (left, 20-mask.height, left+mask.width, 20), mask)
            left += mask.width + 1
    return tile


def grid(count, column):
    frame = Image.new("RGB", (840, 350), (12, 12, 12))
    draw = ImageDraw.Draw(frame)
    for x in range(70, 840, 70):
        draw.line((x, 0, x, 349), fill="gray")
    for y in range(70, 350, 70):
        draw.line((0, y, 839, y), fill="gray")
    frame.paste(icon(count).crop((1, 1, 69, 69)), (column * 70 + 1, 141))
    return frame


def unknown(**changes):
    return dict(dict(row=2, col=4, id=None, name="Unknown", pending=True,
                     confidence=None, quantity=None), **changes)


class Teaching(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(folder.cleanup)
        self.data = LocalData(Path(folder.name))
        self.learning = ItemLearning(self.data)
        self.teach = dict(action="teach", kind="inventory", scan_id="one",
                          row=2, col=4, item_id="chaos", name="Chaos Orb")

    def save(self, *items):
        self.learning.annotate("inventory", items, lambda item: _bgr(icon()))
        self.data.append(dict(id="one", inventory=dict(kind="inventory", items=items)))

    def test_explicit_scanned_slot_required_and_ignored_gear_excluded(self):
        self.save(unknown(), unknown(col=5, ignored=True), unknown(col=6, span_rows=2))
        before = self.data.read("scans", [])
        self.assertEqual(self.learning.state(), {"entries": []})
        for changes in (dict(action="unknown"), dict(kind="currency"), dict(row=True),
                        dict(col=5), dict(col=6), dict(name=" "), dict(item_id=None),
                        dict(scan_id="expired"), dict(col=9, fingerprint="f" * 82)):
            with self.subTest(changes), self.assertRaises(ValueError):
                self.learning.action(dict(self.teach, **changes))
        self.assertEqual(self.data.read("scans", []), before)
        self.assertFalse((self.data.folder / "learning.json").exists())
        self.data.append(dict(id="old", inventory=dict(kind="inventory", items=[unknown()])))
        with self.assertRaises(ValueError):
            self.learning.action(dict(self.teach, scan_id="old", fingerprint="a" * 82))

    def test_only_the_taught_misidentification_can_override_a_known_match(self):
        self.save(unknown(id="wisdom", name="Scroll of Wisdom", pending=False, quantity=2))
        lesson, = self.learning.action(dict(self.teach, fingerprint="wrong"))["entries"]
        self.assertNotIn("fingerprint", lesson)
        stored, = self.data.read("learning", [])
        self.assertNotIn("quantity", stored)
        self.assertRegex(stored["fingerprint"], "^[0-9a-f]{82}$")
        items = [unknown(id="wisdom", quantity=8), unknown(id="divine", quantity=3),
                 unknown(ignored=True), unknown(span_cols=2)]
        self.learning.annotate("inventory", items, lambda item: _bgr(icon()))
        self.assertEqual([i["id"] for i in items], ["chaos", "divine", None, None])
        self.assertEqual(items[0]["quantity"], 8)
        self.assertEqual(items[0]["confidence"], 1)
        self.assertFalse(items[0]["pending"])
        self.learning.action(dict(self.teach, name="Divine Orb", item_id="divine"))
        replacement, = self.learning.state()["entries"]
        self.assertEqual(replacement["item_id"], "divine")
        with self.assertRaises(ValueError):
            self.learning.action(dict(action="forget", id=lesson["id"]))

    def test_correcting_a_slot_only_teaches_when_requested(self):
        self.save(unknown(id="wisdom", name="Scroll of Wisdom", pending=False, quantity=2),
                  unknown(col=8))
        catalog = {"chaos": "Chaos Orb"}
        request = dict(self.teach, action="correct", name="chaos orb", quantity=4, item_id="forged")
        self.data.correct_slot(request, self.learning, catalog)
        self.assertEqual(self.learning.state()["entries"], [])
        self.data.correct_slot(dict(request, action="teach"), self.learning, catalog)
        corrected, untouched = self.data.read("inventory", {})["items"]
        self.assertEqual((corrected["id"], corrected["name"], corrected["quantity"]),
                         ("chaos", "Chaos Orb", 4))
        self.assertTrue(untouched["pending"])
        next_read = unknown(id="wisdom", quantity=11)
        self.learning.annotate("inventory", [next_read], lambda item: _bgr(icon()))
        self.assertEqual((next_read["id"], next_read["quantity"]), ("chaos", 11))

    def test_near_ties_different_colours_and_tiers_are_rejected(self):
        self.save(unknown())
        self.learning.action(self.teach)
        tier = _bgr(icon())
        tier[46:60, 55:57] = tier[46:60, 61:63] = 255
        for tile in (_bgr(icon(colour="magenta")), tier):
            item = unknown(quantity=1)
            self.learning.annotate("inventory", [item], lambda i: tile)
            self.assertTrue(item["pending"])
        entry, = self.data.read("learning", [])
        signature = bytearray.fromhex(entry["fingerprint"])
        signature[2] ^= 1
        rival = dict(entry, item_id="divine", name="Divine Orb", fingerprint=signature.hex())
        self.data.put("learning", [entry, rival])
        item = unknown(quantity=1)
        self.learning.annotate("inventory", [item], lambda i: _bgr(icon()))
        self.assertTrue(item["pending"])
        self.assertEqual(item["review_reason"], "Check item identity")

    def test_stash_only_requires_the_visual_match_and_same_socket(self):
        with patch("atlas.scans.Reader"):
            scanner = Scanner(ROOT)
        scanner.learning = self.learning
        scanner.reader._reader._read_stack.return_value = (15, True, .70)

        def capture(count, col=4, colour="cyan"):
            item = unknown(col=col, quantity=count, rect=dict(left=0, top=0, width=70, height=70))
            with patch("atlas.scans.scan_tab", return_value={"kind": "currency"}), \
                    patch("atlas.scans.read_currency", return_value={"items": [item]}):
                return scanner.scan_stash(icon(colour=colour))

        first = capture(2)
        self.data.append(first)
        self.learning.action(dict(self.teach, scan_id=first["id"], kind="currency"))
        learned, = capture(15)["tab"]["items"]
        self.assertEqual((learned["id"], learned["quantity"], learned["pending"]), ("chaos", 15, False))
        self.assertTrue(learned["count_uncertain"])
        scanner.reader._reader._read_stack.return_value = (15, True, .97)
        self.assertFalse(capture(15)["tab"]["items"][0].get("count_uncertain"))
        for other in (capture(None), capture(2, col=3), capture(2, colour="magenta")):
            self.assertTrue(other["tab"]["items"][0]["pending"])

    @unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
    def test_unknown_art_can_move_and_get_a_fresh_count_then_be_forgotten(self):
        scanner = Scanner(ROOT)
        scanner.learning = self.learning
        first = scanner.scan(grid(2, 4))
        self.data.append(first)
        original, = first["inventory"]["items"]
        self.assertTrue(original["pending"])
        lesson, = self.learning.action(dict(self.teach, scan_id=first["id"]))["entries"]
        scanner.learning = ItemLearning(self.data)
        buffer = BytesIO()
        grid(19, 1).save(buffer, "PNG")
        learned, = scanner.scan(buffer.getvalue())["inventory"]["items"]
        self.assertEqual((learned["col"], learned["id"], learned["quantity"]), (1, "chaos", 19))
        self.assertTrue(learned["learned"])
        self.assertFalse(learned["pending"])
        unreadable, = scanner.scan(grid("", 3), "inventory")["items"]
        self.assertTrue(unreadable["pending"])
        self.assertIsNone(unreadable["quantity"])
        self.assertEqual(unreadable["review_reason"], "Check stack count")
        self.assertEqual(self.data.read("scans", []), [first])
        self.learning.action(dict(action="forget", id=lesson["id"]))
        self.assertTrue(scanner.scan(grid(2, 4))["inventory"]["items"][0]["pending"])
        self.assertEqual(self.learning.state(), {"entries": []})
