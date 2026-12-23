"""Foreground-only PoE 2 panel capture on X11, including XWayland. No hooks or input injection."""
import ctypes as ct
from ctypes.util import find_library
import os
import re

from PIL import Image

from .win_capture import _CAPTURE_FAILED, _CLIENTS, _WINDOW_CHANGED, CaptureError, Window
from .win_capture import GameWindow as _GameWindow


_F8 = 0xFFC5  # XK_F8
_EXE = re.compile(rb"(?:^|[\\/\0])(pathofexile\w*\.exe)(?=[\0 ]|$)", re.I)


class _XImage(ct.Structure):
    _fields_ = [("width", ct.c_int), ("height", ct.c_int), ("xoffset", ct.c_int), ("format", ct.c_int),
                ("data", ct.c_void_p), ("byte_order", ct.c_int), ("bitmap_unit", ct.c_int),
                ("bitmap_bit_order", ct.c_int), ("bitmap_pad", ct.c_int), ("depth", ct.c_int),
                ("bytes_per_line", ct.c_int), ("bits_per_pixel", ct.c_int),
                ("red_mask", ct.c_ulong), ("green_mask", ct.c_ulong), ("blue_mask", ct.c_ulong),
                ("obdata", ct.c_void_p), ("create_image", ct.c_void_p),
                ("destroy_image", ct.CFUNCTYPE(ct.c_int, ct.c_void_p))]


class _X11:
    """Load Xlib only when a game capture adapter is requested."""
    def __init__(self):
        lib = ct.CDLL(find_library("X11") or "libX11.so.6")
        display, window, ref = ct.c_void_p, ct.c_ulong, ct.POINTER

        def bind(name, result, *args):
            func = getattr(lib, name)
            func.restype, func.argtypes = result, args
            setattr(self, name, func)

        bind("XInitThreads", ct.c_int)
        bind("XSetErrorHandler", ct.c_void_p, ct.c_void_p)
        bind("XOpenDisplay", display, ct.c_char_p)
        bind("XDefaultRootWindow", window, display)
        bind("XInternAtom", ct.c_ulong, display, ct.c_char_p, ct.c_int)
        bind("XGetWindowProperty", ct.c_int, display, window, ct.c_ulong, ct.c_long, ct.c_long, ct.c_int,
             ct.c_ulong, ref(ct.c_ulong), ref(ct.c_int), ref(ct.c_ulong), ref(ct.c_ulong), ref(ct.c_void_p))
        bind("XFree", ct.c_int, ct.c_void_p)
        bind("XGetGeometry", ct.c_int, display, window, ref(window), ref(ct.c_int), ref(ct.c_int),
             ref(ct.c_uint), ref(ct.c_uint), ref(ct.c_uint), ref(ct.c_uint))
        bind("XTranslateCoordinates", ct.c_int, display, window, window, ct.c_int, ct.c_int,
             ref(ct.c_int), ref(ct.c_int), ref(window))
        bind("XKeysymToKeycode", ct.c_ubyte, display, ct.c_ulong)
        bind("XQueryKeymap", ct.c_int, display, ct.c_char * 32)
        bind("XGetImage", ref(_XImage), display, window, ct.c_int, ct.c_int, ct.c_uint, ct.c_uint,
             ct.c_ulong, ct.c_int)
        self.XInitThreads()
        # Xlib's default handler ends the process when a window closes mid-request.
        self._quiet = ct.CFUNCTYPE(ct.c_int, ct.c_void_p, ct.c_void_p)(lambda display, event: 0)
        self.XSetErrorHandler(self._quiet)
        self.display = self.XOpenDisplay(None)
        if not self.display:
            raise OSError("No X display.")
        self.root = self.XDefaultRootWindow(self.display)
        self._f8 = self.XKeysymToKeycode(self.display, _F8)
        self._atoms = {name: self.XInternAtom(self.display, name.encode(), False)
                       for name in ("_NET_ACTIVE_WINDOW", "_NET_WM_NAME", "WM_NAME", "_NET_WM_PID")}

    def _property(self, window, name):
        kind, size, count, rest, data = ct.c_ulong(), ct.c_int(), ct.c_ulong(), ct.c_ulong(), ct.c_void_p()
        if self.XGetWindowProperty(self.display, window, self._atoms[name], 0, 256, False, 0,
                                   ct.byref(kind), ct.byref(size), ct.byref(count), ct.byref(rest),
                                   ct.byref(data)) or not data.value:
            return None
        try:
            if size.value == 32:  # Xlib returns 32-bit items as C longs.
                return ct.cast(data, ct.POINTER(ct.c_ulong))[:count.value]
            return ct.string_at(data, count.value) if size.value == 8 else None
        finally:
            self.XFree(data)

    def _number(self, window, name):
        value = self._property(window, name)
        return value[0] if isinstance(value, list) and value else 0

    def focused(self):
        return self._number(self.root, "_NET_ACTIVE_WINDOW")

    def title(self, window):
        for name, encoding in (("_NET_WM_NAME", "utf-8"), ("WM_NAME", "latin-1")):
            value = self._property(window, name)
            if isinstance(value, bytes):
                return value.decode(encoding, "replace")
        return ""

    def pid(self, window):
        return self._number(window, "_NET_WM_PID")

    def geometry(self, window):
        """Client area as left, top, width and height in root window pixels."""
        root, child = ct.c_ulong(), ct.c_ulong()
        x, y, left, top = ct.c_int(), ct.c_int(), ct.c_int(), ct.c_int()
        width, height, border, depth = ct.c_uint(), ct.c_uint(), ct.c_uint(), ct.c_uint()
        if (not self.XGetGeometry(self.display, window, ct.byref(root), ct.byref(x), ct.byref(y),
                                  ct.byref(width), ct.byref(height), ct.byref(border), ct.byref(depth))
                or not self.XTranslateCoordinates(self.display, window, self.root, 0, 0,
                                                  ct.byref(left), ct.byref(top), ct.byref(child))):
            return None
        return left.value, top.value, width.value, height.value

    def key_down(self):
        keys = (ct.c_char * 32)()
        self.XQueryKeymap(self.display, keys)
        return bool(self._f8 and keys.raw[self._f8 >> 3] & 1 << (self._f8 & 7))

    def image(self, window, box):
        """Copy the window's own pixels, or None if any part is off screen or unreadable."""
        left, top, right, bottom = box
        width, height = right - left, bottom - top
        shot = self.XGetImage(self.display, window, left, top, width, height, ct.c_ulong(-1).value, 2)
        if not shot:
            return None
        raw = shot.contents
        try:
            if raw.bits_per_pixel != 32 or raw.byte_order or raw.red_mask != 0xFF0000:
                return None
            return Image.frombytes("RGB", (width, height), ct.string_at(raw.data, raw.bytes_per_line * height),
                                   "raw", "BGRX", raw.bytes_per_line)
        finally:
            raw.destroy_image(shot)


