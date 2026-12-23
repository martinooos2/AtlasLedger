"""Atlas Ledger. Run with the supplied Windows launcher or python app.py."""
import argparse
from contextlib import suppress
import json
import math
import mimetypes
import os
import re
import secrets
import sys
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, RLock
from urllib.parse import unquote, urlsplit

from atlas.ledger import Ledger, preview
from atlas.reader import GEM_IDS, MAX_IMAGE_BYTES
from atlas.conquerors import CONQUEROR_IDS
from atlas.scans import LocalData, Scanner
from atlas import review_images
from atlas.snapshots import Snapshots
from atlas.socket_prices import (ABYSS_ITEMS, market_data, refresh as refresh_sockets, refresh_abyss,
                                 refresh_drops, refresh_essences, refresh_expedition, refresh_fragments)
from atlas.tracking import Tracking
from atlas.learning import ItemLearning
from atlas.library import MAX_LIBRARY_BYTES
from atlas.price_pack import PRICE_DIR
from atlas.profiles import Profiles
from atlas.maplog import MapLog
from atlas.idle import IdleLog
from atlas.live import LiveCapture
from atlas.panels import ITEM_PANELS, SYNC_TABS
from atlas.wealth import WealthSessions, tab_names

ROOT = Path(__file__).resolve().parent
# PyInstaller stores resources in _internal. Only the original price seeds
# and pre-0.21 portable data live beside the executable.
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
MEDIA = {"/": "index.html", "/ui.css": "ui.css", "/ui.js": "ui.js", "/mark.svg": "mark.svg"}
MEDIA["/wealth.js"] = "wealth.js"
for asset in ("dashboard.js", "dashboard.css", "chart.js", "chart.css", "exports.js", "exports.css",
              "activity.js", "activity.css", "tracking.js", "tracking.css", "profiles.js", "profiles.css"):
    MEDIA["/" + asset] = asset
SOURCES = frozenset(ITEM_PANELS)
PRICE_REFRESH = {"/api/socket-prices": refresh_sockets, "/api/abyss-prices": refresh_abyss,
                 "/api/essence-prices": refresh_essences,
                 "/api/drop-prices": refresh_drops,
                 "/api/fragment-prices": refresh_fragments, "/api/expedition-prices": refresh_expedition}


def user_folder():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "AtlasLedger"


