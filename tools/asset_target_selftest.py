"""Actual sidecar CLI with two synthetic roots, no network or live user settings."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SIDECAR = REPO / "MeowLauncher.WinUI" / "Backend" / "sidecar.py"


class AssetTarget(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.a, self.b = (self.base / s for s in ("game A", "game B"))
        self.vid, self.world = "same", "world"
        for root in (self.a, self.b):
            run = self.run_dir(root)
            (run / "saves" / self.world).mkdir(parents=True)
            (run / f"{self.vid}.json").write_text('{"id":"same"}')
            (root / "saves" / self.world).mkdir(parents=True)
        self.source = self.base / "本地 1.zip"
        self.source.write_bytes(b"fixture")
        self.settings = self.base / "MeowLauncher" / "settings4.json"
        self.settings.parent.mkdir()
        self.isolation("on")

    def isolation(self, value):
        self.settings.write_text(json.dumps(dict(mcDir=str(self.a), isolationDefault=value, selected=self.vid)))

    def run_dir(self, root):
        return root / "versions" / self.vid

    def call(self, root, *args):
        env = dict(os.environ, APPDATA=str(self.base), LOCALAPPDATA=str(self.base / "local"), MEOW_MC_DIR=str(root))
        cmd = [sys.executable, "-X", "utf8", str(SIDECAR), *map(str, args)]
        result = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, check=True, timeout=12)
        return json.loads(result.stdout.decode("utf8"))

    def test_mod_import_toggle_and_recycle_pin_root_and_run(self):
        run = self.run_dir(self.b)
        source = self.base / "demo.jar"
        source.write_bytes(b"B")
        for directory in (self.run_dir(self.a) / "mods", self.b / "mods"):
            directory.mkdir()
            (directory / source.name).write_bytes(b"untouched")
        self.assertTrue(self.call(self.b, "--import-asset", "mod", self.vid, source, run)["ok"])
        self.isolation("off")
        for cmd in (("--import-asset", "mod", self.vid, source, run),
                    ("--toggle-mod", source.name, self.vid, run), ("--delete-mod", source.name, self.vid, run)):
            self.assertFalse(self.call(self.b, *cmd)["ok"])
        self.isolation("on")
        self.assertTrue(self.call(self.b, "--toggle-mod", source.name, self.vid, run)["ok"])
        self.assertTrue(self.call(self.b, "--delete-mod", "demo.jar.disabled", self.vid, run)["ok"])
        self.assertEqual((self.b / ".recycle" / "mods" / "demo.jar.disabled").read_bytes(), b"B")
        for directory in (self.run_dir(self.a) / "mods", self.b / "mods"):
            self.assertEqual((directory / source.name).read_bytes(), b"untouched")
            self.assertEqual(len(list(directory.iterdir())), 1)

    def test_concurrent_same_name_imports_preserve_both_files_but_datapacks_refuse_duplicate(self):
        run = self.run_dir(self.b)
        paths = []
        for i in range(4):
            d = self.base / str(i)
            d.mkdir()
            path = d / "same.zip"
            path.write_bytes(bytes([i]) * 65536)
            paths.append(path)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda path: self.call(self.b, "--import-asset", "resourcepack",
                                                          self.vid, path, run), paths))
            packs = list(pool.map(lambda path: self.call(self.b, "--datapack-install", self.vid,
                                                         self.world, path, run), paths))
        self.assertTrue(all(result["ok"] for result in results))
        self.assertEqual(len({result["path"] for result in results}), 4)
        for src, result in zip(paths, results):
            self.assertEqual(Path(result["path"]).read_bytes(), src.read_bytes())
        self.assertEqual(sum(result["ok"] for result in packs), 1)
        winner = next((src, result) for src, result in zip(paths, packs) if result["ok"])
        self.assertEqual(Path(winner[1]["path"]).read_bytes(), winner[0].read_bytes())

    def test_unreadable_store_is_not_a_successful_logout_snapshot(self):
        # Fresh store / signed out is a valid result. Malformed settings must
        # not masquerade as a successful empty account (shell caches old data).
        self.settings.write_text("{}")
        empty = self.call(self.a, "--snapshot")
        self.assertTrue(empty["ok"])
        self.assertIsNone(empty["account"])
        self.settings.write_text("{")
        env = dict(os.environ, APPDATA=str(self.base), LOCALAPPDATA=str(self.base / "local"), MEOW_MC_DIR=str(self.a))
        result = subprocess.run([sys.executable, "-X", "utf8", str(SIDECAR), "--snapshot"],
                                cwd=REPO, env=env, capture_output=True, timeout=12)
        self.assertTrue(result.returncode != 0 or not json.loads(result.stdout.decode("utf8"))["ok"])

    def test_same_name_in_two_roots(self):
        run = self.run_dir(self.b)
        result = self.call(self.b, "--packs", self.vid)
        self.assertTrue(result["ok"])
        self.assertEqual(Path(result["savesDir"]), run / "saves")
        result = self.call(self.b, "--datapack-install", self.vid, self.world, self.source, run)
        self.assertTrue(result["ok"], result)
        dest = Path(result["path"])
        self.assertEqual(dest, run / "saves" / self.world / "datapacks" / self.source.name)
        self.assertEqual(dest.read_bytes(), self.source.read_bytes())
        self.assertFalse((self.run_dir(self.a) / "saves" / self.world / "datapacks").exists())
        self.assertFalse((self.b / "saves" / self.world / "datapacks").exists())

    def test_isolation_changed_during_picker(self):
        old = self.run_dir(self.b)
        self.isolation("off")
        for args in (("--import-asset", "resourcepack", self.vid, self.source, old),
                     ("--datapack-install", self.vid, self.world, self.source, old)):
            self.assertFalse(self.call(self.b, *args)["ok"])
        self.assertFalse((self.b / "resourcepacks").exists())
        self.assertFalse((self.b / "saves" / self.world / "datapacks").exists())

    def test_removed_instance_never_falls_back_to_shared_world(self):
        run = self.run_dir(self.b)
        (run / f"{self.vid}.json").unlink()
        for args in (("--packs", self.vid), ("--import-asset", "shaderpack", self.vid, self.source, run),
                     ("--datapack-install", self.vid, self.world, self.source, run)):
            self.assertFalse(self.call(self.b, *args)["ok"])
        self.assertFalse((run / "shaderpacks").exists())
        self.assertFalse((self.b / "saves" / self.world / "datapacks").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
