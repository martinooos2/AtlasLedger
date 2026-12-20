"""Synthetic Delirium integration checks and local scan retention."""
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from atlas.delirium import _ROWS
from atlas.ledger import Ledger
from atlas.scans import LocalData, Scanner
from atlas.tabs import scan_tab
from vendor.truediv.layout import grid_rect_for


ROOT = Path(__file__).resolve().parents[1]


def game_frame(offset=0, catalog=None):
    frame = Image.new("RGB", (2560, 1440), (12, 12, 12))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((302, 80, 584, 109), fill=(210, 185, 120))
    draw.rectangle((22, 1057 + offset, 861, 1059 + offset), fill="white")
    for base, slots in _ROWS:
        for x, key in slots:
            y = base + offset
            draw.rectangle((x-36, y-36, x+36, y+36), outline="white", width=2)
            if not catalog or key not in ("liquid-envy", "ancient-liquid-envy"):
                continue
            with Image.open(catalog.get(key).icon_path) as source:
                art = source.convert("RGBA").resize((70, 70))
                tile = Image.new("RGB", art.size, (1, 1, 29))
                tile.paste(art, mask=art.getchannel("A"))
            left = 7
            for char in ("13" if key == "liquid-envy" else "2"):
                with Image.open(ROOT / "data/digits" / f"{char}.png") as glyph:
                    mask = glyph.convert("L")
                    tile.paste("white", (left, 20-mask.height, left+mask.width, 20), mask)
                    left += mask.width + 1
            frame.paste(tile, (x-35, y-35))
    rect = grid_rect_for(*frame.size)
    for col in range(1, 12):
        x = rect.left + round(col * rect.width / 12)
        draw.line((x, rect.top, x, rect.top + rect.height), fill="gray")
    for row in range(1, 5):
        y = rect.top + round(row * rect.height / 5)
        draw.line((rect.left, y, rect.left + rect.width, y), fill="gray")
    buf = BytesIO()
    frame.save(buf, format="PNG")
    return buf.getvalue()


class IntegratedScans(unittest.TestCase):
    def test_classifier_covers_both_tab_label_heights(self):
        for offset in (-47, 0):
            with self.subTest(offset=offset):
                reading = scan_tab(game_frame(offset))
                self.assertEqual(reading["kind"], "delirium")
                self.assertEqual(reading["rect"]["top"], 215 + offset)

    @unittest.skipUnless((ROOT / "data/supplement/ancient-liquid-envy.png").is_file()
                         and (ROOT / "data/cache/catalog.json").is_file(),
                         "Run setup for the optional liquid templates")
    def test_detect_delirium_and_save_as_session_source(self):
        scanner = Scanner(ROOT)
        raw = game_frame(catalog=scanner.reader._catalog)
        scan = scanner.scan(raw)
        self.assertEqual(scan["inventory"]["items"], [])
        self.assertEqual(scan["tab"]["kind"], "delirium")
        rows = scan["tab"]["items"]
        self.assertEqual([(i["id"], i["quantity"]) for i in rows],
                         [("liquid-envy", 13), ("ancient-liquid-envy", 2)])
        self.assertEqual(scanner.scan(raw, source="delirium")["items"], rows)
        with self.assertRaises(ValueError):
            scanner.scan(raw, source="essence")
        with TemporaryDirectory(dir=ROOT / "tests") as directory:
            ledger = Ledger(Path(directory) / "sessions.jsonl")
            ledger.save(dict(strategy="Mirrors", source="delirium", minutes=30, maps=1,
                             cost_div=0, before=[], after=rows,
                             prices={"liquid-envy": .1, "ancient-liquid-envy": .5}))
            result, = ledger.list()
            self.assertEqual(result["source"], "delirium")
            self.assertEqual(result["gross_div"], 2.3)


class Retention(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(folder.cleanup)
        self.store = LocalData(Path(folder.name))

    def test_latest_by_layout_plus_100_recent_in_order(self):
        older = [
            {"id": 0, "tab": {"kind": "delirium", "items": []}},
            {"id": 1, "tab": {"kind": "currency", "items": []}},
            {"id": 2, "tab": {"kind": "delirium", "items": [], "checked": True}},
            {"id": 3, "tab": {"kind": "runes", "items": []}},
        ]
        tail = [{"id": i, "tab": None} for i in range(4, 104)]
        tail[45]["tab"] = {"kind": "runes", "items": []}
        self.store.put("scans", older + tail[:-1])
        self.store.append(tail[-1])
        self.assertEqual(self.store.read("scans", []), older[1:3] + tail)
        newest = {"id": 104, "tab": {"kind": "currency", "items": []}}
        self.store.append(newest)
        self.assertEqual(self.store.read("scans", []), [older[2]] + tail[1:] + [newest])

    def test_failed_read_cannot_replace_items_but_empty_stash_can(self):
        original = {"id": 0, "tab": {"kind": "essence", "items": [{"quantity": 3}]}}
        self.store.put("scans", [original] + [{"id": i, "tab": None} for i in range(1, 100)])
        self.store.append({"id": 100, "tab": {"kind": "essence", "detail": "Unreadable"}})
        self.assertEqual(self.store.read("scans", [])[0], original)
        self.store.append({"id": 101, "tab": {"kind": "essence", "items": []}})
        scans = self.store.read("scans", [])
        self.assertNotIn(original, scans)
        self.assertEqual(len(scans), 100)
