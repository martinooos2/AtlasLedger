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
        api.SaveDC.return_value = 1
        api.IntersectClipRect.return_value = 3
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
        with self.assertRaisesRegex(wc.CaptureError, "lost focus"):
            self.game.grab(self.token, (0, 0, 100, 100))
        self.api.ReleaseDC.assert_called_once_with(None, 30)

    def test_no_retry_for_black_or_occluded_display(self):
        self.pixel = bytes(4)
        with self.assertRaises(wc.CaptureError):
            self.game.grab(self.token, (51, 72, 81, 92))
        self.api.WindowFromPoint.return_value = 84
        with self.assertRaisesRegex(wc.CaptureError, "overlays"):
            self.game.grab(self.token, (51, 72, 81, 92))
        self.api.GetDC.assert_called_once_with(None)
        self.api.BitBlt.assert_called_once_with(31, 0, 0, 30, 20, 30, -1869, 102, 0x40CC0020)

    def test_holding_f8_across_focus_changes_requires_a_new_press(self):
        self.api.GetAsyncKeyState.return_value = -32768
        self.assertTrue(self.game.f8_down())
        self.api.IsIconic.return_value = True
        self.assertFalse(self.game.f8_down())
        self.api.IsIconic.return_value = False
        self.assertFalse(self.game.f8_down())
        self.api.GetAsyncKeyState.return_value = 0
        self.assertFalse(self.game.f8_down())
        self.api.GetAsyncKeyState.return_value = -32768
        self.assertTrue(self.game.f8_down())

    def test_f8_pressed_in_background_cannot_trigger_on_focus(self):
        self.api.GetAsyncKeyState.return_value = -32768
        self.api.IsIconic.return_value = True
        self.assertFalse(self.game.f8_down())
        self.api.IsIconic.return_value = False
        self.assertFalse(self.game.f8_down())
        self.api.GetDC.assert_not_called()

    def test_tab_clicks_and_arrows_are_never_polled_for_scans(self):
        self.api.GetAsyncKeyState.side_effect = lambda key: -32768 if key in (0x25, 0x27, 1) else 0
        self.assertFalse(self.game.f8_down())
        self.api.GetAsyncKeyState.assert_called_once_with(0x77)
        self.api.GetCursorPos.assert_not_called()

    def test_display_region_rejected_if_covered_during_read(self):
        self.api.WindowFromPoint.side_effect = [71]*9 + [84]
        with patch.object(wc, "_read_client") as read:
            with self.assertRaisesRegex(wc.CaptureError, "overlays"):
                self.game.grab(self.token, (51, 72, 81, 92))
            read.return_value.close.assert_called_once()

    def test_offset_monitor_accepts_only_the_full_visible_scan_box(self):
        def clip(source, ref):
            if not self.api.IntersectClipRect.called:
                return 3
            ref._obj.left, ref._obj.top = -1920, 30
            ref._obj.right, ref._obj.bottom = -1252, 855
            return 2

        self.api.GetClipBox.side_effect = clip
        with self.game.grab(self.token, (0, 0, 668, 825)) as image:
            self.assertEqual(image.size, (668, 825))
        self.api.IntersectClipRect.assert_called_once_with(30, -1920, 30, -1252, 855)
        self.api.BitBlt.assert_called_once_with(31, 0, 0, 668, 825, 30, -1920, 30, 0x40CC0020)
        self.assertEqual(self.api.WindowFromPoint.call_count, 18)
        self.api.RestoreDC.assert_called_once_with(30, 1)
        self.api.ReleaseDC.assert_called_once_with(None, 30)

    def test_incomplete_or_failed_intersection_never_copies_pixels(self):
        for saved, result, region, left in ((0, 2, 2, -1920), (1, 0, 2, -1920), (1, 1, 2, -1920),
                                            (1, 3, 3, -1920), (1, 2, 2, -1919)):
            with self.subTest(saved=saved, result=result, region=region, left=left):
                self.api.reset_mock()
                self.api.SaveDC.return_value = saved
                self.api.IntersectClipRect.return_value = result

                def clip(source, ref):
                    ref._obj.left, ref._obj.top = left, 30
                    ref._obj.right, ref._obj.bottom = -1252, 855
                    return region if self.api.IntersectClipRect.called else 3

                self.api.GetClipBox.side_effect = clip
                with self.assertRaisesRegex(wc.CaptureError, "one monitor"):
                    self.game.grab(self.token, (0, 0, 668, 825))
                self.api.BitBlt.assert_not_called()
                self.assertEqual(self.api.RestoreDC.call_count, saved)
                self.api.ReleaseDC.assert_called_once_with(None, 30)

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

        # A hole elsewhere in the source is harmless, but a hole inside
        # the requested pixels must still fail, even with a full bounding box.
        exclude = ct.WinDLL("gdi32").ExcludeClipRect
        exclude.argtypes = [wc.wt.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int]
        self.assertEqual(exclude(dc, 50, 20, 60, 30), 3)
        with wc._read_client(api, None, 10, 30, 25, 55) as image:
            self.assertEqual(image.getpixel((0, 0)), (2, 45, 91))
        self.assertEqual(api.GetClipBox(dc, ct.byref(wc.wt.RECT())), 3)
        self.assertEqual(exclude(dc, 13, 36, 16, 40), 3)
        with self.assertRaisesRegex(wc.CaptureError, "one monitor"):
            wc._read_client(api, None, 10, 30, 25, 55)
