from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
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

    def test_forbidden_feed_uses_announced_server_release(self):
        forbidden = HTTPError(channel.FEED, 403, "Forbidden", {}, None)
        message = "Version 0.18.14: fixes\n\nFor SE2 4.0.0.3169 (server runtime 4.0.0.3169). Protocol 21."
        for text, accepted in ((message, True), (message.replace("3169", "3170"), False),
                               (message.replace("server runtime", "client"), False)):
            with self.subTest(text=text), patch.object(channel, "release_json", side_effect=[
                forbidden, [{"commit": {"message": text}, "sha": "a" * 40}],
            ]):
                if accepted:
                    self.assertEqual(channel.latest(), "0.18.14")
                else:
                    with self.assertRaises(ValueError):
                        channel.latest()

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

    def test_havok_promotion_preserves_the_legacy_channel(self):
        archive = self.artifact / "package.zip"
        with ZipFile(archive, "a") as package:
            package.writestr(channel.HAVOK, b"bridge")
        paired = self.stable.with_name("stable-havok.json")
        self.release.update(version=channel.HAVOK_VERSION, source_commit=channel.HAVOK_COMMIT,
                            zip_sha256=sha256(archive.read_bytes()).hexdigest(),
                            havok_sha256=sha256(b"bridge").hexdigest())
        with patch.object(channel, "HAVOK_CHANNEL", paired):
            self.promote()
            self.promote()
        self.assertEqual(json.loads(self.stable.read_bytes()), {"version": "0.18.9"})
        self.assertEqual(json.loads(paired.read_bytes()), self.release)
        self.assertTrue(paired.with_name(f"Y51-SE2Online-{channel.HAVOK_VERSION}-Havok-AMP.zip").is_file())

    def test_rejected_candidate_leaves_current_channel(self):
        for key, value in (("version", "0.18.8"), ("engine_sha256", "different"), ("dll_sha256", "incorrect"),
                           ("zip_sha256", "incorrect"), ("source_commit", "")):
            with self.subTest(key=key), patch.dict(self.release, {key: value}):
                with self.assertRaises(ValueError):
                    self.promote()
                self.assertEqual(json.loads(self.stable.read_bytes()), {"version": "0.18.9"})
                self.assertEqual(list(self.stable.parent.glob("*.zip")), [])
