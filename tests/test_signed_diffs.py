"""Signed changes value both balances at the same frozen prices."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from atlas.ledger import Ledger, preview


def stack(key, n):
    return {"id": key, "name": "Divine Orb" if key == "div" else key, "quantity": n}


def example(**overrides):
    return {
        "strategy": "Hidden Grotto", "minutes": 30, "maps": 2, "cost_div": 0.1,
        "prices": {"a": 0.1, "b": 0.2},
        "before": [stack("a", 9), stack("a", 1), stack("div", 2)],
        "after": [stack("a", 7), stack("b", 1), stack("div", 1)],
        **overrides,
    }


class DifferenceTests(unittest.TestCase):
    def test_signed_change_keeps_costs_and_positive_only_farming_separate(self):
        for source in ("inventory", "wealth", "currency"):
            with self.subTest(source=source):
                result = preview(example(source=source))
                self.assertEqual(result["before_div"], 3)
                self.assertEqual(result["after_div"], 1.9)
                self.assertEqual(result["change_div"], -1.1)
                self.assertEqual(result["change_unpriced"], 0)
                self.assertFalse(result["change_partial"])
                self.assertEqual(result["gross_div"], 0.2)
                self.assertEqual(result["net_div"], 0.1)
                self.assertEqual(result["div_per_hour"], 0.2)
                self.assertEqual([i["value"] for i in result["items"]], [-0.3, -1, 0.2])

    def test_excluded_transfers_not_in_either_balance_or_difference(self):
        data = example(excluded=["a", "div", "unknown"])
        data["after"].append(stack("unknown", 3))
        result = preview(data)
        self.assertEqual(result["before_div"], 0)
        self.assertEqual(result["after_div"], 0.2)
        self.assertEqual(result["change_div"], 0.2)
        self.assertFalse(result["change_partial"])
        self.assertEqual(result["after_unpriced"], 0)
        self.assertTrue(result["items"][0]["excluded"])
        self.assertEqual(result["items"][0]["value"], -0.3)

    def test_missing_loss_rate_is_partial_for_change_only(self):
        result = preview(example(prices={"b": 0.2}))
        self.assertTrue(result["change_partial"])
        self.assertEqual(result["change_unpriced"], 1)
        self.assertEqual(result["change_div"], -0.8)
        self.assertFalse(result["partial"])
        self.assertEqual(result["unpriced"], 0)
        self.assertIsNone(result["items"][0]["value"])

    def test_moved_unpriced_stacks_and_known_zero_do_not_make_change_partial(self):
        result = preview(example(before=[stack("x", 5)], prices={"free": 0},
                                 after=[stack("x", 2), stack("x", 3), stack("free", 2)]))
        self.assertEqual((result["before_unpriced"], result["after_unpriced"]), (1, 1))
        self.assertFalse(result["change_partial"])
        self.assertEqual(result["change_div"], 0)

    def test_recognition_gaps_mark_change_partial_without_inventing_prices(self):
        for field in ("unresolved_before", "unresolved_after"):
            with self.subTest(field=field):
                result = preview(example(**{field: 2}))
                self.assertEqual(result["change_div"], -1.1)
                self.assertTrue(result["change_partial"])
                self.assertEqual(result["change_unpriced"], 0)


class SessionFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        self.log = Path(folder.name) / "farming.jsonl"
        self.mirrors = self.log.parent / "sessions"
        self.ledger = Ledger(self.log)

    def test_session_copy_matches_authoritative_file_and_is_never_reimported(self):
        saved = self.ledger.save(example(note="鏡\nFarming"))
        path = self.mirrors / (saved["id"] + ".json")
        self.assertEqual(list(self.mirrors.iterdir()), [path])
        text = path.read_text(encoding="utf-8")
        self.assertIn("鏡", text)
        self.assertEqual(json.loads(text), saved)
        self.assertEqual(json.loads(self.log.read_text(encoding="utf-8")), saved)
        path.write_text("changed", encoding="utf-8")
        self.assertEqual(self.ledger.list(), [saved])

    def test_failed_mirror_does_not_duplicate_committed_save_or_leave_tmp(self):
        with patch("atlas.ledger.os.replace", side_effect=PermissionError("busy")):
            with self.assertLogs("atlas.ledger", level="WARNING"):
                saved = self.ledger.save(example())
        self.assertEqual(self.ledger.list(), [saved])
        self.assertEqual(list(self.mirrors.iterdir()), [])

    def test_legacy_record_rebuilds_difference_from_frozen_rates(self):
        old = example(id="48a82225-cc81-43a2-b49d-9e234df7daac", saved_at="2026-12-20T08:30:00Z")
        self.log.write_text(json.dumps(old) + "\n", encoding="utf-8")
        newer = self.ledger.save(example(prices={"a": 5, "b": 10}))
        latest, restored = self.ledger.list()
        self.assertEqual(latest, newer)
        self.assertEqual(restored["change_div"], -1.1)
        self.assertEqual(restored["before_div"], 3)
        self.assertEqual(restored["after_div"], 1.9)
        self.assertEqual(len(list(self.mirrors.iterdir())), 1)
