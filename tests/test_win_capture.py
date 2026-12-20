"""Synthetic Win32 handles only. These tests never inspect or capture a desktop."""
import ctypes as ct
from dataclasses import replace
import struct
import unittest
from unittest.mock import Mock, call, patch

from atlas import win_capture as wc


class GameWindowTests(unittest.TestCase):
    def setUp(self):
        self.api = api = Mock()
        api.SetThreadDpiAwarenessContext.return_value = 901
        api.GetForegroundWindow.return_value = 71
        api.WindowFromPoint.return_value = 71
        api.IsIconic.return_value = False
        api.IsWindowVisible.return_value = True
        self.title = "Path of Exile 2"
        self.exe = "PathOfExileSteam.exe"

        def title(hwnd, buf, size):
            buf.value = self.title
            return len(self.title)

        def pid(hwnd, ref):
            ref._obj.value = 19
            return 15

        def path(process, flags, buf, size):
            buf.value = "C:\\Games\\" + self.exe
            return True

        def client(hwnd, ref):
            ref._obj.right, ref._obj.bottom = 1920, 1080
            return True

        def origin(hwnd, ref):
            ref._obj.x, ref._obj.y = -1920, 30
            return True

        def clip(source, ref):
            ref._obj.left = -1920
            ref._obj.right, ref._obj.bottom = 1920, 1440
            return 2

        def bitmap(source, header, flags, pointer, mapping, offset):
            _, w, h = struct.unpack_from("<Iii", header)
            self.pixels = ct.create_string_buffer(self.pixel * (w * -h))
            pointer._obj.value = ct.addressof(self.pixels)
            return 32

        self.pixel = bytes((7, 8, 9, 0))
        api.GetWindowTextW.side_effect = title
        api.GetWindowThreadProcessId.side_effect = pid
        api.OpenProcess.return_value = 20
        api.QueryFullProcessImageNameW.side_effect = path
        api.GetClientRect.side_effect = client
        api.ClientToScreen.side_effect = origin
        api.MonitorFromPoint.return_value = 1
        api.GetDC.return_value = 30
        api.GetClipBox.side_effect = clip
        api.CreateCompatibleDC.return_value = 31
        api.CreateDIBSection.side_effect = bitmap
        api.SelectObject.return_value = 33
        api.BitBlt.return_value = True
        api.GdiFlush.return_value = True
        with patch.object(wc.sys, "platform", "win32"), patch.object(wc, "_Win32", return_value=api):
            self.game = wc.GameWindow()
        self.token = wc.Window(71, 19, -1920, 30, 1920, 1080)

    def test_clients_and_dpi(self):
        for self.exe in ("PathOfExile2.exe", "PathOfExileSteam.exe", "PathOfExile_x64.exe",
                         "PathOfExile2_x64Steam.exe", "PathOfExile2Epic.exe", "PATHOFEXILE_EGS.EXE"):
            self.assertEqual(self.game.active(), self.token)
            self.api.OpenProcess.assert_called_with(0x1000, False, 19)
            self.api.CloseHandle.assert_called_with(20)
            self.api.SetThreadDpiAwarenessContext.assert_called_with(901)
        self.api.SetThreadDpiAwarenessContext.side_effect = [0, 0]
        self.assertIsNone(self.game.active())

    def test_unrelated_clients_and_unavailable_process(self):
        for self.title, self.exe in (("Path of Exile", "PathOfExile.exe"),
                                    ("Path of Exile 2", "fakePathOfExile2.exe"),
                                    ("Path of Exile 2 - Google Chrome", "chrome.exe"),
                                    ("Path of Exile 2", "PathOfExile2.exe.bak")):
            self.assertIsNone(self.game.active())
        self.title, self.exe = "Path of Exile 2", "PathOfExile2.exe"
        self.api.OpenProcess.return_value = None
        self.assertIsNone(self.game.active())
        self.api.GetDC.assert_not_called()

    def test_f8_ignores_toggle_and_background(self):
        self.api.GetAsyncKeyState.return_value = 1
        self.assertFalse(self.game.f8_down())
        self.api.GetAsyncKeyState.return_value = -32768
        self.assertTrue(self.game.f8_down())
        self.api.IsIconic.return_value = True
        self.assertFalse(self.game.f8_down())
        self.api.GetForegroundWindow.return_value = None
        self.assertFalse(self.game.f8_down())
        self.assertEqual(self.api.GetAsyncKeyState.call_args_list, [call(0x77)] * 4)
        self.api.GetDC.assert_not_called()

    def test_capture_is_client_relative_and_releases_handles(self):
        image = self.game.grab(self.token, (51, 72, 81, 92))
        self.assertEqual(image.size, (30, 20))
        self.assertEqual(image.getpixel((0, 0)), (9, 8, 7))
        self.api.GetDC.assert_called_once_with(None)
        self.api.BitBlt.assert_called_once_with(31, 0, 0, 30, 20, 30, -1869, 102, 0x40CC0020)
        self.api.SelectObject.assert_called_with(31, 33)
        self.api.DeleteObject.assert_called_once_with(32)
        self.api.DeleteDC.assert_called_once_with(31)
        self.api.ReleaseDC.assert_called_once_with(None, 30)
        self.api.SetThreadDpiAwarenessContext.assert_called_with(901)
        self.assertEqual(self.game.grab(self.token).size, (1920, 1080))

    def test_invalid_regions_changed_window_or_offscreen(self):
        for box in ((-1, 0, 100, 100), (0, 0, 1921, 1080), (0, 2, 1, 2),
                    (0, 0, 1.2, 2), (0, 0, 1), ()):
            with self.assertRaises(wc.CaptureError):
                self.game.grab(self.token, box)
        with self.assertRaises(wc.CaptureError):
            self.game.grab(replace(self.token, left=12))
        self.api.MonitorFromPoint.return_value = 0
        with self.assertRaises(wc.CaptureError):
            self.game.grab(self.token)
        self.api.GetDC.assert_not_called()

    def test_focus_changes_while_grabbing(self):
        self.api.GetForegroundWindow.side_effect = [71, 71, 71, 71, 0]
        with self.assertRaises(wc.CaptureError):
            self.game.grab(self.token, (0, 0, 100, 100))
        self.api.ReleaseDC.assert_called_once_with(None, 30)

    def test_no_retry_for_black_or_occluded_display(self):
        self.pixel = bytes(4)
        with self.assertRaises(wc.CaptureError):
            self.game.grab(self.token, (51, 72, 81, 92))
        self.api.WindowFromPoint.return_value = 84
        with self.assertRaises(wc.CaptureError):
            self.game.grab(self.token, (51, 72, 81, 92))
        self.api.GetDC.assert_called_once_with(None)
        self.api.BitBlt.assert_called_once_with(31, 0, 0, 30, 20, 30, -1869, 102, 0x40CC0020)

    def test_navigation_only_checks_arrows_and_left_button(self):
        for key in (0x25, 0x27):
            self.api.GetAsyncKeyState.side_effect = lambda vk: -32768 if vk == key else 0
            self.assertTrue(self.game.nav_down())
            self.api.IsIconic.return_value = True
            self.assertFalse(self.game.nav_down())
            self.api.IsIconic.return_value = False
            self.assertFalse(self.game.nav_down(), "A held key cannot re-trigger on refocus")
            self.api.GetAsyncKeyState.side_effect = lambda vk: 0
            self.assertFalse(self.game.nav_down())
        self.assertEqual({c.args[0] for c in self.api.GetAsyncKeyState.call_args_list}, {0x25, 0x27, 1})
        self.api.GetCursorPos.assert_not_called()
        self.api.GetDC.assert_not_called()

    def test_tab_click_uses_scaled_client_area_at_press_only(self):
        # 1080p window on the secondary monitor. Selector x 0..660, y 90..159.
        def position(ref):
            ref._obj.x, ref._obj.y = self.token.left + x, self.token.top + y
            return True

        self.api.GetCursorPos.side_effect = position
        self.api.GetAsyncKeyState.side_effect = lambda vk: -32768 if vk == 1 and held else 0
        positions = ((-1, 100, False), (100, 89, False), (50, 160, False),
                     (661, 140, False), (200, 125, True), (660, 159, True),
                     # Inner Fragments button in a one- or two-row stash.
                     (100, 160, wc.FRAGMENT_BUTTON), (163, 197, wc.FRAGMENT_BUTTON),
                     # Inner button positions overlap across tab types.
                     (200, 197, wc.FRAGMENT_BUTTON | wc.CATALYST_BUTTON | {"runes"}),
                     (260, 160, wc.CATALYST_BUTTON | {"kalguuran"}),
                     (320, 197, wc.CATALYST_BUTTON | {"soulcores"}),
                     (338, 197, frozenset({"soulcores"})), (163, 216, False),
                     (260, 216, frozenset({"kalguuran"})), (260, 221, False))
        for x, y, valid in positions:
            held = False
            self.assertFalse(self.game.nav_down())
            held = True
            self.assertEqual(self.game.nav_down(), valid)
            x, y = 110, 125
            self.assertEqual(self.game.nav_down(), valid, "Dragging into a tab cannot trigger a scan")
        self.assertEqual(self.api.GetCursorPos.call_count, len(positions))
        self.api.GetDC.assert_not_called()

    def test_socket_page_buttons_with_one_or_two_rows_of_stash_labels(self):
        def position(ref):
            ref._obj.x = token.left + round(x * scale)
            ref._obj.y = token.top + round(y * scale)
            return True

        self.api.GetCursorPos.side_effect = position
        pages = ((278, "runes"), (361, "kalguuran"), (445, "soulcores"),
                 (527, "idols"), (610, "ancient"))
        for height in (720, 1080, 1440, 1600, 2160):
            token = replace(self.token, width=height*2, height=height)
            scale = height / 1440
            for x, page in pages:
                # With a single row, the top overlaps the general tab strip.
                for y in (211, 228, 258, 291):
                    with self.subTest(height=height, page=page, y=y):
                        gesture = wc._tab_click(self.api, token)
                        if y == 211:
                            self.assertIs(gesture, True)
                        else:
                            self.assertIsInstance(gesture, frozenset)
                            self.assertEqual(gesture - {"fragments", "breach"}, {page})
            for x, y in ((650, 258), (742, 233)):
                self.assertEqual(wc._tab_click(self.api, token), {'gems'})
            for x, y in ((485, 258), (568, 258), (850, 258), (527, 298)):
                self.assertFalse(wc._tab_click(self.api, token))
        self.api.GetDC.assert_not_called()

    def test_press_in_an_overlay_does_not_count_as_a_tab_click(self):
        def position(ref):
            ref._obj.x, ref._obj.y = self.token.left + 300, self.token.top + 100
            return True
        self.api.GetCursorPos.side_effect = position
        self.api.GetAsyncKeyState.side_effect = lambda vk: -32768 if vk == 1 else 0
        self.api.WindowFromPoint.return_value = 100
        self.assertFalse(self.game.nav_down())
        self.api.WindowFromPoint.return_value = 71
        self.assertFalse(self.game.nav_down())
        self.api.GetDC.assert_not_called()

    def test_display_region_rejected_if_covered_during_read(self):
        self.api.WindowFromPoint.side_effect = [71]*9 + [84]
        with patch.object(wc, "_read_client") as read:
            with self.assertRaises(wc.CaptureError):
                self.game.grab(self.token, (51, 72, 81, 92))
            read.return_value.close.assert_called_once()

    def test_clipped_or_black_frames_and_failed_copy(self):
        with patch.object(self.api, "GetClipBox", return_value=3):  # complex clipping region
            with self.assertRaises(wc.CaptureError):
                self.game.grab(self.token)
        self.api.BitBlt.assert_not_called()
        self.api.BitBlt.return_value = False
        with self.assertRaises(wc.CaptureError):
            self.game.grab(self.token, (1, 1, 4, 4))
        self.api.BitBlt.return_value = True
        self.pixel = bytes(4)
        with self.assertRaises(wc.CaptureError):
            self.game.grab(self.token, (1, 1, 4, 4))
        self.assertEqual(self.api.DeleteObject.call_count, 2)
        self.assertEqual(self.api.ReleaseDC.call_count, 3)

    def test_unavailable_platform(self):
        with patch.object(wc.sys, "platform", "linux"):
            game = wc.GameWindow()
        self.assertFalse(game.available)
        self.assertIsNone(game.active())
        self.assertFalse(game.f8_down())
        self.assertFalse(game.nav_down())
        with self.assertRaises(wc.CaptureError):
            game.grab(self.token)


