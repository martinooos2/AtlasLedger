"""Replay stash visits without a game, screen access or personal readings."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from PIL import Image, ImageDraw

from atlas.live import LiveCapture
from atlas.maplog import MapLog
from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.tracking import Tracking
from atlas.stash_probe import header_box
from atlas.stash_watch import grid_box, unloaded
from atlas.win_capture import Window
from tests.test_stash_probe import strip


class FakeGame:
    available = True
    stash = False
    visible_grid = True
    focused = True
    force = False
    stacks = 3
    highlight = False
    token = Window(1, 2, 0, 0, 1920, 1080)

    def __init__(self):
        self.boxes = []
        self.nav_down = Mock(return_value=False)

    def active(self):
        return self.token if self.focused else None

    def f8_down(self):
        return self.force

    def grab(self, token, box):
        assert token == self.active()
        self.boxes.append(box)
        x, y, right, bottom = box
        image = Image.new("RGB", (right-x, bottom-y), "#080810")
        if self.stash:
            a, b, c, d = header_box(token)
            image.paste(strip().resize((c-a, d-b)), (a-x, b-y))
            if bottom > 590 and self.visible_grid:
                draw = ImageDraw.Draw(image)
                left, top = 1272-x, 591-y
                for i in range(1, 12):
                    xx = left + round(i*630/12)
                    draw.line((xx, top, xx, top+261), fill="gray")
                for i in range(1, 5):
                    yy = top + round(i*262/5)
                    draw.line((left, yy, left+629, yy), fill="gray")
                for i in range(self.stacks):
                    xx = left + round(i*630/12)
                    draw.rectangle((xx+8, top+8, xx+44, top+44), fill="white")
                if self.highlight:
                    draw.rectangle((left+8, top+70, left+25, top+84), fill="gold")
        return image


def inventory(n):
    return {"kind":"inventory", "items":[dict(row=0, col=i, id="chaos", name="Chaos Orb", quantity=1)
                                          for i in range(n)]}


class FakeScanner:
    calls = 0

    def scan_stash(self, frame):
        assert frame.getpixel((1295,620)) == (0,0,0)
        return {"id":"tab-only","tab":{"kind":"currency","name":"Currency","items":[]}}

    def scan_inventory(self, frame):
        assert frame.getpixel((200, 400)) == (0, 0, 0)
        self.calls += 1
        n = sum(frame.getpixel((1295 + round(i*630/12), 620))[0] == 255 for i in range(3))
        return {"id":str(self.calls), "inventory":inventory(n), "tab":None}


class StashWatchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        self.game = FakeGame()
        self.data = LocalData(Path(folder.name))
        self.log = Mock()
        self.log.hideout.return_value = True
        self.live = LiveCapture(FakeScanner(), self.data, self.game, area_log=self.log)
        self.addCleanup(self.live.close)
        self.live.set_auto(True)
        self.time = 0

    def step(self, times=1, process=True):
        for _ in range(times):
            self.time += .25
            self.live._poll(self.time)
            while process and not self.live._jobs.empty():
                frame, method, version = self.live._jobs.get_nowait()
                with frame:
                    self.live._process(frame, method, version)

    def saved(self):
        return [(s["method"], len(s["inventory"]["items"])) for s in self.data.read("scans", [])]

    def test_auto_reads_only_title_and_inventory_even_when_switching_tabs(self):
        self.game.stash = True
        self.step()
        for gesture in (True, frozenset({"fragments"}), frozenset({"breach"}), frozenset({"runes"})):
            self.game.nav_down.return_value = gesture
            self.step(3)
            self.game.nav_down.return_value = False
            self.step()
        self.game.stacks = 0
        self.step(8)
        self.assertEqual(self.saved(), [("Stash open",3), ("After dump",0)])
        self.assertEqual(set(self.game.boxes), {header_box(self.game.token), grid_box(self.game.token)})
        self.game.nav_down.assert_not_called()
        self.assertFalse(any(scan.get("tab") for scan in self.data.read("scans", [])))
        self.assertFalse((self.data.folder / "stash").exists())

    def test_open_unload_settle_and_reopen(self):
        self.step(5)
        self.game.stash = True
        self.game.visible_grid = False
        self.step()
        self.assertEqual(self.saved(), [])
        self.game.visible_grid = True
        self.step(10)
        self.game.stacks = 2
        self.step(4)
        self.game.stacks = 1
        self.step(4)
        self.assertEqual(self.saved(), [("Stash open",3)])
        self.step(9)
        self.assertEqual(self.saved(), [("Stash open",3),("After dump",1)])
        self.game.stash = False
        self.step(3)
        self.game.stash = True
        self.game.stacks = 3
        self.step(10)
        self.assertEqual(self.saved(), [("Stash open",3),("After dump",1),("Stash open",3)])
        self.assertEqual(self.live.scanner.calls, 3)

    def test_quick_close_uses_last_open_grid_even_with_ocr_still_pending(self):
        self.game.stash = True
        self.step(process=False)
        self.game.stacks = 1
        self.step(process=False)
        self.game.stash = False
        self.step()
        self.assertEqual(self.saved(), [("Stash open",3),("After dump",1)])
        self.assertIsNone(self.live._watch.pending)

    def test_no_false_dump_on_glow_or_addition(self):
        self.game.stash = True
        self.game.stacks = 1
        self.step()
        self.game.highlight = True
        self.step(10)
        self.game.stacks = 3
        self.step(10)
        self.assertEqual(self.saved(), [("Stash open",1)])

    def test_f8_is_independent_and_alt_tab_uses_cached_grid_only(self):
        self.game.stash = self.game.force = True
        self.step()
        self.assertEqual(self.game.boxes, [(0, 0, 668, 825)])
        self.game.force = False
        self.step(4)
        self.game.stacks = 0
        self.step(2)
        self.assertIsNotNone(self.live._watch.pending)
        self.game.focused = False
        self.step(10)
        self.assertIsNone(self.live._watch.pending)
        manual, opened, unloaded = self.data.read("scans", [])
        self.assertEqual(opened["method"], "Stash open")
        self.assertEqual(manual["method"], "F8")
        self.assertNotIn("inventory", manual)
        self.assertEqual(unloaded["method"], "After dump")
        self.assertEqual(unloaded["inventory"]["items"], [])

    def test_sync_start_and_cancel_leave_inventory_jobs_and_pending_dump_intact(self):
        self.game.stash = True
        self.step(process=False)
        self.live.sync({"action":"start", "targets":["currency"]})
        self.step(4)
        self.assertEqual(self.saved(), [("Stash open",3)])
        self.assertEqual(self.live.status()["sync"]["completed"], [])
        self.game.stacks = 0
        self.step(2)
        self.live.sync({"action":"cancel"})
        self.step(8)
        self.assertTrue(self.live.status()["auto"])
        self.assertEqual(self.saved(), [("Stash open",3), ("After dump",0)])

    def test_f8_completes_sync_without_resetting_the_inventory_baseline(self):
        self.game.stash = True
        self.live.sync({"action":"start", "targets":["currency"]})
        self.game.nav_down.return_value = True
        self.step(8)
        self.assertEqual(self.saved(), [("Stash open",3)])
        self.assertEqual(self.live.status()["sync"]["completed"], [])
        self.game.force = True
        self.step()
        self.game.force = False
        self.assertEqual(self.live.status()["sync"]["phase"], "done")
        self.assertTrue(self.live.status()["auto"])
        manual = self.data.read("stash/currency", {})
        self.assertEqual(manual["method"], "F8")
        self.game.stacks = 0
        self.step(8)
        self.assertEqual(self.data.read("stash/currency", {}), manual)
        scans = self.data.read("scans", [])
        self.assertEqual([s["method"] for s in scans], ["Stash open", "F8", "After dump"])
        self.assertNotIn("inventory", scans[1])
        self.assertEqual([s["tab"] for s in (scans[0], scans[2])], [None, None])
        regions = [b for b in self.game.boxes if b not in (header_box(self.game.token), grid_box(self.game.token))]
        self.assertEqual(regions, [(0, 0, 668, 825)])

    def test_disable_discards_pending_dump(self):
        self.game.stash = True
        self.step()
        self.game.stacks = 0
        self.step(3)
        self.live.set_auto(False)
        self.step(10)
        self.assertEqual(self.saved(), [("Stash open",3)])

    def test_departure_cancels_queued_and_in_flight_inventory_scans(self):
        self.game.stash = True
        self.step(process=False)
        self.log.hideout.return_value = False
        self.step()
        self.assertEqual(self.live.scanner.calls, 0)
        self.log.hideout.return_value = True
        scan = self.live.scanner.scan_inventory
        def leaving(frame):
            self.log.hideout.return_value = False
            return scan(frame)
        self.live.scanner.scan_inventory = leaving
        self.step()
        self.assertEqual(self.live.scanner.calls, 1)
        self.assertFalse(self.live.status()["scanning"])
        self.assertNotEqual(self.live.status()["state"], "reading")
        self.assertEqual(self.saved(), [])

    def test_disable_and_reenable_cancels_an_inventory_read_in_progress(self):
        scan = self.live.scanner.scan_inventory
        def while_scanning(frame):
            self.live.set_auto(False)
            self.live.set_auto(True)
            return scan(frame)
        self.game.stash = True
        self.live.scanner.scan_inventory = while_scanning
        self.step()
        self.assertEqual(self.live.scanner.calls, 1)
        self.assertEqual(self.live.status()["count"], 0)
        self.assertEqual(self.saved(), [])

    def test_leaving_hideout_discards_unsaved_grid_and_resets_stash(self):
        self.game.stash = True
        self.step()
        self.game.stacks = 0
        self.step()
        self.assertIsNotNone(self.live._watch.pending)
        self.log.hideout.return_value = False
        grab = self.game.grab
        self.game.grab = Mock(side_effect=AssertionError("read outside hideout"))
        self.step(12)
        self.assertIsNone(self.live._watch.pending)
        self.assertIsNone(self.live._last_inventory)
        self.game.grab = grab
        self.log.hideout.return_value = True
        self.game.stacks = 2
        self.step(4)
        self.assertEqual(self.saved(), [("Stash open",3),("Stash open",2)])
        self.assertIsNone(self.live._watch.pending)

    def test_quantity_change_and_unknown_slots(self):
        before, after = inventory(1), inventory(1)
        before["items"][0]["quantity"] = 3
        self.assertTrue(unloaded(before, after))
        self.assertFalse(unloaded(after, before))
        after["items"][0].update(id=None, pending=True)
        self.assertFalse(unloaded(before, after))
        after["ignored"] = after.pop("items")
        self.assertFalse(unloaded(before, after))
        self.assertTrue(unloaded(after, inventory(0)))

    def test_partial_tab_sync_stops_on_departure_and_inventory_resumes(self):
        self.game.stash = True
        self.step()
        self.live.sync({"action":"start", "targets":["currency", "runes"]})
        self.game.force = True
        self.step()
        self.game.force = False
        self.assertEqual(self.live.status()["sync"]["completed"], ["currency"])
        self.log.hideout.return_value = None
        self.step()
        self.assertEqual(self.live.status()["sync"]["phase"], "active")
        self.log.hideout.return_value = False
        self.step()
        self.assertEqual(self.live.status()["sync"]["phase"], "idle")
        self.assertFalse(self.live.status()["scanning"])
        self.log.hideout.return_value = True
        self.game.stacks = 2
        self.step(5)
        opened, manual, returned = self.data.read("scans", [])
        self.assertEqual([s["method"] for s in (opened, manual, returned)], ["Stash open", "F8", "Stash open"])
        self.assertEqual(self.data.read("stash/currency", {})["scan_id"], manual["id"])
        self.assertEqual(len(returned["inventory"]["items"]), 2)

    def test_failed_inventory_read_retries_without_scanning_a_tab(self):
        scan = self.live.scanner.scan_inventory
        self.live.scanner.scan_inventory = Mock(side_effect=ValueError())
        self.game.stash = True
        self.step()
        self.assertEqual(self.live.status()["state"], "error")
        self.assertEqual(self.saved(), [])
        self.live.scanner.scan_inventory = scan
        self.step(4)
        self.assertEqual(self.saved(), [("Stash open",3)])
        self.assertEqual(set(self.game.boxes), {header_box(self.game.token), grid_box(self.game.token)})

    def test_scan_log_retains_status_on_focus_loss(self):
        self.game.stash, self.game.visible_grid = True, False
        self.step()
        self.assertIn("clear inventory", self.live.status()["inventory_check"]["text"])
        self.game.visible_grid = True
        self.step()
        saved = self.live.status()["inventory_check"]
        self.assertIn("Stash open saved", saved["text"])
        self.game.focused = False
        self.step(4)
        self.assertEqual(self.live.status()["inventory_check"], saved)

    def test_three_maps_from_client_log_to_session_without_hotkeys(self):
        path = self.data.folder / "Client.txt"
        log = self.live.area_log = MapLog(path)
        tracker = Tracking(self.data, {"chaos":"Chaos Orb"}, log)
        shots = Snapshots(self.data, tracker)
        self.data.put("prices", {"chaos":0.1})
        start = datetime(2026, 1, 5, 12, 0, 0).astimezone(timezone.utc)
        tracker.since = start.isoformat()
        scan = self.live.scanner.scan_inventory
        def transition(area, seed, second):
            stamp = (start + timedelta(seconds=second)).astimezone().strftime("%Y/%m/%d %H:%M:%S")
            with path.open("a") as out:
                out.write(f'{stamp} 123 123abc [DEBUG Client 2] Generating level 80 area "{area}" with seed {seed}\n')
            self.step(2)
        for n in (1, 2, 3):
            time = 600*n
            self.game.stash = False
            transition("MapStronghold", n, time)
            self.assertFalse(self.live.status()["scanning"])
            if n == 2:
                transition("G_Endgame_Town", 1, time+110)
            transition("HideoutCanal", 1, time+130)
            self.assertTrue(self.live.status()["scanning"])
            when = start + timedelta(seconds=time + (350 if n == 3 else 140))
            self.live.scanner.scan_inventory = lambda frame: dict(scan(frame), when=when.isoformat())
            self.game.stash, self.game.stacks = True, n
            self.step(6)
            self.game.stacks = 0
            when += timedelta(seconds=2)
            self.step(6)
            self.game.stash = False
            self.step()
            self.assertEqual(len([s for s in shots.state()["snapshots"] if s["map_loot"]]), n)
        self.assertEqual(self.saved(), [(method, count) for n in (1,2,3)
                                        for method,count in (("Stash open",n),("After dump",0))])
        self.assertAlmostEqual(sum(s["net_div"] for s in tracker.activity(shots)["sessions"]), 0.6)
