"""Source and isolated --data-dir installs share the same offline market."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.price_pack import PRICE_DIR, PUBLIC_PRICES, with_defaults


ICE = "greater-essence-of-ice"
MIND = "essence-of-the-mind"


class PublicPackTests(unittest.TestCase):
    def test_public_files_are_available_outside_the_profile(self):
        pack = {key: json.loads((PRICE_DIR / (key + ".json")).read_text(encoding="utf-8"))
                for key in PUBLIC_PRICES}
        base = pack.pop("market")
        self.assertEqual(len(pack), 6)
        self.assertEqual(set(base) - {"title", "as_of", "rates", "provider", "sources",
                                      "forgemarks_as_of", "essences_as_of"}, set())
        for key, feed in pack.items():
            self.assertEqual(feed["league"], base["title"])
            self.assertTrue(feed["as_of"])
            self.assertTrue(feed.get("rates") or feed.get("chaos"))
        self.assertEqual(len(pack["essence_prices"]["rates"]), 82)
        self.assertGreater(pack["essence_prices"]["rates"][ICE], 0)
        sockets = pack["socket_prices"]
        self.assertEqual(sockets["chaos"].keys(), sockets["minimums"].keys())

    def test_socket_rates_and_minimums_follow_their_source(self):
        defaults = dict(title="Current", rates={"chaos": .05}, sockets=dict(
            chaos={"a": 1, "b": 2, "c": 3}, minimums={"a": 3, "b": 2, "c": 1}))
        saved = dict(title="Current", rates={"chaos": .025, "a": .9}, sockets=dict(
            chaos={"b": 1.1}, minimums={"b": 3}))
        result = with_defaults(saved, defaults)
        self.assertEqual(result["rates"], saved["rates"])
        self.assertEqual(result["sockets"]["chaos"], {"b": 1.1, "c": 3})
        self.assertEqual(result["sockets"]["minimums"], {"b": 3, "c": 1})
        result["sockets"]["chaos"].clear()
        self.assertEqual(len(with_defaults(None, defaults)["sockets"]["chaos"]), 3)
        other = dict(title="Other", rates={})
        self.assertEqual(with_defaults(other, defaults), other)


class PriceVolumeTests(unittest.TestCase):
    def setUp(self):
        from atlas.scans import LocalData
        from atlas.socket_prices import market_data
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.defaults = market_data(LocalData(PRICE_DIR))
        self.data = LocalData(self.home, price_defaults=self.defaults)

    def test_offline_start_without_any_prices_or_scans(self):
        from atlas.socket_prices import ESSENCE_ITEMS, LEAGUE, market_data
        from atlas.wealth import _rates
        with patch("atlas.socket_prices._get", side_effect=AssertionError):
            market = market_data(self.data)
            rates, _ = _rates(self.data)
        self.assertEqual(market["title"], LEAGUE)
        self.assertEqual(market["essence"]["count"], len(ESSENCE_ITEMS))
        self.assertTrue(all(rates[item] > 0 for item in ESSENCE_ITEMS))
        for category in ("fragments", "breach", "abyss", "expedition", "drops"):
            self.assertGreater(market[category]["count"], 0)
        self.assertTrue(rates.minimums)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_partial_volume_keeps_quotes_overrides_and_opt_out(self):
        from atlas.socket_prices import LEAGUE, market_data
        from atlas.wealth import _rates
        self.data.put("market", dict(title=LEAGUE, rates={"chaos": .035, "exalted": .012}))
        self.data.put("essence_prices", dict(league=LEAGUE, as_of="2027-01-01T00:00:00Z",
                                             chaos_per_divine=24, rates={ICE: .7}))
        self.data.put("prices", {MIND: 0})
        self.data.put("scans", [{"id": "keep"}])
        before = {p: p.read_bytes() for p in self.home.iterdir()}
        market = market_data(self.data)
        self.assertGreater(market["rates"][MIND], 0)
        rates, _ = _rates(self.data)
        self.assertEqual((rates[ICE], rates[MIND], rates["chaos"], rates["exalted"]), (.7, 0, .035, .012))
        self.assertNotEqual(self.defaults["rates"][ICE], .7)
        self.assertEqual(before, {p: p.read_bytes() for p in self.home.iterdir()})
        self.data.put("preferences", dict(market=False))
        self.assertEqual(_rates(self.data)[0], {MIND: 0})
        other = dict(title="Other", rates={"chaos": .06})
        self.data.put("market", other)
        self.assertEqual(market_data(self.data), other)

    def test_first_refresh_checks_pack_coverage_and_updates_only_the_volume(self):
        from atlas.socket_prices import refresh_essences
        ids = [ICE, MIND]
        feed = dict(core=dict(primary="divine", rates={"chaos": 25}),
                    items=[dict(id=k, category="Essences") for k in ids],
                    lines=[dict(id=k, primaryValue=.4, volumePrimaryValue=1) for k in ids])
        with patch("atlas.socket_prices._get", return_value=feed):
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh_essences(self.data, [*ids, "perfect-essence-of-haste"])
            self.assertEqual(list(self.home.iterdir()), [])
            updated = refresh_essences(self.data, ids)
        self.assertEqual(updated["rates"][ICE], .4)
        self.assertEqual(self.data.read("essence_prices", {})["rates"][ICE], .4)
        self.assertNotEqual(self.defaults["rates"][ICE], .4)
        self.assertGreater(updated["rates"]["exalted"], 0)
