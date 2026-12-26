"""离线验证真实安装编排与进度事件，使用临时实例、模拟网络和外部安装器。"""
from pathlib import Path
from unittest.mock import patch
import hashlib
import importlib.util
import json
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml2 import horizon, loaders, net

spec = importlib.util.spec_from_file_location("install_sidecar", ROOT / "MeowLauncher.WinUI/Backend/sidecar.py")
sidecar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sidecar)


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.mc = Path(temp.name)
        self.versions = self.mc / "versions"
        self.events = []
        self.meta = {"id": "26.3", "libraries": [], "downloads": {"client": {"url": "mock", "size": 3}}}
        self.stub(sidecar, "load_settings", return_value={})
        self.stub(sidecar, "game_dir", return_value=self.mc)
        self.lookup = self.stub(net, "mojang_versions", return_value=[dict(id="26.3", url="test")])
        self.stub(net, "mojang_version_json", return_value=self.meta)
        self.transfer = self.stub(net, "_download", side_effect=self.download)

    def stub(self, obj, name, **kwargs):
        return self.enterContext(patch.object(obj, name, **kwargs))

    def download(self, url, dest, progress, **kwargs):
        progress(1, 3)
        dest.write_bytes(b"jar")
        progress(3, 3)

    def install(self, loader="vanilla", **kwargs):
        return sidecar.install_version("26.3", loader, emit=self.events.append, **kwargs)

    def check_events(self):
        steps = self.events[0].split("|", 1)[1].split(";")
        done = set()
        overall = []
        titles = []
        for event in self.events[1:]:
            if event.startswith("@log|"):
                continue
            self.assertNotRegex(event, r"\[安装\]|\[下载\]|\.jar|https?://|JSON|@live")
            if event.startswith("@step|"):
                _, i, state, pct, _ = event.split("|", 4)
                self.assertNotIn(i, done)
                if state in ("2", "3"):
                    done.add(i)
            elif event.startswith("@stat|"):
                overall.append(float(event.split("|")[1]))
            else:
                number, title = event.split("|")
                overall.append(float(number))
                titles.append(title)
        self.assertEqual(len(done), len(steps))
        self.assertEqual(overall, sorted(overall))
        self.assertLess(max(overall), 100)
        if "检查游戏文件" in steps:
            self.assertEqual(titles[-2:], ["保存实例", "检查游戏文件"])
        else:
            self.assertEqual(titles[-1], "保存实例")
        return titles

    def test_duplicate_rejected_before_lookup(self):
        (self.versions / "existing").mkdir(parents=True)
        self.assertFalse(self.install(custom_name="existing")["ok"])
        self.lookup.assert_not_called()

    def test_named_vanilla_keeps_original_and_renames_jar(self):
        base = self.versions / "26.3"
        base.mkdir(parents=True)
        (base / "26.3.json").write_text("original")
        result = self.install(custom_name="new")
        self.assertEqual(result["version"], "new")
        self.assertEqual((base / "26.3.json").read_text(), "original")
        self.assertEqual((self.versions / "new/new.jar").read_bytes(), b"jar")
        self.assertEqual(json.loads((self.versions / "new/new.json").read_text())["clientVersion"], "26.3")
        self.assertEqual(self.check_events(), ["检查安装目录", "获取版本信息", "检查本地文件", "下载游戏文件", "保存实例", "检查游戏文件"])

    def test_final_check_marks_missing_file_as_failed(self):
        self.stub(sidecar, "_version_file_gaps", return_value={"gaps": [{"kind": "library"}]})
        with self.assertRaisesRegex(RuntimeError, "没有下载地址") as err:
            self.install(custom_name="new")
        self.assertEqual(err.exception.install_stage, "检查游戏文件")
        index = self.events[0].split("|", 1)[1].split(";").index("检查游戏文件")
        self.assertTrue(self.events[-1].startswith(f"@step|{index}|3|"))

    def test_failed_default_download_retries_under_same_name(self):
        self.transfer.side_effect = OSError("offline")
        with self.assertRaises(OSError):
            self.install()
        self.assertFalse((self.versions / "26.3").exists())
        self.transfer.side_effect = self.download
        self.assertTrue(self.install()["ok"])
        self.assertEqual((self.versions / "26.3/26.3.jar").read_bytes(), b"jar")

    def test_final_verification_failure_never_publishes_and_both_names_retry(self):
        for custom in ("", "named"):
            public = custom or "26.3"
            with self.subTest(public=public):
                def interrupt(mc, stage, ui):
                    self.assertFalse((self.versions / public).exists())
                    self.assertNotIn(stage, [r["id"] for r in sidecar.scan_versions(mc, {})])
                    raise RuntimeError("verify interrupted")
                with patch.object(sidecar, "_fill_install_gaps", side_effect=interrupt):
                    with self.assertRaisesRegex(RuntimeError, "verify interrupted"):
                        self.install(custom_name=custom)
                self.assertFalse((self.versions / public).exists())
                self.assertTrue(self.install(custom_name=custom)["ok"])
                self.assertEqual((self.versions / public / f"{public}.jar").read_bytes(), b"jar")

    def test_late_destination_collision_keeps_existing_content(self):
        def create_competing(mc, stage, ui):
            concurrent = self.versions / "concurrent"
            concurrent.mkdir()
            (concurrent / "world.dat").write_bytes(b"world")
        with patch.object(sidecar, "_fill_install_gaps", side_effect=create_competing):
            with self.assertRaises(FileExistsError):
                self.install(custom_name="concurrent")
        self.assertEqual((self.versions / "concurrent/world.dat").read_bytes(), b"world")
        self.assertFalse((self.versions / "concurrent/concurrent.json").exists())

    def test_download_failure_does_not_publish_or_move_original(self):
        base = self.versions / "26.3"
        base.mkdir(parents=True)
        (base / "keep").write_text("saved")
        self.transfer.side_effect = OSError("offline")
        with self.assertRaises(OSError) as err:
            self.install(custom_name="new")
        self.assertEqual(err.exception.install_stage, "下载游戏主文件")
        self.assertEqual((base / "keep").read_text(), "saved")
        self.assertFalse((self.versions / "new").exists())
        self.assertTrue((self.mc / ".meow-archive/vanilla-install/MOVES.csv").is_file())
        self.assertFalse(any("保存实例" in event for event in self.events[1:]))

    def loader(self, mc, vid, kind, lv, name, log):
        self.assertTrue((self.versions / "26.3/26.3.jar").exists())
        log("[安装] java -jar installer.jar")
        log("[下载] https://example.invalid/library.jar")
        folder = self.versions / name
        folder.mkdir()
        (folder / (name + ".json")).write_text(json.dumps({"id": name, "inheritsFrom": vid}))
        return name

    def test_forge_parallel_fetch_then_install(self):
        barrier = threading.Barrier(2, timeout=3)
        def fetch(*args, **kwargs):
            barrier.wait()
            return Path("forge.jar")
        def transfer(*args, **kwargs):
            barrier.wait()
            self.download(*args, **kwargs)
        self.transfer.side_effect = transfer
        self.stub(loaders, "prefetch_installer", side_effect=fetch)
        seed = self.stub(loaders, "_preseed_installer_libs")
        self.stub(sidecar, "_install_new_loader", side_effect=self.loader)
        self.install("forge", custom_name="new")
        seed.assert_called_once()
        self.assertEqual(self.check_events()[-3:], ["安装 Forge", "保存实例", "检查游戏文件"])

    def test_neoforge_retry_before_install(self):
        fetch = self.stub(loaders, "prefetch_installer", side_effect=[TimeoutError(), Path("neo.jar")])
        self.stub(loaders, "_preseed_installer_libs")
        self.stub(sidecar, "_install_new_loader", side_effect=self.loader)
        self.install("neoforge", custom_name="new")
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.check_events()[-3:], ["安装 NeoForge", "保存实例", "检查游戏文件"])

    def test_api_download_then_copy(self):
        file = self.mc / "api.jar"
        file.write_bytes(b"mod")
        self.stub(sidecar, "_download_loader_api", return_value=file)
        self.stub(sidecar, "_install_new_loader", side_effect=self.loader)
        self.stub(sidecar, "_mods_context", return_value=(self.mc, "new", self.versions / "new"))
        self.install("fabric", custom_name="new", with_prereq=True)
        self.assertEqual((self.versions / "new/mods/api.jar").read_bytes(), b"mod")
        self.assertEqual(self.check_events()[-4:], ["安装 Fabric", "安装 Fabric API", "保存实例", "检查游戏文件"])

    def test_optional_api_failure_stays_visible(self):
        self.stub(sidecar, "_download_loader_api", side_effect=OSError("offline"))
        self.stub(sidecar, "_install_new_loader", side_effect=self.loader)
        result = self.install("quilt", custom_name="new", with_prereq=True)
        self.assertTrue(result["ok"])
        self.assertIn("未能下载", result["message"])
        self.assertEqual(self.check_events()[-3:], ["安装 Quilt", "保存实例", "检查游戏文件"])

    def test_horizon_preparation_precedes_instance(self):
        path = self.mc / "manifest.json"
        path.write_text(json.dumps(self.meta))
        self.stub(loaders, "horizon_manifest", return_value=path)
        self.stub(loaders, "prefetch_installer", return_value="package")
        self.stub(loaders, "prefetch_horizon_server", return_value="server")
        self.stub(horizon, "install_build", return_value={"buildKey": "key"})
        def prepare(*args, on_log, on_progress):
            self.assertFalse((self.versions / "new").exists())
            on_log("[安装] 完成")
            for value in (0, .5, .1, 1):
                on_progress(value)
        self.stub(horizon, "prepare", side_effect=prepare)
        self.install("horizon", custom_name="new")
        self.assertEqual(self.check_events()[-3:], ["安装 Horizon", "准备 Horizon 资源", "保存实例"])

    def prepare_indexes(self):
        path = self.mc / "assets/indexes/34.json"
        path.parent.mkdir(parents=True)
        old = b'{"objects":{},"v":1}'
        pinned = b'{"objects":{},"v":2}'
        path.write_bytes(old)
        self.meta["assetIndex"] = dict(id="34", url="mock-index", size=len(pinned),
                                       sha1=hashlib.sha1(pinned).hexdigest())
        return path, old, pinned

    def test_horizon_restores_index_and_reuses_cached_copy(self):
        path, old, pinned = self.prepare_indexes()

        def download(url, dest, progress, **kwargs):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(pinned if url == "mock-index" else b"jar")

        self.transfer.side_effect = download
        for attempt in range(2):
            if attempt:
                self.transfer.reset_mock()
                self.transfer.side_effect = AssertionError("unexpected repeat download")
            with net.preserve_asset_index(self.mc, self.meta):
                net.install_vanilla(self.mc, self.meta, preserve_profile=True)
                self.assertEqual(path.read_bytes(), pinned)
            self.assertEqual(path.read_bytes(), old)
        self.transfer.assert_not_called()

    def test_horizon_restores_index_on_prepare_error(self):
        path, old, pinned = self.prepare_indexes()
        with self.assertRaisesRegex(RuntimeError, "prepare failed"):
            with net.preserve_asset_index(self.mc, self.meta):
                path.write_bytes(pinned)
                raise RuntimeError("prepare failed")
        self.assertEqual(path.read_bytes(), old)

    def freeze_index_stats(self, path):
        # Same-size rewrites can share all the file identity/time fields on Windows.
        initial = path.stat()
        real_stat = Path.stat

        def stat(file, *args, **kwargs):
            return initial if file == path else real_stat(file, *args, **kwargs)

        self.enterContext(patch.object(Path, "stat", stat))

    def test_horizon_rollback_with_identical_file_stats(self):
        path, old, pinned = self.prepare_indexes()
        self.freeze_index_stats(path)
        with net.preserve_asset_index(self.mc, self.meta):
            path.write_bytes(pinned)
        self.assertEqual(path.read_bytes(), old)

    def test_horizon_does_not_restore_over_same_stat_concurrent_update(self):
        path, _, pinned = self.prepare_indexes()
        newer = b'{"objects":{},"v":3}'
        self.freeze_index_stats(path)
        with net.preserve_asset_index(self.mc, self.meta):
            path.write_bytes(pinned)
            self.assertTrue(net.valid_file(path, self.meta["assetIndex"]["sha1"]))
            path.write_bytes(newer)
        self.assertEqual(path.read_bytes(), newer)

    def test_horizon_preserves_another_writers_index(self):
        path, _, pinned = self.prepare_indexes()
        newer = b'{"objects":{},"v":3}'
        with net.preserve_asset_index(self.mc, self.meta):
            path.write_bytes(pinned)
            path.write_bytes(newer)
        self.assertEqual(path.read_bytes(), newer)

    def test_pack_diagnostic_lines_do_not_replace_phase(self):
        def run(path, emit):
            for line in ("@phase|下载整合包文件", "@progress|50|1/2", "[安装] 完成", "raw command"):
                emit(line)
            return {"ok": False, "message": "test"}
        self.stub(sidecar, "import_modpack", side_effect=run)
        self.stub(sidecar, "_install_isolation_resolver")
        send = self.stub(sidecar, "_emit_json")
        sidecar.main(["--import-modpack", "test.zip", "--progress"])
        rows = [call.args[0] for call in send.call_args_list]
        self.assertEqual(rows[-1]["errorStage"], "下载整合包文件")
        self.assertEqual([r["stage"] for r in rows[:-1] if not r["stage"].startswith("@log|")],
                         ["@phase|下载整合包文件", "@progress|50|1/2"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
