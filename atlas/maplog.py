"""Read only PoE 2 area transitions from the recent end of Client.txt."""
from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from threading import Lock
from time import monotonic


_TAIL = 8 * 1024 * 1024
_AREA = re.compile(
    rb'^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \d+ [a-fA-F0-9]+ '
    rb'\[DEBUG Client (\d{1,10})\] Generating level \d+ area "([\w-]{1,120})" '
    rb'with seed (\d{1,20})\r?$', re.MULTILINE)
_CLIENT = re.compile(
    rb'^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d \d+ [a-fA-F0-9]+ '
    rb'\[(DEBUG|INFO|WARN|ERROR|CRIT) Client (\d{1,10})\] ', re.MULTILINE)
# Only a complete DEBUG area generation event can allow a capture. These
# engine messages revoke permission, including before the new area is known.
_LEAVING = (
    b"Got Instance Details from login server", b"Connect time to instance server",
    b"Connecting to instance server", b"Connecting to login server", b"Connecting to realm server",
    b"Connected to ", b"Failed to connect", b"Abnormal disconnect", b"Disconnect",
    b"[ENGINE] Build Revision", b"[STARTUP]", b"Login", b"Loading area", b"Leaving area",
)


_EXE = r"PathOfExile2?(?:_x64)?(?:_?(?:Steam|Epic|EGS))?\.exe"
# Under Wine or Proton the log carries Wine's own process numbers, never the system's.
_LOG_PIDS = os.name == "nt"


def _is_hideout(area):
    return area.startswith("Hideout") or area == "PlayerAtlasHideout"


def _running_game(pid=None):
    """Prefer the verified game window PID. A title lookup also works before focus."""
    if os.name != "nt":
        # Proton starts the client in its install folder.
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as file:
                if not re.search(rb"(?:^|[\\/\0])" + _EXE.encode() + rb"(?=[\0 ]|$)", file.read(4096), re.I):
                    return None
            folder = Path(os.readlink(f"/proc/{pid}/cwd"))
            return folder if (folder / "logs" / "Client.txt").is_file() else None
        except OSError:
            return None
    import ctypes as ct
    from ctypes import wintypes as wt

    if pid is None:
        user = ct.WinDLL("user32")
        user.FindWindowW.restype = wt.HWND
        hwnd = user.FindWindowW(None, "Path of Exile 2")
        owner = wt.DWORD()
        if not hwnd or not user.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(owner)):
            return None
        pid = owner.value
    kernel = ct.WinDLL("kernel32")
    kernel.OpenProcess.restype = wt.HANDLE
    process = kernel.OpenProcess(0x1000, False, wt.DWORD(pid))  # QUERY_LIMITED_INFORMATION
    if not process:
        return None
    try:
        path = ct.create_unicode_buffer(32768)
        if kernel.QueryFullProcessImageNameW(wt.HANDLE(process), 0, path, ct.byref(wt.DWORD(len(path)))):
            exe = Path(path.value)
            if re.fullmatch(_EXE, exe.name, re.I):
                return exe.parent
    finally:
        kernel.CloseHandle(wt.HANDLE(process))
    return None


