"""Offline checks for the shared downloader and the local Horizon installer."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml2 import horizon, loaders, net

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

    def test_install_and_launch_use_local_files(self):
        local = self.root / "local.zip"
        with zipfile.ZipFile(local, "w") as z:
            for name in ("horizon-prepare.exe", "horizon-client.exe"):
                z.writestr("horizon-windows-x64/" + name, b"fixture")
        self.body = local.read_bytes()
        package = self.download()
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
