"""Replay map and inventory timelines without touching a game, desktop or live data."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from atlas.maplog import _runs
from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.tracking import Tracking, clean_settings


START = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
CATALOG = {"chaos": "Chaos Orb", "divine": "Divine Orb", "wisdom": "Scroll of Wisdom"}


def iso(seconds):
    return (START + timedelta(seconds=seconds)).isoformat()


def area(at, name, seed=1, client="123"):
    return START + timedelta(seconds=at), client, name, str(seed)


def capture(at, method="Stash open", **stacks):
    items = [dict(id=key, name=CATALOG[key], quantity=qty, row=0, col=list(CATALOG).index(key))
             for key, qty in stacks.items()]
    return dict(id=str(at), when=iso(at), method=method, inventory=dict(kind="inventory", items=items))


def run(name, *visits):
    return dict(id=f"{name}-{visits[0][0]}", name=name, start=iso(visits[0][0]),
                end=iso(visits[-1][1]) if visits[-1][1] is not None else None,
                seconds=sum(b-a for a, b in visits if b is not None),
                segments=[dict(start=iso(a), end=iso(b) if b is not None else None) for a, b in visits],
                returns=[iso(b) for _, b in visits if b is not None])


class TrackingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.data = LocalData(Path(temp.name))
        self.data.put("prices", {"chaos": 0.01, "wisdom": 0.1})
        clock = patch("atlas.tracking.current_time", return_value=START)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.log, self.idle = Mock(), Mock()
        self.log.state.return_value = dict(available=True, maps=[])
        self.idle.update.return_value = []
        self.restart()

    def restart(self):
        self.tracker = Tracking(self.data, CATALOG, self.log, self.idle)
        self.shots = Snapshots(self.data, tracking=self.tracker)

    def now(self, at):
        self.clock.return_value = START + timedelta(seconds=at)

    def configure(self, idle=10, exclude=("wisdom",)):
        return self.tracker.configure(dict(idle_minutes=idle, exclude=list(exclude)))

    def rows(self):
        return {s["id"]: s for s in self.shots.state()["snapshots"]}

    def activity(self):
        return self.tracker.activity(self.shots)

    def test_recover_stagnant_basin_from_saved_scans_after_upgrade(self):
        old = _runs([area(10, "MapStronghold"), area(90, "HideoutLimestone")])
        scans = [capture(95, divine=1), capture(104, "After dump"),
                 capture(310, chaos=8), capture(320, "After dump"),
                 capture(560, divine=2), capture(570, "After dump")]
        self.data.put("map_history", dict(since=iso(0), maps={r["id"]: r for r in old}))
        self.data.put("scans", scans)
        self.log.state.return_value["maps"] = old
        self.assertTrue(self.rows()["310"]["unlinked"])
        self.restart()
        self.log.state.return_value["maps"] = _runs([
            area(10, "MapStronghold"), area(90, "HideoutLimestone"),
            area(120, "ExpeditionLogBook_Basin", 41), area(300, "HideoutLimestone"),
            area(330, "ExpeditionLogBook_Basin", 42), area(550, "HideoutLimestone")])
        rows = self.rows()
        self.assertEqual([s["map_name"] for s in rows.values() if s["map_loot"]],
                         ["Stagnant Basin", "Stagnant Basin", "Stronghold"])
        self.assertEqual(rows["310"]["inventory_div"], .08)
        self.assertEqual(rows["560"]["seconds"], 220)
        self.assertEqual(self.activity()["sessions"][0]["maps"], 3)
        self.assertEqual(self.data.read("scans", []), scans)

    def test_manual_stash_changes_and_withdrawals_never_earn_map_loot(self):
        self.log.state.return_value["maps"] = [run("Mire", (10, 100)), run("Hive", (140, 200))]
        def stash(at, quantity):
            return dict(id=str(at), when=iso(at), method="F8",
                        tab=dict(kind="currency", items=capture(at, divine=quantity)["inventory"]["items"]))

        # A player deposits the first drop and withdraws a different stack.
        # It is carried into the next map, where just two more are found.
        self.data.put("scans", [stash(1, 50), capture(101, chaos=3), stash(102, 1500),
                                capture(104, "After dump", divine=12), stash(108, 1),
                                capture(201, divine=14), stash(203, 3000)])
        self.now(205)
        rows = self.rows()
        self.assertEqual(set(rows), {"101", "104", "201"})
        self.assertFalse(rows["104"]["map_loot"])
        self.assertEqual(rows["101"]["revenue_div"], .03)
        self.assertEqual(rows["201"]["revenue_div"], 2)
        self.assertEqual(self.activity()["sessions"][0]["maps"], 2)

    def test_visit_repeats_reentry_no_automatic_cost(self):
        self.log.state.return_value["maps"] = [run("Mire", (10, 100), (170, 240))]
        self.data.put("scans", [
            capture(101, divine=2), capture(104, "Auto", divine=3),
            capture(110, "After dump"), capture(241, divine=2),
            capture(244, divine=4), capture(245, "After dump")])
        self.now(250)
        rows = self.rows()
        loot = rows["101"]
        self.assertEqual([r["id"] for r in rows.values() if r["map_loot"]], ["101"])
        self.assertEqual(loot["readings"], ["101", "104", "241", "244"])
        self.assertEqual(loot["seconds"], 160)
        self.assertEqual(loot["map_name"], "Mire")
        self.assertEqual(loot["revenue_div"], 7)
        self.assertEqual(loot["cost_div"], 0)
        for key in ("104", "241", "244"):
            self.assertEqual(rows[key]["duplicate_of"], "101")
            self.assertEqual(rows[key]["items"], [])
        session, = self.activity()["sessions"]
        self.assertEqual((session["maps"], session["net_div"]), (1, 7))

    def test_return_link_expires_and_new_entry_prevents_stale_links(self):
        self.log.state.return_value["maps"] = [run("Mire", (1, 50)), run("Slick", (80, 120))]
        self.data.put("scans", [capture(52, chaos=2), capture(85, chaos=3),
                                capture(122, chaos=4), capture(301, chaos=6)])
        self.now(310)
        rows = self.rows()
        self.assertEqual(rows["52"]["map_name"], "Mire")
        self.assertEqual(rows["122"]["map_name"], "Slick")
        for key in ("85", "301"):
            self.assertFalse(rows[key].get("map_ids"))

    def test_second_and_third_map_link_via_town_and_side_area_without_charging_wait(self):
        self.log.state.return_value["maps"] = _runs([
            area(10, "MapMire"), area(50, "HideoutCanal"),
            area(90, "MapMire", 2), area(170, "G_Endgame_Town"), area(195, "HideoutCanal"),
            area(520, "MapSlick", 3), area(600, "Abyss_Depths3"), area(710, "PlayerAtlasHideout")])
        self.data.put("scans", [
            capture(51, divine=1), capture(58, "After dump"),
            capture(490, divine=2), capture(495, "After dump"), capture(500, divine=15),
            capture(503, "After dump"), capture(718, divine=3), capture(721, "After dump")])
        self.now(725)
        rows = self.rows()
        self.assertEqual([r["id"] for r in rows.values() if r["map_loot"]], ["718", "490", "51"])
        self.assertTrue(rows["500"]["unlinked"])
        self.assertEqual(rows["490"]["map_ids"], ["MapMire-2"])
        self.assertEqual(rows["718"]["map_ids"], ["MapSlick-3"])
        session, = self.activity()["sessions"]
        self.assertEqual((session["maps"], session["net_div"], session["seconds"]), (3, 6, 200))

    def test_delayed_first_open_survives_restart_but_transfers_do_not_link(self):
        self.log.state.return_value["maps"] = _runs([
            area(10, "MapBog"), area(50, "G_Endgame_Town"), area(100, "HideoutCanal")])
        self.data.put("scans", [capture(700, divine=2), capture(703, divine=10)])
        self.now(710)
        self.restart()
        rows = self.rows()
        self.assertEqual(rows["700"]["map_ids"], ["MapBog-1"])
        self.assertEqual(rows["700"]["revenue_div"], 2)
        self.assertTrue(rows["703"]["unlinked"])

    def test_delayed_first_open_expires_at_ten_minutes(self):
        self.log.state.return_value["maps"] = _runs([area(10, "MapBog"), area(50, "HideoutCanal")])
        self.data.put("scans", [capture(651, divine=2)])
        self.now(660)
        self.assertTrue(self.rows()["651"]["unlinked"])

    def test_intermediate_zone_cannot_link_a_stale_map_or_another_client(self):
        for transition in [
                [area(60, "Town"), area(361, "HideoutCanal")],
                [area(60, "Town"), area(75, "HideoutCanal", client="456")],
                [area(60, "Town"), area(75, "MapSlick"), area(80, "HideoutCanal")]]:
            with self.subTest(transition=transition):
                maps = _runs([area(10, "MapBog"), *transition])
                self.assertEqual(maps[0]["returns"], [])
                self.assertEqual(maps[0]["seconds"], 50)
                if len(maps) > 1:
                    self.assertEqual(maps[1]["returns"], [iso(80)])

    def test_hideout_departure_invalidates_an_unused_return(self):
        for transition in [area(75, "Town"), area(75, "HideoutCanal", client="456")]:
            with self.subTest(transition=transition):
                self.log.state.return_value["maps"] = _runs([
                    area(10, "MapBog"), area(50, "HideoutCanal"), transition, area(80, "HideoutOther")])
                self.data.put("scans", [capture(85, divine=2)])
                self.now(90)
                self.assertTrue(self.rows()["85"]["unlinked"])

    def test_dump_closes_loot_until_a_real_map_return(self):
        self.log.state.return_value["maps"] = [run("Mire", (10, 55))]
        self.data.put("scans", [capture(56, divine=1), capture(58, "After dump"),
                                capture(68, divine=9), capture(235, divine=12)])
        self.now(240)
        rows = self.rows()
        self.assertEqual(rows["56"]["revenue_div"], 1)
        self.assertFalse(rows["68"]["map_loot"])
        self.assertFalse(rows["235"]["map_loot"])
        self.assertEqual(len(self.activity()["drops"]), 1)

    def test_merged_maps_preserve_active_duration_and_no_costs(self):
        self.log.state.return_value["maps"] = [run("Mire", (10, 55)), run("Slick", (70, 120))]
        self.data.put("scans", [capture(56, divine=1), capture(58, "After dump"), capture(123, divine=1)])
        self.now(150)
        self.shots.action(dict(id="123", action="merge", previous_id="56"))
        merged = self.rows()["56"]
        self.assertEqual(merged["cost_div"], 0)
        self.assertEqual(merged["revenue_div"], 2)
        self.assertEqual(merged["seconds"], 95)
        self.assertEqual(self.activity()["sessions"][0]["maps"], 2)

    def test_excluded_stacks_and_unchanged_items_do_not_count_as_loot(self):
        self.log.state.return_value["maps"] = [run("Mire", (1, 99)), run("Slick", (125, 225))]
        scans = [capture(101, chaos=3, wisdom=40, divine=1),
                 capture(104, "After dump", divine=1, wisdom=40),
                 capture(230, chaos=4, wisdom=39, divine=1)]
        scans[2]["inventory"]["items"][1]["col"] = 7
        self.data.put("scans", scans)
        self.now(231)
        rows = self.rows()
        self.assertEqual(rows["101"]["inventory_div"], 1.03)
        self.assertEqual(rows["230"]["inventory_div"], 0.04)
        self.assertEqual(rows["104"]["items"], [])
        self.assertEqual({i["id"] for i in rows["230"]["carried"]}, {"wisdom", "divine"})
        self.assertTrue(any(i.get("permanent") for i in rows["230"]["carried"]))
        self.configure(exclude=("divine",))
        self.assertEqual(self.rows()["101"]["inventory_div"], 4.03)
        self.assertEqual(self.data.read("scans", []), scans)

    def test_session_timing_limits_idle_to_map_segments_and_ranks_drops(self):
        self.log.state.return_value["maps"] = [
            run("Mire", (10, 60), (100, 140)), run("Slick", (170, 200)),
            run("Oasis", (900, 960))]
        self.idle.update.return_value = [[iso(50), iso(110)], [iso(870), iso(910)]]
        self.data.put("scans", [capture(142, chaos=70), capture(149, "After dump"),
                                capture(202, divine=3), capture(205, "After dump"),
                                capture(965, divine=2, wisdom=40)])
        self.now(1000)
        activity = self.activity()
        current, previous = activity["sessions"]
        self.assertEqual((previous["maps"], previous["seconds"], previous["status"]), (2, 100, "Finished"))
        self.assertEqual((current["maps"], current["seconds"], current["status"]), (1, 50, "Active"))
        self.assertAlmostEqual(previous["net_div"], 3.7)
        self.assertEqual([i["value"] for i in activity["drops"]], [3, 2, 0.7])
        self.now(1561)
        self.assertEqual(self.activity()["sessions"][0]["status"], "Paused")

    def test_active_unscanned_map_is_partial_and_can_pause(self):
        current = run("Oasis", (10, None))
        current["seconds"] = 120
        self.log.state.return_value["maps"] = [current]
        self.configure(idle=1)
        self.now(130)
        self.idle.update.return_value = [[iso(70), iso(130)]]
        session, = self.activity()["sessions"]
        self.assertEqual(session["seconds"], 60)
        self.assertEqual(session["status"], "Paused")
        self.assertTrue(session["partial"])
        self.assertEqual(session["net_div"], 0)
        self.idle.update.assert_called_with(self.clock.return_value, 1)
        self.log.state.return_value["maps"] = [run("Oasis", (10, 160))]
        self.data.append(capture(165, divine=2))
        self.now(166)
        session, = self.activity()["sessions"]
        self.assertEqual(session["maps"], 1)
        self.assertEqual(session["net_div"], 2)
        self.idle.update.assert_called_with(self.clock.return_value, 0)

    def test_no_log_estimates_only_automatic_loot_and_deduplicates_reopens(self):
        self.log.state.return_value["available"] = False
        self.data.put("scans", [capture(5, "Import", divine=20), capture(10, "After dump"),
                                capture(60, divine=2), capture(72, divine=3),
                                capture(80, "After dump"), capture(180, "Auto", divine=1)])
        self.now(190)
        rows = self.rows()
        self.assertTrue(rows["60"]["estimated"])
        self.assertFalse(rows["5"].get("map_ids"))
        self.assertFalse(rows["72"]["map_loot"])
        activity = self.activity()
        session, = activity["sessions"]
        self.assertTrue(session["partial"])
        self.assertEqual((session["maps"], session["net_div"]), (2, 4))
        self.assertEqual([i["value"] for i in activity["drops"]], [3, 1])

    def test_tracking_archive_preserves_baseline_and_does_not_save_other_panels(self):
        self.log.state.return_value["available"] = False
        scans = [capture(60 * n, chaos=n + 2) for n in range(100)]
        scans[0]["previous_slots"] = capture(0, chaos=1)["inventory"]["items"]
        scans[0]["tab"] = dict(kind="currency", items=[])
        scans[0]["inventory"]["items"][0]["descriptor"] = "unused icon"
        self.data.put("scans", scans)
        for n in range(100, 105):
            self.data.append(capture(60 * n, chaos=n + 2))
        self.restart()
        rows = self.rows()
        self.assertEqual(len(rows), 105)
        self.assertTrue(all(row["inventory_div"] == 0.01 for row in rows.values()))
        history = self.data.read("inventory_history", {})
        self.assertEqual(len(history), 5)
        self.assertNotIn("tab", history["0"])
        self.assertNotIn("descriptor", history["0"]["inventory"]["items"][0])
        self.assertEqual(self.activity()["sessions"][0]["maps"], 105)

    def test_map_archive_survives_log_rotation_and_snapshot_edits(self):
        old = run("Earlier", (-900, -450))
        first = run("Mire", (10, 90))
        self.log.state.return_value["maps"] = [old, first]
        self.data.put("scans", [capture(100, divine=2), capture(110, "After dump")])
        self.now(115)
        self.assertEqual(self.activity()["sessions"][0]["maps"], 1)
        self.shots.action(dict(id="100", action="set", items=[
            dict(id="divine", name="Divine Orb", quantity=4)]))
        self.shots.action(dict(id="100", action="rename", name="First Mire"))
        self.log.state.return_value["maps"] = [run("Mire", (120, 220))]
        self.data.append(capture(225, divine=3))
        self.now(230)
        self.restart()
        rows = self.rows()
        self.assertEqual(rows["100"]["name"], "First Mire")
        self.assertEqual(rows["100"]["inventory_div"], 4)
        self.assertNotEqual(rows["100"]["map_ids"], rows["225"]["map_ids"])
        session, = self.activity()["sessions"]
        self.assertEqual((session["maps"], session["net_div"]), (2, 7))
        self.assertEqual(len(self.data.read("map_history", {})["maps"]), 2)

    def test_log_restoration_replaces_estimate_instead_of_charging_twice(self):
        self.log.state.return_value["available"] = False
        self.data.append(capture(110, divine=2))
        self.now(115)
        self.assertTrue(self.rows()["110"]["estimated"])
        self.log.state.return_value = dict(available=True, maps=[run("Ravine", (10, 100))])
        self.now(120)
        row = self.rows()["110"]
        self.assertFalse(row.get("estimated"))
        self.assertEqual(row["map_name"], "Ravine")
        session, = self.activity()["sessions"]
        self.assertEqual((session["maps"], session["net_div"]), (1, 2))

    def test_log_restoration_keeps_manual_correction_but_replaces_estimated_map(self):
        self.log.state.return_value["available"] = False
        self.data.append(capture(110, divine=2))
        self.now(115)
        self.shots.action(dict(id="110", action="set", items=[
            dict(id="divine", name="Divine Orb", quantity=3)]))
        self.log.state.return_value = dict(available=True, maps=[run("Ravine", (10, 100))])
        self.now(120)
        row = self.rows()["110"]
        self.assertEqual(row["map_ids"], ["Ravine-10"])
        self.assertFalse(row.get("estimated"))
        self.assertEqual(row["revenue_div"], 3)
        session, = self.activity()["sessions"]
        self.assertEqual((session["maps"], session["net_div"]), (1, 3))

    def test_invalid_settings_are_rejected_without_writing(self):
        valid = dict(idle_minutes=1, exclude=["chaos", "chaos"])
        self.assertEqual(clean_settings(valid, CATALOG)["exclude"], ["chaos"])
        for mutation in [dict(idle_minutes=True), dict(idle_minutes=0), dict(exclude=["missing"]),
                         dict(idle_minutes=181), dict(exclude=5), dict(exclude=[{}])]:
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.tracker.configure({**valid, **mutation})
        self.assertIsNone(self.data.read("tracking", None))
