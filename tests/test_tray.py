"""Exercise the notification area lifecycle without touching a real taskbar."""
import unittest
from unittest.mock import Mock, call, patch

from atlas import tray


class TrayTests(unittest.TestCase):
    def setUp(self):
        self.api = api = Mock()
        api.GetModuleHandleW.return_value = 420
        api.RegisterWindowMessageW.return_value = 0xc123
        api.CreateWindowExW.return_value = 521
        api.LoadImageW.return_value = 623
        api.CreatePopupMenu.return_value = 724
        api.DefWindowProcW.return_value = 0
        self.events = []
        self.shell = []
        self.enabled = False

        def toggle():
            self.enabled = not self.enabled
            self.events.append("toggle")

        def notify(command, data):
            self.shell.append((command, data._obj.tip, data._obj.hwnd, data._obj.id))
            return True

        api.Shell_NotifyIconW.side_effect = notify
        self.icon = tray.TrayIcon("compass.ico", lambda: self.events.append("open"),
                                  lambda: self.events.append("exit"), toggle, lambda: self.enabled)

    def run_messages(self, *messages):
        def dispatch(_):
            message, argument = next(pending)
            self.assertTrue(self.icon.ready.is_set())
            self.icon._dispatch(521, message, 1, argument)

        pending = iter(messages)
        self.api.GetMessageW.side_effect = [1] * len(messages) + [0]
        self.api.DispatchMessageW.side_effect = dispatch
        with patch.object(tray, "_Win32", return_value=self.api):
            self.icon.run()

    def test_open_toggle_explorer_restart_and_exit(self):
        self.api.TrackPopupMenu.side_effect = [1, 2, 3]
        menu = (0x8001, 0x205)
        self.run_messages((0x8001, 0x202), menu, menu, (0xc123, 0), menu)
        self.assertEqual(self.events, ["open", "open", "toggle", "exit"])
        self.assertEqual(self.shell, [(action, "Atlas Ledger", 521, 1) for action in (0, 0, 2)])
        self.api.AppendMenuW.assert_has_calls([
            call(724, 0, 1, "Open Atlas Ledger"), call(724, 8, 2, "Auto-scan in hideout"),
            call(724, 0x800, 0, None), call(724, 0, 3, "Exit Atlas Ledger")])
        self.assertEqual(self.api.DestroyMenu.call_count, 3)
        self.api.PostQuitMessage.assert_called_once_with(0)
        self.api.DestroyWindow.assert_called_once_with(521)
        self.api.DestroyIcon.assert_called_once_with(623)
        self.assertFalse(self.icon.ready.is_set())

    def test_close_request_posts_only_to_own_window(self):
        self.api.TranslateMessage.side_effect = lambda _: self.icon.close()
        self.run_messages((0x10, 0))
        self.api.PostMessageW.assert_called_once_with(521, 0x10, 0, 0)
        self.api.PostQuitMessage.assert_called_once_with(0)
        self.assertEqual(self.events, ["exit"])
        self.assertEqual(self.shell[-1][0], 2)

    def test_session_shutdown(self):
        self.run_messages((0x11, 0), (0x16, 0))
        self.api.PostQuitMessage.assert_called_once_with(0)
        self.assertEqual(self.events, ["exit"])
        self.assertEqual(self.shell[-1][0], 2)

    def test_hidden_startup_failure_raises_after_cleanup(self):
        self.api.Shell_NotifyIconW.side_effect = None
        self.api.Shell_NotifyIconW.return_value = False
        with self.assertRaises(OSError):
            self.run_messages()
        self.api.GetMessageW.assert_not_called()
        self.api.DestroyWindow.assert_called_once_with(521)
        self.api.DestroyIcon.assert_called_once_with(623)
        self.assertFalse(self.icon.ready.is_set())
        self.assertEqual(self.events, [])

    def test_callback_failure_returns_to_caller_after_cleanup(self):
        self.icon.on_open = Mock(side_effect=RuntimeError("dashboard unavailable"))
        with self.assertRaisesRegex(RuntimeError, "dashboard unavailable"):
            self.run_messages((0x8001, 0x202))
        self.api.PostQuitMessage.assert_called_once_with(1)
        self.assertEqual(self.shell[-1][0], 2)
        self.assertEqual(self.events, ["exit"])
