"""Replay public exchange response shapes locally. No network or player data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.augments import GAZES, SHARED_ART
from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.socket_prices import (GROUPS, HEART, LEAGUE, heart_reference, market_data,
                                 parse_quotes, refresh)
from atlas.tracking import Tracking
from atlas.wealth import _comparison, _rates, _scan_rows


def feeds():
    return {
        group: dict(core=dict(primary="divine", rates=dict(chaos=25)),
                    items=[dict(id=group, image="art/" + group)],
                    lines=[dict(id=group, primaryValue=price, volumePrimaryValue=5)])
        for group, price in zip(GROUPS, (0.02, 0.12, 0.039964))
    }


def jewels():
    return dict(core=dict(primary="divine", rates=dict(chaos=22.31)),
                lines=[dict(name="Heart of the Well", detailsId="heart-of-the-well-diamond",
                            baseType="Diamond", corrupted=False, listingCount=50, primaryValue=0.6724)])


def abyss():
    keys = [*sorted(GAZES), "gnawed-rib"]
    return dict(core=dict(primary="divine", rates=dict(chaos=30)),
                items=[dict(id=k, image="art/" + k) for k in keys],
                lines=[dict(id=k, primaryValue=0.05, volumePrimaryValue=5) for k in keys])


def scan(second, *quantities):
    stacks = [dict(id="Runes", name="Rune", quantity=n, row=0, col=i)
              for i, n in enumerate(quantities)]
    return dict(id=str(second), method="Stash open", when=f"2026-01-01T00:00:{second:02}Z",
                inventory=dict(kind="inventory", items=stacks))


class SocketTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.data = LocalData(Path(temp.name))
        self.saved = parse_quotes(feeds(), GROUPS)
        self.data.put("socket_prices", self.saved)

    def test_exact_cutoff_before_rounding_and_fallback_chaos(self):
        self.assertEqual(self.saved["minimums"], dict(Runes=6, SoulCores=1, Idols=4))
        self.assertEqual(self.saved["chaos"]["SoulCores"], 3)
        self.assertAlmostEqual(self.saved["chaos"]["Idols"] * 3, 2.9973)
        self.assertEqual(_rates(self.data)[0]["Runes"], 0.02)
        self.assertFalse((self.data.folder / "market.json").exists())

    def test_exclude_untraded_ambiguous_and_unknown_icons(self):
        sheets = feeds()
        group = sheets["Runes"]
        for key, icon, volume in (("x", "shared", 1), ("y", "shared", 10), ("z", "z", 0), ("misc", "m", 1)):
            group["items"].append(dict(id=key, image=icon))
            group["lines"].append(dict(id=key, primaryValue=12, volumePrimaryValue=volume))
        actual = parse_quotes(sheets, [*GROUPS, "x", "y", "z"])
        self.assertEqual(actual["chaos"], self.saved["chaos"])

    def test_exact_kalguuran_pairs_have_separate_quotes_and_cutoffs(self):
        sheets = feeds()
        group = sheets["Runes"]
        keys = [*GROUPS, *SHARED_ART, *SHARED_ART.values()]
        for alias, original in SHARED_ART.items():
            for key, price in ((alias, .12), (original, .04)):
                group["items"].append(dict(id=key, image="art/" + original))
                group["lines"].append(dict(id=key, primaryValue=price, volumePrimaryValue=2))
        quotes = parse_quotes(sheets, keys)
        self.assertEqual(len(SHARED_ART), 3)
        for alias, original in SHARED_ART.items():
            self.assertEqual(quotes["chaos"][alias], 3)
            self.assertEqual(quotes["chaos"][original], 1)
            self.assertEqual(quotes["minimums"][alias], 1)
            self.assertEqual(quotes["minimums"][original], 3)
            group["items"].append(dict(id="unknown-" + alias, image="art/" + original))
        self.assertEqual(parse_quotes(sheets, keys)["chaos"], self.saved["chaos"])

    def test_only_gazes_from_abyss_use_the_socketable_cutoff(self):
        sheets = dict(feeds(), Abyss=abyss())
        keys = [*GROUPS, *GAZES, "gnawed-rib"]
        quotes = parse_quotes(sheets, keys)
        self.assertEqual(GAZES, {"amanamus-gaze", "tecrods-gaze", "kurgals-gaze", "ulamans-gaze"})
        self.assertEqual(set(quotes["chaos"]), set(GROUPS) | GAZES)
        for key in GAZES:
            self.assertEqual(quotes["chaos"][key], 1.5)
            self.assertEqual(quotes["minimums"][key], 2)
        # A partial catalog can still use the original three feeds.
        self.assertEqual(parse_quotes(feeds(), keys)["chaos"], self.saved["chaos"])
        self.assertEqual(parse_quotes(sheets, GROUPS)["chaos"], self.saved["chaos"])

    def test_missing_or_unusable_gaze_feed_cannot_replace_socket_prices(self):
        sheets = feeds()
        keys = [*GROUPS, *GAZES, "gnawed-rib"]
        with patch("atlas.socket_prices._get", side_effect=sheets.__getitem__) as fetch:
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh(self.data, keys)
            self.assertEqual([call.args[0] for call in fetch.call_args_list], [*GROUPS, "Abyss"])
            self.assertEqual(self.data.read("socket_prices", None), self.saved)
            sheets["Abyss"] = abyss()
            updated = refresh(self.data, keys)
            self.assertEqual(updated["sockets"]["minimums"]["amanamus-gaze"], 2)
            sheets["Runes"]["lines"][0]["primaryValue"] = .2
            for item in sheets["Abyss"]["lines"]:
                if item["id"] in GAZES:
                    item["volumePrimaryValue"] = 0
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh(self.data, keys)
            self.assertEqual(market_data(self.data), updated)

    def test_refresh_preserves_base_and_failed_request_preserves_previous_quotes(self):
        base = dict(title=LEAGUE, provider="Saved", rates=dict(chaos=0.05, currency=1))
        self.data.put("market", base)
        sheets = feeds()
        sheets["Runes"]["lines"][0]["primaryValue"] = 0.04
        with patch("atlas.socket_prices._get", side_effect=sheets.__getitem__):
            updated = refresh(self.data, GROUPS)
            self.assertEqual(updated["sockets"]["minimums"]["Runes"], 3)
            self.assertEqual(_rates(self.data)[0]["Runes"], 0.05)
            sheets["Idols"]["lines"] = []
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh(self.data, GROUPS)
        with patch("atlas.socket_prices._get", side_effect=TimeoutError):
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh(self.data, GROUPS)
        self.assertEqual(self.data.read("market", None), base)
        self.assertEqual(market_data(self.data), updated)

    def test_no_mixing_leagues(self):
        self.data.put("market", dict(title="Other", rates={}))
        self.assertNotIn("sockets", market_data(self.data))
        with patch("atlas.socket_prices._get") as fetch:
            with self.assertRaisesRegex(ValueError, LEAGUE):
                refresh(self.data, GROUPS)
            fetch.assert_not_called()

    def test_generic_heart_reference_rejects_specific_or_unsafe_quotes(self):
        sheet = jewels()
        quote = heart_reference(sheet)
        self.assertEqual((quote["id"], quote["provider"], quote["scope"]), (HEART, "poe.ninja", "generic"))
        self.assertEqual((quote["divine"], quote["chaos"]), (0.6724, 15.001244))
        line = sheet["lines"][0]
        for change in (dict(identified=True), dict(identified=False), dict(corrupted=True),
                       dict(variant="special"), dict(baseType="Emerald"), dict(detailsId="other"),
                       dict(listingCount=0), dict(primaryValue=float("nan")), dict(primaryValue=-1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                heart_reference(dict(sheet, lines=[dict(line, **change)]))
        with self.assertRaises(ValueError):
            heart_reference(dict(sheet, lines=[line, line]))
        sheet["core"]["rates"]["chaos"] = 0
        with self.assertRaises(ValueError):
            heart_reference(sheet)

    def test_heart_respects_local_chaos_market_and_manual_prices(self):
        sheets = dict(feeds(), UniqueJewels=jewels())
        self.data.put("market", dict(title=LEAGUE, rates={"chaos": 0.05}))
        with patch("atlas.socket_prices._get", side_effect=sheets.__getitem__):
            updated = refresh(self.data, [*GROUPS, HEART])
        self.assertEqual(updated["sockets"]["heart"]["chaos"], 15.001244)
        self.assertNotIn(HEART, updated["sockets"]["chaos"])
        rates, _ = _rates(self.data)
        self.assertNotIn(HEART, rates.minimums)
        self.assertAlmostEqual(rates[HEART], 15.001244 * 0.05)
        for manual in (0, 1.25):
            self.data.put("prices", {HEART: manual})
            self.assertEqual(_rates(self.data)[0][HEART], manual)
        self.data.put("prices", {"chaos": 0})
        self.assertNotIn(HEART, _rates(self.data)[0])
        self.data.put("prices", {"chaos": 0.05})
        self.data.put("preferences", dict(market=False))
        self.assertNotIn(HEART, _rates(self.data)[0])

    def test_failed_heart_refresh_keeps_last_estimate_and_updates_socketables(self):
        sheets = dict(feeds(), UniqueJewels=jewels())
        with patch("atlas.socket_prices._get", side_effect=sheets.__getitem__):
            old = refresh(self.data, [*GROUPS, HEART])["sockets"]
            sheets["UniqueJewels"]["lines"] = []
            sheets["Runes"]["lines"][0]["primaryValue"] = 0.04
            updated = refresh(self.data, [*GROUPS, HEART])["sockets"]
        self.assertTrue(updated["heart_unavailable"])
        self.assertEqual(updated["heart"], old["heart"])
        self.assertEqual(updated["minimums"]["Runes"], 3)
        self.assertEqual(market_data(self.data)["sockets"], updated)

    def test_explicit_prices_market_off_and_zero_chaos(self):
        self.data.put("prices", {"Runes": 0, "chaos": 0.1})
        rates, _ = _rates(self.data)
        self.assertEqual(rates["Runes"], 0)
        self.assertNotIn("Runes", rates.minimums)
        self.assertAlmostEqual(rates["SoulCores"], 0.3)
        self.data.put("market", dict(title=LEAGUE, rates={"Idols": 1}))
        self.data.put("prices", {"chaos": 0})
        self.assertNotIn("Idols", _rates(self.data)[0])
        self.data.put("preferences", dict(market=False))
        self.assertNotIn("Runes", _rates(self.data)[0])

    def test_separate_small_stacks_and_only_new_units_count(self):
        rows = _scan_rows([scan(1, 3, 4), scan(2, 3, 4, 6), scan(3, 4, 4, 6), scan(4)],
                          _rates(self.data)[0])
        self.assertEqual([r["inventory_div"] for r in rows], [0, 0, 0.12, 0])
        self.assertEqual(rows[1]["carried"][2]["quantity"], 6)

    def test_repeated_openings_do_not_pool_small_stacks(self):
        shots = Snapshots(self.data, Tracking(self.data, GROUPS))
        for slots, expected in (((3, 4), 0), ((6, 4), 0.12)):
            self.data.put("scans", [scan(1, *slots), scan(2, *slots)])
            rows = shots.state()["snapshots"]
            self.assertEqual(sum(r["revenue_div"] for r in rows), expected)

    def test_deposit_into_larger_stack_does_not_create_wealth(self):
        def panel(key, *sizes):
            return dict(scan_id=key, items=scan(1, *sizes)["inventory"]["items"],
                        unverified=False, unresolved=0)
        before = dict(id="w", name="test", started_at=scan(1)["when"],
                      panels=dict(inventory=panel(1, 2, 2), runes=panel(1, 6)))
        after = dict(inventory=panel(2), runes=panel(2, 10))
        self.assertEqual(_comparison(self.data, before, after)["change_div"], 0)
