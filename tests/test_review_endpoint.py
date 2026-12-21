"""Exercise review images through a private local server with synthetic inventory art."""
from base64 import b64decode
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from uuid import uuid4

from PIL import Image

from app import LocalApp, ROOT
from atlas.profiles import Profiles
from atlas.scans import LocalData
from atlas.scans import Scanner
from tests.test_learning import grid


@contextmanager
def serving(folder, profiles=None):
    with LocalApp(folder, Scanner(ROOT), window=SimpleNamespace(available=False), profiles=profiles) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
class ReviewEndpointTests(unittest.TestCase):
    def request(self, server, path, body=None, *, authenticated=True, expected=200, token=None):
        headers = {"X-Atlas": token or server.token} if authenticated else {}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        with closing(HTTPConnection(server.host, timeout=15)) as conn:
            conn.request("GET" if body is None else "POST", "/api/" + path, body, headers)
            with conn.getresponse() as response:
                self.assertEqual(response.status, expected, path)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                return json.load(response)

    def test_boot_prices_with_isolated_data_dir_and_managed_profile(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            isolated = home / "volume"
            with serving(isolated) as server:
                first = self.request(server, "boot")
                self.assertIsNone(first["profiles"])
                self.assertEqual(first["market"]["essence"]["count"], 82)
                self.assertFalse((isolated / "market.json").exists())
            profiles = Profiles(home / "user", home / "app", search_roots=[])
            with serving(profiles.root, profiles) as server:
                self.assertEqual(self.request(server, "boot")["market"], first["market"])

    def test_import_private_slot_crop_survives_correction_teaching_and_restart(self):
        tmp = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        with serving(folder) as server:
            source = BytesIO()
            with grid(2, 4) as frame:
                metadata = Image.Exif()
                metadata[270] = "test-only"
                frame.save(source, "PNG", exif=metadata)
            scan = self.request(server, "import", source.getvalue())
            self.assertIsNone(scan["tab"])
            path = "review-images/" + scan["id"] + "/inventory"
            self.request(server, path, authenticated=False, expected=403)
            images = self.request(server, path)
            self.assertEqual(set(images), {"2:4"})
            encoded = images["2:4"]
            with Image.open(BytesIO(b64decode(encoded, validate=True))) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertLessEqual(max(image.size), 64)
                self.assertNotIn("exif", image.info)
                # The white stack digit is in the top left, above the synthetic artwork.
                corner = image.crop((0, 0, image.width // 2, image.height // 3))
                self.assertGreater(corner.convert("L").getextrema()[1], 150)
            self.assertEqual(self.request(server, "review-images/" + scan["id"] + "/currency"), {})
            self.assertEqual(self.request(server, f"review-images/{uuid4()}/inventory"), {})
            self.assertNotIn(encoded, json.dumps(scan))
            for action in ("correct", "teach"):
                edit = dict(action=action, scan_id=scan["id"], kind="inventory", row=2, col=4,
                            quantity=3, name="Chaos Orb")
                result = self.request(server, "learning", edit)
                self.assertNotIn(encoded, json.dumps(result))
                self.assertEqual(self.request(server, path), images)
            for endpoint in ("boot", "scans"):
                self.assertNotIn(encoded, json.dumps(self.request(server, endpoint)))
            for name in ("scans", "inventory"):
                self.assertNotIn(encoded, (folder / (name + ".json")).read_text(encoding="utf-8"))
            self.assertEqual(self.request(server, "learning")["entries"][0]["thumbnail"], encoded)
            shared = self.request(server, "learning/export")
            self.assertNotIn(encoded, json.dumps(shared))
            self.assertNotIn(scan["id"], json.dumps(shared))
            self.assertEqual(self.request(server, "learning/import", shared)["skipped"], 1)
            # A legacy reading of the same slot must never borrow a later preview.
            legacy = dict(scan, id=str(uuid4()))
            server.data.put("scans", [legacy, *server.data.read("scans", [])])
        with serving(folder) as restarted:
            self.assertEqual(self.request(restarted, path), images)
            self.assertEqual(self.request(restarted, "review-images/" + legacy["id"] + "/inventory"), {})
            self.assertEqual(self.request(restarted, "learning")["entries"][0]["thumbnail"], encoded)

    def test_profile_selection_is_private_and_old_windows_cannot_edit_the_new_profile(self):
        tmp = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        root, app = home / "user", home / "new"
        previous = LocalData(home / "Atlas Ledger" / "local")
        previous.put("prices", {"chaos": .1})
        previous.put("learning", [dict(item_id="manual-relic", name="Relic", kind="inventory",
                                       row=1, col=1, fingerprint="a"*82)])
        profiles = Profiles(root, app, [home])
        with serving(root, profiles) as server:
            server.start_capture()
            old_token = server.token
            info = self.request(server, "boot")["profiles"]
            self.assertTrue(info["pending"])
            self.request(server, "prices", {"chaos": .8}, expected=400)
            self.request(server, "profiles/discover", {"path": ""}, authenticated=False, expected=403)
            self.request(server, "profiles/apply", {"active": "default"}, authenticated=False, expected=403)
            self.request(server, "learning/export", authenticated=False, expected=403)
            self.request(server, "learning/import", {}, authenticated=False, expected=403)
            key = info["candidates"][0]["id"]
            counts = self.request(server, "profiles/apply", {"imports": [key], "active": key})
            self.assertEqual(counts["added"], 1)
            self.request(server, "prices", {"chaos": 99}, expected=403, token=old_token)
            self.assertEqual(self.request(server, "boot")["prices"], {"chaos": .1})
            self.assertEqual(self.request(server, "tracking")["custom"]["manual-relic"], "Relic")
            shared = self.request(server, "learning/export")
            self.request(server, "learning/import", dict(shared, version=999), expected=400)
            self.assertEqual(self.request(server, "learning/export"), shared)
            self.request(server, "profiles/apply", {"active": "default"})
            self.assertEqual(self.request(server, "boot")["prices"], {})
            self.assertEqual(self.request(server, "learning/export"), shared)
            self.assertEqual(self.request(server, "learning/import", shared)["added"], 0)
            self.assertIs(server.scanner.learning, server.learning)
            self.assertIs(server.capture.data, server.data)
            self.assertIs(server.snapshots.data, server.data)
            self.assertIs(server.tracking.data, server.data)
            self.assertIs(server.wealth.data, server.data)
        self.assertEqual(Profiles(root, app, [home]).active, "default")
        self.assertEqual(previous.read("prices", {}), {"chaos": .1})

    def test_stash_recovery_clear_and_included_examples_end_to_end(self):
        with TemporaryDirectory(dir=ROOT / "tests") as temp:
            folder = Path(temp)
            data = LocalData(folder)
            data.put("stash/currency", dict(scan_id=str(uuid4()), when="2026-12-01T10:00:00+00:00",
                     kind="currency", items=[dict(id="divine", name="Divine Orb", quantity=5)]))
            with serving(folder) as server:
                self.request(server, "stash/clear", {"confirm": True}, authenticated=False, expected=403)
                for payload in ({}, {"confirm": False}, {"confirm": 1}, {"confirm": True, "other": 1}):
                    self.request(server, "stash/clear", payload, expected=400)
                self.assertEqual(self.request(server, "boot")["scans"][0]["tab"]["kind"], "currency")
                info = self.request(server, "learning")
                self.assertTrue(info["starter_enabled"])
                self.assertEqual(len(info["starter"]), 14)
                self.assertNotIn("fingerprint", json.dumps(info))
                self.assertEqual(self.request(server, "learning/export")["entries"], [])
                self.request(server, "learning/starter", {"enabled": "false"}, expected=400)
                self.request(server, "learning/starter", {"enabled": False})
                result = self.request(server, "stash/clear", {"confirm": True})
                self.assertEqual(result["cleared"], 1)
                self.assertEqual(result["scans"], [])
            with serving(folder) as server:
                self.assertEqual(self.request(server, "boot")["scans"], [])
                self.assertFalse(self.request(server, "learning")["starter_enabled"])
                self.assertEqual(self.request(server, "learning/starter", {"enabled": True}), info)