def _steam_roots():
    if os.name != "nt":
        home = Path.home()
        yield from (home / ".steam" / "steam", home / ".local" / "share" / "Steam",
                    home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam")
        return
    import winreg

    for hive, key, field in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as handle:
                yield Path(winreg.QueryValueEx(handle, field)[0])
        except OSError:
            continue
    if "ProgramFiles(x86)" in os.environ:
        yield Path(os.environ["ProgramFiles(x86)"]) / "Steam"


def _game_dirs():
    running = _running_game()
    if running:
        yield running
    for root in dict.fromkeys(_steam_roots()):
        apps = root / "steamapps"
        yield apps / "common" / "Path of Exile 2"
        try:
            with (apps / "libraryfolders.vdf").open(encoding="utf-8", errors="replace") as file:
                folders = file.read(1024 * 1024)
        except OSError:
            continue
        for folder in re.findall(r'"path"\s+"([^"]+)"', folders, re.I):
            library = Path(folder.replace("\\\\", "\\"))
            if library.is_absolute():
                yield library / "steamapps" / "common" / "Path of Exile 2"
    if "ProgramFiles" in os.environ:
        yield Path(os.environ["ProgramFiles"]) / "Grinding Gear Games" / "Path of Exile 2"


# PoE2DB's Expedition Logbook areas use terrain IDs rather than Map* IDs.
# https://poe2db.tw/us/Expedition_Logbook
_LOGBOOK = {
    "Basin": "Stagnant Basin", "Tropical": "Lush Isle", "Peninsula": "Craggy Peninsula",
    "Tundra": "Frigid Bluffs", "Atoll": "Barren Atoll", "Digsite": "Exhumed Ruins",
    "Reef": "Bleached Shoals", "Wastes": "Scorched Cay", "Heath": "Moor of Fallen Skies",
    "Gully": "Sloughed Gully", "Prairie": "Grazed Prairie",
}
_BOSS_ISLANDS = {
    "ExpeditionSubArea_MedvedBoss": "Sprawling Jungle",
    "ExpeditionSubArea_VoranaBoss": "Mournful Cliffside",
    "ExpeditionSubArea_UhtredBoss": "Secluded Temple",
    "ExpeditionSubArea_OlrothBoss": "Obscure Island",
}


def _map_name(area):
    if area in _BOSS_ISLANDS:
        return _BOSS_ISLANDS[area]
    if area.startswith("ExpeditionLogBook_"):
        terrain = area.removeprefix("ExpeditionLogBook_")
        return _LOGBOOK.get(terrain, "Expedition · " + terrain.replace("_", " "))
    label = area.removeprefix("Map").removeprefix("UberBoss_").strip("_")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label.replace("_", " ")).strip() or area


def _runs(events):
    """Join visits by instance, ending each timed segment on the next area load."""
    maps = {}
    active = None
    in_excavation = False
    pending = home = None
    for when, client, area, seed in events:
        key = f"{area}-{seed}"
        stamp = when.isoformat()
        if home is not None:
            if client == last_client and key == home_key:
                continue
            # A different zone or game client closes the last return, even
            # when no further map has started. Keep older readings linkable.
            home.setdefault("return_ends", []).append(stamp)
            home = None
        if active:
            if client == last_client and key == active["id"]:
                continue
            # A new client means we missed the exit. Never bill offline time.
            stop = when if client == last_client and when >= entered else entered
            active["end"] = active["segments"][-1]["end"] = stop.isoformat()
            active["seconds"] += int((stop - entered).total_seconds())
            if client == last_client and when >= entered:
                pending, exited = active, when
            active = None
        if area.startswith(("Map", "ExpeditionLogBook_")) or area in _BOSS_ISLANDS:
            pending = None
            in_excavation = False
            active = maps.setdefault(key, dict(id=key, name=_map_name(area), start=stamp,
                                               seconds=0, returns=[], segments=[]))
            active["end"] = None
            active["segments"].append(dict(start=stamp, end=None))
            entered, last_client = when, client
        elif pending is not None:
            # A logbook can end inside its excavation. Allow the portal back
            # even after a long dig, without billing time in the side area.
            if in_excavation:
                exited = when
                in_excavation = False
            if client != last_client or not 0 <= (when - exited).total_seconds() <= 300:
                pending = None
            elif area.startswith("ExpeditionSubArea_") and pending["id"].startswith("ExpeditionLogBook_"):
                in_excavation = True
            elif _is_hideout(area):
                pending["returns"].append(stamp)
                home, home_key = pending, key
                pending = None
    return sorted(maps.values(), key=lambda row: row["start"])


