"""Synthetic launch and release-name regressions. No real credentials, network or game processes."""
import hashlib
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "MeowLauncher.WinUI/Backend")]
import sidecar
from ml2 import core, health, mcmod_names, net


class LaunchCache(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "names.json"
        self.enterContext(patch.object(mcmod_names, "cache_path", return_value=self.cache))
        self.enterContext(patch.object(net, "mojang_versions", return_value=[{"id": "26.4.1", "type": "release"}]))

    def test_new_major_ignores_weekly_ttl_and_retries_daily(self):
        self.cache.write_text(json.dumps({"fetched": time.time(), "versions": {"26.2": {"codename": "混沌立方"}}}))
        html = 'version-content-block<span class="name">26.3</span><div class="content">26.3是奔赴荒野的正式版</div>'
        with patch.object(mcmod_names, "_read_all", return_value=html) as read:
            self.assertTrue(mcmod_names.refresh()["refreshed"])
            self.assertFalse(mcmod_names.refresh()["refreshed"])
            read.assert_called_once()
            saved = json.loads(self.cache.read_bytes())
            self.assertEqual(saved["versions"]["26.2"]["codename"], "混沌立方")
            with patch.object(time, "time", return_value=saved["fetched"] + 86401):
                self.assertFalse(mcmod_names.is_fresh(self.cache, "26.4"))
                self.assertTrue(mcmod_names.is_fresh(self.cache, "26.3"))

    def test_failed_refresh_preserves_names(self):
        before = b'{"versions":{"26.4":{"codename":"Deep Freeze"}}}'
        self.cache.write_bytes(before)
        with patch.object(mcmod_names, "_read_all", side_effect=TimeoutError()):
            self.assertFalse(mcmod_names.refresh(force=True)["ok"])
        self.assertEqual(self.cache.read_bytes(), before)

    def fixture(self, corrupt=False):
        directory = self.root / "versions/test"
        directory.mkdir(parents=True)
        (directory / "test.jar").write_bytes(b"client")
        (directory / "test.json").write_text(json.dumps({"id": "test", "assetIndex": {"id": "test"},
            "javaVersion": {"majorVersion": 21}, "libraries": []}))
        digest = hashlib.sha1(b"asset").hexdigest()
        index = self.root / "assets/indexes/test.json"
        index.parent.mkdir(parents=True)
        index.write_text(json.dumps({"objects": {"a": {"hash": digest, "size": 5}}}))
        path = self.root / "assets/objects" / digest[:2] / digest
        path.parent.mkdir(parents=True)
        path.write_bytes(b"wrong" if corrupt else b"asset")
        java = self.root / "java.exe"
        java.write_bytes(b"fixture")
        settings = {"accounts": [{"type": "offline", "name": "Example"}]}
        for name, result in {"_prune_running": [], "game_dir": self.root, "load_settings": settings,
                             "active_account": settings["accounts"][0], "settings_path": self.root / "settings.json",
                             "_set_priority": None, "_instance_tuning": SimpleNamespace(
                                 memory_mb=2048, java_path=str(java), jvm="", jvm_auto=False)}.items():
            self.enterContext(patch.object(sidecar, name, return_value=result))
        self.enterContext(patch.object(core, "java_details", return_value={"major": 21, "arch": core.system_arch()}))
        self.launcher = self.enterContext(patch.object(core, "Launcher"))
        self.launcher.return_value.start.return_value.pid = 0
        self.launcher.return_value.log_path = ""
        self.scan = self.enterContext(patch.object(health, "version_gaps", wraps=health.version_gaps))
        self.download = self.enterContext(patch.object(net, "_download"))
        return path

    def test_clean_one_scan_no_download(self):
        self.fixture()
        events = []
        self.assertTrue(sidecar.launch_version("test", events.append, auto_repair=True)["ok"])
        self.scan.assert_called_once()
        self.download.assert_not_called()
        self.assertEqual([s.split("|")[-1] for s in events if s.startswith("3|")], ["等待游戏窗口"])

    def test_recovery_retries_with_exact_selected_exe_and_original_instance(self):
        self.fixture()
        runtime = self.root / "自定义运行时" / "bin"
        runtime.mkdir(parents=True)
        returned = runtime / "java.exe"
        returned.write_bytes(b"fixture")
        (runtime / "javaw.exe").write_bytes(b"not selected")
        with patch.object(sidecar, "_auto_java", side_effect=AssertionError("must not rediscover")):
            self.assertTrue(sidecar.launch_version("test", java_once=str(returned))["ok"])
        version, options = self.launcher.call_args.args
        self.assertEqual(version.dir, self.root / "versions" / "test")
        self.assertEqual(options.java, returned)
        self.assertEqual(options.version_id, "test")

    def test_same_size_corruption_requires_verified_repair(self):
        path = self.fixture(corrupt=True)
        self.download.side_effect = lambda url, dest, **kw: dest.write_bytes(b"asset")
        self.assertTrue(sidecar.launch_version("test", auto_repair=True)["ok"])
        self.assertEqual(path.read_bytes(), b"asset")
        self.assertEqual(self.scan.call_count, 2)
        self.launcher.return_value.start.assert_called_once()

    def test_manual_check_is_read_only_and_repair_verifies_again(self):
        path = self.fixture(corrupt=True)
        report = sidecar.verify_version("test")
        self.assertTrue(report["ok"])
        self.assertFalse(report["clean"])
        self.assertEqual(report["missingAssets"], 1)
        self.assertEqual(report["samples"], [{"kind": "asset", "name": "a"}])
        self.assertEqual(path.read_bytes(), b"wrong")
        self.download.assert_not_called()
        self.assertFalse(sidecar.repair_version("test")["ok"])
        self.download.side_effect = lambda url, dest, **kw: dest.write_bytes(b"asset")
        self.assertTrue(sidecar.repair_version("test")["ok"])
        self.assertTrue(sidecar.verify_version("test")["clean"])
        self.launcher.assert_not_called()

    def test_failed_repair_stops_launch(self):
        self.fixture(corrupt=True)
        self.assertFalse(sidecar.launch_version("test", auto_repair=True)["ok"])
        self.launcher.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
