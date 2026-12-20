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
from atlas.stash_watch import unloaded
from atlas.win_capture import Window
from tests.test_stash_probe import strip


class FakeGame:
    available = True
    stash = False
    visible_grid = True
    focused = True
    force = False
    nav = False
    stacks = 3
    highlight = False
    token = Window(1, 2, 0, 0, 1920, 1080)

    def active(self):
        return self.token if self.focused else None

    def f8_down(self):
        return self.force

    def nav_down(self):
        return self.nav

    def grab(self, token, box):
        assert token == self.active()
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

    def scan(self, frame):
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
        self.game.force = False
        self.step(4)
        self.game.stacks = 0
        self.step(2)
        self.assertIsNotNone(self.live._watch.pending)
        self.game.focused = False
        self.step(10)
        self.assertIsNone(self.live._watch.pending)
        opened, manual, unloaded = self.data.read("scans", [])
        self.assertEqual(opened["method"], "Stash open")
        self.assertEqual(manual["method"], "F8")
        self.assertNotIn("inventory", manual)
        self.assertEqual(unloaded["method"], "After dump")
        self.assertEqual(unloaded["inventory"]["items"], [])

    def test_no_automatic_scans_during_sync_or_after_disable(self):
        self.game.stash = True
        self.live.sync({"action":"start", "targets":["currency"]})
        self.step(8)
        self.assertEqual(self.saved(), [])
        self.live.sync({"action":"cancel"})
        self.step()
        self.game.stacks = 0
        self.step(3)
        self.live.set_auto(False)
        self.step(10)
        self.assertEqual(self.saved(), [("Stash open",3)])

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
        self.step()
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
        self.assertEqual(self.saved(), [("Stash open",3),("Stash open",2)])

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
        scan = self.live.scanner.scan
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
            self.live.scanner.scan = lambda frame: dict(scan(frame), when=when.isoformat())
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
