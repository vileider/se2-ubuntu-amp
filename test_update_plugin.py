from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zipfile import ZipFile

import update_plugin as updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plugin = self.root / "Plugin" / updater.DLL
        self.plugin.parent.mkdir()
        self.plugin.write_bytes(b"previous")
        engine = self.root / "Game2/SpaceEngineers2.dll"
        engine.parent.mkdir()
        engine.write_bytes(b"test engine")
        releases = Path(__file__).resolve().parent / "updates"
        self.release = json.loads((releases / updater.CHANNEL).read_bytes())
        self.release["engine_sha256"] = sha256(engine.read_bytes()).hexdigest()
        package = releases / f"Y51-SE2Online-{self.release['version']}-AMP.zip"
        self.download = Mock(return_value=package.read_bytes())

    def test_install_and_repeat_preserves_backup(self):
        updater.update(self.root, self.release, self.download)
        self.assertEqual(sha256(self.plugin.read_bytes()).hexdigest(), self.release["dll_sha256"])
        updater.update(self.root, self.release, self.download)
        self.download.assert_called_once()
        self.assertEqual(self.plugin.with_suffix(".dll.previous").read_bytes(), b"previous")

    def paired(self, dll=b"patched DLL", bridge=b"native bridge"):
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            archive.writestr(updater.DLL, dll)
            archive.writestr(updater.HAVOK, bridge)
            archive.writestr(updater.LICENSE, b"license")
        bundle = output.getvalue()
        release = dict(self.release, dll_sha256=sha256(dll).hexdigest(),
                       havok_sha256=sha256(bridge).hexdigest(), zip_sha256=sha256(bundle).hexdigest())
        return release, Mock(return_value=bundle)

    @unittest.skipUnless(os.name == "posix", "AMP uses Linux symbolic links")
    def test_paired_release_switches_both_and_rolls_back_together(self):
        first, first_download = self.paired()
        second, second_download = self.paired(b"next patched DLL", b"next native bridge")
        updater.update(self.root, first, first_download)
        previous_generation = self.plugin.resolve()
        self.assertEqual(previous_generation.read_bytes(), b"patched DLL")
        self.assertEqual(previous_generation.with_name(updater.HAVOK).read_bytes(), b"native bridge")
        self.assertNotEqual(previous_generation.parent, self.plugin.parent)
        updater.update(self.root, second, second_download)
        updater.update(self.root, second, second_download)
        second_download.assert_called_once()
        self.assertEqual(self.plugin.read_bytes(), b"next patched DLL")
        self.assertEqual(self.plugin.resolve().with_name(updater.HAVOK).read_bytes(), b"next native bridge")
        self.plugin.with_suffix(".dll.previous").replace(self.plugin)
        self.assertEqual(self.plugin.resolve(), previous_generation)
        self.assertEqual(self.plugin.resolve().with_name(updater.HAVOK).read_bytes(), b"native bridge")

    @unittest.skipUnless(os.name == "posix", "AMP uses Linux symbolic links")
    def test_failed_switch_leaves_previous_pair_selected(self):
        old, download_old = self.paired()
        updater.update(self.root, old, download_old)
        previous_generation = self.plugin.resolve()
        latest, download_latest = self.paired(b"another DLL", b"another bridge")
        real_replace = os.replace

        def fail_only_on_selection(source, target):
            if target == self.plugin:
                raise OSError("interrupted")
            real_replace(source, target)

        with patch.object(updater.os, "replace", side_effect=fail_only_on_selection), self.assertRaises(OSError):
            updater.update(self.root, latest, download_latest)
        self.assertEqual(self.plugin.resolve(), previous_generation)
        self.assertEqual(previous_generation.with_name(updater.HAVOK).read_bytes(), b"native bridge")

    def test_bad_bridge_checksum_prevents_replacing_dll(self):
        release, download = self.paired()
        with self.assertRaisesRegex(ValueError, r"libY51[.]Havok[.]Linux[.]so checksum mismatch"):
            updater.update(self.root, {**release, "havok_sha256": "wrong"}, download)
        self.assertEqual(self.plugin.read_bytes(), b"previous")

    def test_default_picks_havok_channel_and_only_falls_back_for_missing_channel(self):
        paired, _ = self.paired()
        download = Mock(return_value=json.dumps(paired).encode())
        self.assertEqual(updater.read_channel(download), paired)
        download.assert_called_once_with(f"{updater.UPDATES}/{updater.HAVOK_CHANNEL}", 8192)
        missing = HTTPError(updater.HAVOK_CHANNEL, 404, "missing", {}, None)
        download.side_effect = [missing, json.dumps(self.release).encode()]
        self.assertEqual(updater.read_channel(download), self.release)
        unavailable = HTTPError(updater.HAVOK_CHANNEL, 503, "unavailable", {}, None)
        download.side_effect = unavailable
        with self.assertRaises(HTTPError):
            updater.read_channel(download)

    def test_invalid_release_keeps_installed_plugin(self):
        for key in ("engine_sha256", "zip_sha256", "dll_sha256"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                updater.update(self.root, dict(self.release, **{key: "incorrect"}), self.download)
            self.assertEqual(self.plugin.read_bytes(), b"previous")
            self.assertFalse(self.plugin.with_suffix(".dll.previous").exists())
