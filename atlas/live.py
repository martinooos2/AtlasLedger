"""Foreground stash and inventory scans. Only readings go to local storage."""
from queue import Empty, Full, Queue
from datetime import datetime, timezone
from threading import Event, Lock, Thread
from time import monotonic

from PIL import Image

from .maplog import MapLog
from .panels import SYNC_TABS
from .stash_probe import header_box, is_open
from .stash_watch import StashWatch, grid_box, thumbnail, unloaded
from .tabs import scan_tab
from .win_capture import CaptureError, FRAGMENT_BUTTON, GameWindow


_SWITCH_DELAY = 0.30
_PROBE_INTERVAL = 0.25  # At most four automatic stash checks per second.
_OPEN = "Stash open"
_DUMP = "After dump"


class LiveCapture:
    """Watch the focused stash and dispatch snapshots to the OCR worker."""
    def __init__(self, scanner, data, window=None, *, auto_default=False, area_log=None):
        self.window = GameWindow() if window is None else window
        self.area_log = MapLog() if area_log is None else area_log
        self._hideout_pid = None
        self.scanner, self.data = scanner, data
        self._lock, self._stop = Lock(), Event()
        self._jobs = Queue(maxsize=2)
        self._threads = []
        self._generation = 0
        self._restore_auto = False
        self._sync_home = None
        targets = data.read("sync", list(SYNC_TABS))
        if not self._valid_targets(targets):
            targets = list(SYNC_TABS)
        auto = self.window.available and data.read("auto_scan", auto_default) is True
        self._status = dict(available=self.window.available, auto=auto, active=False,
                            hideout=None, scanning=False, inventory_check=None,
                            sync=dict(phase="idle", targets=targets, completed=[]),
                            state="idle", message="", count=0, last_id=None, revision=0)
        self._pending = None
        self._next_focus = 0
        self._held = self._nav_held = False
        self._watch = StashWatch()
        self._last_inventory = None
        self._retry = Event()

    def start(self):
        if self.window.available and not self._threads:
            for fn in (self._consume, self._listen):
                thread = Thread(target=fn, name="Atlas " + fn.__name__, daemon=True)
                self._threads.append(thread)
                thread.start()

    def close(self):
        self._stop.set()
        for thread in self._threads:
            thread.join()
        self._watch.reset()
        while not self._jobs.empty():
            self._jobs.get_nowait()[0].close()

    def status(self):
        with self._lock:
            return self._status.copy()

    def _inventory_check(self, text):
        """Last meaningful result, retained across Alt-Tab. Called under the status lock."""
        check = self._status["inventory_check"]
        if not check or check["text"] != text:
            self._update(inventory_check=dict(text=text, when=datetime.now(timezone.utc).isoformat()))

    def _update(self, **fields):
        # Called with the status lock held. Idle polling doesn't trigger UI redraws.
        if any(self._status[k] != value for k, value in fields.items()):
            self._status.update(fields)
            self._status["scanning"] = (self._status["auto"] and self._status["active"]
                                        and self._status["hideout"] is True)
            self._status["revision"] += 1

    def set_auto(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Choose whether to enable automatic scanning.")
        if enabled and not self.window.available:
            raise ValueError("Game capture is unavailable on this computer.")
        with self._lock:
            if self._status["auto"] != enabled:
                # Only explicit choices persist. Sync's temporary mode never does.
                self.data.put("auto_scan", enabled)
                # Discard automatic scans still in flight, including after a quick off/on.
                self._generation += 1
                self._hideout_pid = None
                self._update(auto=enabled, hideout=None, state="waiting" if enabled else "idle", message="")
                if self._status["sync"]["phase"] == "active":
                    self._update(sync=dict(self._status["sync"], phase="idle", completed=[]))
            return self._status.copy()

    @staticmethod
    def _valid_targets(targets):
        return (isinstance(targets, list) and 0 < len(targets) <= len(SYNC_TABS)
                and all(k in SYNC_TABS for k in targets) and len(set(targets)) == len(targets))

    def sync(self, payload):
        """Track fresh in-game reads only. Never count an older scan or a file import."""
        if not self.window.available or not isinstance(payload, dict):
            raise ValueError("Game capture unavailable.")
        with self._lock:
            batch = self._status["sync"]
            if payload == {"action": "cancel"} and batch["phase"] == "active":
                self._generation += 1
                self._update(auto=self._restore_auto, state="idle", message="Sync cancelled",
                             sync=dict(batch, phase="idle", completed=[]))
            elif payload.get("action") == "start" and self._valid_targets(payload.get("targets")):
                if batch["phase"] == "active":
                    raise ValueError("Sync is already running.")
                targets = list(payload["targets"])
                self.data.put("sync", targets)
                self._restore_auto = self._status["auto"]
                self._sync_home = self._hideout_pid
                self._generation += 1
                self._update(auto=True, state="waiting", message="Waiting for your first tab",
                             sync=dict(phase="active", targets=targets, completed=[]))
            else:
                raise ValueError("Check your sync selection and try again.")
            return self._status.copy()

    def _advance(self, tab, generation):
        batch = self._status["sync"]
        if batch["phase"] != "active" or generation != self._generation or not tab or "items" not in tab:
            return
        kind = tab["kind"]
        if kind not in batch["targets"] or kind in batch["completed"]:
            return
        completed = [*batch["completed"], kind]
        done = len(completed) == len(batch["targets"])
        self._update(sync=dict(batch, completed=completed, phase="done" if done else "active"))
        if done and not self._restore_auto:
            self._generation += 1
            self._update(auto=False)

    def _listen(self):
        while not self._stop.is_set():
            try:
                self._poll(monotonic())
            except Exception as exc:
                # Losing the game window or a temporary capture failure is recoverable.
                msg = str(exc) if isinstance(exc, CaptureError) else "Capture failed. Try borderless mode."
                with self._lock:
                    self._update(state="error", message=msg)
                self._pending = None
            self._stop.wait(0.016)

    def _check_area(self, pid):
        """Under the status lock, revoke old work on departure or lost verification."""
        try:
            area = self.area_log.hideout(pid) if pid and self._status["auto"] else None
        except (OSError, ValueError):
            area = None
        verified = pid if area is True else None
        batch = self._status["sync"]
        if batch["phase"] == "active":
            if verified:
                self._sync_home = verified
            elif area is False and self._sync_home == pid:
                # Leaving with an unfinished checklist must not suspend the
                # inventory watcher on every subsequent return.
                self._generation += 1
                self._sync_home = None
                self._update(auto=self._restore_auto, state="idle",
                             message="Sync stopped on departure. Scanned tabs are saved.",
                             sync=dict(batch, phase="idle", completed=[]))
        if pid and self._status["auto"] and self._status["active"]:
            if area is None:
                self._inventory_check("Waiting for Client.txt to confirm this game instance.")
            elif verified and verified != self._hideout_pid:
                self._inventory_check("Hideout confirmed. Waiting for the stash title.")
        if self._hideout_pid is not None and verified != self._hideout_pid:
            self._generation += 1
            self._last_inventory = None
            if self._status["state"] == "reading":
                self._update(state="waiting", message="")
        self._hideout_pid = verified
        self._update(hideout=area)
        return verified is not None

    def _poll(self, now):
        down = self.window.f8_down()
        force = down and not self._held
        self._held = down
        periodic = now >= self._next_focus
        due = self._pending and now >= self._pending[2]
        # Between area checks, only listen for navigation inside a verified
        # hideout. A new gesture or a delayed read must pass the gate again.
        nav = None
        if not (periodic or force or due):
            with self._lock:
                if not self._status["scanning"]:
                    return
            nav = self.window.nav_down()
            if not nav or self._nav_held:
                self._nav_held = nav
                return
        if periodic:
            self._next_focus = now + _PROBE_INTERVAL
        token = self.window.active()
        with self._lock:
            self._update(active=token is not None)
            # On Alt-Tab only a previously captured grid can still be saved.
            eligible = self._check_area(token.pid if token else self._hideout_pid)
            generation = self._generation
            watching = eligible and self._status["sync"]["phase"] != "active"
        if not watching or self._retry.is_set():
            self._retry.clear()
            self._watch.reset()
        if token is None or not eligible:
            self._pending = None
            self._nav_held = False
        if token is None:
            # Alt-Tab can happen between the final deposit and the idle timer.
            # Finish with the cached in-game grid only. Never read the desktop.
            previous = self._watch.context
            if (watching and previous and previous[1] == generation
                    and self._watch.pending is not None and not self._jobs.full()):
                self._finish_dump(previous[0], generation, visible=False)
            self._watch.reset()
            return
        if not eligible and not force:
            return
        if nav is None:
            nav = eligible and self.window.nav_down()
        switched = nav and not self._nav_held
        self._nav_held = nav
        if self._watch.context != (token, generation):
            self._watch.reset()
        if watching and periodic and token.height >= 720 and not self._jobs.full():
            try:
                self._probe(token, generation, now)
            except CaptureError:
                # An unavailable inventory must not consume a stash-only gesture.
                if not (force or switched or self._pending):
                    raise
        if force:
            self._pending = None
        elif switched:
            # Rapid tab changes replace the pending gesture. Wait for the
            # final transition without taking intermediate screenshots.
            self._pending = (token, generation, now + _SWITCH_DELAY, nav)
            return
        elif self._pending:
            original, version, due, nav = self._pending
            if token != original or generation != version or not eligible:
                self._pending = None
                return
            if now < due:
                return
            self._pending = None
        else:
            return

        method = "F8" if force else "Auto"
        with self._lock:
            if not self._valid(method, generation):
                return
        if self._jobs.full():
            raise CaptureError("Reader busy. Try the tab again in a moment.")
        h = token.height
        if h < 720:
            raise CaptureError("Stash scans need a game window at least 720 pixels tall.")
        # F8 and tab-strip gestures update the stash independently. Never
        # sample the inventory in this path or overwrite its loot baseline.
        with self.window.grab(token, (0, 0, round(890*h/1440), round(1100*h/1440))) as left:
            if method == "Auto":
                # Arrows and clicks in the same area also occur during gameplay.
                with left.crop(header_box(token)) as title:
                    if not is_open(title):
                        return
            frame = Image.new("RGB", (token.width, h))
            frame.paste(left, (0, 0))
        # A click in this area can also be a withdrawal on another tab. Check
        # geometry on the same captured panel before starting any item OCR.
        if method == "Auto" and nav == FRAGMENT_BUTTON and scan_tab(frame)["kind"] != "fragments":
            frame.close()
            return
        self._queue(frame, method, generation)

    def _panels(self, token):
        h = token.height
        grid = grid_box(token)
        # One physical read covers both panels. Copy only the panel regions
        # to a black canvas for OCR, preserving native coordinates.
        box = (0, 0, token.width, max(round(1140 * h / 1440), grid[3]))
        with self.window.grab(token, box) as pixels:
            frame = Image.new("RGB", (token.width, h))
            if h >= 720:
                frame.paste(pixels.crop((0, 0, round(890 * h / 1440), round(1100 * h / 1440))))
            frame.paste(pixels.crop(grid), grid[:2])
        return frame

    def _seed(self, frame, token, generation):
        # Recheck the title on the opening frame, after the small probe.
        self._watch.reset()
        with frame.crop(header_box(token)) as title:
            if not is_open(title):
                return False
        with frame.crop(grid_box(token)) as grid:
            sample = thumbnail(grid, token)
        if sample is None:
            return False
        self._watch.seed(token, generation, sample)
        return True

    def _probe(self, token, generation, now):
        watch = self._watch
        try:
            with self.window.grab(token, header_box(token)) as title:
                visible = is_open(title)
        except CaptureError as exc:
            # Loading screens can return a black patch. Never infer a close
            # from a missing or obstructed capture.
            with self._lock:
                self._inventory_check(str(exc))
            return
        if not visible:
            if watch.pending is not None:
                # The player closed the stash before the idle timer expired.
                # Use only the last valid open inventory, never the world view.
                self._finish_dump(token, generation, visible=False)
            watch.reset()
            return
        with self._lock:
            if not self._valid(_OPEN, generation):
                return
        if watch.reference is None:
            frame = self._panels(token)
            if self._seed(frame, token, generation):
                self._queue(frame, _OPEN, generation)
            else:
                frame.close()
                with self._lock:
                    self._inventory_check("Stash detected. Waiting for a clear inventory grid.")
            return
        with self.window.grab(token, grid_box(token)) as grid:
            if not watch.observe(grid, token, now):
                return
        self._finish_dump(token, generation, visible=True)

    def _finish_dump(self, token, generation, *, visible):
        with self._lock:
            if not self._valid(_DUMP, generation):
                return
        # Use the sampled inventory itself, so a last-second click or close
        # cannot replace a validated grid with part of the game world.
        frame = Image.new("RGB", (token.width, token.height))
        frame.paste(self._watch.pending, grid_box(token)[:2])
        if visible:
            h = token.height
            try:
                with self.window.grab(token, (0, 0, round(890*h/1440), round(1100*h/1440))) as left:
                    with left.crop(header_box(token)) as title:
                        if is_open(title):
                            frame.paste(left, (0, 0))
            except CaptureError:
                frame.close()
                return
        self._watch.saved()
        self._queue(frame, _DUMP, generation)

    def _queue(self, frame, method, generation):
        try:
            self._jobs.put_nowait((frame, method, generation))
        except Full:
            frame.close()
            raise CaptureError("Reader busy. Try again in a moment.")

    def _valid(self, method, generation):
        if self._stop.is_set():
            return False
        if method == "F8":
            return True
        # The log can advance during a delayed gesture or OCR. Recheck it
        # before consuming a queued image and before appending its result.
        return generation == self._generation and self._check_area(self._hideout_pid)

    def _consume(self):
        while not self._stop.is_set():
            try:
                frame, method, generation = self._jobs.get(timeout=0.15)
            except Empty:
                continue
            try:
                self._process(frame, method, generation)
            finally:
                frame.close()

    def _process(self, frame, method, generation):
        with self._lock:
            if not self._valid(method, generation):
                return
            self._update(state="reading", message="Syncing …")
        try:
            stash_only = method in ("F8", "Auto")
            capture = self.scanner.scan_stash(frame) if stash_only else self.scanner.scan(frame)
            capture["method"] = method
            tab = capture["tab"]
            if stash_only and tab is None:
                raise CaptureError("Open a supported stash tab and clear tooltips.")
            label = tab["name"] if tab else "Inventory"
            if tab and not stash_only:
                label += " + inventory"
            if tab and "items" not in tab:
                label += " (stash layout only)"
            if method in (_OPEN, _DUMP):
                label = method + " · " + label
            with self._lock:
                if not self._valid(method, generation):
                    return
                if method == _DUMP and (self._last_inventory is None or
                                        not unloaded(self._last_inventory, capture["inventory"])):
                    self._update(state="ok", message="Done · No items removed")
                    return
                self.data.append(capture)
                if not stash_only:
                    self._last_inventory = capture["inventory"]
                    self._inventory_check(method + " saved · " + str(len(capture["inventory"]["items"])) + " inventory entries.")
                self._advance(tab, generation)
                self._update(state="ok", message="Done · " + label,
                             last_id=capture["id"], count=self._status["count"] + 1)
            return
        except CaptureError as exc:
            error = str(exc)
        except ValueError:
            error = ("Open a supported stash tab and clear tooltips." if stash_only else
                     "Keep the full inventory visible and move off the items.")
        except OSError:
            error = "Could not save this scan. Check the local folder."
        except Exception:
            error = "Reader error. Reopen the stash with the full inventory visible."
        with self._lock:
            if self._valid(method, generation):
                if method == _OPEN:
                    self._retry.set()
                if method in (_OPEN, _DUMP):
                    self._inventory_check(method + " · " + error)
                self._update(state="error", message=method + " · " + error)
