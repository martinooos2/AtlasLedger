import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import UUID

from atlas.ledger import Ledger, preview


def stack(key, name, qty):
    return {"id": key, "name": name, "quantity": qty}


def sample(**changes):
    return {
        "strategy": "Timed Mirrors", "minutes": 30, "maps": 6, "cost_div": 0.3,
        "prices": {"chaos": 0.04, "old": 0.1},
        "before": [stack("chaos", "Chaos Orb", 2), stack("old", "Exalted Orb", 4)],
        "after": [stack("chaos", "Chaos Orb", 8), stack("chaos", "Chaos Orb", 4),
                  stack("div", "Divine Orb", 1), stack("gear", "Ring", 3)],
        **changes,
    }


class SessionTests(unittest.TestCase):
    def test_signed_changes_aggregate_stacks_and_only_price_gains(self):
        data = sample()
        result = preview(data)
        by_id = {row["id"]: row for row in result["items"]}
        self.assertEqual(by_id["chaos"]["delta"], 10)
        self.assertEqual(by_id["old"]["value"], -0.4)
        self.assertEqual(by_id["div"]["price"], 1)
        self.assertNotIn("div", data["prices"])
        self.assertIsNone(by_id["gear"]["price"])
        self.assertIsNone(by_id["gear"]["value"])
        self.assertEqual(result["unpriced"], 1)
        self.assertEqual(result["gross_div"], 1.4)
        self.assertEqual(result["net_div"], 1.1)
        self.assertEqual(result["div_per_hour"], 2.2)
        self.assertFalse({"id", "saved_at"}.intersection(result))

    def test_excluded_transfers_stay_visible_without_affecting_totals(self):
        result = preview(sample(excluded=["chaos", "gear", "chaos"], source="currency"))
        by_id = {row["id"]: row for row in result["items"]}
        self.assertEqual(result["source"], "currency")
        self.assertEqual(result["excluded"], ["chaos", "gear"])
        self.assertTrue(by_id["chaos"]["excluded"])
        self.assertTrue(by_id["gear"]["excluded"])
        self.assertFalse(by_id["div"]["excluded"])
        self.assertEqual(by_id["chaos"]["delta"], 10)
        self.assertEqual(by_id["chaos"]["value"], 0.4)
        self.assertEqual(result["unpriced"], 0)
        self.assertEqual(result["gross_div"], 1)
        self.assertEqual(result["net_div"], 0.7)
        self.assertEqual(result["div_per_hour"], 1.4)

    def test_moving_a_stack_and_removing_an_unpriced_item_do_not_create_income(self):
        result = preview(sample(
            before=[stack("x", "Divine Orb Shard", 5), stack("y", "Belt", 1)],
            after=[stack("x", "Divine Orb Shard", 1), stack("x", "Divine Orb Shard", 4)],
            prices={}, minutes=60 * 48,
        ))
        self.assertEqual(result["unpriced"], 0)
        self.assertIsNone(result["items"][0]["price"])
        self.assertEqual(result["net_div"], -0.3)
        self.assertEqual(result["div_per_hour"], -0.00625)

    def test_reject_invalid_payloads(self):
        for change in (
            {"minutes": 0}, {"minutes": 1e-320}, {"minutes": float("inf")},
            {"cost_div": -1}, {"maps": False}, {"maps": 1.4}, {"strategy": " "},
            {"prices": {"div": float("nan")}}, {"prices": {"chaos": -1}},
            {"prices": {"chaos": 1e308}}, {"prices": None}, {"note": 2},
            {"source": "unknown"}, {"source": []}, {"source": None},
            {"excluded": "chaos"}, {"excluded": [" "]}, {"excluded": [None]},
            {"before": [stack("chaos", "Chaos Orb", None)]},
            {"after": [stack("x", "Ring", -1)]}, {"after": [stack("x", "Ring", True)]},
            {"after": [stack("chaos", "Different name", 1)]}, {"after": [None]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview(sample(**change))


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "player" / "farming.jsonl"
        self.ledger = Ledger(self.path)

    def test_exclusions_and_sources_roundtrip_with_older_records(self):
        legacy = self.ledger.save(sample())
        old_fields = {k: v for k, v in legacy.items() if k not in ("source", "excluded")}
        old_fields["items"] = [{k: v for k, v in item.items() if k != "excluded"}
                               for item in legacy["items"]]
        self.path.write_text(json.dumps(old_fields) + "\n", encoding="utf-8")
        restored, = self.ledger.list()
        self.assertEqual(restored, legacy)
        self.assertEqual(restored["source"], "inventory")
        self.assertEqual(restored["excluded"], [])
        self.assertTrue(all(not row["excluded"] for row in restored["items"]))
        saved = [self.ledger.save(sample(source=source, excluded=["div", "gear"]))
                 for source in ("currency", "normal", "quad")]
        self.assertEqual(self.ledger.list(), saved[::-1] + [legacy])
        self.assertEqual(saved[0]["net_div"], 0.1)

    def test_newest_first_historical_prices_and_utf8_roundtrip(self):
        self.assertEqual(self.ledger.list(), [])
        self.assertFalse(self.path.exists())
        first = self.ledger.save(sample(note="δοκιμή\n鏡"))
        second = self.ledger.save(sample(prices={"chaos": 1}))
        self.assertNotEqual(first["id"], second["id"])
        self.assertIsNotNone(datetime.fromisoformat(first["saved_at"]).tzinfo)
        self.assertEqual(UUID(first["id"]).version, 4)
        self.assertEqual(Ledger(self.path).list(), [second, first])
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("鏡", text)
        self.assertEqual([json.loads(s) for s in text.splitlines()], [first, second])
        with self.assertRaises(ValueError):
            self.ledger.save(sample(minutes=0))
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_preserve_torn_lines_and_records_without_terminal_newline(self):
        first = self.ledger.save(sample())
        self.path.write_bytes(self.path.read_bytes().rstrip(b"\n"))
        second = self.ledger.save(sample())
        with self.path.open("ab") as stream:
            stream.write(b'null\n{"id":null}\n{}\n{"note":"\xe2')
        damaged = self.path.read_bytes()
        third = self.ledger.save(sample())
        self.assertTrue(self.path.read_bytes().startswith(damaged + b"\n"))
        self.assertEqual(self.ledger.list(), [third, second, first])

    def test_concurrent_append_across_instances(self):
        def append(index):
            return Ledger(self.path).save(sample(note=str(index)))

        with ThreadPoolExecutor(max_workers=5) as pool:
            written = list(pool.map(append, range(16)))
        self.assertCountEqual(self.ledger.list(), written)
        self.assertEqual(len(self.path.read_bytes().splitlines()), len(written))


if __name__ == "__main__":
    unittest.main()
