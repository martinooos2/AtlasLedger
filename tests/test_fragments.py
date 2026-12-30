"""Verify fixed stash sockets, counter safeguards and separate tab balances."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFilter

from atlas.fragments import LAYOUTS, ROWS, SPANS, read_fixed_page, read_fragments
from atlas.augments import AUGMENT_ROWS, SHARED_ART
from atlas.panels import RUNE_PAGES
from atlas.ledger import preview
from atlas.reader import Reader
from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.socket_prices import (BREACH_ITEMS, EXPEDITION_ITEMS, FRAGMENT_AND_BREACH, FRAGMENT_ITEMS,
                                 LEAGUE, market_data, parse_expedition, parse_fragments,
                                 refresh_expedition, refresh_fragments)
from atlas.tabs import scan_tab
from atlas.wealth import _comparison, _panels, _rates


ROOT = Path(__file__).resolve().parents[1]
SPLINTER = "simulacrum-splinter"
BREACH = "breach-splinter"
CALL = "call-of-the-shadows"
INVITATION = "kulemaks-invitation"


def frame(offset=0, layout=ROWS):
    image = Image.new("RGB", (1920, 1440))
    draw = ImageDraw.Draw(image)
    draw.rectangle((302, 80, 584, 109), fill=(210, 185, 120))
    draw.rectangle((22, 1057 + offset, 861, 1059 + offset), fill="white")
    for base, row in layout:
        for x, key in row:
            y = base + offset
            cols, rows = SPANS.get(key, (1, 1))
            dx, dy = cols*35 + 2, rows*35 + 2
            draw.rectangle((x-dx, y-dy, x+dx, y+dy), outline="white", width=2)
            draw.rectangle((x-17, y-17, x+17, y+17), fill=(32, 30, 34))
    return image


def add_stack(image, x, y, key, icon_path, count, *, outline=False):
    cols, rows = SPANS.get(key, (1, 1))
    tile = Image.new("RGB", (cols*70, rows*70), (1, 1, 29))
    with Image.open(icon_path) as source:
        icon = source.convert("RGBA").resize((105, 70) if key == "head-of-the-king" else tile.size)
    tile.paste(icon, ((tile.width-icon.width)//2, 0), icon.getchannel("A"))
    left = 7
    digits = Image.new("L", tile.size)
    for char in str(count):
        with Image.open(ROOT / "data/digits" / f"{char}.png") as glyph:
            mask = glyph.convert("L")
            digits.paste(mask, (left, 20-mask.height))
            left += mask.width + 1
    if outline:
        tile.paste("black", (0, 0, *tile.size), digits.filter(ImageFilter.MaxFilter(5)))
    tile.paste("white", (0, 0, *tile.size), digits)
    image.paste(tile, (x-cols*35, y-rows*35))


class FragmentReaderTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine._read_stack.return_value = (12, True, .95)
        self.engine._match_cell.return_value = (SimpleNamespace(id=CALL, name="Call of the Shadows"), .96)
        self.reader = SimpleNamespace(_reader=self.engine, _lock=Lock())

    def test_dim_slots_and_shifted_layouts(self):
        for shift in (-47, 0):
            for kind, layout in LAYOUTS.items():
                image = frame(shift, layout)
                self.assertEqual(scan_tab(image)["kind"], kind)
                self.assertEqual(read_fixed_page(self.reader, image, kind)["items"], [])
        self.engine._match_cell.assert_not_called()
        self.engine._read_stack.assert_not_called()

    def test_reject_incomplete_layout(self):
        image = frame()
        ImageDraw.Draw(image).rectangle((0, 752, 850, 885), fill="black")
        with self.assertRaises(ValueError):
            read_fragments(self.reader, image)

    def test_idols_second_row_must_be_visible(self):
        image = frame(layout=LAYOUTS["idols"])
        ImageDraw.Draw(image).rectangle((90, 445, 800, 535), fill="black")
        with self.assertRaisesRegex(ValueError, "Idols page is not fully visible"):
            read_fixed_page(self.reader, image, "idols")

    @unittest.skipUnless((ROOT / "data/supplement/bat-idol.webp").is_file(), "Local icons unavailable")
    def test_idols_after_bat_slot_and_legacy_screenshots(self):
        # Independent socket positions from the two layouts. Empty neighbours
        # must not turn into stacks when the second row moves by half a slot.
        reader = Reader(ROOT)
        layout = LAYOUTS["idols"]
        keys = ("stag-idol", "rabbit-idol", "fox-idol", "panther-idol",
                "stoat-idol", "hawk-idol", "bat-idol")
        for centers in ((174, 264, 354, 444, 534, 624, 714), (219, 309, 399, 489, 579, 669)):
            row = tuple(zip(centers, keys))
            for shift in (-47, 0):
                with self.subTest(sockets=len(row), shift=shift):
                    image = frame(shift, (layout[0], (490, row), *layout[2:]))
                    expected = {}
                    for col in (1, 3, 5):
                        x, key = row[col]
                        add_stack(image, x, 490+shift, key, reader._catalog.get(key).icon_path,
                                  1, outline=True)
                        expected[key] = (1, x-35)
                    self.assertEqual(scan_tab(image)["kind"], "idols")
                    items = read_fixed_page(reader, image, "idols")["items"]
                    self.assertEqual(len(items), 3)
                    self.assertEqual({i["id"]: (i["quantity"], i["rect"]["left"])
                                      for i in items if not i["pending"]}, expected)

    def test_rune_page_layouts_are_disjoint(self):
        self.assertEqual(tuple(AUGMENT_ROWS), RUNE_PAGES)
        seen = set()
        for layout, size in zip(AUGMENT_ROWS.values(), (67, 61, 48, 32, 17), strict=True):
            ids = {key for _, row in layout for _, key in row}
            self.assertEqual(len(ids), size)
            self.assertTrue(ids.isdisjoint(seen))
            seen.update(ids)
        self.assertTrue(set(SHARED_ART) <= seen)

    @unittest.skipUnless((ROOT / "data/supplement/soul-core-of-vizoma.png").is_file()
                         and (ROOT / "data/supplement/bat-idol.webp").is_file(), "Local icons unavailable")
    def test_each_rune_page_full_including_matching_icon_pairs(self):
        reader = Reader(ROOT)
        for kind, layout in AUGMENT_ROWS.items():
            for shift, n in ((0, 1), (-47, 12)):
                with self.subTest(kind=kind, shift=shift):
                    image = frame(shift, layout)
                    expected = {}
                    for y, row in layout:
                        for x, key in row:
                            expected[key] = n
                            add_stack(image, x, y+shift, key, reader._catalog.get(key).icon_path,
                                      n, outline=True)
                    self.assertEqual(scan_tab(image)["kind"], kind)
                    items = read_fixed_page(reader, image, kind)["items"]
                    self.assertEqual(len(items), len(expected))
                    self.assertEqual({i["id"]: i["quantity"] for i in items if not i["pending"]}, expected)

    def test_special_runes_require_matching_inscription(self):
        layout = AUGMENT_ROWS["runes"]
        image = frame(layout=layout)
        y, row = layout[-1]
        x, key = row[0]
        self.engine._match_cell.return_value = (SimpleNamespace(id=key, name="Rune"), .99)
        ImageDraw.Draw(image).rectangle((x-8, y-8, x+8, y+8), fill="red")
        with patch("atlas.fragments._rune_detail", return_value=.96):
            item, = read_fixed_page(self.reader, image, "runes")["items"]
            self.assertIsNone(item["id"])
            self.assertTrue(item["pending"])

    @unittest.skipUnless((ROOT / "data/supplement/ancient-rune-of-dueling.png").is_file(),
                         "Local icons unavailable")
    def test_inventory_cannot_disambiguate_shared_kalguuran_art(self):
        from vendor.truediv.layout import grid_rect_for
        reader = Reader(ROOT)
        image = Image.new("RGB", (2560, 1440), (12, 12, 12))
        rect = grid_rect_for(*image.size)
        draw = ImageDraw.Draw(image)
        for i in range(1, 12):
            x = rect.left + i * 70
            draw.line((x, rect.top, x, rect.top + rect.height), fill="gray")
        for i in range(1, 5):
            y = rect.top + i * 70
            draw.line((rect.left, y, rect.left + rect.width, y), fill="gray")
        for col, key in enumerate(SHARED_ART):
            add_stack(image, rect.left + 35 + col * 70, rect.top + 35, key,
                      reader._catalog.get(key).icon_path, 1, outline=True)
        found = reader.read(image)["items"]
        self.assertEqual(len(found), 3)
        for item in found:
            self.assertTrue(item["pending"])
            self.assertIsNone(item["id"])
            self.assertIn("share", item["review_reason"])

    def test_empty_rune_page_replaces_only_its_own_balance(self):
        scans = [dict(id=str(n), when="2026-12-20", tab=dict(kind=kind,
                      items=[dict(id=kind, name=kind, quantity=n+1)]))
                 for n, kind in enumerate(RUNE_PAGES)]
        scans.extend([dict(id="new", when="2026-12-21", tab=dict(kind="idols", items=[])),
                      dict(id="partial", when="2026-12-22", tab=dict(kind="runes"))])
        latest = _panels(scans)
        self.assertEqual(list(latest), list(RUNE_PAGES))
        self.assertEqual([sum(i["quantity"] for i in p["items"]) for p in latest.values()],
                         [1, 2, 3, 0, 5])

    def test_inner_buttons_alone_cannot_replace_the_catalyst_page(self):
        image = frame(layout=LAYOUTS["breach"])
        ImageDraw.Draw(image).rectangle((110, 600, 800, 1015), fill="black")
        self.assertNotEqual(scan_tab(image)["kind"], "breach")
        with self.assertRaises(ValueError):
            read_fixed_page(self.reader, image, "breach")

    @unittest.skipUnless((ROOT / "data/supplement/ravens-reflection.webp").is_file()
                         and (ROOT / "data/cache/catalog.json").is_file(), "Local icons unavailable")
    def test_breach_and_expedition_with_full_and_partially_filled_rows(self):
        reader = Reader(ROOT)
        examples = {
            "breach": [0, 0, 0, 17, 8, 7, 6, 11, 6, 6, 5, 30, 0, 4, 12, 20,
                       2, 0, 7, 5, 1, 0, 4, 2, 2, 0, 2, 0, 0],
            "expedition": [0]*7 + [303, 13, 0, 9, 8, 3, 0] + [0]*13 + [1, 4, 2, 2],
        }
        for kind, counts in examples.items():
            layout = LAYOUTS[kind]
            slots = [(x, y, key) for y, row in layout for x, key in row]
            self.assertEqual(len(slots), len(counts))
            for shift in (0, -47):
                with self.subTest(kind=kind, shift=shift):
                    image = frame(shift, layout)
                    expected = {}
                    for (x, y, key), count in zip(slots, counts):
                        if shift:
                            count = 1234
                        if count:
                            expected[key] = count
                            add_stack(image, x, y+shift, key, reader._catalog.get(key).icon_path, count)
                    self.assertEqual(scan_tab(image)["kind"], kind)
                    items = read_fixed_page(reader, image, kind)["items"]
                    self.assertEqual(len(items), len(expected))
                    self.assertEqual({i["id"]: i["quantity"] for i in items if not i["pending"]}, expected)
                    self.assertEqual(sum(expected.values()), len(slots)*1234 if shift else
                                     {"breach": 157, "expedition": 345}[kind])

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

    def test_faint_one_requires_shape_and_no_trailing_digit(self):
        from atlas.fragments import _thin_one
        import numpy as np
        tile = np.zeros((70, 70, 3), np.uint8)
        self.engine._read_stack.return_value = (1, True, .77)
        self.assertFalse(_thin_one(self.engine, tile))
        tile[8:21, 10:12] = tile[9:11, 8:10] = 180
        self.assertTrue(_thin_one(self.engine, tile))
        tile[8:21, 20:22] = 180
        self.assertFalse(_thin_one(self.engine, tile))

    def test_scaled_one_with_dim_art_requires_original_and_both_contrast_checks(self):
        from atlas.fragments import _augment_stack
        import numpy as np
        tile = np.zeros((70, 70, 3), np.uint8)
        tile[8:21, 11:13] = tile[9:11, 9:11] = 110
        tile[15:21, 24:27] = 140
        self.engine._read_stack.return_value = (1, True, .77)
        self.assertEqual(_augment_stack(self.engine, tile, 1080, None), 1)
        self.engine._read_stack.return_value = (11, True, .77)
        self.assertIsNone(_augment_stack(self.engine, tile, 1080, None))
        self.engine._read_stack.return_value = (1, True, .77)
        tile[8:16, 20:22] = 105  # A faint trailing digit.
        self.assertIsNone(_augment_stack(self.engine, tile, 1080, None))
        tile[8:16, 20:22] = 0
        tile[18:21, 24:27] = 190  # A clipped but bright stroke.
        self.assertIsNone(_augment_stack(self.engine, tile, 1080, None))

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

    def test_upgrade_combined_cache_and_reject_missing_catalysts(self):
        self.assertEqual(len(BREACH_ITEMS), 29)
        self.assertEqual(len(FRAGMENT_AND_BREACH), 46)
        with self.assertRaises(ValueError):
            parse_fragments(self.feeds, FRAGMENT_AND_BREACH)
        self.feeds["Breach"] = sheet((BREACH, "Breach", .005), ("flesh-catalyst", "Breach", .01),
                                      ("refined-flesh-catalyst", "Breach", .02))
        with patch("atlas.socket_prices._get", side_effect=self.feeds.__getitem__) as fetch:
            market = refresh_fragments(self.data, FRAGMENT_AND_BREACH)
            self.assertEqual(market["fragments"]["count"], 4)
            self.assertEqual(market["breach"]["count"], 3)
            self.assertEqual(market["rates"]["refined-flesh-catalyst"], .02)
            self.assertEqual(_rates(self.data)[0]["flesh-catalyst"], .01)
            refresh_fragments(self.data, FRAGMENT_AND_BREACH)
            self.assertEqual(fetch.call_count, 2)

    def test_expedition_filters_unrelated_items_and_reuses_latest_triskelion_price(self):
        tri = "shattered-triskelion"
        self.assertEqual(len(EXPEDITION_ITEMS), 31)
        sheets = {"Verisium": sheet(("verisium", "Verisium", .0001), ("runic-alloy", "Verisium", .01)),
                  "Expedition": sheet(("blazing-flux", "Expedition", .05), ("perfect-flux", "Expedition", 5)),
                  "Fragments": sheet((tri, "Fragments", 4))}
        quotes = parse_expedition(sheets, [*EXPEDITION_ITEMS, "perfect-flux"])
        self.assertEqual(quotes["rates"], {"verisium": .0001, "blazing-flux": .05, "runic-alloy": .01, tri: 4})
        with patch("atlas.socket_prices._get", side_effect=sheets.__getitem__) as fetch:
            market = refresh_expedition(self.data, EXPEDITION_ITEMS)
            self.assertEqual(market["expedition"]["count"], 4)
            refresh_expedition(self.data, EXPEDITION_ITEMS)
            self.assertEqual(fetch.call_count, 3)
            self.quotes["rates"][tri] = 8
            self.quotes["as_of"] = "2099-01-01T00:00:00Z"
            self.data.put("fragment_prices", self.quotes)
            self.assertEqual(_rates(self.data)[0][tri], 8)
            quotes["as_of"] = "2020-01-01T00:00:00Z"
            self.data.put("expedition_prices", quotes)
            sheets["Verisium"]["lines"].clear()
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh_expedition(self.data, EXPEDITION_ITEMS)
            self.assertEqual(self.data.read("expedition_prices", {}), quotes)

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

    def test_independent_breach_and_expedition_balances_do_not_enter_map_loot(self):
        self.data.put("prices", {"flesh-catalyst": .02, "verisium": .001})
        for n, (kind, key, quantity) in enumerate((
                ("breach", "flesh-catalyst", 17), ("expedition", "verisium", 303),
                ("breach", "flesh-catalyst", 17), ("expedition", "verisium", 305))):
            stack = dict(id=key, name=key, quantity=quantity)
            self.data.append(dict(id=str(n), when=f"2026-01-01T00:00:0{n}Z", method="F8",
                                  tab=dict(kind=kind, name=kind.capitalize(), items=[stack])))
            if n == 1:
                baseline = dict(id="two", name="Run", started_at="2026-01-01T00:00:01Z",
                                panels=_panels(self.data.read("scans", [])))
        current = _panels(self.data.read("scans", []))
        self.assertEqual(self.data.read("stash/breach", {})["scan_id"], "2")
        self.assertEqual(self.data.read("stash/expedition", {})["scan_id"], "3")
        self.assertEqual(Snapshots(self.data).state()["snapshots"], [])
        comparison = _comparison(self.data, baseline, current)
        self.assertAlmostEqual(comparison["after_div"], .645)
        self.assertAlmostEqual(comparison["change_div"], .002)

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
