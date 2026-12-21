"""Essence quotes should also work on profiles with older market snapshots."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.profiles import Profiles
from atlas.scans import LocalData
from atlas.socket_prices import ESSENCE_ITEMS, LEAGUE, market_data, parse_essences, refresh_essences
from atlas.wealth import _rates


HASTE = "perfect-essence-of-haste"
MIND = "essence-of-the-mind"


def sheet():
    prices = {HASTE: .01, MIND: .002, "chaos": .5}
    return dict(core=dict(primary="divine", rates={"chaos": 25}),
                items=[dict(id=k, category="Essences") for k in prices],
                lines=[dict(id=k, primaryValue=v, volumePrimaryValue=1) for k, v in prices.items()])


class EssenceQuoteTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.data = LocalData(self.home / "local")

    def test_scoped_traded_ids_only(self):
        self.assertEqual(len(ESSENCE_ITEMS), 82)
        self.assertIn("essence-of-the-breach", ESSENCE_ITEMS)
        self.assertIn("greater-essence-of-alacrity", ESSENCE_ITEMS)
        feed = sheet()
        catalog = [HASTE, MIND, "chaos"]
        feed["lines"][1]["volumePrimaryValue"] = 0
        self.assertEqual(parse_essences({"Essences": feed}, catalog)["rates"], {HASTE: .01})
        feed["items"][0]["category"] = "Currency"
        with self.assertRaises(ValueError):
            parse_essences({"Essences": feed}, catalog)

    def test_seed_on_upgrade_and_keep_custom_prices(self):
        app, root = self.home / "app", self.home / "profiles"
        first = Profiles(root, app, search_roots=[])
        data = LocalData(first.folder)
        original = dict(title=LEAGUE, rates={"chaos": .04, HASTE: .3})
        data.put("market", original)
        data.put("prices", {MIND: 0})
        cache = parse_essences({"Essences": sheet()}, ESSENCE_ITEMS)
        LocalData(app / "local").put("essence_prices", cache)
        reopened = LocalData(Profiles(root, app, search_roots=[]).folder)
        rates, label = _rates(reopened)
        self.assertIn("Essence", label)
        self.assertEqual((rates[HASTE], rates[MIND]), (.01, 0))
        self.assertNotIn(HASTE, rates.minimums)
        self.assertEqual(reopened.read("market", None), original)
        reopened.put("preferences", dict(market=False))
        self.assertEqual(_rates(reopened)[0], {MIND: 0})

    def test_refresh_caches_and_rejects_truncation_or_cross_league_prices(self):
        feed = sheet()
        with patch("atlas.socket_prices._get", return_value=feed) as fetch:
            result = refresh_essences(self.data, ESSENCE_ITEMS)
            self.assertEqual(result["essence"]["count"], 2)
            self.assertEqual(result["rates"]["chaos"], .04)
            refresh_essences(self.data, ESSENCE_ITEMS)
            fetch.assert_called_once_with("Essences")
            old = self.data.read("essence_prices", {})
            old["as_of"] = "2021-01-01T00:00:00Z"
            self.data.put("essence_prices", old)
            feed["lines"] = feed["lines"][:1]
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh_essences(self.data, ESSENCE_ITEMS)
            self.assertEqual(self.data.read("essence_prices", None), old)
            self.data.put("market", dict(title="Other", rates={}))
            self.assertNotIn("essence", market_data(self.data))
            with self.assertRaisesRegex(ValueError, LEAGUE):
                refresh_essences(self.data, ESSENCE_ITEMS)
