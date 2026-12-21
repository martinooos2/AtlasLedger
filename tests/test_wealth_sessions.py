"""Exercise saved wealth sessions using private, synthetic scan histories."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from atlas.scans import LocalData
from atlas.wealth import WealthSessions


def stack(quantity, key="divine", name="Divine Orb"):
    return dict(id=key, name=name, quantity=quantity, pending=False)


def slot(quantity, row=0, col=0, key="divine", name="Divine Orb"):
    return dict(stack(quantity, key, name), row=row, col=col)


def capture(inventory, stash=None, kind="currency"):
    def panel(key, items):
        return dict(kind=key, name=key.capitalize(), items=items, validated=True)

    return dict(id=str(uuid4()), when=datetime.now(timezone.utc).isoformat(),
                inventory=panel("inventory", inventory),
                tab=None if stash is None else panel(kind, stash))


class WealthSessionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "local"
        self.data = LocalData(self.folder)
        self.wealth = WealthSessions(self.data)

    def start(self):
        active = self.wealth.action({"action": "start", "name": "Test"})["active"]
        self.assertEqual(active["source"], "wealth")
        self.assertEqual(active["name"], "Test")
        return active["id"]

    def finish(self, key, *, partial=False):
        result = self.wealth.action({"action": "finish", "id": key, "allow_partial": partial})
        self.assertIsNone(result["active"])
        saved, = result["sessions"]
        self.assertEqual(saved["id"], key)
        self.assertEqual(saved["source"], "wealth")
        self.assertEqual(saved["name"], "Test")
        return saved

    def test_examples_are_not_a_personal_balance(self):
        self.data.put("calibration", [capture([stack(100)], [stack(200)])])
        self.data.put("crop_test", [capture([stack(300)])])
        self.assertEqual(self.wealth.state()["available"], [])
        with self.assertRaises(ValueError):
            self.start()
        self.assertIsNone(self.wealth.state()["active"])

    def test_scan_log_has_one_row_per_reading_and_does_not_save_sessions(self):
        scans = [capture([slot(1)], [stack(45)]), capture([slot(1)]),
                 capture([slot(1)], [stack(46)])]
        for scan in scans:
            self.data.append(scan)
        state = self.wealth.state()
        self.assertEqual(state["sessions"], [])
        rows = state["scans"]
        self.assertEqual([r["id"] for r in rows], [s["id"] for s in reversed(scans)])
        self.assertEqual([r["inventory_div"] for r in rows], [0, 0, 1])
        self.assertFalse(any(r["changed"] for r in rows))
        for row in rows:
            self.assertNotIn("tab", row)
            self.assertNotIn("change_div", row)
            item, = row["items"] if row["initial"] else row["carried"]
            self.assertEqual(item["quantity"], 1)
            self.assertNotIn("stash", item)
        self.assertEqual(rows[2]["items"][0]["value"], 1)
        self.assertEqual(rows[0]["items"], [])
        self.assertEqual(rows[1]["items"], [])

    def test_stash_sync_never_becomes_a_map_or_resets_the_loot_baseline(self):
        def tab_only(method, quantity):
            entry = capture([], [stack(quantity)])
            del entry["inventory"]
            return dict(entry, method=method)

        self.data.append(tab_only("F8", 50))
        self.assertEqual(self.wealth.state()["scans"], [])
        self.assertEqual(self.wealth.state()["available"], ["currency"])
        opening = dict(capture([slot(3)], [stack(50)]), method="Stash open")
        self.data.append(opening)
        self.data.append(tab_only("Auto", 50))
        self.assertEqual(self.wealth.state()["available"], ["currency", "inventory"])
        session = self.start()
        self.data.append(dict(capture([]), method="After dump"))
        self.data.append(tab_only("Auto", 53))
        saved = self.finish(session)
        self.assertEqual(saved["change_div"], 0)
        self.data.append(dict(capture([slot(3)]), method="Stash open"))
        self.data.append(tab_only("F8", 53))
        self.data.append(dict(capture([slot(3)]), method="Stash open"))
        rows = self.wealth.state()["scans"][::-1]
        self.assertEqual([r["map_loot"] for r in rows], [True, False, True, False])
        self.assertEqual([r["inventory_div"] for r in rows], [3, 0, 3, 0])

    def test_inventory_overlap_is_per_slot_and_resets_after_deposit(self):
        scans = [capture([slot(7)], [stack(90)]),
                 capture([slot(10)], [stack(500)]),
                 capture([slot(6)], [stack(504)]),
                 capture([slot(6), slot(2, 4, 11)]),
                 capture([slot(2, 4, 11)], [stack(510)]),
                 capture([], [stack(512)]),
                 capture([slot(7)])]
        for n, scan in enumerate(scans):
            scan["method"] = "F8" if n % 2 == 0 else "Auto"
            self.data.append(scan)
        rows = self.wealth.state()["scans"][::-1]
        self.assertEqual([r["inventory_div"] for r in rows], [7, 3, 0, 2, 0, 0, 7])
        self.assertEqual([sum(i["quantity"] for i in r["carried"]) for r in rows], [0, 7, 6, 6, 2, 0, 0])
        self.assertEqual(rows[1]["items"][0]["quantity"], 3)
        self.assertEqual(rows[4]["carried"][0]["col"], 11)
        self.assertEqual(self.data.read("scans", []), scans)

    def test_two_stacks_same_type_and_replacement_are_priced_independently(self):
        self.data.put("prices", {"chaos": 0.1})
        self.data.append(capture([slot(10), slot(3, 1), slot(5, 2)]))
        self.data.append(capture([slot(8, 1), slot(9), slot(5, 2, 0, "chaos", "Chaos Orb")]))
        row = self.wealth.state()["scans"][0]
        self.assertEqual(row["inventory_div"], 5.5)
        self.assertEqual([(i["id"], i["quantity"]) for i in row["items"]], [("divine", 5), ("chaos", 5)])
        self.assertEqual(sum(i["quantity"] for i in row["carried"]), 12)

    def test_corrected_position_is_used_and_added_manual_stack_has_no_invented_slot(self):
        first = capture([slot(1)])
        self.data.append(first)
        self.data.append(capture([slot(5), stack(1)]))
        self.data.update_capture(dict(scanId=first["id"], kind="inventory", items=[slot(3), stack(1)]))
        row = self.wealth.state()["scans"][0]
        self.assertEqual(row["inventory_div"], 3)
        self.assertEqual(row["carried"][0]["quantity"], 3)

    def test_oldest_visible_scan_does_not_count_an_item_again_after_rotation(self):
        scans = [capture([slot(2)]) for _ in range(100)]
        scans[0]["tab"] = capture([], [stack(90)])["tab"]
        self.data.put("scans", scans)
        self.data.append(capture([slot(2)]))
        self.data.append(capture([slot(3)]))
        rows = WealthSessions(LocalData(self.folder)).state()["scans"]
        self.assertEqual(len(rows), 100)
        self.assertEqual(sum(r["inventory_div"] for r in rows), 1)
        self.assertEqual(rows[0]["inventory_div"], 1)
        self.assertFalse(any(row["initial"] for row in rows))

    def test_unpriced_carryover_does_not_make_new_loot_partial(self):
        rune = slot(1, 4, 11, "rune", "Rune")
        self.data.append(capture([rune]))
        self.data.append(capture([rune, slot(1)]))
        row, first = self.wealth.state()["scans"]
        self.assertTrue(first["partial"])
        self.assertIsNone(first["inventory_div"])
        self.assertFalse(row["partial"])
        self.assertEqual(row["inventory_div"], 1)
        self.assertEqual(row["unpriced"], 0)

    def test_putting_loot_away_shows_empty_inventory_and_no_wealth_loss(self):
        self.data.append(capture([stack(1), stack(1)], [stack(10)]))
        key = self.start()
        self.data.append(capture([stack(2)]))
        self.data.append(capture([], [stack(12)]))
        empty, merged, first = self.wealth.state()["scans"]
        self.assertEqual([r["inventory_div"] for r in (first, merged, empty)], [2, 2, 0])
        self.assertEqual(first["items"], merged["items"])
        self.assertFalse(merged["changed"])
        self.assertTrue(empty["changed"])
        self.assertEqual(empty["items"], [])
        self.assertEqual(self.finish(key)["change_div"], 0)

    def test_inventory_value_and_warnings_are_independent_of_stash_and_prior_scan(self):
        pending = dict(id=None, name="Unknown", quantity=None, pending=True)
        missing = stack(1, "rune", "Unpriced Rune")
        self.data.append(capture([pending, missing]))
        scan = capture([stack(4)], [stack(90), pending, missing])
        scan["tab"]["validated"] = False
        self.data.append(scan)
        self.data.append(capture([stack(4), missing, pending], [stack(20)]))
        partial, complete, unknown = self.wealth.state()["scans"]
        self.assertIsNone(unknown["inventory_div"])
        self.assertTrue(unknown["partial"])
        self.assertEqual(complete["inventory_div"], 4)
        self.assertFalse(complete["partial"])
        self.assertEqual(complete["items"][0]["value"], 4)
        self.assertEqual(partial["inventory_div"], 4)
        self.assertEqual((partial["unresolved"], partial["unpriced"]), (1, 1))
        self.assertTrue(partial["partial"])
        self.assertIsNone(partial["items"][-1]["value"])

    def test_manual_items_without_cell_coordinates_and_priced_zero(self):
        rune = stack(2, "rune", "Rune")
        self.data.append(capture([rune]))
        self.data.append(capture([rune], [stack(5)]))
        for row in self.wealth.state()["scans"]:
            self.assertIsNone(row["inventory_div"])
            self.assertTrue(row["partial"])
        self.data.put("prices", {"rune": 0})
        for row in self.wealth.state()["scans"]:
            self.assertEqual(row["inventory_div"], 0)
            self.assertFalse(row["partial"])

    def test_level_20_gem_uses_market_divine_rate_for_scan_rows_and_wealth(self):
        gem = stack(1, "uncut-skill-gem-20", "Uncut Skill Gem (Level 20)")
        self.data.put("market", {"rates": {"chaos": 0.02, gem["id"]: 3.03}})
        self.data.append(capture([]))
        key = self.start()
        self.data.append(capture([gem]))
        state = self.wealth.state()
        self.assertAlmostEqual(state["scans"][0]["inventory_div"], 3.03)
        self.assertAlmostEqual(state["active"]["change_div"], 3.03)
        self.data.put("prices", {"chaos": 0.01})
        self.assertAlmostEqual(self.finish(key)["change_div"], 3.03)
        self.data.put("prices", {gem["id"]: 2.5})
        self.assertEqual(self.wealth.state()["scans"][0]["inventory_div"], 2.5)
        self.data.put("prices", {})
        self.data.put("preferences", {"market": False})
        state = self.wealth.state()
        self.assertEqual(state["scans"][0]["unpriced"], 1)
        self.assertTrue(state["scans"][0]["partial"])
        self.assertAlmostEqual(state["sessions"][0]["change_div"], 3.03)

    def test_transfer_zero_and_active_survives_restart(self):
        self.data.append(capture([stack(2)], [stack(10)]))
        key = self.start()
        self.wealth = WealthSessions(LocalData(self.folder))
        self.assertEqual(self.wealth.state()["active"]["id"], key)
        self.data.append(capture([], [stack(12)]))
        result = self.finish(key)
        self.assertEqual(result["before_div"], 12)
        self.assertEqual(result["after_div"], 12)
        self.assertEqual(result["change_div"], 0)
        self.assertFalse(result["change_partial"])
        saved = self.folder / "sessions" / (key + ".json")
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["change_div"], 0)
        self.assertIsNone(WealthSessions(LocalData(self.folder)).state()["active"])

    def test_latest_panels_and_split_stacks_count_once(self):
        self.data.append(capture([stack(7)], [stack(14)]))
        self.data.append(capture([stack(2)], [stack(4), stack(6)]))
        key = self.start()
        self.data.append(capture([stack(4)], [stack(10), stack(3)]))
        self.data.append(capture([stack(4)], [stack(10), stack(3)]))
        result = self.finish(key)
        self.assertEqual((result["before_div"], result["after_div"], result["change_div"]), (12, 17, 5))
        self.assertEqual([item["delta"] for item in result["items"]], [5])

    def test_spending_is_negative_and_a_new_tab_is_outside_the_session(self):
        self.data.append(capture([stack(2)], [stack(10)]))
        key = self.start()
        self.data.append(capture([], [stack(8)]))
        self.data.append(capture([], [stack(80)], kind="ritual"))
        result = self.finish(key)
        self.assertEqual((result["before_div"], result["after_div"], result["change_div"]), (12, 8, -4))
        self.assertEqual([item["delta"] for item in result["items"]], [-4])

    def test_unrefreshed_tab_requires_explicit_partial_finish(self):
        self.data.append(capture([stack(2)], [stack(10)]))
        key = self.start()
        self.data.append(capture([stack(3)]))
        with self.assertRaises(ValueError):
            self.wealth.action({"action": "finish", "id": key})
        self.assertEqual(self.wealth.state()["active"]["id"], key)
        self.assertTrue(self.finish(key, partial=True)["change_partial"])
        following = self.start()
        self.assertNotEqual(following, key)
        state = self.wealth.state()
        self.assertEqual(state["active"]["before_div"], 13)
        self.assertEqual(state["sessions"][0]["id"], key)

    def test_opening_only_requires_confirmation_and_preserves_history_on_restart(self):
        self.data.append(capture([stack(2)], [stack(10)]))
        key = self.start()
        finish = dict(action="finish", id=key)
        for extra in ({}, {"allow_partial": True}, {"allow_no_scan": "true"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.wealth.action(dict(finish, **extra))
        self.assertEqual(self.wealth.state()["active"]["id"], key)
        self.assertIsNone(self.wealth.action(dict(finish, allow_no_scan=True))["active"])
        self.wealth = WealthSessions(LocalData(self.folder))
        saved, = self.wealth.state()["sessions"]
        self.assertEqual(saved["id"], key)
        self.assertEqual(saved["before_div"], 12)
        self.assertTrue(saved["change_partial"])
        self.assertIsNone(saved["after_div"])
        self.assertIsNone(saved["change_div"])
        self.assertEqual(saved["after"], {})
        self.assertEqual(saved["items"], [])
        self.assertNotEqual(self.start(), key)

    def test_f8_purchase_between_maps_does_not_change_loot_or_inventory_baseline(self):
        self.data.append(dict(capture([slot(1)]), method="Stash open"))
        self.data.append(dict(capture([]), method="After dump"))
        purchase = dict(capture([], [stack(1000)]), method="F8")
        del purchase["inventory"]
        self.data.append(purchase)
        self.data.append(dict(capture([slot(2)]), method="Stash open"))
        maps = [r for r in self.wealth.state()["scans"] if r["map_loot"]]
        self.assertEqual([r["inventory_div"] for r in maps], [2, 1])
        self.assertEqual(self.data.read("stash/currency", {})["scan_id"], purchase["id"])

    def test_stale_buttons_cannot_finish_or_cancel_another_session(self):
        self.data.append(capture([], [stack(10)]))
        previous = self.start()
        self.assertIsNone(self.wealth.action({"action": "cancel", "id": previous})["active"])
        key = self.start()
        self.assertNotEqual(key, previous)
        for action in ("cancel", "finish"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.wealth.action({"action": action, "id": previous, "allow_partial": True})
        self.assertEqual(self.wealth.state()["active"]["id"], key)
        self.assertEqual(self.wealth.state()["sessions"], [])

    def test_finish_prices_both_balances_at_one_rate_then_freezes_history(self):
        self.data.put("prices", {"chaos": 0.1})
        self.data.append(capture([], [stack(10, "chaos", "Chaos Orb")]))
        key = self.start()
        self.data.put("prices", {"chaos": 0.25})
        self.data.append(capture([], [stack(14, "chaos", "Chaos Orb")]))
        result = self.finish(key)
        self.assertEqual((result["before_div"], result["after_div"], result["change_div"]), (2.5, 3.5, 1))
        self.data.put("prices", {"chaos": 4})
        self.data.append(capture([], [stack(19, "chaos", "Chaos Orb")]))
        historical, = WealthSessions(LocalData(self.folder)).state()["sessions"]
        self.assertEqual(historical["before_div"], 2.5)
        self.assertEqual(historical["after_div"], 3.5)
        self.assertEqual(historical["change_div"], 1)

    def test_missing_price_marks_change_partial_without_inventing_a_rate(self):
        self.data.append(capture([], [stack(10)]))
        key = self.start()
        self.data.append(capture([stack(1, "unpriced-rune", "Unpriced Rune")], [stack(12)]))
        result = self.finish(key, partial=True)
        self.assertEqual(result["change_div"], 2)
        self.assertTrue(result["change_partial"])
