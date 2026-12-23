"""Use only synthetic pixels, even when running on a Windows desktop."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

from atlas.live import LiveCapture
from atlas.maplog import MapLog
from atlas.scans import LocalData
from atlas.stash_probe import header_box
from atlas.win_capture import CaptureError
from tests.test_stash_probe import strip


@dataclass(frozen=True)
class Token:
    width: int = 1920
    height: int = 1080
    pid: int = 777


class FixtureWindow:
    available = True
    focused = True
    down = False
    header = True

    def __init__(self):
        self.boxes = []
        self.probes = []
        self.nav_down = Mock(return_value=True)

    def active(self):
        return Token() if self.focused else None

    def f8_down(self):
        return self.down

    def grab(self, token, box):
        assert token == self.active()
        if box == header_box(token):
            self.probes.append(box)
        else:
            self.boxes.append(box)
        x, y, right, bottom = box
        frame = Image.new("RGB", (right-x, bottom-y), "blue")
        if self.header:
            a, b, c, d = header_box(token)
            frame.paste(strip().resize((c-a, d-b)), (a-x, b-y))
        return frame


class LiveTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(directory.cleanup)
        self.data = LocalData(Path(directory.name))
        self.window, self.scanner = FixtureWindow(), Mock()
        self.log = Mock()
        self.log.hideout.return_value = True
        self.live = LiveCapture(self.scanner, self.data, self.window, area_log=self.log)
        self.addCleanup(self.live.close)
        self.t = 0
        self.scanner.scan_stash.side_effect = self.read

    def read(self, frame):
        self.assertEqual(frame.getpixel((1410, 620)), (0, 0, 0))
        self.assertEqual(frame.getpixel((200, 400)), (0, 0, 255))
        self.assertEqual(frame.getpixel((820, 400)), (0, 0, 0))
        self.assertEqual(frame.getpixel((1410, 480)), (0, 0, 0))
        tab = None if not self.window.header else {"kind":"currency", "name":"Currency", "items":[]}
        return {"id":str(self.t), "tab":tab}

    def poll(self, times=1):
        for _ in range(times):
            self.t += 0.25
            self.live._poll(self.t)

    def press_f8(self):
        self.window.down = True
        self.poll()
        self.finish()
        self.window.down = False
        self.poll()

    def finish(self):
        job = self.live._jobs.get_nowait()
        try:
            self.live._process(*job)
        finally:
            job[0].close()

    def test_idle_without_f8_or_when_not_focused_never_grabs(self):
        self.poll(5)
        self.window.focused = False
        self.live.set_auto(True)
        self.window.down = True
        self.poll(6)
        self.assertFalse(self.window.boxes)
        self.assertFalse(self.window.probes)
        self.assertTrue(self.live._jobs.empty())

    def test_clear_discards_queued_f8_resets_checklist_and_allows_next_press(self):
        self.live.sync({"action": "start", "targets": ["currency", "runes"]})
        self.press_f8()
        self.assertEqual(self.live.status()["sync"]["completed"], ["currency"])
        self.window.down = True
        self.poll()
        before = self.live._generation
        result = self.live.clear_stash()
        self.assertEqual(result["cleared"], 1)
        self.assertEqual(result["capture"]["stash_revision"], 1)
        self.assertEqual(result["capture"]["sync"], dict(phase="idle", targets=["currency","runes"], completed=[]))
        self.assertEqual(before, self.live._generation)
        self.finish()
        self.assertEqual(self.data.read("scans", []), [])
        self.window.down = False
        self.poll()
        self.press_f8()
        self.assertEqual(len(self.data.read("scans", [])), 1)

    def test_f8_already_in_reader_cannot_undo_clear(self):
        def clear_during_ocr(frame):
            self.live.clear_stash()
            return self.read(frame)

        self.scanner.scan_stash.side_effect = clear_during_ocr
        self.press_f8()
        self.assertEqual(self.data.read("scans", []), [])
        self.assertIsNone(self.live.status()["last_id"])
        self.assertFalse((self.data.folder / "stash/currency.json").exists())

    def test_f8_only_reads_the_stash_on_each_new_press(self):
        for n in (1, 2):
            self.window.down = True
            self.poll(6)
            self.finish()
            self.assertTrue(self.live._jobs.empty())
            self.window.down = False
            self.poll()
            self.assertEqual(self.live.status()["count"], n)
        self.assertEqual(self.window.boxes, [(0, 0, 668, 825)] * 2)
        self.scanner.scan.assert_not_called()
        self.scanner.scan_inventory.assert_not_called()
        self.assertEqual([row["method"] for row in self.data.read("scans", [])], ["F8", "F8"])
        self.assertCountEqual([p.name for p in self.data.folder.iterdir()], ["scans.json", "stash"])
        self.assertFalse(any("inventory" in row for row in self.data.read("scans", [])))

    def test_f8_without_stash_never_records_an_inventory(self):
        self.window.header = False
        self.window.down = True
        self.poll()
        self.finish()
        self.assertFalse(self.data.read("scans", []))
        self.scanner.scan.assert_not_called()
        self.scanner.scan_inventory.assert_not_called()

    def test_desktop_auto_start_and_explicit_choice_survive_restart(self):
        def reopen(default):
            app = LiveCapture(self.scanner, self.data, self.window, auto_default=default)
            self.addCleanup(app.close)
            return app
        app = reopen(True)
        self.assertTrue(app.status()["auto"])
        app.set_auto(False)
        app.sync({"action":"start", "targets":["currency"]})
        self.assertFalse(reopen(True).status()["auto"])
        self.live.set_auto(True)
        self.assertTrue(reopen(False).status()["auto"])

    def test_auto_checks_only_title_until_stash_opens_and_none_when_off(self):
        self.window.header = False
        self.poll(3)
        self.assertFalse(self.window.probes)
        self.live.set_auto(True)
        self.poll(300)
        self.assertEqual(self.window.probes, [header_box(Token())] * 300)
        self.live.set_auto(False)
        self.poll(5)
        self.assertEqual(len(self.window.probes), 300)
        self.assertEqual(self.window.boxes, [])
        self.assertTrue(self.live._jobs.empty())

    def test_limit_to_four_probe_cycles_per_second_in_hideout(self):
        self.window.header = False
        self.live.set_auto(True)
        for ms in range(1000):
            self.live._poll(ms / 1000)
        self.assertEqual(len(self.window.probes), 4)
        self.assertEqual(self.log.hideout.call_count, 4)
        self.log.hideout.return_value = False
        for ms in range(1000, 5000):
            self.live._poll(ms / 1000)
        self.assertEqual(len(self.window.probes), 4)
        self.assertFalse(self.live.status()["scanning"])

    def test_focus_and_real_log_gate_all_automatic_reads_including_sync(self):
        path = self.data.folder / "Client.txt"
        def append(message, level="DEBUG", pid=777):
            with path.open("a") as out:
                out.write(f"2026/12/20 18:05:04 456 12ab [{level} Client {pid}] {message}\n")
        entering = 'Generating level 65 area "HideoutLimestone" with seed 1'
        pids = patch("atlas.maplog._LOG_PIDS", True)  # Windows process numbers on any system.
        pids.start()
        self.addCleanup(pids.stop)
        self.live.area_log = MapLog(path)
        self.live.set_auto(True)
        self.window.header = False
        self.poll(4)
        self.assertIsNone(self.live.status()["hideout"])
        append(entering, pid=995)
        self.poll(4)
        self.assertIsNone(self.live.status()["hideout"])
        append('Generating level 80 area "MapBeach" with seed 903')
        self.poll(4)
        self.assertIs(self.live.status()["hideout"], False)
        self.live.sync({"action":"start", "targets":["currency"]})
        self.poll(4)
        self.live.sync({"action":"cancel"})
        self.window.nav_down.assert_not_called()
        self.assertFalse(self.window.boxes or self.window.probes)
        append(entering)
        self.poll()
        self.assertTrue(self.live.status()["scanning"])
        self.assertEqual(len(self.window.probes), 1)
        append("Got Instance Details from login server", level="INFO")
        self.poll(4)
        self.assertFalse(self.live.status()["scanning"])
        self.assertTrue(self.live.status()["auto"])
        append('Generating level 1 area "G1_town" with seed 1')
        self.poll(4)
        self.assertEqual(len(self.window.probes), 1)
        self.assertFalse(self.window.boxes)
        append(entering)
        self.poll()
        self.assertTrue(self.live.status()["scanning"])
        self.assertEqual(len(self.window.probes), 2)
        path.unlink()
        self.poll(3)
        self.assertIsNone(self.live.status()["hideout"])
        self.assertFalse(self.live.status()["scanning"])
        self.assertEqual(len(self.window.probes), 2)
        self.assertTrue(self.data.read("auto_scan", False))

    def test_manual_stash_only_shortcut_still_works_with_unknown_area(self):
        self.log.hideout.return_value = None
        self.live.set_auto(True)
        self.window.down = True
        self.poll(4)
        self.finish()
        self.assertFalse(self.window.probes)
        self.assertEqual(len(self.window.boxes), 1)
        self.assertEqual(self.data.read("scans", [])[0]["method"], "F8")
        self.assertFalse(self.live.status()["scanning"])

    def test_navigation_outside_the_stash_never_queues_tab_reads(self):
        self.window.header = False
        self.live.set_auto(True)
        self.poll(8)
        self.window.nav_down.assert_not_called()
        self.assertTrue(self.live._jobs.empty())
        self.assertFalse(self.window.boxes)

    def test_f8_skips_the_automatic_probe_on_the_same_poll(self):
        self.live.set_auto(True)
        self.live._probe = Mock(side_effect=CaptureError("Inventory blocked"))
        self.window.down = True
        self.poll()
        self.finish()
        self.live._probe.assert_not_called()
        self.assertEqual(self.data.read("scans", [])[0]["method"], "F8")

    def test_unrecognized_f8_tab_does_not_replace_inventory(self):
        self.data.put("inventory", {"scan_id": "previous"})
        self.scanner.scan_stash.side_effect = None
        self.scanner.scan_stash.return_value = {"id":"unknown", "tab":None}
        self.press_f8()
        self.assertEqual(self.live.status()["state"], "error")
        self.assertEqual(self.data.read("scans", []), [])
        self.assertEqual(self.data.read("inventory", {}), {"scan_id": "previous"})
        self.scanner.scan_inventory.assert_not_called()

    def test_error_recovers_on_force_and_does_not_blank_result_on_focus_loss(self):
        self.scanner.scan_stash.side_effect = ValueError()
        self.press_f8()
        self.assertEqual(self.live.status()["state"], "error")
        self.scanner.scan_stash.side_effect = self.read
        self.press_f8()
        message = self.live.status()["message"]
        self.window.focused = False
        self.poll(3)
        self.assertEqual(self.live.status()["count"], 1)
        self.assertEqual(self.live.status()["message"], message)
        self.assertFalse(self.live.status()["active"])

    def test_no_partial_scan_on_capture_failure(self):
        self.window.down = True
        self.window.grab = Mock(side_effect=CaptureError("window changed"))
        with self.assertRaises(CaptureError):
            self.poll()
        self.assertTrue(self.live._jobs.empty())
        self.assertFalse(self.data.read("scans", []))
        self.poll(8)
        self.window.grab.assert_called_once()

    def test_toggle_only_accepts_a_boolean_on_supported_windows(self):
        for value in (1, "true", None, [], {}):
            with self.assertRaises(ValueError):
                self.live.set_auto(value)
        self.window.available = False
        with self.assertRaises(ValueError):
            self.live.set_auto(True)

    def test_sync_requires_fresh_complete_f8_readings(self):
        self.window.down = True
        self.poll()
        self.live.sync({"action": "start", "targets": ["currency", "runes"]})
        self.assertFalse(self.live.status()["auto"])
        self.finish()  # An F8 already queued at the start is not a new visit.
        self.assertEqual(self.live.status()["sync"]["completed"], [])
        self.window.down = False
        self.poll()
        for _ in range(2):
            self.press_f8()
        self.assertEqual(self.live.status()["sync"]["completed"], ["currency"])
        self.scanner.scan_stash.side_effect = None
        tab = {"kind": "runes", "name": "Runes"}
        self.scanner.scan_stash.return_value = {"id": "layout", "tab": tab}
        self.press_f8()
        self.assertEqual(self.live.status()["sync"]["phase"], "active")
        tab["items"] = []
        self.press_f8()
        self.assertEqual(self.live.status()["sync"]["phase"], "done")
        self.assertFalse(self.live.status()["auto"])
        self.assertEqual(self.data.read("sync", []), ["currency", "runes"])

    def test_sync_can_be_cancelled_and_restarted_without_enabling_auto(self):
        start = {"action": "start", "targets": ["currency"]}
        self.live.sync(start)
        self.poll(10)
        self.assertFalse(self.window.probes or self.window.boxes)
        self.assertTrue(self.live._jobs.empty())
        status = self.live.sync({"action": "cancel"})
        self.assertEqual(status["sync"]["phase"], "idle")
        self.assertFalse(status["auto"])
        self.live.sync(start)
        self.press_f8()
        self.assertEqual(self.live.status()["sync"]["phase"], "done")
        self.assertFalse(self.live.status()["auto"])

    def test_special_tabs_and_socket_pages_advance_only_on_f8(self):
        pages = ["abyss", "fragments", "breach", "runes", "kalguuran", "soulcores", "idols", "ancient"]
        for page in pages:
            self.assertIn(page, self.live.status()["sync"]["targets"])
        self.live.sync({"action": "start", "targets": pages})
        self.scanner.scan_stash.side_effect = None
        for index, kind in enumerate(pages):
            with self.subTest(page=kind):
                self.window.nav_down.return_value = frozenset({kind})
                self.poll(4)
                self.assertTrue(self.live._jobs.empty())
                self.assertEqual(len(self.window.boxes), index)
                self.assertEqual(self.live.status()["sync"]["completed"], pages[:index])
                self.scanner.scan_stash.return_value = dict(
                    id=str(index), tab=dict(kind=kind, name=kind.capitalize(), items=[]))
                self.press_f8()
                self.assertEqual(self.live.status()["sync"]["completed"], pages[:index+1])
                snapshot = self.data.read("stash/" + kind, {})
                self.assertEqual(snapshot["scan_id"], str(index))
                self.assertEqual(snapshot["method"], "F8")
        self.assertEqual(self.live.status()["sync"]["phase"], "done")
        self.assertEqual(self.window.boxes, [(0, 0, 668, 825)] * len(pages))
        self.assertEqual(self.scanner.scan_stash.call_count, len(pages))
        self.window.nav_down.assert_not_called()
        self.scanner.scan.assert_not_called()
        self.scanner.scan_inventory.assert_not_called()

    def test_sync_rejects_bad_selections(self):
        for targets in ([], ["unknown"], ["currency", "currency"], "currency", ["tablets"], [None]):
            with self.assertRaises(ValueError):
                self.live.sync({"action": "start", "targets": targets})
        self.assertFalse(self.live.status()["auto"])
