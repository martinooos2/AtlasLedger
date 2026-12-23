"""AFK timing without observing the test machine's input."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.idle import IdleLog, idle_seconds
from atlas.scans import LocalData


START = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def stamp(seconds):
    return (START + timedelta(seconds=seconds)).isoformat()


class IdleTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = LocalData(Path(temp.name))
        self.log = IdleLog(self.data)

    def sample(self, time, idle, minutes=1):
        with patch("atlas.idle.idle_seconds", return_value=idle) as getter:
            ranges = self.log.update(START + timedelta(seconds=time), minutes)
            if not minutes:
                getter.assert_not_called()
            return ranges

    def test_threshold_active_end_and_resume(self):
        self.assertEqual(self.sample(0, 0), [])
        self.assertEqual(self.sample(60, 60), [])
        self.assertEqual(self.sample(75, 75), [[stamp(60), stamp(75)]])
        self.assertEqual(self.sample(90, 90), [[stamp(60), stamp(90)]])
        result = self.sample(105, 5)
        self.assertEqual(result, [[stamp(60), stamp(100)]])
        result.clear()
        self.assertEqual(self.data.read("idle", []), [[stamp(60), stamp(100)]])
        self.assertEqual(self.sample(180, 80), [[stamp(60), stamp(100)], [stamp(160), stamp(180)]])

    def test_no_backdating_across_restart_settings_or_timer_failure(self):
        self.assertEqual(self.sample(0, 300), [])
        prior = [[stamp(0), stamp(10)]]
        self.assertEqual(self.sample(10, 310), prior)
        self.log = IdleLog(self.data)
        self.assertEqual(self.sample(100, 400), prior)
        self.assertEqual(self.sample(110, None), prior)
        self.assertEqual(self.sample(120, 420), prior)
        self.assertEqual(self.sample(130, 430, minutes=0), prior)
        self.assertEqual(self.sample(140, 440, minutes=2), prior)
        self.assertEqual(self.sample(150, 450, minutes=2), prior + [[stamp(140), stamp(150)]])

    def test_x11_idle_and_unavailable_display_or_library(self):
        with patch("atlas.idle.os.name", "posix"), patch("atlas.idle._x11_idle", return_value=1500) as query:
            with patch.dict("atlas.idle.os.environ", DISPLAY=":0"):
                self.assertEqual(idle_seconds(), 1.5)
                query.return_value = None
                self.assertIsNone(idle_seconds())
                query.side_effect = OSError
                self.assertIsNone(idle_seconds())
            with patch.dict("atlas.idle.os.environ", clear=True):
                query.reset_mock()
                self.assertIsNone(idle_seconds())
                query.assert_not_called()

    def test_windows_tick_wrap_failure_and_future_ticks(self):
        def fake_last_input(info):
            info._obj.dwTime = 0xFFFFFF00
            return 1

        with patch("atlas.idle.os.name", "nt"), patch("atlas.idle.ct.windll", create=True) as dll:
            get_input = dll.user32.GetLastInputInfo
            get_input.return_value = 0
            self.assertIsNone(idle_seconds())
            get_input.side_effect = fake_last_input
            dll.kernel32.GetTickCount.return_value = 744
            self.assertEqual(idle_seconds(), 1)
            dll.kernel32.GetTickCount.return_value = 0xFFFFFEFF
            self.assertIsNone(idle_seconds())
