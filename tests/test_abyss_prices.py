"""Replay the three exchange feeds and check stash, inventory and farming totals."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.ledger import preview
from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.socket_prices import ABYSS_ITEMS, LEAGUE, market_data, parse_abyss, refresh_abyss
from atlas.wealth import _comparison, _panels, _rates


RIB = "preserved-rib"
OMEN = "omen-of-the-liege"
INVITATION = "kulemaks-invitation"


def feeds():
    return {
        group: dict(core=dict(primary="divine", rates=dict(chaos=25)),
                    items=[dict(id=k, category=group)],
                    lines=[dict(id=k, primaryValue=price, volumePrimaryValue=2)])
        for group, k, price in (("Abyss", RIB, .03), ("Ritual", OMEN, .004),
                                ("Fragments", INVITATION, 2.4))
    }


class AbyssPriceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.data = LocalData(Path(temp.name))
        self.sheets = feeds()
        self.cache = parse_abyss(self.sheets, ABYSS_ITEMS)
        self.data.put("abyss_prices", self.cache)

    def test_only_eligible_traded_items_and_divine_units(self):
        self.assertEqual(len(ABYSS_ITEMS), 21)
        sheet = self.sheets["Abyss"]
        for key, volume in (("unrelated", 4), ("gnawed-rib", 0), (OMEN, 4)):
            sheet["items"].append(dict(id=key, category="Abyss"))
            sheet["lines"].append(dict(id=key, primaryValue=50, volumePrimaryValue=volume))
        quotes = parse_abyss(self.sheets, [*ABYSS_ITEMS, "unrelated"])
        self.assertEqual(quotes["rates"], {RIB: .03, OMEN: .004, INVITATION: 2.4})
        self.assertEqual(market_data(self.data)["rates"]["chaos"], .04)
        for price in (-1, float("nan"), True, None):
            sheet["lines"][0]["primaryValue"] = price
            with self.assertRaises(ValueError):
                parse_abyss(self.sheets, ABYSS_ITEMS)

    def test_price_overlay_keeps_base_manual_and_opt_out(self):
        original = dict(title=LEAGUE, rates={OMEN: 8, "chaos": .05})
        self.data.put("market", original)
        rates = _rates(self.data)[0]
        self.assertEqual(rates["chaos"], .05)
        self.assertEqual(rates[OMEN], .004)
        self.assertNotIn(OMEN, rates.minimums)
        self.assertNotIn("preserved-vertebrae", rates)
        self.data.put("prices", {OMEN: 0, "preserved-vertebrae": .5})
        self.assertEqual(_rates(self.data)[0][OMEN], 0)
        self.data.put("preferences", dict(market=False))
        self.assertEqual(_rates(self.data)[0], {OMEN: 0, "preserved-vertebrae": .5})
        self.assertEqual(self.data.read("market", None), original)

    def test_cache_refresh_and_failure_keep_last_complete_prices(self):
        with patch("atlas.socket_prices._get", side_effect=self.sheets.__getitem__) as fetch:
            refresh_abyss(self.data, ABYSS_ITEMS)
            fetch.assert_not_called()
            self.cache["as_of"] = "2020-03-01T00:00:00Z"
            self.data.put("abyss_prices", self.cache)
            self.sheets["Ritual"]["lines"][0]["primaryValue"] = .01
            self.sheets["Fragments"]["lines"] = []
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh_abyss(self.data, ABYSS_ITEMS)
            self.assertEqual(self.data.read("abyss_prices", None), self.cache)
            self.sheets["Fragments"] = feeds()["Fragments"]
            result = refresh_abyss(self.data, ABYSS_ITEMS)
            self.assertEqual(result["rates"][OMEN], .01)
            self.assertEqual(result["abyss"]["count"], 3)

    def test_reject_other_league(self):
        self.data.put("market", dict(title="Other", rates={}))
        self.assertNotIn("abyss", market_data(self.data))
        with patch("atlas.socket_prices._get") as fetch:
            with self.assertRaisesRegex(ValueError, LEAGUE):
                refresh_abyss(self.data, ABYSS_ITEMS)
            fetch.assert_not_called()

    def test_abyss_balances_are_replaced_without_creating_map_income(self):
        def capture(n, amount):
            stack = dict(id=RIB, name="Preserved Rib", quantity=amount)
            return dict(id=str(n), when=f"2026-01-01T00:00:0{n}Z", method="F8",
                        tab=dict(kind="abyss", name="Abyss", items=[stack]))
        self.data.append(capture(1, 50))
        baseline = dict(id="ab", name="Run", started_at="2026-01-01T00:00:01Z",
                        panels=_panels(self.data.read("scans", [])))
        self.data.append(capture(2, 51))
        self.data.append(capture(3, 51))
        current = _panels(self.data.read("scans", []))
        self.assertEqual(self.data.read("stash/abyss", {})["scan_id"], "3")
        self.assertEqual(Snapshots(self.data).state()["snapshots"], [])
        change = _comparison(self.data, baseline, current)
        self.assertAlmostEqual(change["after_div"], 1.53)
        self.assertAlmostEqual(change["change_div"], .03)
        farming = preview(dict(strategy="Abyss", source="abyss", minutes=10, maps=1, cost_div=0,
                               prices={RIB: .03}, before=[], after=current["abyss"]["items"]))
        self.assertAlmostEqual(farming["after_div"], 1.53)
