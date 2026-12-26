"""Offline lifecycle tests: real sidecar commands, independent roots and failure rollback."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "MeowLauncher.WinUI/Backend/sidecar.py"
sys.path[:0] = [str(ROOT), str(CLI.parent)]
import sidecar
from ml2 import core, isolation, health
from ml2.launch_profile import instance_key
from ml2.state_io import lock_file


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.a, self.b = self.tmp / "root A", self.tmp / "root B"
        self.enterContext(patch.dict(os.environ, APPDATA=str(self.tmp), LOCALAPPDATA=str(self.tmp),
                                    MEOW_MC_DIR=str(self.a)))
        self.save({"mcDir": str(self.a)})

    def save(self, value):
        path = sidecar.settings_path()
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def profile(self, vid, root=None, **metadata):
        path = (root or self.a) / "versions" / vid
        path.mkdir(exist_ok=True, parents=True)
        (path / (vid + ".json")).write_text(json.dumps({"id": vid, **metadata}), encoding="utf-8")
        return path

    def cli(self, *args):
        line = subprocess.check_output([sys.executable, str(CLI), *args], cwd=ROOT)
        return json.loads(line)

    def symlink(self, link, target, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except OSError as exc:
            self.skipTest(f"Fixture symlink not permitted: {exc}")

    def test_snapshot_deduplicates_alias_roots_but_not_distinct_instances(self):
        self.profile("same")
        self.profile("same", self.b)
        alias = self.tmp / "alias"
        self.symlink(alias, self.a, True)
        env_roots = [str(self.a), str(alias), str(self.b)]
        with patch.dict(os.environ, MEOW_MC_DIRS=json.dumps(env_roots)):
            result = self.cli("--snapshot")
        self.assertTrue(result["ok"], result)
        self.assertCountEqual([(v["id"], Path(v["root"])) for v in result["versions"]],
                              [("same", self.a), ("same", self.b)])

    def test_nested_wrapper_is_management_only_not_a_second_root(self):
        self.profile("normal")
        wrapper = self.profile("pack", libraries=[{"name": "net.minecraftforge:forge:1.20"}])
        inner = wrapper / ".minecraft"
        self.profile("inner-only", inner)
        self.profile("pack", self.b)
        # Even a wrapper without an outer JSON must be visible in management.
        (self.a / "versions" / "bare" / ".minecraft").mkdir(parents=True)
        self.save({"mcDir": str(self.a), "selected": "pack", "mcDirs": [str(self.a), str(self.b)]})
        scan = self.cli("--scan-dir", str(self.a))
        self.assertEqual([v["id"] for v in scan["versions"]], ["normal"])
        self.assertCountEqual([v["id"] for v in scan["invalidVersions"]], ["pack", "bare"])
        for row in scan["invalidVersions"]:
            self.assertFalse(row["valid"])
            self.assertEqual(row["invalidReason"], "NESTED_GAME_DIR")
            self.assertNotIn("loader", row)
        snap = self.cli("--snapshot")
        self.assertTrue(snap["selectionBlocked"], snap)
        self.assertIsNone(snap["current"])
        self.assertCountEqual([(Path(v["root"]), v["id"]) for v in snap["versions"]],
                              [(self.a, "normal"), (self.b, "pack")])
        # User chooses the other valid root explicitly; same ID is not itself an error.
        with patch.dict(os.environ, MEOW_MC_DIR=str(self.b)):
            self.assertTrue(self.cli("--select-version", "pack")["ok"])
            self.assertEqual(Path(self.cli("--snapshot")["current"]["root"]), self.b)
        moved = self.tmp / "relocated pack"
        wrapper.rename(moved)
        chosen = moved / ".minecraft"
        self.assertTrue(self.cli("--set-dir", str(chosen))["ok"])
        with patch.dict(os.environ, MEOW_MC_DIR=str(chosen)):
            self.assertTrue(self.cli("--select-version", "inner-only")["ok"])
            self.assertEqual(Path(self.cli("--snapshot")["current"]["root"]), chosen)

    def test_old_snapshot_and_checked_repair_cannot_bypass_new_nested_marker(self):
        wrapper = self.profile("looks-valid", mainClass="example.Main", libraries=[])
        self.save({"mcDir": str(self.a), "selected": "looks-valid"})
        self.assertEqual(self.cli("--snapshot")["current"]["id"], "looks-valid")
        cached = core.Version(self.a, "looks-valid")
        self.profile("private-inner", wrapper / ".minecraft")
        def contents():
            return {p.relative_to(self.tmp): (p.stat().st_mtime_ns, p.read_bytes()) if p.is_file()
                    else None for p in self.tmp.rglob("*")}
        before = contents()
        for args in [("--verify-version",), ("--repair-version",), ("--select-version",), ("--launch",)]:
            result = self.cli(*args, "looks-valid", "--auto-repair", "--progress")
            self.assertFalse(result["ok"], result)
            self.assertFalse(result["clean"])
            self.assertEqual(result["errorCode"], "NESTED_GAME_DIR")
            self.assertEqual(result["message"], sidecar.NESTED_GAME_DIR_HINT)
        with patch.object(core.Version, "_read_profile", side_effect=AssertionError("read profile")), \
                patch.object(sidecar, "_version_file_gaps", side_effect=AssertionError("ran verification")), \
                patch.object(sidecar, "_prune_running", side_effect=AssertionError("ran launch")):
            self.assertFalse(sidecar.repair_version("looks-valid", checked={"version": cached, "gaps": []})["ok"])
            with self.assertRaises(sidecar.NestedGameDirectoryError):
                core.Version(self.a, "looks-valid")
            with self.assertRaises(sidecar.NestedGameDirectoryError):
                isolation.run_dir_for(self.a, "looks-valid")
            self.assertFalse(sidecar.launch_version("looks-valid", auto_repair=True)["ok"])
        self.assertEqual(before, contents(), "Refusal must not change settings, create a lock, or touch game files")

    def test_scan_refuses_wrapper_without_opening_outer_or_inner_profile(self):
        wrapper = self.profile("wrap")
        self.profile("other", wrapper / ".minecraft")
        with patch("builtins.open", side_effect=AssertionError("opened profile")), \
                patch.object(Path, "read_text", side_effect=AssertionError("read profile")):
            rows = sidecar.scan_versions(self.a, {}, diagnostics=True)
            self.assertEqual([(r["id"], r["valid"]) for r in rows], [("wrap", False)])
        # Only the immediate instance/.minecraft marker counts; never recurse
        # into e.g. a saved backup in a valid instance.
        valid = self.profile("vanilla")
        self.profile("backup", valid / "backups" / ".minecraft")
        self.assertEqual([v["id"] for v in self.cli("--scan-dir", str(self.a))["versions"]], ["vanilla"])

    def test_alias_root_legacy_keys_and_java_survive_rename(self):
        self.profile("old")
        alias = self.tmp / "alias"
        self.symlink(alias, self.a, True)
        # Explicit old-style keys (prior to canonical root implementation).
        key = os.path.normcase(os.path.abspath(alias)) + "|old"
        self.save({"mcDir": str(self.a), "selected": "old", "perInstance": {
            key: {"mem": 16000, "useGlobal": False, "isolation": "on",
                  "javaByRoot": {str(alias): "java fixture"}}},
                   "lastPlayed": {key: 123}})
        self.assertEqual(sidecar.instance_launch_settings("old")["overrideMem"], 16000)
        with patch.dict(os.environ, MEOW_MC_DIR=str(alias)):
            self.assertEqual(sidecar.instance_launch_settings("old")["overrideMem"], 16000)
            self.assertTrue(sidecar.rename_version("old", "new")["ok"])
        actual = sidecar.instance_launch_settings("new")
        self.assertEqual(actual["overrideMem"], 16000)
        self.assertEqual(actual["javaPath"], "java fixture")
        rows = sidecar.scan_versions(self.a, sidecar.load_settings())
        self.assertEqual([(v["id"], v["lastPlayed"]) for v in rows], [("new", 123)])
        self.profile("old")
        self.assertEqual(sidecar.instance_launch_settings("old")["overrideMem"], 4096)
        self.assertEqual(sidecar.load_settings()["selected"], "new")

    def test_archive_clears_only_matching_records_and_preserves_metadata(self):
        for root in (self.a, self.b):
            self.profile("same", root)
        ka, kb = instance_key(self.a, "same"), instance_key(self.b, "same")
        self.save({"mcDir": str(self.a), "selected": "same", "currentVersion": "same",
                   "perInstance": {ka: {"mem": 16000}, kb: {"mem": 8000}},
                   "lastPlayed": {ka: 123, kb: 456},
                   "hiddenVersions": {"a": {"id": "same", "root": str(self.a)},
                                      "b": {"id": "same", "root": str(self.b)}}})
        result = self.cli("--delete-version", "same")
        self.assertTrue(result["ok"], result)
        self.profile("same")
        st = sidecar.load_settings()
        self.assertEqual(st["perInstance"], {kb: {"mem": 8000}})
        self.assertEqual(st["lastPlayed"], {kb: 456})
        self.assertEqual(set(st["hiddenVersions"]), {"b"})
        self.assertNotIn("selected", st)
        self.assertEqual(sidecar.instance_launch_settings("same")["overrideMem"], 4096)
        self.assertEqual(sidecar.hidden_ids(st, self.a), set())
        archived = Path(result["trash"])
        self.assertTrue((archived / "same.json").exists())
        metadata = json.loads(archived.with_name(archived.name + ".settings.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["records"]["lastPlayed"], {ka: 123})
        self.assertEqual(metadata["records"]["perInstance"], {ka: {"mem": 16000}})

    def test_archive_failed_settings_commit_restores_directory_and_records(self):
        d = self.profile("old")
        key = instance_key(self.a, "old")
        self.save({"mcDir": str(self.a), "perInstance": {key: {"mem": 12000}}})
        with patch.object(sidecar, "save_settings", side_effect=OSError("fixture disk full")):
            self.assertFalse(sidecar.delete_version("old")["ok"])
        self.assertTrue((d / "old.json").exists())
        self.assertEqual(sidecar.instance_launch_settings("old")["overrideMem"], 12000)
        self.assertFalse(list((sidecar.settings_path().parent / "trash").iterdir()))

    def test_rename_real_cli_keeps_game_saves_and_exact_version(self):
        old, new = "1.21.2-pre1", "我的实例"
        d = self.profile(old, jar=old)
        (d / (old + ".jar")).write_bytes(b"my client")
        (d / "saves").mkdir()
        (d / "saves/world").write_bytes(b"level")
        self.save({"mcDir": str(self.a), "selected": old, "currentVersion": old,
                   "perInstance": {old: {"isolation": "on"}}, "lastPlayed": {old: 15}})
        self.assertTrue(self.cli("--rename-version", old, new)["ok"])
        v = core.Version(self.a, new)
        self.assertEqual(v.base_version, old)
        self.assertEqual(v.raw["jar"], new)
        self.assertEqual(v.client_jar().read_bytes(), b"my client")
        self.assertEqual(Path(v.classpath()).read_bytes(), b"my client")
        self.assertEqual((v.dir / "saves/world").read_bytes(), b"level")
        self.assertFalse(d.exists())
        st = sidecar.load_settings()
        self.assertEqual(st["selected"], new)
        self.assertEqual(st["perInstance"][instance_key(self.a, new)]["isolation"], "on")
        self.assertEqual(st["lastPlayed"][instance_key(self.a, new)], 15)
        self.assertEqual(sidecar.scan_versions(self.a, st)[0]["baseVersion"], old)

    def test_own_jar_precedes_reinstalled_vanilla_for_launch_and_health(self):
        d = self.profile("1.21")
        (d / "1.21.jar").write_bytes(b"old")
        self.assertTrue(sidecar.rename_version("1.21", "custom")["ok"])
        (self.profile("1.21") / "1.21.jar").write_bytes(b"new")
        v = core.Version(self.a, "custom")
        self.assertEqual(v.client_jar().read_bytes(), b"old")
        self.assertIn("custom.jar", v.classpath())
        (v.dir / "custom.json").write_text(json.dumps({**v.raw, "downloads": {"client": {
            "size": 3, "sha1": hashlib.sha1(b"old").hexdigest()}}}))
        self.assertFalse(health.version_gaps(core.Version(self.a, "custom"))["gaps"])

    def test_rename_rolls_back_on_failed_settings_commit(self):
        d = self.profile("old")
        raw = b'\xef\xbb\xbf{  "id": "old" }\r\n'
        (d / "old.json").write_bytes(raw)
        (d / "old.jar").write_bytes(b"keep")
        with patch.object(sidecar, "save_settings", side_effect=OSError("full disk")):
            res = sidecar.rename_version("old", "new")
        self.assertFalse(res["ok"])
        self.assertEqual((d / "old.json").read_bytes(), raw)
        self.assertEqual((d / "old.jar").read_bytes(), b"keep")
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["old.jar", "old.json"])
        self.assertEqual([p.name for p in d.parent.iterdir()], ["old"])

    def test_existing_internal_destination_is_never_overwritten(self):
        d = self.profile("old")
        (d / "new.jar").write_bytes(b"unrelated")
        self.assertFalse(sidecar.rename_version("old", "new")["ok"])
        self.assertEqual((d / "new.jar").read_bytes(), b"unrelated")

    def test_cross_root_legacy_keys_and_switch(self):
        for root in (self.a, self.b):
            self.profile("same", root)
        self.save({"mcDir": str(self.a), "selected": "same", "perInstance": {"same": {"mem": 8000}},
                   "lastPlayed": {"same": 123}})
        with patch.dict(os.environ, MEOW_MC_DIR=str(self.b)):
            self.assertEqual(sidecar.instance_launch_settings("same")["overrideMem"], 4096)
            self.assertEqual(sidecar.scan_versions(self.b, sidecar.load_settings())[0]["lastPlayed"], 0)
            self.assertTrue(self.cli("--select-version", "same")["ok"])
        st = sidecar.load_settings()
        self.assertEqual(st["mcDir"], str(self.b))
        self.assertNotIn("same", st["perInstance"])
        self.assertEqual(sidecar.instance_launch_settings("same")["overrideMem"], 8000)

    def test_root_specific_running_actions_and_stable_settings(self):
        self.profile("same")
        other = [{"version": "same", "root": str(self.b), "pid": 123}]
        with patch.object(sidecar, "_prune_running", return_value=other):
            self.assertTrue(sidecar.rename_version("same", "new")["ok"])
            self.assertTrue(sidecar.rename_version("new", "same")["ok"])
            with patch.object(sidecar, "install_version", return_value={"ok": False, "message": "fixture"}) as ins:
                self.assertFalse(sidecar.change_version("same", "1.21")["ok"])
                ins.assert_called_once()
            self.assertTrue(sidecar.delete_version("same")["ok"])
        self.profile("same")
        with patch.object(sidecar, "_prune_running", return_value=[{**other[0], "root": str(self.a)}]):
            self.assertFalse(sidecar.rename_version("same", "new")["ok"])
            self.assertFalse(sidecar.change_version("same", "1.21")["ok"])
            self.assertFalse(sidecar.delete_version("same")["ok"])

    def exercise_loader_change(self, kind, library, *, fail=False):
        from ml2 import loaders, net
        old, new = "1.20", "1.21"
        old_profile = self.profile("custom", clientVersion=old, libraries=[{"name": library + ":old"}])
        (old_profile / "custom.jar").write_bytes(b"old jar")
        (old_profile / "saves").mkdir()
        (old_profile / "saves/world").write_bytes(b"world")
        original_meta = (old_profile / "custom.json").read_bytes()
        self.save({"mcDir": str(self.a), "selected": "custom", "perInstance": {
            instance_key(self.a, "custom"): {"isolation": "on"}}})

        client = b"new client"
        meta = {"id": new, "libraries": [], "downloads": {"client": {
            "size": len(client), "sha1": hashlib.sha1(client).hexdigest(), "url": "fixture"}}}
        # Exercise the sidecar's real loader staging/publish implementation,
        # with only the network and external loader installer substituted.
        def download(_url, dest, *args, **kwargs):
            dest.write_bytes(client)

        def external_install(mc, base, loader, version, **_kwargs):
            self.assertEqual((base, loader, version), (new, kind, "0.2"))
            generated_id = "generated-loader"
            self.profile(generated_id, mc, inheritsFrom=base, libraries=[{"name": library + ":0.2"}])
            self.assertFalse((mc / "versions" / generated_id / (generated_id + ".jar")).exists())
            return generated_id

        def verify(version):
            # The loader library itself is a mock coordinate; don't perform its
            # download. The actual client's expected path and bytes are real.
            self.assertEqual(version.client_jar().read_bytes(), client)
            return {"gaps": []}

        with patch.object(net, "mojang_versions", return_value=[{"id": new, "url": "fixture"}]), \
                patch.object(net, "mojang_version_json", return_value=meta), \
                patch.object(net, "_download", side_effect=download), \
                patch.object(loaders, "can_query_loader", return_value=True), \
                patch.object(loaders, "install_loader", side_effect=external_install), \
                patch.object(sidecar, "_version_file_gaps", side_effect=verify):
            if fail:
                replace = os.replace
                def fail_profile_commit(a, b):
                    if Path(b) == old_profile / "custom.json":
                        raise OSError("fixture profile commit failure")
                    return replace(a, b)
                with patch.object(sidecar.os, "replace", side_effect=fail_profile_commit):
                    result = sidecar.change_version("custom", new, "0.2")
            else:
                result = sidecar.change_version("custom", new, "0.2")
        self.assertEqual((old_profile / "saves/world").read_bytes(), b"world")
        selected = sidecar.load_settings()
        self.assertEqual(selected["selected"], "custom")
        self.assertTrue(selected["perInstance"][instance_key(self.a, "custom")]["isolation"] == "on")
        # The base installed by the real loader flow must remain available.
        self.assertEqual((self.a / "versions" / new / (new + ".jar")).read_bytes(), client)
        if fail:
            self.assertFalse(result["ok"], result)
            self.assertEqual((old_profile / "custom.json").read_bytes(), original_meta)
            self.assertEqual((old_profile / "custom.jar").read_bytes(), b"old jar")
            self.assertFalse((old_profile / "custom.json.part").exists())
            self.assertFalse((old_profile / "custom.jar.part").exists())
        else:
            self.assertTrue(result["ok"], result)
            version = core.Version(self.a, "custom")
            self.assertEqual(version.base_version, new)
            self.assertEqual(version.client_jar(), old_profile / "custom.jar")
            self.assertEqual(version.client_jar().read_bytes(), client)
            self.assertEqual(version.loader.lower(), kind)
            self.assertEqual(version.loader_version, "0.2")
            self.assertEqual((Path(result["backup"]) / "custom.jar").read_bytes(), b"old jar")
            self.assertFalse(list((self.a / "versions").glob("meow-change-*")))

    def test_change_flattened_fabric_borrows_valid_base_jar(self):
        self.exercise_loader_change("fabric", "net.fabricmc:fabric-loader")

    def test_change_flattened_quilt_borrows_valid_base_jar(self):
        self.exercise_loader_change("quilt", "org.quiltmc:quilt-loader")

    def test_flattened_loader_change_rolls_back_after_profile_commit_error(self):
        self.exercise_loader_change("fabric", "net.fabricmc:fabric-loader", fail=True)

    def test_real_change_to_existing_vanilla_does_not_replace_it(self):
        d = self.profile("mine", clientVersion="1.19")
        (d / "mine.jar").write_bytes(b"old")
        (d / "world").write_bytes(b"save")
        target = self.profile("1.21")
        (target / "1.21.jar").write_bytes(b"new")
        result = self.cli("--change-version", "mine", "1.21")
        self.assertTrue(result["ok"], result)
        self.assertEqual((Path(result["backup"]) / "mine.jar").read_bytes(), b"old")
        self.assertEqual((d / "world").read_bytes(), b"save")
        self.assertEqual((target / "1.21.jar").read_bytes(), b"new")
        self.assertEqual(core.Version(self.a, "mine").client_jar().read_bytes(), b"new")

    def test_unhide_without_root_does_not_unhide_another_root(self):
        for root in (self.a, self.b):
            self.profile("same", root)
            with patch.dict(os.environ, MEOW_MC_DIR=str(root)):
                self.assertTrue(sidecar.hide_version("same")["ok"])
        self.assertTrue(sidecar.unhide_version("same")["ok"])
        self.assertEqual(sidecar.hidden_ids(sidecar.load_settings(), self.b), {"same"})

    def test_running_shared_instance_blocks_isolation_migration(self):
        self.profile("demo")
        with patch.object(sidecar, "_prune_running", return_value=[{"root": str(self.a), "version": "other"}]):
            result = sidecar.set_instance_launch_settings("demo", {"useGlobal": True, "isolation": "on"})
        self.assertFalse(result["ok"])

    def test_parent_guard_for_rename_archive_change(self):
        d = self.profile("base")
        dep = self.profile("modded", inheritsFrom="base")
        for op in [(sidecar.delete_version, ("base",)), (sidecar.rename_version, ("base", "new")),
                   (sidecar.change_version, ("base", "new"))]:
            result = op[0](*op[1])
            self.assertFalse(result["ok"])
            self.assertIn("modded", result["message"])
        self.assertTrue(d.exists() and dep.exists())

    def test_invalid_names_or_linked_directories_not_selected_or_changed(self):
        d = self.profile("owned")
        self.assertFalse(sidecar.rename_version("..", "new")["ok"])
        self.assertFalse(sidecar.rename_version("owned", "CON.txt")["ok"])
        link = d.parent / "alias"
        self.symlink(link, d, True)
        for op in [sidecar.select_version, sidecar.delete_version, sidecar.launch_version]:
            self.assertFalse(op("alias")["ok"])
        self.assertTrue((d / "owned.json").is_file())
        self.assertFalse(sidecar.change_version("owned", "..")["ok"])

    def test_linked_profile_parent_rejected_before_use(self):
        d = self.profile("external", root=self.b)
        child = self.profile("mod", inheritsFrom="base")
        self.symlink(child.parent / "base", d, True)
        with self.assertRaises(ValueError):
            core.Version(self.a, "mod")

    def test_linked_isolation_target_fails_before_moving_any_save(self):
        d = self.profile("demo")
        (self.a / "saves/world").mkdir(parents=True)
        (self.a / "saves/world/level.dat").write_bytes(b"world")
        other = self.tmp / "other"
        other.mkdir()
        (d / "saves").mkdir()
        self.symlink(d / "saves/world", other, True)
        with self.assertRaises(ValueError):
            isolation.migrate_content(self.a, "demo", False, True)
        self.assertEqual((self.a / "saves/world/level.dat").read_bytes(), b"world")
        self.assertFalse(list(other.iterdir()))

    def test_settings_failure_restores_isolation_content(self):
        d = self.profile("demo")
        (self.a / "saves/world").mkdir(parents=True)
        (self.a / "saves/world/level.dat").write_bytes(b"world")
        with patch.object(sidecar, "save_settings", side_effect=OSError("disk")):
            self.assertFalse(sidecar.set_instance_launch_settings("demo", {"useGlobal": True, "isolation": "on"})["ok"])
        self.assertTrue((self.a / "saves/world/level.dat").exists())
        self.assertFalse((d / "saves").exists())

    def test_stale_snapshots_preserve_concurrent_play_and_preferences(self):
        a, b = sidecar.load_settings(), sidecar.load_settings()
        ka, kb = instance_key(self.a, "test"), instance_key(self.b, "test")
        a["lastPlayed"] = {ka: 3}
        a["mem"] = 6000
        sidecar.save_settings(a)
        b["lastPlayed"] = {kb: 4}
        sidecar.save_settings(b)
        st = sidecar.load_settings()
        self.assertEqual(st["mem"], 6000)
        self.assertEqual(st["lastPlayed"], {ka: 3, kb: 4})

    def test_root_lock_refuses_competing_cli_request(self):
        d = self.profile("old")
        key = hashlib.sha256(sidecar.root_key(self.a).encode()).hexdigest()
        lock = sidecar.settings_path().parent / "locks" / (key + ".lock")
        with lock_file(lock):
            self.assertFalse(self.cli("--rename-version", "old", "new")["ok"])
        self.assertTrue(d.is_dir())
        self.assertTrue(self.cli("--rename-version", "old", "new")["ok"])

    def test_concurrent_registry_writers_preserve_every_process(self):
        script = ('import sys; sys.path.insert(0,"MeowLauncher.WinUI/Backend"); import sidecar as s; '
                  's.pid_alive=lambda *a:True; s._process_identity=lambda pid:{}; s._record_running(int(sys.argv[1]),sys.argv[1],s.Path.cwd(),"")')
        children = [subprocess.Popen([sys.executable,"-c",script,str(pid)], cwd=ROOT) for pid in range(1, 5)]
        self.assertEqual([p.wait(timeout=15) for p in children], [0]*4)
        self.assertEqual(sorted(r["pid"] for r in sidecar._load_running()), [1,2,3,4])


if __name__ == "__main__":
    unittest.main(verbosity=2)
