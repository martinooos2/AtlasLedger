"""AFK timing from the Windows session's idle duration. No input events."""
import ctypes as ct
from datetime import datetime, timedelta, timezone
import os


class _LastInputInfo(ct.Structure):
    _fields_ = [("cbSize", ct.c_uint32), ("dwTime", ct.c_uint32)]


def idle_seconds():
    """Return seconds without system input, or None if the timer is unavailable."""
    if os.name != "nt":
        return None
    try:
        info = _LastInputInfo(ct.sizeof(_LastInputInfo), 0)
        if not ct.windll.user32.GetLastInputInfo(ct.byref(info)):
            return None
        # Both values are DWORDs. Account for the 49.7-day tick counter wrap.
        elapsed = (ct.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
        # A spurious future last-input tick must not look like weeks of inactivity.
        return elapsed / 1000 if elapsed < 0x80000000 else None
    except (AttributeError, OSError):
        return None


class IdleLog:
    """Record only paused UTC ranges observed while the tracker runs."""
    def __init__(self, data):
        self.data = data
        self._previous = None
        self._threshold = None
        self._paused = False
        self._ranges = None
        self._saved_at = None

    def update(self, now: datetime, idle_minutes: int):
        """Return [start, end] ISO pairs. Set idle_minutes to zero to stop sampling."""
        now = now.astimezone(timezone.utc)
        with self.data.lock:
            if self._ranges is None:
                self._ranges = self.data.read("idle", [])
            if self._previous and now <= self._previous:
                return [pair.copy() for pair in self._ranges]
            seconds = idle_seconds() if idle_minutes > 0 else None
            was_paused = self._paused
            self._paused = False
            added = False
            # Never backdate a pause across launch, an unavailable timer or a settings change.
            if seconds is not None and self._previous and self._threshold == idle_minutes:
                last_input = now - timedelta(seconds=seconds)
                if was_paused:
                    # Resume between polls, rounding no earlier than the previous observation.
                    stop = now if last_input <= self._previous else last_input
                    self._ranges[-1][1] = stop.isoformat()
                if seconds > idle_minutes * 60:
                    self._paused = True
                    if not was_paused or last_input > self._previous:
                        start = max(self._previous, last_input + timedelta(minutes=idle_minutes))
                        self._ranges.append([start.isoformat(), now.isoformat()])
                        self._ranges = self._ranges[-4096:]
                        added = True
            self._previous = now if seconds is not None else None
            self._threshold = idle_minutes
            # Checkpoint a long pause once a minute and commit both boundaries immediately.
            if added or (was_paused and (not self._paused or not self._saved_at
                                         or now - self._saved_at >= timedelta(minutes=1))):
                self.data.put("idle", self._ranges)
                self._saved_at = now
            return [pair.copy() for pair in self._ranges]
