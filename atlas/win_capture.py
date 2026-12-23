"""Foreground-only PoE 2 panel capture. No hooks or input injection."""
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import PureWindowsPath
import struct
import sys

from PIL import Image


class CaptureError(RuntimeError):
    """The game window could not be captured safely."""


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    left: int
    top: int
    width: int
    height: int


_CLIENTS = {
    f"pathofexile{version}{arch}{platform}.exe"
    for version in ("2", "")
    for arch in ("", "_x64")
    for platform in ("", "steam", "_steam", "epic", "_epic", "egs", "_egs")
}
_F8 = 0x77
_SRCCOPY = 0x00CC0020
_CAPTUREBLT = 0x40000000
_QUERY_LIMITED_INFORMATION = 0x1000
_CAPTURE_FAILED = "Could not read the PoE 2 window. Try windowed or borderless mode."
_WINDOW_CHANGED = "PoE 2 moved or lost focus. Click back into the game and try again."
_WINDOW_COVERED = "Another window may be covering PoE 2. Move it or hide overlays and try again."
_WINDOW_CLIPPED = "Windows could not show the full scan area. Keep PoE 2 on one monitor and try again."


class _Win32:
    """Load Windows libraries only when a game capture adapter is requested."""
    def __init__(self):
        user = ct.WinDLL("user32")
        kernel = ct.WinDLL("kernel32")
        gdi = ct.WinDLL("gdi32")

        def bind(lib, name, result, *args):
            func = getattr(lib, name)
            func.restype, func.argtypes = result, args
            setattr(self, name, func)

        bind(user, "GetForegroundWindow", wt.HWND)
        bind(user, "WindowFromPoint", wt.HWND, wt.POINT)
        bind(user, "IsWindowVisible", wt.BOOL, wt.HWND)
        bind(user, "IsIconic", wt.BOOL, wt.HWND)
        bind(user, "GetWindowTextW", ct.c_int, wt.HWND, wt.LPWSTR, ct.c_int)
        bind(user, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, wt.LPDWORD)
        bind(user, "GetClientRect", wt.BOOL, wt.HWND, wt.LPRECT)
        bind(user, "ClientToScreen", wt.BOOL, wt.HWND, wt.LPPOINT)
        bind(user, "MonitorFromPoint", wt.HMONITOR, wt.POINT, wt.DWORD)
        bind(user, "SetThreadDpiAwarenessContext", wt.HANDLE, wt.HANDLE)
        bind(user, "GetAsyncKeyState", wt.SHORT, ct.c_int)
        bind(user, "GetDC", wt.HDC, wt.HWND)
        bind(user, "ReleaseDC", ct.c_int, wt.HWND, wt.HDC)
        bind(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        bind(kernel, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, wt.LPDWORD)
        bind(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
        bind(gdi, "GetClipBox", ct.c_int, wt.HDC, wt.LPRECT)
        bind(gdi, "SaveDC", ct.c_int, wt.HDC)
        bind(gdi, "RestoreDC", wt.BOOL, wt.HDC, ct.c_int)
        bind(gdi, "IntersectClipRect", ct.c_int, wt.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int)
        bind(gdi, "CreateCompatibleDC", wt.HDC, wt.HDC)
        bind(gdi, "CreateDIBSection", wt.HBITMAP, wt.HDC, ct.c_void_p, wt.UINT,
             ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD)
        bind(gdi, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
        bind(gdi, "BitBlt", wt.BOOL, wt.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
             wt.HDC, ct.c_int, ct.c_int, wt.DWORD)
        bind(gdi, "GdiFlush", wt.BOOL)
        bind(gdi, "DeleteObject", wt.BOOL, wt.HGDIOBJ)
        bind(gdi, "DeleteDC", wt.BOOL, wt.HDC)


@contextmanager
def _physical_pixels(api):
    # Per-monitor v2, falling back to v1 on older Windows 10 builds.
    old = api.SetThreadDpiAwarenessContext(-4) or api.SetThreadDpiAwarenessContext(-3)
    if not old:
        raise CaptureError("Could not determine physical game window coordinates.")
    try:
        yield
    finally:
        api.SetThreadDpiAwarenessContext(old)


def _game_pid(api, hwnd):
    # Some launchers share client filenames with PoE 1. Require both the
    # second game's title and an allowlisted client, never a browser title.
    title = ct.create_unicode_buffer(256)
    if not api.GetWindowTextW(hwnd, title, len(title)):
        return None
    name = title.value.casefold().strip()
    if name != "path of exile 2" and not name.startswith("path of exile 2 "):
        return None
    pid = wt.DWORD()
    if not api.GetWindowThreadProcessId(hwnd, ct.byref(pid)):
        return None
    process = api.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not process:
        return None
    try:
        path = ct.create_unicode_buffer(1024)
        if api.QueryFullProcessImageNameW(process, 0, path, ct.byref(wt.DWORD(len(path)))):
            if PureWindowsPath(path.value).name.casefold() in _CLIENTS:
                return pid.value
    finally:
        api.CloseHandle(process)
    return None


def _active(api):
    hwnd = api.GetForegroundWindow()
    if not hwnd or api.IsIconic(hwnd) or not api.IsWindowVisible(hwnd):
        return None
    pid = _game_pid(api, hwnd)
    if not pid:
        return None
    rect, origin = wt.RECT(), wt.POINT()
    if not api.GetClientRect(hwnd, ct.byref(rect)) or not api.ClientToScreen(hwnd, ct.byref(origin)):
        return None
    width, height = rect.right, rect.bottom
    if not 480 <= height <= width <= 10_000 or width * height > 40_000_000:
        return None
    # Negative virtual screen coordinates are valid on secondary monitors.
    for x in (origin.x, origin.x + width - 1):
        for y in (origin.y, origin.y + height - 1):
            if not api.MonitorFromPoint(wt.POINT(x, y), 0):
                return None
    if api.GetForegroundWindow() == hwnd:
        return Window(hwnd, pid, origin.x, origin.y, width, height)
    return None


def _read_client(api, hwnd, left, top, right, bottom):
    # Copy only the requested rectangle, in client or physical coordinates.
    source = api.GetDC(hwnd)
    if not source:
        raise CaptureError(_CAPTURE_FAILED)
    target = bitmap = old = None
    saved = 0
    try:
        clip = wt.RECT()
        region = api.GetClipBox(source, ct.byref(clip))
        if region == 3 and hwnd is None:  # COMPLEXREGION
            # Offset monitors can make the desktop nonrectangular. Intersect
            # with the requested pixels, then verify the entire visible box.
            saved = api.SaveDC(source)
            if not saved or api.IntersectClipRect(source, left, top, right, bottom) not in (2, 3):
                raise CaptureError(_WINDOW_CLIPPED)
            region = api.GetClipBox(source, ct.byref(clip))
            if (clip.left, clip.top, clip.right, clip.bottom) != (left, top, right, bottom):
                raise CaptureError(_WINDOW_CLIPPED)
        if (region != 2  # SIMPLEREGION
                or clip.left > left or clip.top > top or clip.right < right or clip.bottom < bottom):
            raise CaptureError(_WINDOW_CLIPPED)
        target = api.CreateCompatibleDC(source)
        if not target:
            raise CaptureError(_CAPTURE_FAILED)
        width, height = right - left, bottom - top
        # BITMAPINFOHEADER, top-down 32-bit BI_RGB with no palette.
        info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = ct.c_void_p()
        bitmap = api.CreateDIBSection(source, info, 0, ct.byref(pixels), None, 0)
        if not bitmap or not pixels.value:
            raise CaptureError(_CAPTURE_FAILED)
        old = api.SelectObject(target, bitmap)
        operation = _SRCCOPY if hwnd else _SRCCOPY | _CAPTUREBLT
        if not old or not api.BitBlt(target, 0, 0, width, height, source, left, top, operation):
            raise CaptureError(_CAPTURE_FAILED)
        if not api.GdiFlush():
            raise CaptureError(_CAPTURE_FAILED)
        return Image.frombytes("RGB", (width, height), ct.string_at(pixels, width * height * 4),
                               "raw", "BGRX")
    finally:
        if old:
            api.SelectObject(target, old)
        if bitmap:
            api.DeleteObject(bitmap)
        if target:
            api.DeleteDC(target)
        if saved:
            api.RestoreDC(source, saved)
        api.ReleaseDC(hwnd, source)


def _display_region(api, token, box):
    """Verify game visibility around a single copy from the composed display."""
    x, y, right, bottom = box
    x, right = x + token.left, right + token.left
    y, bottom = y + token.top, bottom + token.top

    def visible():
        return all(api.WindowFromPoint(wt.POINT(i, j)) == token.hwnd
                   for i in (x, (x + right) // 2, right - 1)
                   for j in (y, (y + bottom) // 2, bottom - 1))

    if _active(api) != token:
        raise CaptureError(_WINDOW_CHANGED)
    if not visible():
        raise CaptureError(_WINDOW_COVERED)
    image = _read_client(api, None, x, y, right, bottom)
    if not visible():
        image.close()
        raise CaptureError(_WINDOW_CHANGED if _active(api) != token else _WINDOW_COVERED)
    return image


class GameWindow:
    def __init__(self):
        self._api = None
        self._f8_held = False
        self._f8_window = None
        if sys.platform == "win32":
            try:
                self._api = _Win32()
            except (AttributeError, OSError):
                pass

    @property
    def available(self):
        return self._api is not None

    def active(self):
        if self.available:
            try:
                with _physical_pixels(self._api):
                    return _active(self._api)
            except (CaptureError, OSError):
                pass
        return None

    def _pressed(self):
        return bool(self._api.GetAsyncKeyState(_F8) & 0x8000)

    def f8_down(self):
        """Latch the focused game on press. Refocusing while held is not a new press."""
        if not self.available or not self._pressed():
            self._f8_held = False
            self._f8_window = None
            return False
        token = self.active()
        if not self._f8_held:
            self._f8_held = True
            self._f8_window = token
        elif self._f8_window != token:
            self._f8_window = None
        return self._f8_window is not None

    def _checked(self, token, box):
        if not self.available or not isinstance(token, Window):
            raise CaptureError(_WINDOW_CHANGED)
        if box is None:
            box = (0, 0, token.width, token.height)
        if (not isinstance(box, (tuple, list)) or len(box) != 4
                or not all(type(v) is int for v in box)
                or not 0 <= box[0] < box[2] <= token.width
                or not 0 <= box[1] < box[3] <= token.height):
            raise CaptureError("The requested scan is outside the game window.")
        return box

    def grab(self, token, box=None):
        """Return the requested client area only if this exact window stayed active."""
        box = self._checked(token, box)
        try:
            with _physical_pixels(self._api):
                if _active(self._api) != token:
                    raise CaptureError(_WINDOW_CHANGED)
                image = _display_region(self._api, token, box)
                if image.getbbox() is None:
                    image.close()
                    raise CaptureError(_CAPTURE_FAILED)
                if _active(self._api) != token:
                    image.close()
                    raise CaptureError(_WINDOW_CHANGED)
                return image
        except OSError as exc:
            raise CaptureError(_CAPTURE_FAILED) from exc
