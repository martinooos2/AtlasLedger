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
from atlas.scans import Scanner
from tests.test_learning import grid


@contextmanager
def serving(folder):
    with LocalApp(folder, Scanner(ROOT), window=SimpleNamespace(available=False)) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@unittest.skipUnless((ROOT / "data/cache/catalog.json").is_file(), "Local templates unavailable")
class ReviewEndpointTests(unittest.TestCase):
    def request(self, server, path, body=None, *, authenticated=True, expected=200):
        headers = {"X-Atlas": server.token} if authenticated else {}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        with closing(HTTPConnection(server.host, timeout=15)) as conn:
            conn.request("GET" if body is None else "POST", "/api/" + path, body, headers)
            with conn.getresponse() as response:
                self.assertEqual(response.status, expected, path)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                return json.load(response)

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
            for endpoint in ("boot", "scans", "learning"):
                self.assertNotIn(encoded, json.dumps(self.request(server, endpoint)))
            for name in ("scans", "inventory", "learning"):
                self.assertNotIn(encoded, (folder / (name + ".json")).read_text(encoding="utf-8"))
            # A legacy reading of the same slot must never borrow a later preview.
            legacy = dict(scan, id=str(uuid4()))
            server.data.put("scans", [legacy, *server.data.read("scans", [])])
        with serving(folder) as restarted:
            self.assertEqual(self.request(restarted, path), images)
            self.assertEqual(self.request(restarted, "review-images/" + legacy["id"] + "/inventory"), {})