class MapLog:
    """Thread-safe incremental reader. No chat, raw lines or log paths in the API."""
    def __init__(self, path=None):
        self._lock = Lock()
        self._explicit = path is not None
        self._path = Path(path) if self._explicit else None
        self._retry = 0
        self._lookup_pid = None
        self._lookup_after = 0
        self._bound = False
        self._identity = None
        self._offset = 0
        self._events = deque(maxlen=4096)
        self._maps = []
        self._checkpoint = None
        self._client = None
        self._hideout = None
        self._size = 0

    def _refresh(self, file):
        info = os.fstat(file.fileno())
        identity = info.st_dev, info.st_ino
        size = info.st_size
        reset = identity != self._identity or size < self._size or size - self._offset > _TAIL
        if not reset and self._checkpoint:
            # Detect truncate-and-regrow even if the file ID and length didn't change.
            position, fields = self._checkpoint
            file.seek(position)
            match = _AREA.match(file.readline(512))
            reset = not match or match.groups() != fields
        if not reset and self._offset == size:
            return
        start = max(0, size - _TAIL) if reset else self._offset
        file.seek(start)
        data = file.read(size - start)
        # Skip any initial fragment and leave an unfinished line on disk for next time.
        first = data.find(b"\n") + 1 if reset and start else 0
        end = data.rfind(b"\n") + 1
        if reset:
            self._events.clear()
            self._checkpoint = None
            self._client = self._hideout = None
        changed = reset
        for match in _AREA.finditer(data, first, end):
            timestamp, client, area, seed = match.groups()
            try:
                local = datetime.fromisoformat(timestamp.decode("ascii").replace("/", "-"))
                when = local.astimezone(timezone.utc)
            except (ValueError, OverflowError, OSError):
                continue
            name = area.decode("ascii")
            self._events.append((when, client, name, seed.decode("ascii")))
            self._checkpoint = (start + match.start(), match.groups())
            self._client, self._hideout = int(client), _is_hideout(name)
            first = match.end()
            changed = True
        # Inspect only headers and known transition prefixes after the latest
        # trusted area. Never keep chat, server addresses or raw message bodies.
        for header in _CLIENT.finditer(data, first, end):
            level, pid = header.groups()
            client = int(pid)
            if self._client != client:
                self._client, self._hideout = client, None
            if data.startswith(_LEAVING, header.end(), end):
                self._hideout = False
            elif level == b"DEBUG" and data.startswith(b"Generating level", header.end(), end):
                # Malformed area or timestamp. The last known area is unsafe.
                self._hideout = None
        self._identity, self._offset, self._size = identity, start + end, size
        if changed:
            self._maps = None

    def _read(self, pid=None):
        try:
            # Startup discovery may have found another Steam library before
            # the game started. Check the actual client on first focus and
            # after a restart. Throttle retries while its log is unavailable.
            if pid is not None and not self._explicit and (
                    pid != self._lookup_pid or
                    ((not self._bound or self._client != pid) and monotonic() >= self._lookup_after)):
                self._lookup_pid = pid
                self._lookup_after = monotonic() + 10
                folder = _running_game(pid)
                self._bound = folder is not None
                if folder is not None:
                    candidate = folder / "logs" / "Client.txt"
                    if self._path != candidate:
                        self._identity = None
                        self._path = candidate
            if self._path is None and monotonic() >= self._retry:
                self._retry = monotonic() + 10
                for folder in _game_dirs():
                    candidate = folder / "logs" / "Client.txt"
                    if candidate.is_file():
                        self._path = candidate
                        break
            if self._path is None:
                return False
            with self._path.open("rb") as file:
                self._refresh(file)
            return True
        except OSError:
            self._identity = None
            # Keep looking for the verified install's log during rotation.
            # Falling back to an old install could authorize a recycled PID.
            if not self._explicit and not self._bound:
                self._path = None
            return False

    def _owned(self, pid):
        if _LOG_PIDS:
            return self._client == pid
        # Without comparable process numbers only the focused game's own log counts.
        return self._client is not None and (self._bound or self._explicit)

    def hideout(self, pid: int) -> bool | None:
        """Only True permits Auto-scan. An incomplete tail or other PID is unknown."""
        if type(pid) is not int or not 0 < pid <= 0xFFFFFFFF:
            return None
        with self._lock:
            if not self._read(pid) or self._offset != self._size or not self._owned(pid):
                return None
            return self._hideout

    def state(self):
        with self._lock:
            if not self._read():
                return dict(available=False, maps=[])
            if self._maps is None:
                self._maps = _runs(self._events)
            maps = deepcopy(self._maps)
            for run in maps:
                if run["end"] is None:
                    entered = datetime.fromisoformat(run["segments"][-1]["start"])
                    elapsed = datetime.now(timezone.utc) - entered
                    run["seconds"] += max(0, int(elapsed.total_seconds()))
            return dict(available=True, maps=maps)
