"""Windows entry point for the portable build."""
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import os
from pathlib import Path
import subprocess
from threading import Event, Thread
import webbrowser

from .tray import TrayIcon


def open_dashboard(url):
    for folder in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if not os.environ.get(folder):
            continue
        edge = Path(os.environ[folder]) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_file():
            try:
                subprocess.Popen([str(edge), "--no-first-run", "--app=" + url],
                                 creationflags=subprocess.CREATE_NO_WINDOW,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                return
            except OSError:
                continue
    if not webbrowser.open(url):
        ct.windll.user32.MessageBoxW(None, "Open this address in your browser.\n" + url,
                                     "Atlas Ledger", 0x40)


class LaunchEvent:
    """Second launches signal the running ledger for this data folder."""
    def __init__(self, folder):
        api = self.api = ct.WinDLL("kernel32", use_last_error=True)
        api.CreateEventW.argtypes = [ct.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
        api.CreateEventW.restype = wt.HANDLE
        api.SetEvent.argtypes = api.CloseHandle.argtypes = [wt.HANDLE]
        api.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        api.WaitForSingleObject.restype = wt.DWORD
        key = hashlib.sha256(os.fsencode(str(folder.resolve()).casefold())).hexdigest()
        ct.set_last_error(0)
        self.handle = api.CreateEventW(None, False, False, "Local\\AtlasLedger." + key)
        if not self.handle:
            raise ct.WinError(ct.get_last_error())
        self.primary = ct.get_last_error() != 183  # ERROR_ALREADY_EXISTS

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.api.CloseHandle(self.handle)

    def reopen(self):
        if not self.api.SetEvent(self.handle):
            raise ct.WinError(ct.get_last_error())

    def requested(self):
        return self.api.WaitForSingleObject(self.handle, 250) == 0


def run_desktop(http, icon, launch, opener=open_dashboard):
    stopped = Event()
    def enabled():
        return not (http.profiles and http.profiles.pending) and http.capture.status()["auto"]

    def toggle():
        with http.profile_lock:
            if http.profiles and http.profiles.pending:
                opener(http.url)
            elif http.capture.status()["available"]:
                http.capture.set_auto(not enabled())

    tray = TrayIcon(icon, lambda: opener(http.url), stopped.set, toggle, enabled)
    http.exit_desktop = tray.close

    def open_windows():
        while not stopped.is_set() and not tray.ready.wait(0.1):
            pass
        if not stopped.is_set():
            opener(http.url)
        while not stopped.is_set():
            if launch.requested() and not stopped.is_set():
                opener(http.url)

    server = Thread(target=http.serve_forever, args=(0.1,), name="Atlas HTTP", daemon=True)
    windows = Thread(target=open_windows, name="Atlas dashboard", daemon=True)
    server.start()
    try:
        windows.start()
        tray.run()
    finally:
        stopped.set()
        http.closing.set()
        http.shutdown()
        server.join()
        windows.join(timeout=1)
