import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from service import check_files

REPO = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("prepare_runtime", REPO / "prepare-runtime.py")
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


class PanelImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / prepare.PANEL_ARCHIVE

    def write_archive(self, *, prefix="", extra=None, manifest_size=6):
        files = {"runtime/Game2/SpaceEngineers2.dll": b"engine",
                 "runtime/SE2-Licenses.txt": b"license"}
        manifest = {"EngineVersion": "4.0.0.3169",
                    "Files": [{"Path": path, "Bytes": len(content)} for path, content in files.items()]}
        manifest["Files"][0]["Bytes"] = manifest_size
        with zipfile.ZipFile(self.archive, "w") as bundle:
            bundle.writestr(prefix + "runtime-manifest.json", json.dumps(manifest))
            for path, data in files.items():
                bundle.writestr(prefix + path, data)
            if extra is not None:
                bundle.writestr(extra, b"unexpected")

    def test_both_standalone_archive_layouts(self):
        for prefix in ("", "standalone.1/"):
            with self.subTest(prefix=prefix):
                self.write_archive(prefix=prefix)
                package = self.root / (prefix or "bare")
                with patch.object(prepare, "ENGINE_HASH", hashlib.sha256(b"engine").hexdigest()):
                    runtime = prepare.extract_standalone(self.archive, package)
                self.assertEqual((runtime / "Game2/SpaceEngineers2.dll").read_bytes(), b"engine")

    def test_rejects_unsafe_paths_and_wrong_sizes_before_extraction(self):
        for options in ({"extra": "../outside"}, {"extra": "runtime\\Game2\\SpaceEngineers2.dll"},
                        {"manifest_size": 12}):
            with self.subTest(options=options):
                self.write_archive(**options)
                with self.assertRaises(ValueError):
                    prepare.extract_standalone(self.archive, self.root / "package")
                self.assertFalse((self.root / "package").exists())

    @unittest.skipUnless(os.name == "posix", "AMP importer uses Linux file locking")
    def test_resumes_partial_import_and_preserves_world_on_repeated_update(self):
        ready = self.root / prepare.IMPORT_READY
        for name in ("Game2/SpaceEngineers2.dll", "Game2/steam_appid.txt",
                     "GameData/Vanilla/Vanilla.vrgproj", "VRage/GameData/Engine/Engine.vrgproj",
                     "pulsar/Modern.bin", "pulsar/Modern/Local/linux-compat/plugin.dll",
                     "pulsar/Modern/Local/linux-compat/plugin.xml", "Plugin/Y51_SE2Online.dll",
                     "native/lib/libVRage.Physics.Native.so", "SE2-Licenses.txt", "se2-panel-v4.pyz"):
            path = ready / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("1133870" if path.name == "steam_appid.txt" else "fixture")
        (ready / "pulsar/Modern.bin").chmod(0o755)
        (ready / "Game2").rename(self.root / "Game2")
        (self.root / "se2-panel-v4.pyz").write_text("fixture")
        world = self.root / "profile/AppData/SaveGames/World/checkpoint"
        world.parent.mkdir(parents=True)
        world.write_bytes(b"saved world")

        prepare.import_from_panel(self.root)
        check_files(self.root)
        self.assertFalse(ready.exists())
        prepare.import_from_panel(self.root)
        self.assertEqual(world.read_bytes(), b"saved world")

    def test_panel_template_reuses_production_update_stages(self):
        def template(name):
            return dict(line.split("=", 1) for line in (REPO / name).read_text().splitlines())

        legacy = template("y51-se2.kvp")
        panel = template("y51-se2-panel.kvp")
        self.assertNotEqual(legacy["Meta.AppConfigId"], panel["Meta.AppConfigId"])
        self.assertEqual(panel["Meta.ConfigRoot"], "y51-se2-panel.kvp")
        self.assertEqual(panel["Meta.SpecificDockerImage"], "ghcr.io/vileider/se2-ubuntu-amp:panel-v1")
        self.assertEqual(panel["App.PreStartStages"], legacy["App.PreStartStages"])
        self.assertEqual(panel["App.UpdateSources"], "@IncludeJson[y51-se2-panel-updates.json]")
        stages = json.loads((REPO / "y51-se2-panel-updates.json").read_text())
        self.assertIn("--import-archive", stages[0]["UpdateSourceArgs"])
        self.assertEqual(stages[1:], json.loads((REPO / "y51-se2updates.json").read_text()))