class LocalApp(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 32  # A page of icons can load alongside live updates.

    def __init__(self, folder, scanner, port=0, *, window=None, auto_default=False, area_log=None,
                 profiles=None):
        self.profiles = profiles
        self.profile_lock = RLock()
        self.running = False
        self.window, self.auto_default, self.area_log = window, auto_default, area_log
        self.exit_desktop = None
        self.closing = Event()
        self.scanner = scanner
        self.catalog = scanner.reader.catalog()
        self.starter = json.loads((ROOT / "starter-items.json").read_text(encoding="utf-8"))
        # Also available with --data-dir, where profile migration never runs.
        self.price_defaults = market_data(LocalData(PRICE_DIR))
        self._open_profile(profiles.folder if profiles else folder)
        self.icons = {item.id: item.icon_path for item in scanner.reader._catalog.items()}
        # The exchange lists Abyss omens under Ritual and the invitation under
        # Fragments. Keep the dashboard breakdown aligned with the stash tab.
        self.categories = {item.id: "Abyss" if item.id in ABYSS_ITEMS else item.category
                           for item in scanner.reader._catalog.items()}
        self.categories.update({key: "Conquerors" for key in CONQUEROR_IDS if key in self.icons})
        self.categories.update({key: "GEM" for key in GEM_IDS if key in self.icons})
        super().__init__(("127.0.0.1", port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.url = "http://" + self.host

    def _open_profile(self, folder):
        data = LocalData(folder, price_defaults=self.price_defaults)
        data.restore_stash()
        library = self.profiles.library if self.profiles else data
        self.learning = ItemLearning(data, library, starter=self.starter)
        area_log = self.area_log if self.area_log is not None else MapLog()
        capture = LiveCapture(self.scanner, data, self.window, auto_default=self.auto_default, area_log=area_log)
        tracking = Tracking(data, {item["id"]: item["name"] for item in self.catalog},
                            area_log if self.auto_default else None, IdleLog(data) if self.auto_default else None,
                            library=library, learning=self.learning)
        self.data, self.capture, self.tracking = data, capture, tracking
        self.wealth = WealthSessions(data)
        self.ledger = Ledger(folder / "farming.jsonl")
        self.scanner.learning = self.learning
        self.snapshots = Snapshots(data, tracking)
        # Other dashboard windows still carry the previous token. They must
        # reload before they can write prices or scans to this profile.
        self.token = secrets.token_hex(24)

    def start_capture(self):
        self.running = True
        if not (self.profiles and self.profiles.pending):
            self.capture.start()
            self.tracking.start()

    def apply_profiles(self, payload):
        result = self.profiles.apply(payload)
        if self.profiles.folder != self.data.folder:
            self.capture.close()
            self.tracking.close()
            self._open_profile(self.profiles.folder)
        if self.running:
            self.start_capture()
        return result

    def server_close(self):
        with self.profile_lock:
            self.running = False
            self.capture.close()
            self.tracking.close()
        super().server_close()

    def boot(self):
        return dict(capture=self.capture.status(), tabs=tab_names(self.data), sync_tabs=SYNC_TABS,
                    desktop=bool(self.exit_desktop), profiles=self.profiles.state() if self.profiles else None,
                    categories=self.categories, tab_colors=self.data.read("tab_colors", {}),
                    catalog=self.catalog, prices=self.data.read("prices", {}),
                    market=market_data(self.data), preferences=self.data.read("preferences", {}),
                    scans=self.data.read("scans", []), calibration=self.data.read("calibration", []),
                    loot_test=self.data.read("loot_test", []),
                    map_tests={key: self.data.read(key + "_test", []) for key in ("grotto", "fortress", "mire", "crop")},
                    history=self.ledger.list())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def send(self, value, code=200, mime="application/json"):
        if not isinstance(value, bytes):
            value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(value)))
        self.send_header("Cache-Control", "private, max-age=3600" if mime.startswith("image/") else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        # A dashboard can close or refresh while a poll is in flight.
        with suppress(ConnectionError):
            self.end_headers()
            self.wfile.write(value)

    def allow(self, private=False):
        if self.headers.get("Host") != self.server.host:
            return False
        if self.headers.get("Origin", self.server.url) != self.server.url:
            return False
        return not private or self.headers.get("X-Atlas") == self.server.token

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.allow(path.startswith("/api/")):
            return self.send({"error": "Local access only. Reopen Atlas Ledger."}, 403)
        if path in MEDIA:
            file = ROOT / "web" / MEDIA[path]
            body = file.read_bytes()
            if path == "/":
                body = body.replace(b"_LEDGER_TOKEN_", self.server.token.encode("ascii"))
            return self.send(body, mime=mimetypes.guess_type(file.name)[0] or "application/octet-stream")
        if path.startswith("/icon/"):
            icon = self.server.icons.get(unquote(path[6:]))
            if icon and icon.is_file() and icon.resolve().is_relative_to(ROOT / "data"):
                return self.send(icon.read_bytes(), mime="image/webp" if icon.suffix == ".webp" else "image/png")
        if path == "/api/closing" and self.server.exit_desktop:
            return self.send({"closing": self.server.closing.wait(20)})
        with self.server.profile_lock:
            if not self.allow(True):
                return self.send({"error": "Profile changed. Reload this window."}, 403)
            return self._get_profile(path)

    def _get_profile(self, path):
        if path == "/api/capture":
            return self.send(self.server.capture.status())
        if path.startswith("/api/review-images/"):
            scan_id, _, kind = path.removeprefix("/api/review-images/").partition("/")
            return self.send(review_images.load(self.server.data, scan_id, kind))
        if path in ("/api/boot", "/api/scans", "/api/wealth", "/api/snapshots",
                    "/api/activity", "/api/tracking", "/api/learning", "/api/learning/export"):
            try:
                if path == "/api/activity":
                    return self.send(self.server.tracking.activity(self.server.snapshots))
                if path == "/api/tracking":
                    return self.send(self.server.tracking.options())
                if path == "/api/learning":
                    return self.send(self.server.learning.state())
                if path == "/api/learning/export":
                    return self.send(self.server.learning.export_library())
                if path == "/api/snapshots":
                    return self.send(self.server.snapshots.state())
                if path == "/api/wealth":
                    return self.send(self.server.wealth.state())
                if path == "/api/scans":
                    return self.send(self.server.data.read("scans", []))
                return self.send(self.server.boot())
            except (OSError, ValueError) as error:
                if path == "/api/learning/export" and isinstance(error, ValueError):
                    return self.send({"error": str(error)}, 400)
                return self.send({"error": "Could not read saved data. Check your profile folder."}, 500)
        return self.send({"error": "Unknown route."}, 404)

    def do_POST(self):
        if not self.allow(True):
            return self.send({"error": "Reopen the app to reconnect."}, 403)
        path = urlsplit(self.path).path
        try:
            image = path == "/api/import" or path.startswith("/api/read/")
            limit = MAX_IMAGE_BYTES if image else 1024 * 1024
            if path == "/api/learning/import":
                limit = MAX_LIBRARY_BYTES
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= limit:
                return self.send({"error": f"Empty or oversized input. Limit is {limit // (1024*1024)} MiB."}, 413)
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("Incomplete input. Try again.")
            # A request can arrive before a switch and finish uploading after it.
            with self.server.profile_lock:
                if not self.allow(True):
                    return self.send({"error": "Profile changed. Reload this window."}, 403)
                if self.server.profiles and self.server.profiles.pending and path not in (
                        "/api/profiles/discover", "/api/profiles/apply", "/api/exit"):
                    raise ValueError("Choose a profile before saving or scanning.")
                data = self.server.data
                if path not in PRICE_REFRESH:
                    return self._post_profile(path, image, raw)
            # Slow external quotes always finish in the requesting profile.
            if json.loads(raw) != {"action": "refresh"}:
                raise ValueError("Invalid price request.")
            return self.send(PRICE_REFRESH[path](data, self.server.icons))
        except (ValueError, RecursionError, OverflowError) as error:
            self.send({"error": str(error) or "Invalid input."}, 400)
        except OSError:
            self.send({"error": "Could not read or write local data. Check file permissions."}, 500)
        except Exception as error:
            print("Local request failed.", type(error).__name__, file=sys.stderr)
            self.send({"error": "Unexpected reader error. Check the input and retry."}, 500)

    def _post_profile(self, path, image, raw):
        if image:
            source = None if path == "/api/import" else path[10:]
            if source is not None and source not in SOURCES:
                raise ValueError("Unsupported panel.")
            if source is None:
                # Import scans and Watch folder share this route. Only an
                # in-game F8 press can write a new stash balance.
                result = self.server.scanner.scan_inventory(raw)
                modified = self.headers.get("X-Atlas-Modified", "")
                if modified.isascii() and modified.isdecimal() and len(modified) <= 13:
                    seconds = int(modified) / 1000
                    if 0 < seconds <= datetime.now(timezone.utc).timestamp():
                        result["file_modified"] = datetime.fromtimestamp(seconds, timezone.utc).isoformat()
                self.server.data.append(result)
            else:
                result = self.server.scanner.scan(raw, source)
            return self.send(result)
        payload = json.loads(raw)
        if path == "/api/sync":
            return self.send(self.server.capture.sync(payload))
        if path == "/api/stash/clear":
            if (not isinstance(payload, dict) or set(payload) != {"confirm"}
                    or payload["confirm"] is not True):
                raise ValueError("Confirm clearing this profile’s saved stash readings.")
            return self.send(self.server.capture.clear_stash())
        if path == "/api/profiles/discover" and self.server.profiles:
            if not isinstance(payload, dict) or set(payload) != {"path"}:
                raise ValueError("Choose an Atlas Ledger folder.")
            return self.send(self.server.profiles.discover(payload["path"]))
        if path == "/api/profiles/apply" and self.server.profiles:
            return self.send(self.server.apply_profiles(payload))
        if path == "/api/learning/import":
            return self.send(self.server.learning.import_library(payload))
        if path == "/api/learning/starter":
            if not isinstance(payload, dict) or set(payload) != {"enabled"}:
                raise ValueError("Choose whether to use the included examples.")
            return self.send(self.server.learning.set_starter(payload["enabled"]))
        if path == "/api/exit" and self.server.exit_desktop and payload == {"exit": True}:
            self.send({"ok": True})
            self.server.exit_desktop()
            return
        if path == "/api/tab-colors":
            if (not isinstance(payload, dict) or set(payload) - (set(tab_names(self.server.data)) | {"inventory"})
                    or any(not isinstance(v, str) or not re.fullmatch(r"#[\dA-Fa-f]{6}", v, re.ASCII)
                           for v in payload.values())):
                raise ValueError("Choose a valid colour for each tab.")
            self.server.data.put("tab_colors", payload)
            return self.send(payload)
        if path == "/api/tabs":
            if not isinstance(payload, dict):
                raise ValueError("Invalid tab names.")
            return self.send(tab_names(self.server.data, payload))
        if path == "/api/wealth":
            return self.send(self.server.wealth.action(payload))
        if path == "/api/snapshots":
            return self.send(self.server.snapshots.action(payload))
        if path == "/api/tracking":
            return self.send(self.server.tracking.configure(payload))
        if path == "/api/learning":
            if isinstance(payload, dict) and payload.get("action") == "forget":
                return self.send(self.server.learning.action(payload))
            return self.send(self.server.data.correct_slot(payload, self.server.learning,
                                                           self.server.tracking.catalog))
        if path == "/api/capture":
            if not isinstance(payload, dict) or set(payload) != {"auto"}:
                raise ValueError("Invalid auto-scan setting.")
            return self.send(self.server.capture.set_auto(payload["auto"]))
        if path == "/api/preview":
            return self.send(preview(payload))
        if path == "/api/save":
            return self.send(self.server.ledger.save(payload))
        if path in ("/api/market", "/api/snapshot-view"):
            key = "market" if path == "/api/market" else "snapshot_view"
            if key == "market" and type(payload) is not bool:
                raise ValueError("Expected a checkbox value.")
            if key == "snapshot_view" and payload not in ("loot", "all", "changed"):
                raise ValueError("Choose a snapshot view.")
            with self.server.data.lock:
                prefs = self.server.data.read("preferences", {})
                prefs[key] = payload
                self.server.data.put("preferences", prefs)
            return self.send({"ok": True})
        if path == "/api/review":
            return self.send(self.server.data.update_capture(payload))
        if path == "/api/prices":
            if not isinstance(payload, dict) or any(
                type(v) not in (float, int) or not 0 <= v <= 1e12 or not math.isfinite(v)
                for v in payload.values()
            ):
                raise ValueError("Unit prices must be finite, non-negative numbers.")
            self.server.data.put("prices", payload)
            return self.send({"ok": True})
        self.send({"error": "Unknown route."}, 404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--data-dir", type=Path, help="Use an isolated folder instead of the shared profile")
    parser.add_argument("--calibrate", nargs="+", type=Path, metavar="PNG")
    parser.add_argument("--client-log", type=Path, metavar="TXT",
                        help="The game's logs/Client.txt if it is not found automatically")
    args = parser.parse_args()
    folder = args.data_dir or user_folder()
    area_log = MapLog(args.client_log) if args.client_log else None
    if sys.platform == "win32" and getattr(sys, "frozen", False) and not args.no_browser and not args.calibrate:
        from atlas.desktop import LaunchEvent, run_desktop
        with LaunchEvent(folder) as launch:
            if not launch.primary:
                launch.reopen()
                return
            profiles = None if args.data_dir else Profiles(folder, APP_DIR)
            with LocalApp(folder, Scanner(ROOT), args.port, auto_default=True, area_log=area_log, profiles=profiles) as http:
                http.start_capture()
                run_desktop(http, ROOT / "atlas.ico", launch)
        return
    scanner = Scanner(ROOT)
    if args.calibrate:
        readings = []
        for n, file in enumerate(args.calibrate, 1):
            capture = scanner.scan(file.read_bytes())
            readings.append(capture)
            inv, tab = capture["inventory"], capture["tab"] or {}
            print(n, inv["elapsed_ms"], "ms inventory", len(inv["items"]), "stacks |",
                  tab.get("kind"), len(tab.get("items", [])), "slots |", capture["elapsed_ms"], "ms total")
        LocalData(args.data_dir or APP_DIR / "local").put("calibration", readings)
        return
    profiles = None if args.data_dir else Profiles(folder, APP_DIR)
    # Other systems have no packaged build. Start from source with its defaults.
    with LocalApp(folder, scanner, args.port, auto_default=sys.platform != "win32", area_log=area_log,
                  profiles=profiles) as http:
        http.start_capture()
        print(http.url, flush=True)
        print("\nAtlas Ledger is running locally. Keep this window open while you use the dashboard.")
        print("If the page does not open, copy the address above into your browser.")
        if http.capture.status()["available"]:
            print("F8 syncs the visible stash tab. Auto-scan tracks loot at your hideout stash.")
        print("Press Ctrl+C here to stop scanning and close Atlas Ledger.\n", flush=True)
        if not args.no_browser:
            webbrowser.open(http.url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if sys.platform != "win32" or not getattr(sys, "frozen", False) or "--no-browser" in sys.argv:
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(error), "Atlas Ledger could not run", 0x10)
        sys.exit(1)
