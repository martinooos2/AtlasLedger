"""Verify exchange filters and the separate reference for the Mark of Silas."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.conquerors import CONQUEROR_IDS
from atlas.mark_price import MARK, URL, parse_mark
from atlas.reader import GEM_IDS
from atlas.scans import LocalData
from atlas.socket_prices import DROP_GROUPS, DROP_ITEMS, LEAGUE, market_data, parse_drops, refresh_drops
from atlas.wealth import _rates


def feeds():
    sheets = {}
    candidates = DROP_ITEMS | {"uncut-skill-gem-19": "UncutGems", "uncut-support-gem-20": "UncutGems",
                               "uncut-spirit-gem-18": "UncutGems", "simulacrum": "Fragments"}
    for group in DROP_GROUPS:
        keys = [k for k, category in candidates.items() if category == group]
        sheets[group] = dict(core=dict(primary="divine", rates=dict(chaos=25)),
                             items=[dict(id=k, category=group) for k in keys],
                             lines=[dict(id=k, primaryValue=3 if k in GEM_IDS else .01,
                                         volumePrimaryValue=12) for k in keys])
    return sheets


def mark_page(hours=0):
    stamp = datetime.now(timezone.utc) - timedelta(hours=hours)
    return (f'<link rel="canonical" href="{URL}"><p data-price-age="{stamp.isoformat()}"></p>'
            '<tr data-row data-name="mark of silas" data-volume="1" data-divine="128"></tr>')


class DropPriceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.data = LocalData(Path(temp.name))
        self.sheets = feeds()
        self.catalog = {i["id"] for page in self.sheets.values() for i in page["items"]} | {MARK}

    def test_only_xx_and_conquerors_with_no_socket_floor(self):
        cache = parse_drops(self.sheets, self.catalog)
        self.assertEqual(set(cache["rates"]), (CONQUEROR_IDS - {MARK}) | set(GEM_IDS))
        self.data.put("drop_prices", cache)
        rates, _ = _rates(self.data)
        self.assertEqual(rates[GEM_IDS[1]], 3)
        self.assertEqual(rates["crimson-copper"], .01)
        self.assertFalse(rates.minimums)
        self.data.put("prices", {GEM_IDS[1]: 7})
        self.assertEqual(_rates(self.data)[0][GEM_IDS[1]], 7)
        self.data.put("market", dict(title="Standard", rates={}))
        self.assertNotIn("drops", market_data(self.data))

    def test_partial_gem_reply_cannot_replace_cached_prices(self):
        old = parse_drops(self.sheets, self.catalog)
        old["as_of"] = "2024-01-01T00:00:00Z"
        self.data.put("drop_prices", old)
        self.sheets["UncutGems"]["lines"][0]["volumePrimaryValue"] = 0
        with patch("atlas.socket_prices._get", side_effect=self.sheets.__getitem__):
            with self.assertRaisesRegex(ValueError, "unchanged"):
                refresh_drops(self.data, self.catalog)
        self.assertEqual(self.data.read("drop_prices", None), old)

    def test_low_volume_mark_is_separate_and_cached(self):
        mark = parse_mark(mark_page())
        with patch("atlas.socket_prices._get", side_effect=self.sheets.__getitem__) as get, \
                patch("atlas.socket_prices.fetch_mark", return_value=mark) as fetch:
            result = refresh_drops(self.data, self.catalog)
            self.assertEqual(result["drops"]["count"], 23)
            self.assertEqual(result["drops"]["mark"]["volume"], 1)
            self.assertEqual(result["rates"][MARK], 128)
            self.assertEqual(refresh_drops(self.data, self.catalog), result)
            self.assertEqual(get.call_count, 3)
            self.assertEqual(fetch.call_count, 1)
            old = self.data.read("drop_prices", {})
            old["as_of"] = "2024-01-01T00:00:00Z"
            self.data.put("drop_prices", old)
            fetch.side_effect = OSError()
            self.sheets["UncutGems"]["lines"][1]["primaryValue"] = 4
            updated = refresh_drops(self.data, self.catalog)
            self.assertEqual(updated["rates"][GEM_IDS[1]], 4)
            self.assertTrue(updated["drops"]["mark_unavailable"])
            self.assertEqual(updated["drops"]["mark"], mark)
            self.assertEqual(old["league"], LEAGUE)

    def test_reject_stale_wrong_league_duplicate_and_untraded_mark(self):
        page = mark_page()
        for bad in (mark_page(30), page.replace(URL, "other"), page * 2,
                    page.replace('volume="1"', 'volume="0"'), page.replace('divine="128"', 'divine="nan"')):
            with self.assertRaises(ValueError):
                parse_mark(bad)
