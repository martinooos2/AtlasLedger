"""Replay public exchange response shapes locally. No network or player data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.socket_prices import GROUPS, LEAGUE, market_data, parse_quotes, refresh
from atlas.tracking import Tracking
from atlas.wealth import _comparison, _rates, _scan_rows


def feeds():
    return {
        group: dict(core=dict(primary="divine", rates=dict(chaos=25)),
                    items=[dict(id=group, image="art/" + group)],
                    lines=[dict(id=group, primaryValue=price, volumePrimaryValue=5)])
        for group, price in zip(GROUPS, (0.02, 0.12, 0.039964))
    }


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
