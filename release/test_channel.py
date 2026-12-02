from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import channel


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.stable = root / "stable.json"
        self.stable.write_text('{"version":"0.18.9"}')
        patched = patch.object(channel, "CHANNEL", self.stable)
        patched.start()
        self.addCleanup(patched.stop)
        self.artifact = root / "build"
        self.artifact.mkdir()
        archive = self.artifact / "package.zip"
        with ZipFile(archive, "w") as package:
            package.writestr(channel.DLL, b"linux")
            package.writestr("LICENSE-Y51.txt", b"license")
        self.release = {"version": "0.18.10", "engine_sha256": channel.ENGINE_SHA,
                        "zip_sha256": sha256(archive.read_bytes()).hexdigest(),
                        "dll_sha256": sha256(b"linux").hexdigest(), "source_commit": "a" * 40}

    def promote(self):
        (self.artifact / "channel.json").write_text(json.dumps(self.release))
        channel.promote(self.artifact, self.release["version"])

    def test_publish_and_retry_same_source(self):
        self.promote()
        self.promote()
        self.assertEqual(json.loads(self.stable.read_bytes()), self.release)
        self.release["source_commit"] = "b" * 40
        with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
            self.promote()

    def test_rejected_candidate_leaves_current_channel(self):
        for key, value in (("version", "0.18.8"), ("engine_sha256", "different"), ("dll_sha256", "incorrect"),
                           ("zip_sha256", "incorrect"), ("source_commit", "")):
            with self.subTest(key=key), patch.dict(self.release, {key: value}):
                with self.assertRaises(ValueError):
                    self.promote()
                self.assertEqual(json.loads(self.stable.read_bytes()), {"version": "0.18.9"})
                self.assertEqual(list(self.stable.parent.glob("*.zip")), [])
