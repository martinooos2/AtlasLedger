"""Synthetic Client.txt replays. No access to a user's game or log."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.maplog import MapLog


def area(time, name, seed=1, client=123):
    return (f'2026/12/20 {time} 12345 2caa05ff [DEBUG Client {client}] '
            f'Generating level 80 area "{name}" with seed {seed}\r\n').encode("ascii")


def message(text, level="INFO", client=123):
    return f'2026/12/20 16:15:12 12345 2caa05ff [{level} Client {client}] {text}\r\n'.encode("ascii")


def utc(time):
    return datetime.fromisoformat(f"2026-12-20T{time}").astimezone(timezone.utc).isoformat()


class MapLogTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "Client.txt"
        self.reader = MapLog(self.path)
        # Windows process numbers, whatever system runs the tests.
        pids = patch("atlas.maplog._LOG_PIDS", True)
        pids.start()
        self.addCleanup(pids.stop)

    def append(self, *lines):
        with self.path.open("ab") as file:
            file.writelines(lines)

    def test_expedition_logbook_uses_instance_seed_and_display_name(self):
        self.append(area("16:00:00", "MapStronghold"), area("16:05:00", "HideoutShoreline"),
                    area("16:06:00", "ExpeditionLogBook_Basin", 100),
                    area("16:15:00", "HideoutShoreline"),
                    area("16:16:00", "ExpeditionLogBook_Basin", 101),
                    area("16:25:00", "HideoutShoreline"),
                    area("16:26:00", "ExpeditionLogBook_Heath", 101))
        runs = self.reader.state()["maps"]
        self.assertEqual([r["name"] for r in runs],
                         ["Stronghold", "Stagnant Basin", "Stagnant Basin", "Moor of Fallen Skies"])
        self.assertEqual(runs[1]["returns"], [utc("16:15:00")])
        self.assertEqual(runs[2]["seconds"], 540)
        self.assertFalse(self.reader.hideout(123))

    def test_expedition_side_zone_is_not_a_standalone_island(self):
        self.append(area("15:00:00", "ExpeditionLogBook_Basin", 2),
                    area("15:04:00", "ExpeditionSubArea_Volcano", 12),
                    area("15:11:00", "ExpeditionLogBook_Basin", 2),
                    area("15:13:00", "HideoutShoreline"),
                    area("15:14:00", "ExpeditionSubArea_OlrothBoss", 21),
                    area("15:16:00", "HideoutShoreline"))
        basin, island = self.reader.state()["maps"]
        self.assertEqual(basin["seconds"], 360)
        self.assertEqual(basin["returns"], [utc("15:13:00")])
        self.assertEqual(island["name"], "Obscure Island")
        self.assertEqual(island["seconds"], 120)

    def test_long_dig_then_direct_portal_links_back_to_basin(self):
        self.append(area("15:00:00", "ExpeditionLogBook_Basin", 2),
                    area("15:04:00", "ExpeditionSubArea_Vein", 10),
                    area("15:16:00", "HideoutShoreline"))
        basin, = self.reader.state()["maps"]
        self.assertEqual(basin["seconds"], 240)
        self.assertEqual(basin["returns"], [utc("15:16:00")])

    def test_return_and_reentry_only_count_time_in_map(self):
        self.append(area("16:08:08", "MapBurialBog", 18), area("16:19:40", "HideoutLimestone"))
        first = self.reader.state()["maps"][0]
        self.append(area("16:26:28", "MapBurialBog", 18), area("16:27:25", "HideoutLimestone"),
                    area("16:27:42", "MapBurialBog", 19), area("16:30:32", "PlayerAtlasHideout"))
        result = self.reader.state()
        self.assertTrue(result["available"])
        bog, other = result["maps"]
        self.assertEqual(first["id"], bog["id"])
        self.assertNotEqual(bog["id"], other["id"])
        self.assertEqual(bog["name"], "Burial Bog")
        self.assertEqual(bog["seconds"], 749)
        self.assertEqual(bog["returns"], [utc("16:19:40"), utc("16:27:25")])
        self.assertEqual(bog["start"], utc("16:08:08"))
        self.assertEqual(bog["end"], utc("16:27:25"))
        self.assertEqual(bog["segments"], [
            dict(start=utc("16:08:08"), end=utc("16:19:40")),
            dict(start=utc("16:26:28"), end=utc("16:27:25"))])
        self.assertEqual(other["seconds"], 170)
        self.assertEqual(other["returns"], [utc("16:30:32")])
        bog["returns"].clear()
        self.assertEqual(len(self.reader.state()["maps"][0]["returns"]), 2)

    def test_side_area_is_neither_a_map_nor_a_hideout_return(self):
        self.append(area("12:00:00", "MapExcavation"), area("12:01:00", "Abyss_Depths3"),
                    area("12:02:00", "MapExcavation"), area("12:04:00", "HideoutShoreline"))
        run, = self.reader.state()["maps"]
        self.assertEqual(run["seconds"], 180)
        self.assertEqual(run["returns"], [utc("12:04:00")])

    def test_missing_log_and_partial_line_then_live_finish(self):
        self.assertEqual(self.reader.state(), dict(available=False, maps=[]))
        line = area("17:01:16", "MapUberBoss_CopperCitadel", 1234567890)
        self.append(line[:-4])
        self.assertEqual(self.reader.state(), dict(available=True, maps=[]))
        self.append(line[-4:])
        with patch("atlas.maplog.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.fromisoformat(utc("17:01:34"))
            active, = self.reader.state()["maps"]
            self.assertEqual(active["seconds"], 18)
            self.assertIsNone(active["end"])
            self.assertIsNone(active["segments"][0]["end"])
        self.append(area("17:03:57", "HideoutLimestone"))
        done, = self.reader.state()["maps"]
        self.assertEqual(done["name"], "Copper Citadel")
        self.assertEqual(done["seconds"], 161)
        self.assertEqual(active["id"], done["id"])

    def test_bounded_tail_and_safe_concurrent_refresh(self):
        recent = area("14:01:00", "MapMire") + area("14:02:00", "HideoutCanal")
        self.append(area("14:00:00", "MapOlder"), b"unrelated\n" * 100, recent)
        with patch("atlas.maplog._TAIL", len(recent) + 4):
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: self.reader.state(), range(10)))
        self.assertTrue(all(result == results[0] for result in results))
        run, = results[0]["maps"]
        self.assertEqual(run["name"], "Mire")
        self.assertEqual(run["seconds"], 60)

    def test_replacement_and_truncate_regrow(self):
        self.append(area("11:00:00", "MapOld"), area("11:05:00", "HideoutOld"))
        self.assertEqual(self.reader.state()["maps"][0]["name"], "Old")
        self.path.write_bytes(area("11:00:00", "MapNew") + area("11:05:00", "HideoutNew"))
        run, = self.reader.state()["maps"]
        self.assertEqual(run["name"], "New")
        self.path.rename(self.path.with_suffix(".bak"))
        self.append(area("14:01:00", "MapSlick"))
        run, = self.reader.state()["maps"]
        self.assertEqual(run["name"], "Slick")
        self.path.write_bytes(b"")
        self.assertEqual(self.reader.state()["maps"], [])

    def test_invalid_times_chat_and_restarted_client(self):
        self.append(area("99:99:00", "MapInvalid"), b"chat: private text \xff\n",
                    area("13:00:00", "MapFake").replace(b"[DEBUG", b"[INFO"),
                    b"message: " + area("13:00:00", "MapFake"),
                    area("13:01:00", "MapRavine"), area("16:01:00", "HideoutCanal", client=456))
        run, = self.reader.state()["maps"]
        self.assertEqual(run["seconds"], 0)
        self.assertEqual(run["name"], "Ravine")
        self.assertEqual(run["returns"], [])
        self.assertNotIn("private", repr(vars(self.reader)))

    def test_auto_scan_requires_latest_area_and_matching_foreground_pid(self):
        self.assertIsNone(self.reader.hideout(123))
        self.append(message("[WINDOW] Gained focus"))
        self.assertIsNone(self.reader.hideout(123))
        self.append(area("16:14:00", "HideoutLimestone"))
        self.assertIs(self.reader.hideout(123), True)
        for invalid in [0, -1, "123", True, None, 234]:
            self.assertIsNone(self.reader.hideout(invalid))
        self.append(message("[WINDOW] Gained focus", client=234))
        self.assertIsNone(self.reader.hideout(123))
        self.assertIsNone(self.reader.hideout(234))
        self.append(area("16:15:00", "PlayerAtlasHideout", client=234))
        self.assertIs(self.reader.hideout(234), True)
        for name in ("MapRavine", "MapHideoutFarmlands_Claimable", "G_Endgame_Town", "Abyss_Hub"):
            self.append(area("16:16:00", name, client=234))
            self.assertIs(self.reader.hideout(234), False)

    def test_auto_scan_stops_before_new_instance_and_on_disconnect_or_login(self):
        for level, text in (
            ("DEBUG", "Got Instance Details from login server"),
            ("INFO", "Connecting to instance server at example"),
            ("DEBUG", "Connect time to instance server was 78ms"),
            ("INFO", "Abnormal disconnect: example"),
            ("INFO", "Connecting to login server"),
            ("INFO", "Connected to example.login"),
            ("INFO", "[STARTUP] Loading Start"),
        ):
            with self.subTest(message=text):
                self.append(area("16:15:00", "HideoutShoreline"))
                self.assertIs(self.reader.hideout(123), True)
                self.append(message(text, level), message("[WINDOW] Lost focus"))
                self.assertIs(self.reader.hideout(123), False)
                self.assertIs(MapLog(self.path).hideout(123), False)
        self.append(area("16:16:00", "HideoutLimestone"))
        self.assertIs(self.reader.hideout(123), True)

    def test_auto_scan_denies_incomplete_and_malformed_area_records(self):
        self.append(area("16:15:00", "HideoutLimestone"))
        self.assertIs(self.reader.hideout(123), True)
        leaving = message("Got Instance Details from login server", level="DEBUG")
        self.append(leaving[:-3])
        self.assertIsNone(self.reader.hideout(123))
        self.assertIsNone(self.reader.hideout(123))
        self.append(leaving[-3:])
        self.assertIs(self.reader.hideout(123), False)
        entering = area("16:16:00", "HideoutShoreline")
        self.append(entering[:-1])
        self.assertIsNone(self.reader.hideout(123))
        self.append(entering[-1:])
        self.assertIs(self.reader.hideout(123), True)
        self.append(area("99:99:99", "MapMire"))
        self.assertIsNone(self.reader.hideout(123))
        self.append(entering, message("Generating level 85 area", "DEBUG"))
        self.assertIsNone(self.reader.hideout(123))

    def test_auto_scan_ignores_chat_and_defers_run_calculations(self):
        spoof = area("16:15:00", "HideoutLimestone").decode("ascii").strip()
        self.append(area("16:14:00", "MapMire"), message("@private: " + spoof),
                    area("16:15:00", "HideoutLimestone").replace(b"[DEBUG", b"[INFO"))
        with patch("atlas.maplog._runs", side_effect=AssertionError), \
                patch("atlas.maplog.deepcopy", side_effect=AssertionError):
            self.assertIs(self.reader.hideout(123), False)
            self.append(area("16:15:00", "HideoutLimestone"),
                        message("@private: Connecting to instance server"))
            self.assertIs(self.reader.hideout(123), True)
        self.assertNotIn("private", repr(vars(self.reader)))
        run, = self.reader.state()["maps"]
        self.assertEqual((run["name"], run["seconds"]), ("Mire", 60))
        self.append(area("16:16:00", "MapSlick"))
        self.reader.state()
        self.assertIs(self.reader.hideout(123), False)

    def test_auto_scan_fails_closed_on_truncation_or_missing_and_rotated_log(self):
        self.append(area("16:15:00", "HideoutLimestone"))
        self.assertIs(self.reader.hideout(123), True)
        self.path.write_bytes(b"")
        self.assertIsNone(self.reader.hideout(123))
        self.append(area("16:16:00", "HideoutLimestone"))
        self.assertIs(self.reader.hideout(123), True)
        self.path.rename(self.path.with_suffix(".old"))
        self.assertIsNone(self.reader.hideout(123))
        self.append(message("[WINDOW] Gained focus"))
        self.assertIsNone(self.reader.hideout(123))
        self.append(area("16:17:00", "HideoutLimestone"))
        self.assertIs(self.reader.hideout(123), True)
        self.path.write_bytes(area("16:18:00", "MapMire") + message("[WINDOW] Gained focus"))
        self.assertIs(self.reader.hideout(123), False)

    def test_focus_replaces_an_old_install_and_tracks_multiple_returns(self):
        old = self.path.parent / "Old"
        game = self.path.parent / "Current"
        for folder in (old, game):
            (folder / "logs").mkdir(parents=True)
        # A stale PID may even match a new process after a reboot.
        (old / "logs/Client.txt").write_bytes(area("09:00:00", "MapOld") +
                                             area("09:05:00", "HideoutOld"))
        self.path = game / "logs/Client.txt"
        with patch("atlas.maplog._game_dirs", return_value=[old]), \
                patch("atlas.maplog._running_game", return_value=game) as resolve:
            log = MapLog()
            self.assertEqual(log.state()["maps"][0]["name"], "Old")
            self.assertIsNone(log.hideout(123))
            self.assertFalse(log.state()["available"])
            for hour, seed in (("11", 7), ("12", 8)):
                self.append(area(f"{hour}:00:00", "MapSlick", seed))
                self.assertIs(log.hideout(123), False)
                self.append(area(f"{hour}:05:00", "HideoutCanal"))
                self.assertIs(log.hideout(123), True)
            self.assertEqual([m["id"] for m in log.state()["maps"]], ["MapSlick-7", "MapSlick-8"])
            resolve.assert_called_once_with(123)

    def test_pid_change_switches_log_immediately_and_retries_are_limited(self):
        old, game = self.path.parent / "Old", self.path.parent / "Current"
        for folder in (old, game):
            (folder / "logs").mkdir(parents=True)
        (old / "logs/Client.txt").write_bytes(area("09:05:00", "HideoutOld", client=456))
        (game / "logs/Client.txt").write_bytes(area("11:00:00", "HideoutCanal"))
        with patch("atlas.maplog._game_dirs", return_value=[old]), \
                patch("atlas.maplog.monotonic", return_value=100) as clock, \
                patch("atlas.maplog._running_game", side_effect=[None, game, old]) as resolve:
            log = MapLog()
            for _ in range(40):
                self.assertIsNone(log.hideout(123))
            resolve.assert_called_once_with(123)
            clock.return_value += 10
            self.assertIs(log.hideout(123), True)
            self.assertIs(log.hideout(456), True)
            resolve.assert_called_with(456)
            self.assertEqual(resolve.call_count, 3)

    def test_explicit_log_never_performs_install_lookup(self):
        self.append(area("12:00:00", "HideoutCanal"))
        with patch("atlas.maplog._running_game", side_effect=AssertionError):
            self.assertIsNone(self.reader.hideout(456))
            self.assertIs(self.reader.hideout(123), True)

    def test_proton_trusts_only_the_given_log_or_the_focused_install(self):
        game = self.path.parent / "Game"
        (game / "logs").mkdir(parents=True)
        for file in (self.path, game / "logs" / "Client.txt"):
            file.write_bytes(area("12:00:00", "HideoutCanal"))
        with patch("atlas.maplog._LOG_PIDS", False), patch("atlas.maplog._game_dirs", return_value=[game]):
            self.assertIs(self.reader.hideout(4567), True)
            self.append(area("12:05:00", "MapRavine"))
            self.assertIs(self.reader.hideout(4567), False)
            with patch("atlas.maplog._running_game", return_value=None):
                found = MapLog()
                self.assertTrue(found.state()["available"])
                self.assertIsNone(found.hideout(4567))
            with patch("atlas.maplog._running_game", return_value=game):
                self.assertIs(MapLog().hideout(4567), True)

    def test_alternate_steam_library(self):
        root = self.path.parent / "Steam"
        (root / "steamapps").mkdir(parents=True)
        library = self.path.parent / "Another Library"
        game = library / "steamapps" / "common" / "Path of Exile 2"
        (game / "logs").mkdir(parents=True)
        (game / "logs" / "Client.txt").write_bytes(area("15:12:34", "MapHiddenGrotto"))
        folder = str(library).replace("\\", "\\\\")
        (root / "steamapps" / "libraryfolders.vdf").write_text(
            f'"libraryfolders" {{ "1" {{ "path" "{folder}" }} }}', encoding="utf-8")
        with patch("atlas.maplog._steam_roots", return_value=[root]), \
                patch("atlas.maplog._running_game", return_value=None):
            run, = MapLog().state()["maps"]
            self.assertEqual(run["name"], "Hidden Grotto")
