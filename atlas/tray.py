"""Windows notification icon and local dashboard controls."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import sys
from threading import Event, Lock


_NAME = "Atlas Ledger"
_WM_CLOSE, _WM_QUERYENDSESSION, _WM_ENDSESSION = 0x10, 0x11, 0x16
_WM_TRAY, _WM_LBUTTONUP, _WM_RBUTTONUP = 0x8001, 0x202, 0x205
_NIM_ADD, _NIM_MODIFY, _NIM_DELETE = 0, 1, 2
_OPEN, _TOGGLE, _EXIT = 1, 2, 3
_WNDPROC = getattr(ct, "WINFUNCTYPE", ct.CFUNCTYPE)(
    ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class _WindowClass(ct.Structure):
    _fields_ = [
        ("style", wt.UINT), ("proc", _WNDPROC), ("class_extra", ct.c_int),
        ("window_extra", ct.c_int), ("instance", wt.HINSTANCE), ("icon", wt.HICON),
        ("cursor", wt.HANDLE), ("background", wt.HBRUSH),
        ("menu_name", wt.LPCWSTR), ("class_name", wt.LPCWSTR),
    ]


class _IconData(ct.Structure):
    # NOTIFYICONDATAW through hBalloonIcon, including all unused fields.
    _fields_ = [
        ("size", wt.DWORD), ("hwnd", wt.HWND), ("id", wt.UINT),
        ("flags", wt.UINT), ("message", wt.UINT), ("icon", wt.HICON),
        ("tip", wt.WCHAR * 128), ("state", wt.DWORD), ("mask", wt.DWORD),
        ("info", wt.WCHAR * 256), ("version", wt.UINT), ("title", wt.WCHAR * 64),
        ("info_flags", wt.DWORD), ("guid", wt.DWORD * 4), ("balloon", wt.HICON),
    ]


class _Win32:
    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Atlas Ledger's tray requires Windows.")
        user = ct.WinDLL("user32")
        shell = ct.WinDLL("shell32")
        kernel = ct.WinDLL("kernel32")

        def bind(library, name, result, *args):
            function = getattr(library, name)
            function.restype, function.argtypes = result, args
            setattr(self, name, function)

        bind(kernel, "GetModuleHandleW", wt.HINSTANCE, wt.LPCWSTR)
        bind(shell, "Shell_NotifyIconW", wt.BOOL, wt.DWORD, ct.POINTER(_IconData))
        bind(shell, "ExtractIconExW", wt.UINT, wt.LPCWSTR, ct.c_int,
             ct.POINTER(wt.HICON), ct.POINTER(wt.HICON), wt.UINT)
        bind(user, "LoadImageW", wt.HANDLE, wt.HINSTANCE, wt.LPCWSTR, wt.UINT,
             ct.c_int, ct.c_int, wt.UINT)
        bind(user, "DestroyIcon", wt.BOOL, wt.HICON)
        bind(user, "RegisterWindowMessageW", wt.UINT, wt.LPCWSTR)
        bind(user, "RegisterClassW", wt.ATOM, ct.POINTER(_WindowClass))
        bind(user, "UnregisterClassW", wt.BOOL, wt.LPCWSTR, wt.HINSTANCE)
        bind(user, "CreateWindowExW", wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR,
             wt.DWORD, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
             wt.HWND, wt.HMENU, wt.HINSTANCE, ct.c_void_p)
        bind(user, "DestroyWindow", wt.BOOL, wt.HWND)
        bind(user, "DefWindowProcW", ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        bind(user, "GetMessageW", ct.c_int, ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
        bind(user, "TranslateMessage", wt.BOOL, ct.POINTER(wt.MSG))
        bind(user, "DispatchMessageW", ct.c_ssize_t, ct.POINTER(wt.MSG))
        bind(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        bind(user, "PostQuitMessage", None, ct.c_int)
        bind(user, "CreatePopupMenu", wt.HMENU)
        bind(user, "AppendMenuW", wt.BOOL, wt.HMENU, wt.UINT, ct.c_size_t, wt.LPCWSTR)
        bind(user, "GetCursorPos", wt.BOOL, wt.LPPOINT)
        bind(user, "SetForegroundWindow", wt.BOOL, wt.HWND)
        bind(user, "TrackPopupMenu", wt.UINT, wt.HMENU, wt.UINT, ct.c_int, ct.c_int,
             ct.c_int, wt.HWND, wt.LPRECT)
        bind(user, "DestroyMenu", wt.BOOL, wt.HMENU)


class TrayIcon:
    """Run on the application thread. A different thread may call close()."""

    def __init__(self, icon_path: Path, on_open, on_exit, on_toggle, auto_enabled):
        self.icon_path = Path(icon_path)
        self.on_open = on_open
        self.on_exit = on_exit
        self.on_toggle = on_toggle
        self.auto_enabled = auto_enabled
        self.ready = Event()
        self._lock = Lock()
        self._hwnd = None
        self._closing = False
        self._error = None
        self._data = None

    def close(self):
        """Request shutdown without destroying a window on the wrong thread."""
        with self._lock:
            self._closing = True
            if self._hwnd and not self._api.PostMessageW(self._hwnd, _WM_CLOSE, 0, 0):
                raise OSError("Could not close the Atlas Ledger tray.")

    def _load_icon(self):
        if self.icon_path.suffix.lower() == ".exe":
            handle = wt.HICON()
            if self._api.ExtractIconExW(str(self.icon_path), 0, None, ct.byref(handle), 1) == 1:
                return handle.value
            return None
        # IMAGE_ICON, LR_LOADFROMFILE | LR_DEFAULTSIZE
        return self._api.LoadImageW(None, str(self.icon_path), 1, 0, 0, 0x50)

    def _show(self):
        data = ct.byref(self._data)
        # Explorer can also emit TaskbarCreated on a display change when
        # the previous icon is still registered. Keep the same HWND and ID.
        if not (self._api.Shell_NotifyIconW(_NIM_ADD, data)
                or self._api.Shell_NotifyIconW(_NIM_MODIFY, data)):
            raise OSError("Windows could not display the Atlas Ledger tray icon.")

    def _menu(self, hwnd):
        api = self._api
        menu = api.CreatePopupMenu()
        if not menu:
            raise OSError("Could not create the Atlas Ledger menu.")
        try:
            entries = [(0, _OPEN, "Open Atlas Ledger"),
                       (8 if self.auto_enabled() else 0, _TOGGLE, "Auto-scan in hideout"),
                       (0x800, 0, None), (0, _EXIT, "Exit Atlas Ledger")]
            for flags, key, label in entries:
                if not api.AppendMenuW(menu, flags, key, label):
                    raise OSError("Could not add an Atlas Ledger menu item.")
            point = wt.POINT()
            if not api.GetCursorPos(ct.byref(point)):
                return 0
            api.SetForegroundWindow(hwnd)
            # TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON
            choice = api.TrackPopupMenu(menu, 0x182, point.x, point.y, 0, hwnd, None)
            api.PostMessageW(hwnd, 0, 0, 0)
            return choice
        finally:
            api.DestroyMenu(menu)

    def _dispatch(self, hwnd, msg, wparam, lparam):
        try:
            if msg == _WM_QUERYENDSESSION:
                return 1
            if msg == _WM_CLOSE or (msg == _WM_ENDSESSION and wparam):
                self._api.PostQuitMessage(0)
                return 0
            if msg == self._taskbar_created and self._data is not None:
                self._show()
                return 0
            if msg == _WM_TRAY and wparam == 1:
                if lparam == _WM_LBUTTONUP:
                    self.on_open()
                elif lparam == _WM_RBUTTONUP:
                    choice = self._menu(hwnd)
                    if choice == _OPEN:
                        self.on_open()
                    elif choice == _TOGGLE:
                        self.on_toggle()
                    elif choice == _EXIT:
                        self._api.PostQuitMessage(0)
                return 0
            return self._api.DefWindowProcW(hwnd, msg, wparam, lparam)
        except BaseException as exc:
            # ctypes cannot propagate exceptions across a window procedure.
            self._error = exc
            self._api.PostQuitMessage(1)
            return 0

    def run(self):
        """Block until exit. Startup and callback failures reach the caller."""
        api = self._api = _Win32()
        self._taskbar_created = api.RegisterWindowMessageW("TaskbarCreated")
        instance = api.GetModuleHandleW(None)
        klass = _WindowClass(proc=_WNDPROC(self._dispatch), instance=instance,
                             class_name=f"AtlasLedger.Tray.{id(self)}")
        if not self._taskbar_created or not instance or not api.RegisterClassW(ct.byref(klass)):
            raise OSError("Could not register the Atlas Ledger tray window.")
        icon = hwnd = None
        try:
            icon = self._load_icon()
            if not icon:
                raise OSError("Could not load the Atlas Ledger icon.")
            # A hidden top-level window receives Explorer's broadcast when
            # it restarts. A message-only window would miss that notification.
            hwnd = api.CreateWindowExW(0, klass.class_name, _NAME, 0, 0, 0, 0, 0,
                                       None, None, instance, None)
            if not hwnd:
                raise OSError("Could not create the Atlas Ledger tray window.")
            self._data = _IconData(size=ct.sizeof(_IconData), hwnd=hwnd, id=1, flags=7,
                                   message=_WM_TRAY, icon=icon, tip=_NAME)
            self._show()
            with self._lock:
                self._hwnd = hwnd
                self.ready.set()
                if self._closing:
                    return
            msg = wt.MSG()
            while True:
                result = api.GetMessageW(ct.byref(msg), None, 0, 0)
                if result == -1:
                    raise OSError("Windows could not read tray messages.")
                if not result:
                    break
                api.TranslateMessage(ct.byref(msg))
                api.DispatchMessageW(ct.byref(msg))
            if self._error is not None:
                raise self._error
        finally:
            with self._lock:
                self._hwnd = None
            if self._data is not None:
                api.Shell_NotifyIconW(_NIM_DELETE, ct.byref(self._data))
                self._data = None
            if hwnd:
                api.DestroyWindow(hwnd)
            if icon:
                api.DestroyIcon(icon)
            api.UnregisterClassW(klass.class_name, instance)
            if self.ready.is_set():
                self.ready.clear()
                self.on_exit()