def _is_client(pid):
    # Proton runs the Windows client as an ordinary process named after its .exe.
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as file:
            match = _EXE.search(file.read(4096))
    except OSError:
        return False
    return bool(match) and match[1].decode("ascii").casefold() in _CLIENTS


def _active(api):
    # Require both the second game's title and an allowlisted client, never a browser title.
    window = api.focused()
    if not window:
        return None
    name = api.title(window).casefold().strip()
    if name != "path of exile 2" and not name.startswith("path of exile 2 "):
        return None
    pid = api.pid(window)
    shape = api.geometry(window) if pid and _is_client(pid) else None
    if not shape:
        return None
    left, top, width, height = shape
    if not 480 <= height <= width <= 10_000 or width * height > 40_000_000:
        return None
    return Window(window, pid, left, top, width, height) if api.focused() == window else None


class GameWindow(_GameWindow):
    def __init__(self):
        super().__init__()
        if self._api is None and os.environ.get("DISPLAY"):
            try:
                self._api = _X11()
            except (AttributeError, OSError):
                pass

    def active(self):
        return _active(self._api) if self.available else None

    def _pressed(self):
        return self._api.key_down()

    def grab(self, token, box=None):
        """Return the requested client area only if this exact window stayed active."""
        box = self._checked(token, box)
        if _active(self._api) != token:
            raise CaptureError(_WINDOW_CHANGED)
        # ponytail: reads the window itself and trusts the compositor to keep it whole. Without
        # one, an overlay above the game is copied too. Add a stacking check if that matters.
        image = self._api.image(token.hwnd, box)
        if image is None or image.getbbox() is None:
            if image is not None:
                image.close()
            raise CaptureError(_CAPTURE_FAILED)
        if _active(self._api) != token:
            image.close()
            raise CaptureError(_WINDOW_CHANGED)
        return image
