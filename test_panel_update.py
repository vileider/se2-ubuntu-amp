import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("panel_update", ROOT / "enable-panel-update.py")
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)
STAGES = json.loads((ROOT / "y51-se2updates.json").read_bytes())
ORIGINAL = b"A=1\r\nApp.UpdateSources=[]\r\nB=2\r\n"


class PanelUpdateTests(unittest.TestCase):
    def test_patch_and_backup_are_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "GenericModule.kvp"
            cfg.write_bytes(ORIGINAL)
            panel.install(cfg, STAGES)
            panel.install(cfg, STAGES)
            data = cfg.read_bytes()
            self.assertEqual(json.loads(panel.setting(data)[1]), STAGES)
            self.assertEqual(panel.SETTING.sub(b"App.UpdateSources=[]", data), ORIGINAL)
            self.assertEqual([p.read_bytes() for p in cfg.parent.glob("*.before-y51-*")], [ORIGINAL])

    def test_migrates_existing_stock_update_stages(self):
        legacy = [{**STAGES[0], "UpdateSourceData": panel.LEGACY_UPDATER}, *STAGES[1:]]
        for stages in (legacy[:2], legacy):
            data = ORIGINAL.replace(b"[]", json.dumps(stages).encode())
            self.assertTrue(panel.needs_change(data, STAGES))

    def test_refresh_only_replaces_the_managed_downloader_in_a_custom_pipeline(self):
        old = dict(STAGES[0], UpdateSourceData=panel.LEGACY_UPDATER, OverwriteExistingFiles=False,
                   SkipOnFailure=True, ExtraSerializedField="leave this alone")
        before = {"UpdateSource": "Executable", "UpdateStageName": "Local preparation"}
        between = {"UpdateSource": "FetchURL", "UpdateStageName": "Local add-on", "UpdateSourceArgs": "addon.py"}
        after = {"UpdateSource": "Executable", "UpdateStageName": "Local verification"}
        custom = [before, old, between, STAGES[1], after]
        expected = [before, dict(old, UpdateSourceData=STAGES[0]["UpdateSourceData"],
                                OverwriteExistingFiles=True, SkipOnFailure=False), between, STAGES[1], after]
        raw = ORIGINAL.replace(b"[]", json.dumps(custom).encode())
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "GenericModule.kvp"
            cfg.write_bytes(raw)
            self.assertTrue(panel.needs_change(raw, STAGES))
            panel.install(cfg, STAGES)
            self.assertEqual(json.loads(panel.setting(cfg.read_bytes())[1]), expected)
            self.assertFalse(panel.needs_change(cfg.read_bytes(), STAGES))
            self.assertEqual([p.read_bytes() for p in cfg.parent.glob("*.before-y51-*")], [raw])

    def test_refreshes_amp_serialized_numeric_stages(self):
        numeric = [{**step, "UpdateSource": {"FetchURL": 1, "Executable": 8}[step["UpdateSource"]]}
                   for step in STAGES]
        numeric[0]["UpdateSourceData"] = panel.LEGACY_UPDATER
        expected = [{**numeric[0], "UpdateSourceData": STAGES[0]["UpdateSourceData"]}, *numeric[1:]]
        self.assertEqual(panel.planned_stages(numeric, STAGES), expected)
        self.assertEqual(panel.planned_stages(expected, STAGES), expected)

    def test_rejects_duplicate_managed_downloaders_or_a_reversed_pipeline(self):
        for stages in ([*STAGES, STAGES[0]], [STAGES[1], STAGES[0]]):
            with self.subTest(stages=stages), self.assertRaisesRegex(ValueError, "preserving update stages"):
                panel.planned_stages(stages, STAGES)

    def test_rejects_custom_and_duplicate_settings(self):
        for data in (ORIGINAL.replace(b"[]", b'[{"UpdateSource":"Other"}]'), ORIGINAL * 2):
            with self.subTest(data=data), self.assertRaises(ValueError):
                panel.needs_change(data, STAGES)

    def test_updates_between_stop_and_start_and_checks_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            inst = home / ".ampdata/instances/Test01"
            game = inst / "SpaceEngineers2"
            (game / "Game2").mkdir(parents=True)
            (game / "Game2/SpaceEngineers2.dll").touch()
            (game / "state").mkdir()
            cfg = inst / "GenericModule.kvp"
            cfg.write_bytes(ORIGINAL)

            def manager(cmd, check):
                if cmd[1] == "-q":
                    self.assertEqual(cfg.read_bytes(), ORIGINAL)
                else:
                    self.assertFalse(panel.needs_change(cfg.read_bytes(), STAGES))

            with (
                patch.object(Path, "home", return_value=home),
                patch.object(panel.os, "geteuid", return_value=cfg.stat().st_uid, create=True),
                patch.dict(panel.sys.modules, {"fcntl": Mock(LOCK_EX=2, LOCK_NB=4)}),
                patch.object(panel, "running", side_effect=[True, False]),
                patch.object(panel.subprocess, "run", side_effect=manager) as commands,
                patch.object(panel.subprocess, "check_output", side_effect=lambda cmd: cfg.read_bytes()) as read,
            ):
                panel.main("Test01")
            self.assertEqual([call.args[0][1] for call in commands.call_args_list], ["-q", "-s"])
            self.assertEqual(read.call_args.args[0][:3], ["docker", "exec", "AMP_Test01"])
