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

    def append(self, *lines):
        with self.path.open("ab") as file:
            file.writelines(lines)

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
