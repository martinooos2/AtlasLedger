"""Foreground-only PoE 2 panel capture. No hooks or input injection."""
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import PureWindowsPath
import struct
import sys

from PIL import Image

from .panels import RUNE_PAGES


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
_F8, _LEFT, _RIGHT, _LBUTTON = 0x77, 0x25, 0x27, 0x01
FRAGMENT_BUTTON = frozenset({"fragments"})
CATALYST_BUTTON = frozenset({"breach"})
_SOCKET_BUTTONS = tuple(zip((244, 327, 410, 492, 575), RUNE_PAGES, strict=True))
_SRCCOPY = 0x00CC0020
_CAPTUREBLT = 0x40000000
_QUERY_LIMITED_INFORMATION = 0x1000
_CAPTURE_FAILED = "Could not read the PoE 2 window. Try windowed or borderless mode."
_WINDOW_CHANGED = "Bring the full PoE 2 window to the foreground and try again."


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
        bind(user, "GetCursorPos", wt.BOOL, wt.LPPOINT)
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
    try:
        clip = wt.RECT()
        if (api.GetClipBox(source, ct.byref(clip)) != 2  # SIMPLEREGION
                or clip.left > left or clip.top > top or clip.right < right or clip.bottom < bottom):
            raise CaptureError(_WINDOW_CHANGED)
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

    if not visible() or _active(api) != token:
        raise CaptureError(_WINDOW_CHANGED)
    image = _read_client(api, None, x, y, right, bottom)
    if not visible():
        image.close()
        raise CaptureError(_WINDOW_CHANGED)
    return image


def _tab_click(api, token):
    """Called once at physical button down, never as the cursor moves."""
    cursor = wt.POINT()
    if not api.GetCursorPos(ct.byref(cursor)) or api.WindowFromPoint(cursor) != token.hwnd:
        return False
    scale = token.height / 1440
    x, y = cursor.x - token.left, cursor.y - token.top
    if 0 <= x <= round(880 * scale) and round(120 * scale) <= y <= round(212 * scale):
        return True
    # One row of stash labels shifts inner buttons up by 47px. The two
    # possible ranges overlap both each other and the ordinary strip.
    # LiveCapture checks the settled page before allowing any item read.
    if not round(212 * scale) < y <= round(293 * scale):
        return False
    candidates = frozenset()
    # GEM's Uncut filter can restore a full reading after a category filter.
    if round(649 * scale) <= x <= round(839 * scale) and y <= round(283 * scale):
        candidates |= {"gems"}
    if y <= round(287 * scale):
        if round(111 * scale) <= x <= round(325 * scale):
            candidates |= FRAGMENT_BUTTON
        if round(225 * scale) <= x <= round(438 * scale):
            candidates |= CATALYST_BUTTON
    for left, kind in _SOCKET_BUTTONS:
        if round(left * scale) <= x <= round((left + 69) * scale):
            candidates |= {kind}
            break
    return candidates or False


class GameWindow:
    def __init__(self):
        self._api = None
        self._pressed = {}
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

    def _down(self, keys):
        if not self.available:
            return False
        down = [key for key in keys if self._api.GetAsyncKeyState(key) & 0x8000]
        for key in keys:
            if key not in down:
                self._pressed.pop(key, None)
        if not down:
            return False
        # Latch the original target through release. Regaining focus or
        # dragging into the selector cannot turn a held input into a new tap.
        try:
            with _physical_pixels(self._api):
                token = _active(self._api)
                for key in down:
                    if key not in self._pressed:
                        gesture = token and (key != _LBUTTON or _tab_click(self._api, token))
                        self._pressed[key] = (token, gesture) if gesture else None
                    elif self._pressed[key] and self._pressed[key][0] != token:
                        self._pressed[key] = None
                return next((self._pressed[k][1] for k in down if self._pressed[k]), False)
        except (CaptureError, OSError):
            for key in down:
                self._pressed[key] = None
            return False

    def f8_down(self):
        return self._down((_F8,))

    def nav_down(self):
        """Return a latched arrow/tab gesture or candidate inner page layouts."""
        return self._down((_LEFT, _RIGHT, _LBUTTON))

    def grab(self, token, box=None):
        """Return the requested client area only if this exact window stayed active."""
        if not self.available or not isinstance(token, Window):
            raise CaptureError(_WINDOW_CHANGED)
        if box is None:
            box = (0, 0, token.width, token.height)
        if (not isinstance(box, (tuple, list)) or len(box) != 4
                or not all(type(v) is int for v in box)
                or not 0 <= box[0] < box[2] <= token.width
                or not 0 <= box[1] < box[3] <= token.height):
            raise CaptureError("The requested scan is outside the game window.")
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
