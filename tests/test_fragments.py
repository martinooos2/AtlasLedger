"""Verify fixed fragment sockets, counter safeguards and separate tab balances."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from atlas.fragments import ROWS, SPANS, read_fragments
from atlas.ledger import preview
from atlas.reader import Reader
from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.socket_prices import FRAGMENT_ITEMS, LEAGUE, market_data, parse_fragments, refresh_fragments
from atlas.tabs import scan_tab
from atlas.wealth import _comparison, _panels, _rates


ROOT = Path(__file__).resolve().parents[1]
SPLINTER = "simulacrum-splinter"
BREACH = "breach-splinter"
CALL = "call-of-the-shadows"
INVITATION = "kulemaks-invitation"


def frame(offset=0):
    image = Image.new("RGB", (1920, 1440))
    draw = ImageDraw.Draw(image)
    draw.rectangle((302, 80, 584, 109), fill=(210, 185, 120))
    draw.rectangle((22, 1057 + offset, 861, 1059 + offset), fill="white")
    for base, row in ROWS:
        for x, key in row:
            y = base + offset
            cols, rows = SPANS.get(key, (1, 1))
            dx, dy = cols*35 + 2, rows*35 + 2
            draw.rectangle((x-dx, y-dy, x+dx, y+dy), outline="white", width=2)
            draw.rectangle((x-17, y-17, x+17, y+17), fill=(32, 30, 34))
    return image


def add_stack(image, x, y, key, icon_path, count):
    cols, rows = SPANS.get(key, (1, 1))
    tile = Image.new("RGB", (cols*70, rows*70), (1, 1, 29))
    with Image.open(icon_path) as source:
        icon = source.convert("RGBA").resize((105, 70) if key == "head-of-the-king" else tile.size)
    tile.paste(icon, ((tile.width-icon.width)//2, 0), icon.getchannel("A"))
    left = 7
    for char in str(count):
        with Image.open(ROOT / "data/digits" / f"{char}.png") as glyph:
            mask = glyph.convert("L")
            tile.paste("white", (left, 20-mask.height, left+mask.width, 20), mask)
            left += mask.width + 1
    image.paste(tile, (x-cols*35, y-rows*35))


class FragmentReaderTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine._read_stack.return_value = (12, True, .95)
        self.engine._match_cell.return_value = (SimpleNamespace(id=CALL, name="Call of the Shadows"), .96)
        self.reader = SimpleNamespace(_reader=self.engine, _lock=Lock())

    def test_dim_slots_and_shifted_layouts(self):
        for shift in (-47, 0):
            image = frame(shift)
            self.assertEqual(scan_tab(image)["kind"], "fragments")
            self.assertEqual(read_fragments(self.reader, image)["items"], [])
        self.engine._match_cell.assert_not_called()
        self.engine._read_stack.assert_not_called()

    def test_reject_incomplete_layout(self):
        image = frame()
        ImageDraw.Draw(image).rectangle((0, 752, 850, 885), fill="black")
        with self.assertRaises(ValueError):
            read_fragments(self.reader, image)

    def test_wrong_icon_or_missing_counter_left_for_review(self):
        image = frame()
        draw = ImageDraw.Draw(image)
        draw.rectangle((135, 502, 160, 524), fill="white")
        item, = read_fragments(self.reader, image)["items"]
        self.assertTrue(item["pending"])
        self.assertIsNone(item["id"])
        self.engine._read_stack.return_value = (1, False, 0)
        draw.rectangle((352, 795, 374, 821), fill="white")
        item = read_fragments(self.reader, image)["items"][1]
        self.assertEqual(item["id"], CALL)
        self.assertTrue(item["pending"])
        self.assertIsNone(item["quantity"])

    def test_scaled_digits_need_consistent_evidence(self):
        image = frame()
        ImageDraw.Draw(image).rectangle((352, 795, 374, 821), fill="white")
        self.assertIsNone(read_fragments(self.reader, image.resize((960, 720)))["items"][0]["quantity"])
        self.engine._read_stack.assert_not_called()
        for counts, expected in (((7, 729, 729), 729), ((7, 729, 728), None), ((7, 829, 829), None)):
            with patch("atlas.fragments._counter", side_effect=counts):
                item, = read_fragments(self.reader, image.resize((1600, 1200)))["items"]
                self.assertEqual(item["quantity"], expected)

    @unittest.skipUnless((ROOT / "data/supplement/ravens-reflection.webp").is_file()
                         and (ROOT / "data/cache/catalog.json").is_file(), "Local fragment icons unavailable")
    def test_all_twenty_sockets_and_corner_counts(self):
        reader = Reader(ROOT)
        counts = {BREACH: 729, CALL: 12, SPLINTER: 285, "breachlord-sac": 4}
        image = frame(-47)
        expected = {}
        for y, row in ROWS:
            for x, key in row:
                expected[key] = counts.get(key, 1)
                add_stack(image, x, y-47, key, reader._catalog.get(key).icon_path, expected[key])
        self.assertEqual(scan_tab(image)["kind"], "fragments")
        items = read_fragments(reader, image)["items"]
        self.assertEqual(len(items), 20)
        self.assertEqual([item["name"] for item in items if item["pending"]], [])
        self.assertEqual({item["id"]: item["quantity"] for item in items}, expected)
        self.assertEqual(sum(i.get("span_cols") == 2 for i in items), 5)

    @unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
    def test_splinter_art_cannot_hide_a_fourth_digit(self):
        reader = Reader(ROOT)
        image = frame()
        for count in (1000, 1234, 2222, 5000):
            with self.subTest(count=count):
                for x, y, key in ((150, 513, BREACH), (480, 807, SPLINTER)):
                    add_stack(image, x, y, key, reader._catalog.get(key).icon_path, count)
                items = read_fragments(reader, image)["items"]
                self.assertEqual({i["id"]: i["quantity"] for i in items}, {BREACH: count, SPLINTER: count})


def sheet(*quotes):
    return dict(core=dict(primary="divine", rates=dict(chaos=25)),
                items=[dict(id=k, category=c) for k, c, _ in quotes],
                lines=[dict(id=k, primaryValue=p, volumePrimaryValue=5) for k, _, p in quotes])


class FragmentMarketTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(temp.cleanup)
        self.data = LocalData(Path(temp.name))
        self.feeds = {"Fragments": sheet((CALL, "Ritual", .02), (SPLINTER, "Delirium", .03),
                                         (INVITATION, "Fragments", 2), ("unrelated", "Fragments", 50)),
                      "Breach": sheet((BREACH, "Breach", .001))}
        self.quotes = parse_fragments(self.feeds, FRAGMENT_ITEMS)
        self.data.put("fragment_prices", self.quotes)

    def test_only_eligible_ids_and_categories(self):
        self.assertEqual(len(FRAGMENT_ITEMS), 20)
        self.assertEqual(self.quotes["rates"], {CALL: .02, SPLINTER: .03, INVITATION: 2, BREACH: .001})
        self.feeds["Fragments"]["items"][0]["category"] = "Currency"
        self.feeds["Fragments"]["lines"][1]["volumePrimaryValue"] = 0
        prices = parse_fragments(self.feeds, [*FRAGMENT_ITEMS, "unrelated"])
        self.assertEqual(prices["rates"], {INVITATION: 2, BREACH: .001})
        for bad in (None, float("inf"), 0, -1, True):
            self.feeds["Breach"]["lines"][0]["primaryValue"] = bad
            with self.assertRaises(ValueError):
                parse_fragments(self.feeds, FRAGMENT_ITEMS)

    def test_newest_shared_quote_manual_override_and_opt_out(self):
        for stamp, value in (("2020-01-01T00:00:00Z", 2), ("2099-01-01T00:00:00Z", 3)):
            self.data.put("abyss_prices", dict(league=LEAGUE, as_of=stamp, chaos_per_divine=25,
                                               rates={INVITATION: 3}))
            self.assertEqual(market_data(self.data)["rates"][INVITATION], value)
        self.data.put("prices", {INVITATION: 4})
        self.assertEqual(_rates(self.data)[0][INVITATION], 4)
        self.data.put("preferences", dict(market=False))
        self.assertEqual(_rates(self.data)[0], {INVITATION: 4})

    def test_bad_feed_keeps_saved_rates_and_recent_cache_skips_network(self):
        with patch("atlas.socket_prices._get", side_effect=self.feeds.__getitem__) as fetch:
            refresh_fragments(self.data, FRAGMENT_ITEMS)
            fetch.assert_not_called()
            self.quotes["as_of"] = "2020-01-01T00:00:00Z"
            self.data.put("fragment_prices", self.quotes)
            self.feeds["Breach"]["lines"].clear()
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh_fragments(self.data, FRAGMENT_ITEMS)
            self.assertEqual(self.data.read("fragment_prices", None), self.quotes)
            self.feeds["Breach"] = sheet((BREACH, "Breach", .002))
            self.assertEqual(refresh_fragments(self.data, FRAGMENT_ITEMS)["rates"][BREACH], .002)

    def test_repeat_and_empty_scans_update_only_the_fragment_balance(self):
        def capture(n, kind, amount):
            items = [dict(id=SPLINTER, name="Simulacrum Splinter", quantity=amount)] if amount else []
            return dict(id=str(n), when=f"2026-01-01T00:00:0{n}Z", method="F8",
                        tab=dict(kind=kind, name=kind.capitalize(), items=items))
        self.data.append(capture(0, "fragments", 0))
        self.data.append(capture(1, "delirium", 2))
        baseline = dict(id="frag", name="Run", started_at="2026-01-01T00:00:01Z",
                        panels=_panels(self.data.read("scans", [])))
        for n in (2, 3):
            self.data.append(capture(n, "fragments", 285))
        current = _panels(self.data.read("scans", []))
        self.assertEqual(self.data.read("stash/fragments", {})["scan_id"], "3")
        self.assertEqual(Snapshots(self.data).state()["snapshots"], [])
        self.assertAlmostEqual(_comparison(self.data, baseline, current)["after_div"], 287*.03)
        self.assertAlmostEqual(_comparison(self.data, baseline, current)["change_div"], 285*.03)
        first_seen = _comparison(self.data, dict(baseline, panels={"delirium": current["delirium"]}), current)
        self.assertEqual(first_seen["new_tabs"], ["fragments"])
        self.assertEqual(first_seen["change_div"], 0)
        farming = preview(dict(strategy="Fragments", source="fragments", minutes=10, maps=1, cost_div=0,
                               prices={SPLINTER: .03}, before=[], after=current["fragments"]["items"]))
        self.assertAlmostEqual(farming["after_div"], 285*.03)
        self.data.append(capture(4, "fragments", 0))
        after = _panels(self.data.read("scans", []))
        self.assertAlmostEqual(_comparison(self.data, baseline, after)["change_div"], 0)