@unittest.skipUnless(wc.sys.platform == "win32", "Native Windows GDI test")
class MemoryBitmapTests(unittest.TestCase):
    def test_native_copy_of_synthetic_bitmap(self):
        # A memory DC with a generated colour pattern exercises the ctypes
        # signatures without accessing any screen, window or keyboard state.
        api = wc._Win32()
        dc = api.CreateCompatibleDC(None)
        self.assertTrue(dc)
        self.addCleanup(api.DeleteDC, dc)
        ptr = ct.c_void_p()
        header = struct.pack("<IiiHHIIiiII", 40, 100, -80, 1, 32, 0, 0, 0, 0, 0, 0)
        bitmap = api.CreateDIBSection(dc, header, 0, ct.byref(ptr), None, 0)
        self.assertTrue(bitmap)
        self.addCleanup(api.DeleteObject, bitmap)
        old = api.SelectObject(dc, bitmap)
        self.assertTrue(old)
        self.addCleanup(api.SelectObject, dc, old)
        ct.memmove(ptr, bytes([1, 2, 3, 0])*8000, 32000)
        ct.memmove(ptr.value + 4*(30*100 + 10), bytes([91, 45, 2, 0]), 4)
        api.GetDC = lambda _: dc
        api.ReleaseDC = lambda hwnd, source: 1
        result = wc._read_client(api, -99, 10, 30, 25, 55)
        self.assertEqual(result.size, (15, 25))
        self.assertEqual(result.getpixel((0, 0)), (2, 45, 91))
        self.assertEqual(result.getpixel((1, 1)), (3, 2, 1))
