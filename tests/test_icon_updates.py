"""Verify that cached and newly supplied icons use the same checksum pins."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import setup_data


class IconUpdateTests(unittest.TestCase):
    def test_only_pinned_encodings_are_accepted(self):
        manifest = {"idol": {
            "file": "icon.png", "url": "https://web.poecdn.com/gen/image/icon.png",
            "sha256": sha256(b"original").hexdigest(),
            "alternate_sha256": sha256(b"reencoded").hexdigest(),
        }}
        with TemporaryDirectory() as tmp, patch.object(setup_data, "ROOT", Path(tmp).resolve()):
            source = setup_data.ROOT / "icon.png"
            cached = setup_data.ROOT / "data/supplement/idol.png"
            for content in (b"original", b"reencoded"):
                source.write_bytes(content)
                setup_data.install_icons(manifest, source.parent)
                self.assertEqual(cached.read_bytes(), content)
                source.unlink()
                setup_data.install_icons(manifest, source.parent)
                cached.write_bytes(b"stale")

            source.write_bytes(b"unknown")
            with self.assertRaisesRegex(ValueError, "Icon checksum failed"):
                setup_data.install_icons(manifest, source.parent)
            self.assertEqual(cached.read_bytes(), b"stale")
