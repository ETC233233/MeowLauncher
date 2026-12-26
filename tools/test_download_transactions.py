"""Offline transactions through resource, pack, sidecar and worker entry points."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256, sha512
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml2 import horizon, loaders, modpack, net
from ml2.filelock import writer_lock

spec = importlib.util.spec_from_file_location("sidecar_transactions", ROOT / "MeowLauncher.WinUI/Backend/sidecar.py")
sidecar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sidecar)


class Fixture(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.enterContext(patch.dict(os.environ, APPDATA=workspace.name, LOCALAPPDATA=workspace.name,
                                     MEOW_PROXY_MODE="direct", MEOW_HORIZON_DIR=str(self.root / "horizon")))
        self.body = b"new mod"
        self.calls = []

    def fetch(self, url, tmp, progress=None):
        self.calls.append(url)
        body = self.body if url.endswith("/ok") else b"garbage"
        tmp.write_bytes(body)
        if progress:
            progress(3, len(body))
            progress(len(body), len(body))

    def version(self, pid, *files, deps=()):
        return {"id": pid + "-version", "project_id": pid,
                "files": [{"url": "https://example.invalid/ok", "filename": f, "size": len(self.body),
                           "hashes": {"sha512": sha512(self.body).hexdigest()}} for f in files],
                "dependencies": [{"project_id": d, "dependency_type": "required"} for d in deps],
                "loaders": ["fabric"], "game_versions": ["1.20.1"]}

    def test_resource_filename_rejects_windows_aliases_before_transfer(self):
        with patch.object(net, "_fetch_to") as download:
            for name in ["bad/jar.jar", "bad\\file.jar", "C:bad.jar", "NUL.jar", "com¹.jar", "name.jar.", "x\nj.jar"]:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    net.install_modrinth_version(self.version("a", name), self.root)
                with self.subTest(name=name), self.assertRaises(ValueError):
                    net.install_curseforge_file({"fileName": name}, self.root)
            download.assert_not_called()

    def test_curseforge_verifies_sha1_and_length_before_replacing(self):
        path = self.root / "mod.jar"
        path.write_bytes(b"old")
        f = {"fileName": path.name, "fileLength": 7, "hashes": [{"algo": 1, "value": sha1(self.body).hexdigest()}]}
        urls = ["https://fixture.invalid/bad", "https://fixture.invalid/ok"]
        with patch.object(net, "_fetch_to", side_effect=self.fetch), patch.object(net, "cf_file_urls", return_value=urls):
            self.assertEqual(net.install_curseforge_file(f, self.root).read_bytes(), self.body)
            self.assertEqual(self.calls, urls)
            f["fileLength"] = 99
            with self.assertRaisesRegex(RuntimeError, "大小"):
                net.install_curseforge_file(f, self.root)
        self.assertEqual(path.read_bytes(), self.body)
        self.assertEqual(list(self.root.glob("*.part")), [])

    def test_two_writers_verifying_same_destination_have_private_staging(self):
        gate = threading.Barrier(2)
        path = self.root / "shared.jar"
        paths = []
        def fetch(url, tmp, progress=None):
            paths.append(tmp)
            tmp.write_bytes(self.body if url.endswith("/good") else b"invalid")
            gate.wait(timeout=5)
        def download(route):
            return net._download("https://fixture.invalid/" + route, path, sha512=sha512(self.body).hexdigest())
        with patch.object(net, "_fetch_to", side_effect=fetch), ThreadPoolExecutor(2) as pool:
            a, b = pool.submit(download, "bad"), pool.submit(download, "good")
            with self.assertRaisesRegex(RuntimeError, "哈希"):
                a.result()
            self.assertEqual(b.result(), path)
        self.assertEqual(len(set(paths)), 2)
        self.assertEqual(path.read_bytes(), self.body)
        self.assertFalse(any(p.exists() for p in paths))

    def test_fast_source_corrupt_falls_back(self):
        bad, good = "https://fixture.invalid/bad", "https://fixture.invalid/ok"
        path = self.root / "file.jar"
        def verify(p):
            if p.read_bytes() != self.body:
                raise ValueError("bad file")
        with patch.object(net, "_race_source", return_value=bad), patch.object(net, "_fetch_to", side_effect=self.fetch):
            self.assertEqual(net._stream_race([good, bad], path, verify=verify).read_bytes(), self.body)
        self.assertEqual(self.calls, [bad, good])
        self.assertEqual(list(self.root.glob("*.part")), [])

    def pack(self, files):
        path = self.root / "pack.mrpack"
        info = {"formatVersion": 1, "game": "minecraft", "name": "pack",
                "dependencies": {"minecraft": "1.20.1"}, "files": files}
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("modrinth.index.json", json.dumps(info))
            archive.writestr("overrides/config/value.txt", "base")
            archive.writestr("client-overrides/config/value.txt", "client")
        return path

    def entry(self, path="mods/test.jar"):
        return {"path": path, "downloads": ["https://fixture.invalid/bad", "https://fixture.invalid/ok"],
                "hashes": {"sha512": sha512(self.body).hexdigest()}, "fileSize": len(self.body)}

    def test_mrpack_fallback_delta_progress_and_override_order(self):
        events = []
        files = [self.entry(), {"path": "server-only.jar", "env": {"client": "unsupported"}}]
        with patch.object(net, "_fetch_to", side_effect=self.fetch), patch.object(modpack, "_prepare_parent", return_value="1.20.1"):
            result = modpack.install_archive(self.pack(files), self.root, on_log=lambda _: None, on_progress=events.append)
        instance = Path(result["dir"])
        self.assertEqual((instance / "mods/test.jar").read_bytes(), self.body)
        self.assertEqual((instance / "config/value.txt").read_text(), "client")
        self.assertFalse((instance / "server-only.jar").exists())
        self.assertEqual(sum(events), len(self.body))
        self.assertEqual(len(self.calls), 2)

    def test_mrpack_duplicate_case_alias_rejected_before_downloading(self):
        with patch.object(net, "_fetch_to") as fetch, self.assertRaisesRegex(modpack.PackError, "重复"):
            modpack.install_archive(self.pack([self.entry(), self.entry("Mods/Test.jar")]), self.root, on_log=lambda _: None)
        fetch.assert_not_called()
        self.assertEqual(list((self.root / "versions").iterdir()), [])

    def test_corrupt_mrpack_does_not_publish_an_instance_or_replace_siblings(self):
        old = self.root / "versions" / "pack"
        old.mkdir(parents=True)
        (old / "world").write_bytes(b"save")
        entry = self.entry()
        entry["hashes"]["sha512"] = "0" * 128
        with patch.object(net, "_fetch_to", side_effect=self.fetch), self.assertRaisesRegex(modpack.PackError, "失败"):
            modpack.install_archive(self.pack([entry]), self.root, on_log=lambda _: None)
        self.assertEqual(list(old.parent.iterdir()), [old])
        self.assertEqual((old / "world").read_bytes(), b"save")

    def setup_mods(self):
        entries = {"main": self.version("main", "z-main.jar", "a-other.jar", deps=["dep"]),
                   "dep": self.version("dep", "z-dep.jar", "a-notdep.jar")}
        self.mods = self.root / "mods"
        self.mods.mkdir()
        self.enterContext(patch.object(sidecar, "_online_context", return_value=({}, net, self.root, "test", self.root, "1.20.1", "Fabric")))
        self.enterContext(patch.object(net, "mods_dir_for", return_value=self.mods))
        self.enterContext(patch.object(net, "modrinth_versions", side_effect=lambda p, **kw: [entries[p]]))
        self.enterContext(patch.object(net, "_fetch_to", side_effect=self.fetch))
        return entries

    def install(self, **options):
        return sidecar.install_online("modrinth", "main", "test", **options)

    def test_sidecar_preview_cards_and_install_use_same_first_primary(self):
        self.setup_mods()
        plan = self.install(plan_only=True)
        self.assertEqual(plan["dependencies"], ["z-dep.jar"])
        self.assertEqual(plan["dependencyCards"][0]["name"], "z-dep.jar")
        result = self.install(confirmation=plan["confirmation"])
        self.assertEqual(result["file"], "z-main.jar")
        self.assertEqual({p.name for p in self.mods.glob("*.jar")}, {"z-main.jar", "z-dep.jar"})
        self.assertEqual((self.mods / "z-main.jar").read_bytes(), self.body)

    def test_final_publish_failure_rolls_back_only_its_dependencies(self):
        self.setup_mods()
        main = self.mods / "z-main.jar"
        main.write_bytes(b"previous")
        other = self.mods / "existing.jar"
        other.write_bytes(b"keep")
        plan = self.install(plan_only=True)
        replace = os.replace
        def fail_main(src, dst):
            if Path(dst) == main:
                raise PermissionError("file in use")
            return replace(src, dst)
        with patch("os.replace", side_effect=fail_main), self.assertRaises(PermissionError):
            self.install(confirmation=plan["confirmation"])
        self.assertEqual(main.read_bytes(), b"previous")
        self.assertEqual(other.read_bytes(), b"keep")
        self.assertFalse((self.mods / "z-dep.jar").exists())
        self.assertFalse(any(self.root.glob(".meow-mod-*")))
        self.assertTrue(self.install(confirmation=plan["confirmation"])["ok"])

    def test_existing_corrupt_dependency_is_reported_not_replaced_or_ignored(self):
        self.setup_mods()
        dep = self.mods / "z-dep.jar"
        dep.write_bytes(b"damaged")  # Same size as the expected fixture.
        with self.assertRaisesRegex(RuntimeError, "哈希"):
            self.install()
        self.assertFalse((self.mods / "z-main.jar").exists())
        self.assertEqual(dep.read_bytes(), b"damaged")

    def test_competing_writer_is_not_overwritten(self):
        self.setup_mods()
        plan = self.install(plan_only=True)
        def race(url, tmp, progress=None):
            self.fetch(url, tmp, progress)
            (self.mods / "z-dep.jar").write_bytes(b"different")
        with patch.object(net, "_fetch_to", side_effect=race), self.assertRaisesRegex(RuntimeError, "不同内容"):
            self.install(confirmation=plan["confirmation"])
        self.assertEqual((self.mods / "z-dep.jar").read_bytes(), b"different")
        self.assertFalse((self.mods / "z-main.jar").exists())

    def test_horizon_refresh_exclusion_before_fetch_and_release(self):
        root = self.root / "horizon" / "release"
        root.mkdir(parents=True)
        lockpath = root / ".meow-refresh.lock"
        with writer_lock(lockpath), patch.object(net, "_download") as download:
            with self.assertRaisesRegex(RuntimeError, "另一个安装"):
                loaders.prefetch_installer("26.3", "horizon", on_log=lambda _: None)
            download.assert_not_called()
        with writer_lock(lockpath):
            pass

    def test_horizon_locked_package_keeps_both_old_manifest_files(self):
        def fetch(url, tmp, progress=None):
            name = url.rsplit("/", 1)[1]
            values = {horizon.ASSET_NAME: self.body,
                      "SHA256SUMS": f"{sha256(self.body).hexdigest()}  {horizon.ASSET_NAME}".encode(),
                      "SHA256SUMS.sig": b"fixture signature"}
            tmp.write_bytes(values[name])
        with patch.object(net, "_fetch_to", side_effect=fetch), patch.object(horizon, "verify_release_sums", return_value=True):
            archive = loaders.prefetch_installer("26.3", "horizon", on_log=lambda _: None)
            original = {p: p.read_bytes() for p in [archive, archive.with_name("SHA256SUMS"), archive.with_name("SHA256SUMS.sig")]}
            self.body = b"updated release"
            replace = os.replace
            def locked(src, dst):
                if Path(dst) == archive:
                    raise PermissionError("launcher in use")
                return replace(src, dst)
            with patch("os.replace", side_effect=locked):
                self.assertEqual(loaders.prefetch_installer("26.3", "horizon", on_log=lambda _: None), archive)
        self.assertEqual({p: p.read_bytes() for p in original}, original)
        self.assertFalse(any(archive.parent.glob(".refresh-*")))

    def test_archive_with_missing_hash_stops_before_fetch(self):
        entry = self.entry()
        entry.pop("hashes")
        with patch.object(net, "_fetch_to") as fetch, self.assertRaisesRegex(modpack.PackError, "校验"):
            modpack.install_archive(self.pack([entry]), self.root, on_log=lambda _: None)
        fetch.assert_not_called()

    def test_empty_url_is_a_failure_not_a_success(self):
        failed, done = [], []
        job = {"url": "", "dest": str(self.root / "missing.jar")}
        self.assertEqual(net.download_jobs_auto([job], on_file=done.append, on_fail=lambda d,e: failed.append(d)), 1)
        self.assertEqual(failed, [job["dest"]])
        self.assertFalse(done)

    def test_process_worker_uses_alternates_hashes_and_delta_counter(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                data = b"good" if self.path == "/ok" else b"x" * 27
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            def log_message(self, *args):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(srv.shutdown)
        base = "http://127.0.0.1:" + str(srv.server_port)
        job = {"urls": [base + "/bad", base + "/ok"], "dest": str(self.root / "worker.jar"),
               "sha512": sha512(b"good").hexdigest(), "size": 4}
        deltas, completed = [], []
        self.assertEqual(net.download_jobs_auto([job], many=1, on_bytes=deltas.append, on_file=completed.append), 0)
        self.assertEqual(sum(deltas), 4)
        self.assertEqual(completed, [job["dest"]])
        self.assertEqual(Path(job["dest"]).read_bytes(), b"good")
        self.assertFalse(any(self.root.glob("*.part")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
