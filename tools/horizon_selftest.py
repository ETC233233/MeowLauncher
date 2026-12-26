"""Offline checks for the shared downloader and the local Horizon installer."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "MeowLauncher.WinUI/Backend"))
import sidecar
from ml2 import core, horizon, isolation, loaders, net

BASE = "https://github.com/horizon-rust/horizon/releases/download/nightly"
MIRROR = "https://mirror.example/files/"


class HorizonDownload(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, MEOW_HORIZON_DIR=temp.name,
                                     MEOW_GITHUB_MIRROR=MIRROR, NO_PROXY="*"))
        self.requests = []
        self.bad = {}
        self.body = b"archive"
        self.enterContext(patch.object(net, "_fetch_to", side_effect=self.fetch))
        self.enterContext(patch.object(horizon, "verify_release_sums",
                                       side_effect=lambda data, sig: sig == b"signed"))

    def fetch(self, url, temp, progress=None):
        self.requests.append(url)
        name = url.rsplit("/", 1)[-1]
        digest = hashlib.sha256(self.body).hexdigest()
        contents = {"SHA256SUMS": f"{digest}  {horizon.ASSET_NAME}".encode(),
                    "SHA256SUMS.sig": b"signed", horizon.ASSET_NAME: self.body}
        temp.write_bytes(self.bad.get(url, contents[name]))

    def download(self):
        return loaders.prefetch_installer("26.3", "horizon", on_log=None)

    def test_mirror_and_direct(self):
        self.assertEqual(self.download().read_bytes(), self.body)
        self.assertEqual(len(self.requests), 3)
        self.assertTrue(all(url.startswith(MIRROR + BASE) for url in self.requests))
        self.requests.clear()
        os.environ["MEOW_GITHUB_MIRROR"] = ""
        self.download()
        self.assertEqual(self.requests, [BASE + "/SHA256SUMS", BASE + "/SHA256SUMS.sig"])

    def test_scope(self):
        for url in ("https://api.github.com/repos/a/b", "https://github.com/a/b",
                    "https://github.com.example/releases/download/a/b", MIRROR + BASE,
                    "https://piston-meta.mojang.com/v1/packages/x/26.3.json"):
            self.assertEqual(net.github_candidates(url), (url,))

    def test_bad_signature_retries_pair_before_archive(self):
        self.bad[MIRROR + BASE + "/SHA256SUMS.sig"] = b"bad"
        self.download()
        self.assertEqual(self.requests[2:], [BASE + "/" + name for name in
                                             ("SHA256SUMS", "SHA256SUMS.sig", horizon.ASSET_NAME)])

    def test_bad_archive_retries_original_with_hash_verification(self):
        self.bad[MIRROR + BASE + "/" + horizon.ASSET_NAME] = b"oops"
        self.assertEqual(self.download().read_bytes(), self.body)
        self.assertEqual(len(self.requests), 6)
        self.assertEqual(self.requests[-1], BASE + "/" + horizon.ASSET_NAME)

    def test_failed_refresh_preserves_verified_cache(self):
        original = self.download()
        self.body = b"new"
        for base in (MIRROR + BASE, BASE):
            self.bad[base + "/" + horizon.ASSET_NAME] = b"wrong"
        self.assertEqual(self.download().read_bytes(), b"archive")
        original.write_bytes(b"corrupt cache")
        with self.assertRaises(RuntimeError):
            self.download()

    def sample_package(self):
        local = self.root / "local.zip"
        with zipfile.ZipFile(local, "w") as z:
            for name in ("horizon-prepare.exe", "horizon-client.exe"):
                z.writestr("horizon-windows-x64/" + name, b"fixture")
        self.body = local.read_bytes()
        return self.download()

    API = {"minecraft": "26.3", "launch_api": "0.1.1"}

    def test_installer_waits_for_complete_refreshed_release(self):
        package = self.sample_package()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            for name in ("horizon-prepare.exe", "horizon-client.exe"):
                z.writestr("horizon-windows-x64/" + name, b"updated tool")
        self.body = archive.getvalue()
        publishing, resume = threading.Event(), threading.Event()
        replace = os.replace
        def pause(src, dst):
            if Path(dst) == package:
                publishing.set()
                if not resume.wait(5):
                    raise TimeoutError("fixture publication stalled")
            return replace(src, dst)
        with (patch.object(os, "replace", side_effect=pause),
              patch.object(horizon, "_run_json", return_value=self.API), ThreadPoolExecutor(2) as pool):
            refresh = pool.submit(self.download)
            self.assertTrue(publishing.wait(3))
            install = pool.submit(horizon.install_build, package)
            try:
                with self.assertRaises(TimeoutError):
                    install.result(timeout=.15)
            finally:
                resume.set()
            self.assertEqual(refresh.result(timeout=5), package)
            build = install.result(timeout=5)
        self.assertEqual(Path(build["client"]).read_bytes(), b"updated tool")

    def test_installer_repairs_corrupt_executable_from_verified_archive(self):
        package = self.sample_package()
        with patch.object(horizon, "_run_json", return_value=self.API):
            build = horizon.install_build(package)
            client = Path(build["client"])
            client.write_bytes(b"damaged")
            with self.assertRaises(RuntimeError):
                horizon.locate_build(build["buildKey"])
            horizon.install_build(package)
        self.assertEqual(client.read_bytes(), b"fixture")

    def test_legacy_build_upgrades_on_verified_reinstall(self):
        package = self.sample_package()
        with patch.object(horizon, "_run_json", return_value=self.API):
            build = horizon.install_build(package)
            metadata = Path(build["buildDir"]) / "build.json"
            legacy = json.loads(metadata.read_bytes())
            del legacy["toolSha256"]
            metadata.write_text(json.dumps(legacy))
            self.assertNotIn("toolSha256", horizon.locate_build(build["buildKey"]))
            upgraded = horizon.install_build(package)
        self.assertIn("toolSha256", upgraded)
        self.assertEqual(upgraded["buildKey"], build["buildKey"])

    def test_repair_rolls_back_if_publication_fails(self):
        package = self.sample_package()
        replace = os.replace
        def fail_publish(source, dest):
            if Path(source).name.startswith(".stage-"):
                raise OSError("file is in use")
            return replace(source, dest)
        with patch.object(horizon, "_run_json", return_value=self.API):
            build = horizon.install_build(package)
            client = Path(build["client"])
            client.write_bytes(b"previous")
            with patch.object(os, "replace", side_effect=fail_publish):
                with self.assertRaisesRegex(OSError, "file is in use"):
                    horizon.install_build(package)
            self.assertEqual(client.read_bytes(), b"previous")
            self.assertEqual(Path(build["prepare"]).read_bytes(), b"fixture")
            horizon.install_build(package)
            self.assertEqual(client.read_bytes(), b"fixture")

    def test_sidecar_verifies_and_repairs_only_the_pinned_local_archive(self):
        package = self.sample_package()
        mc, vid = self.root / "mc", "my-horizon"
        self.enterContext(patch.dict(os.environ, MEOW_MC_DIR=str(mc)))
        self.enterContext(patch.object(sidecar, "load_settings", return_value={}))
        self.enterContext(patch.object(net, "_download", side_effect=AssertionError("unexpected download")))
        with patch.object(horizon, "_run_json", return_value=self.API), patch.object(horizon, "check", return_value=(True, "")):
            build = horizon.install_build(package)
            profile = horizon.write_instance(mc, vid, build)
            before = profile.read_bytes()
            client = Path(build["client"])
            client.write_bytes(b"broken")
            self.assertFalse(sidecar.verify_version(vid)["clean"])
            self.assertTrue(sidecar.repair_version(vid)["ok"])
            self.assertTrue(sidecar.verify_version(vid)["clean"])
            self.assertEqual(client.read_bytes(), b"fixture")
            client.unlink()

            # A matching manifest but damaged archive must never get executed.
            original = package.read_bytes()
            package.write_bytes(b"broken archive")
            self.assertFalse(sidecar.repair_version(vid)["ok"])
            self.assertFalse(client.exists())
            package.write_bytes(original)

            # A newer nightly in cache must not substitute for the pinned build.
            digest = hashlib.sha256(b"next release").hexdigest()
            package.with_name("SHA256SUMS").write_bytes(f"{digest}  {horizon.ASSET_NAME}".encode())
            self.assertFalse(sidecar.repair_version(vid)["ok"])
            self.assertFalse(client.exists())
            self.assertEqual(profile.read_bytes(), before)

    def test_failed_probe_does_not_publish_partial_install(self):
        package = self.sample_package()
        key = f"nightly-{hashlib.sha256(self.body).hexdigest()[:12]}"
        target = self.root / "builds" / key
        with patch.object(horizon, "_run_json", side_effect=RuntimeError("probe failed")):
            with self.assertRaisesRegex(RuntimeError, "probe failed"):
                horizon.install_build(package)
        self.assertFalse(target.exists())

    def test_failed_repair_does_not_partially_overwrite_existing_build(self):
        package = self.sample_package()
        with patch.object(horizon, "_run_json", return_value=self.API):
            build = horizon.install_build(package)
        client, prepare = Path(build["client"]), Path(build["prepare"])
        client.unlink()
        prepare.write_bytes(b"previous")
        with patch.object(horizon, "_run_json", side_effect=RuntimeError("probe failed")):
            with self.assertRaisesRegex(RuntimeError, "probe failed"):
                horizon.install_build(package)
        self.assertFalse(client.exists())
        self.assertEqual(prepare.read_bytes(), b"previous")

    def test_concurrent_installers_publish_one_complete_build(self):
        package = self.sample_package()
        barrier = threading.Barrier(2)
        def install():
            barrier.wait(timeout=10)
            return horizon.install_build(package)
        with patch.object(horizon, "_run_json", return_value=self.API), ThreadPoolExecutor(2) as workers:
            futures = [workers.submit(install) for _ in range(2)]
            builds = [f.result(timeout=15) for f in futures]
        self.assertEqual(builds[0], builds[1])
        self.assertEqual(Path(builds[0]["prepare"]).read_bytes(), b"fixture")

    def test_concurrent_prepare_reuses_one_checked_resource_tree(self):
        build = {"buildKey": "nightly-001122334455", "prepare": "horizon-prepare.exe"}
        manifest, server = self.root / "version.json", self.root / "server.jar"
        manifest.write_text("{}")
        server.write_bytes(b"server")
        output = horizon.resources_dir(build["buildKey"])
        marker = output / "complete"
        barrier = threading.Barrier(2)
        def wait():
            time.sleep(.1)  # second caller arrives while the first is preparing
            marker.write_text("ready")
            return 0
        def fake_process(*args, **kwargs):
            return SimpleNamespace(stdout=io.StringIO(), stderr=io.StringIO(), wait=wait)
        def run():
            barrier.wait(timeout=5)
            return horizon.prepare(build, self.root, manifest, server)
        with (patch.object(horizon, "find_java_home", return_value=self.root),
              patch.object(horizon, "check", side_effect=lambda *args: (marker.exists(), "")),
              patch.object(horizon.subprocess, "Popen", side_effect=fake_process) as start,
              ThreadPoolExecutor(2) as workers):
            results = [f.result(timeout=10) for f in [workers.submit(run), workers.submit(run)]]
        self.assertEqual(start.call_count, 1)
        self.assertCountEqual([r["reused"] for r in results], [False, True])

    def test_install_and_launch_use_local_files(self):
        package = self.sample_package()
        self.enterContext(patch.object(net, "_download", side_effect=AssertionError("unexpected download")))
        with patch.object(horizon, "_run_json", return_value={"minecraft": "26.3", "launch_api": "0.1.1"}):
            build = horizon.install_build(package)
        self.assertEqual(horizon.install_build(package), build)
        name = "26.3-Horizon"
        profile = horizon.write_instance(self.root, name, build)
        version = SimpleNamespace(dir=profile.parent, raw=json.loads(profile.read_bytes()))
        with patch.object(horizon, "check", return_value=(True, "")), patch.object(horizon.subprocess, "Popen") as spawn:
            spawn.return_value.pid = 123
            result = horizon.launch(name, self.root, version, {"uuid": "fake", "access_token": "fixture-token"})
            self.assertEqual(result["pid"], 123)
            self.assertIn("--session-stdin", spawn.call_args.args[0])
            self.assertNotIn("fixture-token", str(spawn.call_args))
            self.assertNotIn("fixture-token", Path(result["log_path"]).read_text(encoding="utf-8"))
            spawn.return_value.stdin.write.assert_called_once()


class HorizonInstance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.mc = Path(temp.name)
        self.vid = "测试实例"
        self.key = "nightly-abcdef123456"
        self.enterContext(patch.dict(os.environ, MEOW_HORIZON_DIR=str(self.mc / "runtime"),
                                     APPDATA=temp.name, LOCALAPPDATA=temp.name, MEOW_MC_DIR=temp.name))
        self.profile = horizon.write_instance(self.mc, self.vid, {"buildKey": self.key, "launchApi": "0.1.1"})
        self.local = self.profile.parent
        self.settings = {"isolationDefault": "off", "perInstance": {self.vid: {"isolation": "off"}}}
        self.enterContext(patch.object(sidecar, "load_settings", return_value=self.settings))
        self.enterContext(patch.object(isolation, "_resolver", sidecar._isolation_resolver))
        self.network = self.enterContext(patch.object(net, "_download", side_effect=AssertionError("unexpected network")))
        self.java_scan = self.enterContext(patch.object(sidecar, "_version_file_gaps",
                                                        side_effect=AssertionError("unexpected Java scan")))

    def test_fresh_profile_matches_launch_directory_before_first_run(self):
        (self.mc / "mods").mkdir()
        (self.mc / "mods/other.jar").write_bytes(b"other")
        self.assertFalse((self.local / "logs").exists())
        self.assertEqual(sidecar._mods_context(self.vid)[2], self.local)
        self.assertEqual(sidecar._run_dir_of(self.vid)[0], self.local)
        self.assertEqual(Path(sidecar.list_packs(self.vid)["dir"]), self.local)
        self.assertEqual(sidecar.scan_versions(self.mc, self.settings)[0]["mods"], 0)
        self.assertEqual(isolation.saves_dir_for(self.mc, self.vid), self.local / "saves")
        self.assertEqual(isolation.resourcepacks_dir_for(self.mc, self.vid), self.local / "resourcepacks")

    def test_settings_cannot_move_horizon_worlds_to_shared_root(self):
        (self.local / "saves/world").mkdir(parents=True)
        (self.mc / "saves/other").mkdir(parents=True)
        self.assertEqual([row["name"] for row in sidecar.list_saves(self.vid)["saves"]], ["world"])
        before = sidecar.instance_launch_settings(self.vid)
        self.assertTrue(before["isolationFixed"])
        self.assertTrue(before["isolated"])
        self.assertEqual(before["isolation"], "on")
        with patch.object(isolation, "migrate_content") as move, patch.object(sidecar, "save_settings") as save:
            self.assertFalse(sidecar.set_instance_launch_settings(
                self.vid, {"useGlobal": True, "isolation": "off"})["ok"])
            save.assert_not_called()
            self.assertTrue(sidecar.set_instance_launch_settings(
                self.vid, {"useGlobal": True, "isolation": "follow"})["ok"])
            move.assert_not_called()
        self.assertTrue((self.local / "saves/world").exists())
        self.assertFalse((self.mc / "saves/world").exists())

    def test_same_name_java_profile_in_other_root_still_follows_settings(self):
        other = self.mc / "other"
        dst = other / "versions" / self.vid
        (dst / "logs").mkdir(parents=True)
        (dst / self.profile.name).write_text(json.dumps({"id": self.vid}))
        self.assertEqual(isolation.run_dir_for(other, self.vid), other)
        self.assertTrue(core.Version(self.mc, self.vid).is_isolated)
        self.assertFalse(core.Version(other, self.vid).is_isolated)

    def test_missing_java_parent_only_ignored_by_horizon(self):
        version = core.Version(self.mc, self.vid)
        self.assertEqual(version.base_version, "26.3")
        self.assertEqual(version.loader, "Horizon")
        self.profile.write_text(json.dumps({"id": self.vid, "inheritsFrom": "26.3"}))
        with self.assertRaises(FileNotFoundError):
            core.Version(self.mc, self.vid)

    def mock_build(self, ready):
        build = {"buildKey": self.key, "prepare": "test-prepare"}
        self.enterContext(patch.object(horizon, "locate_build", return_value=build))
        return self.enterContext(patch.object(horizon, "check", return_value=(ready, "check")))

    def test_verify_and_repair_reuse_prepared_runtime(self):
        check = self.mock_build(True)
        verified = sidecar.verify_version(self.vid)
        self.assertTrue(verified["ok"] and verified["clean"])
        self.assertEqual(verified["missing"], 0)
        check.assert_called_once_with(horizon.resources_dir(self.key), "test-prepare")
        self.assertTrue(sidecar.repair_version(self.vid)["ok"])
        self.network.assert_not_called()
        self.java_scan.assert_not_called()

    def test_missing_build_never_upgrades_to_another_nightly(self):
        self.assertFalse(sidecar.verify_version(self.vid)["ok"])
        result = sidecar.repair_version(self.vid)
        self.assertFalse(result["ok"])
        self.assertIn("运行时缺失", result["message"])
        self.network.assert_not_called()
        self.java_scan.assert_not_called()

    def test_repair_prepares_pinned_build_and_preserves_instance(self):
        self.mock_build(False)
        verified = sidecar.verify_version(self.vid)
        self.assertTrue(verified["ok"])
        self.assertFalse(verified["clean"])
        self.assertEqual(verified["missing"], 1)
        self.assertEqual(verified["samples"][0]["kind"], "horizon")
        before = self.profile.read_bytes()
        manifest = self.mc / "manifest.json"
        manifest.write_text(json.dumps({"id": "26.3"}))
        self.enterContext(patch.object(loaders, "horizon_manifest", return_value=manifest))
        self.enterContext(patch.object(loaders, "prefetch_horizon_server", return_value=self.mc / "server.jar"))
        install = self.enterContext(patch.object(net, "install_vanilla"))
        events = []
        with patch.object(horizon, "prepare") as prepare:
            result = sidecar.repair_version(self.vid, events.append)
            self.assertTrue(result["ok"], result)
            self.assertEqual(prepare.call_args.args[0]["buildKey"], self.key)
        self.assertTrue(events[-1].startswith("100|"))
        install.assert_called_once_with(self.mc, {"id": "26.3"}, preserve_profile=True)
        with patch.object(horizon, "prepare", side_effect=RuntimeError("failed")):
            self.assertFalse(sidecar.repair_version(self.vid)["ok"])
        self.assertEqual(before, self.profile.read_bytes())
        self.java_scan.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
