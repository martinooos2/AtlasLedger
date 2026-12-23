"""Synthetic X11 answers only. These tests never open a display or inspect a process."""
import unittest
from unittest.mock import Mock, mock_open, patch

from PIL import Image

from atlas import win_capture as wc
from atlas import x11_capture as xc


class X11WindowTests(unittest.TestCase):
    def setUp(self):
        self.api = api = Mock()
        api.focused.return_value = 71
        api.title.return_value = "Path of Exile 2"
        api.pid.return_value = 19
        api.geometry.return_value = (-1920, 30, 1920, 1080)
        api.key_down.return_value = False
        api.image.side_effect = lambda window, box: Image.new("RGB", (box[2] - box[0], box[3] - box[1]), (9, 8, 7))
        self.process = patch.object(xc, "_is_client", return_value=True)
        self.client = self.process.start()
        self.addCleanup(patch.stopall)
        with patch.object(wc.sys, "platform", "linux"), patch.object(xc, "_X11", return_value=api), \
                patch.dict(xc.os.environ, DISPLAY=":0"):
            self.game = xc.GameWindow()
        self.token = xc.Window(71, 19, -1920, 30, 1920, 1080)

    def test_requires_focused_game_title_and_allowlisted_client(self):
        self.assertTrue(self.game.available)
        self.assertEqual(self.game.active(), self.token)
        self.client.assert_called_with(19)
        self.client.return_value = False
        self.api.title.return_value = "Path of Exile 2 - Web Browser"
        self.assertIsNone(self.game.active())
        self.client.return_value = True
        for title in ("Path of Exile", "Path of Exile 20", ""):
            self.api.title.return_value = title
            self.assertIsNone(self.game.active())
        self.api.title.return_value = "Path of Exile 2"
        for field, value in (("pid", 0), ("geometry", None), ("geometry", (0, 0, 640, 400)), ("focused", 0)):
            answer = getattr(self.api, field)
            valid, answer.return_value = answer.return_value, value
            self.assertIsNone(self.game.active())
            answer.return_value = valid
        self.assertEqual(self.game.active(), self.token)
        self.api.focused.side_effect = [71, 72]
        self.assertIsNone(self.game.active())

    def test_client_names_come_from_the_process_command_line(self):
        self.process.stop()
        for line, expected in ((b"Z:\\home\\me\\Path of Exile 2\\PathOfExileSteam.exe\0", True),
                               (b"/games/Path of Exile 2/PathOfExile2_x64.exe\0--nopatch\0", True),
                               (b"/usr/bin/browser\0--title=PathOfExileSteam.exe\0", False),
                               (b"/games/PathOfExileTool.exe\0", False)):
            with patch("builtins.open", mock_open(read_data=line)):
                self.assertIs(xc._is_client(19), expected)
        with patch("builtins.open", side_effect=OSError):
            self.assertFalse(xc._is_client(19))

    def test_f8_latches_only_a_press_made_in_the_game(self):
        self.assertFalse(self.game.f8_down())
        self.api.key_down.return_value = True
        self.assertTrue(self.game.f8_down())
        self.api.focused.return_value = 72
        self.assertFalse(self.game.f8_down())
        self.api.focused.return_value = 71
        self.assertFalse(self.game.f8_down())
        self.api.key_down.return_value = False
        self.assertFalse(self.game.f8_down())
        self.api.key_down.return_value = True
        self.assertTrue(self.game.f8_down())

    def test_grab_copies_only_the_requested_window_pixels(self):
        with self.game.grab(self.token, (10, 20, 110, 70)) as image:
            self.assertEqual((image.size, image.getpixel((0, 0))), ((100, 50), (9, 8, 7)))
        self.api.image.assert_called_once_with(71, (10, 20, 110, 70))
        self.assertEqual(self.game.grab(self.token).size, (1920, 1080))
        for box in ((0, 0, 1921, 10), (5, 5, 5, 9), (0, 0, 1.5, 9), "box"):
            with self.assertRaises(xc.CaptureError):
                self.game.grab(self.token, box)
        with self.assertRaises(xc.CaptureError):
            self.game.grab(xc.Window(72, 19, -1920, 30, 1920, 1080))
        self.assertEqual(self.api.image.call_count, 2)

    def test_unreadable_black_or_refocused_frames_are_rejected(self):
        for shot in (None, Image.new("RGB", (4, 4))):
            self.api.image.side_effect = None
            self.api.image.return_value = shot
            with self.assertRaisesRegex(xc.CaptureError, "Could not read"):
                self.game.grab(self.token, (0, 0, 4, 4))
        self.api.image.return_value = Image.new("RGB", (4, 4), "white")
        self.api.focused.side_effect = [71, 71, 72, 72]
        with self.assertRaisesRegex(xc.CaptureError, "lost focus"):
            self.game.grab(self.token, (0, 0, 4, 4))

    def test_unavailable_without_a_display(self):
        with patch.object(wc.sys, "platform", "linux"), patch.dict(xc.os.environ), \
                patch.object(xc, "_X11", side_effect=AssertionError):
            xc.os.environ.pop("DISPLAY", None)
            game = xc.GameWindow()
        with patch.object(wc.sys, "platform", "linux"), patch.dict(xc.os.environ, DISPLAY=":0"), \
                patch.object(xc, "_X11", side_effect=OSError):
            broken = xc.GameWindow()
        for game in (game, broken):
            self.assertFalse(game.available)
            self.assertIsNone(game.active())
            self.assertFalse(game.f8_down())
            with self.assertRaises(xc.CaptureError):
                game.grab(self.token)


if __name__ == "__main__":
    unittest.main()
