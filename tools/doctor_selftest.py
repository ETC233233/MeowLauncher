"""Offline Meow Doctor checks using disposable game roots and synthetic archives."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml2 import core, doctor, isolation
from ml2.doctor_mods import _matches
from ml2.launch_profile import instance_key


def archive(entries):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, json.dumps(data) if isinstance(data, dict) else data)
    return stream.getvalue()


def fabric(key, **kwargs):
    return {"fabric.mod.json": {"id": key, "version": "1.0", **kwargs}}


class Doctor(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.appdata = Path(temp.name)
        self.enterContext(patch.dict(os.environ, APPDATA=temp.name))
        self.enterContext(patch.object(isolation, "_resolver", None))
        self.mc = self.appdata / "游戏 目录"
        self.vid = "测试 Pack"
        self.directory = self.mc / "versions" / self.vid
        self.mods = self.directory / "mods"
        self.mods.mkdir(parents=True)
        self.logs = self.directory / "logs"
        self.logs.mkdir()
        self.profile = self.directory / (self.vid + ".json")
        self.profile.write_text(json.dumps({"clientVersion": "1.21.1",
            "libraries": [{"name": "net.fabricmc:fabric-loader:0.16.9"}]}))

    def jar(self, name, entries):
        (self.mods / name).write_bytes(archive(entries))

    def report(self):
        return doctor.diagnose(self.mc, self.vid)

    def codes(self):
        return [x["code"] for x in self.report()["findings"]]

    def cli(self, vid, *window):
        cmd = [sys.executable, "-X", "utf8", "MeowLauncher.WinUI/Backend/sidecar.py", "--doctor", vid, *map(str, window)]
        result = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, MEOW_MC_DIR=str(self.mc)),
                                capture_output=True, check=True, timeout=10)
        return json.loads(result.stdout)

    def test_shared_cli_respects_root_specific_settings_and_is_read_only(self):
        self.jar("local.jar", fabric("local", depends={"foo": "*"}))
        self.assertEqual(self.cli(self.vid)["total"], 1)
        settings = self.appdata / "MeowLauncher/settings4.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"mcDir": "other", "perInstance": {
            instance_key(self.mc, self.vid): {"isolation": "off"}}}))
        before = {p: p.read_bytes() for p in self.appdata.rglob("*") if p.is_file()}
        report = self.cli(self.vid)
        self.assertTrue(report["shared"])
        self.assertEqual(report["enabled"], 0)
        self.assertEqual(report["total"], 0)
        self.assertEqual(before, {p: p.read_bytes() for p in self.appdata.rglob("*") if p.is_file()})

    def test_sidecar_returns_utf8_under_an_ascii_pipe_default(self):
        self.jar("中文.jar", fabric("main", depends={"lib": "*"}))
        with patch.dict(os.environ, PYTHONIOENCODING="ascii"):
            self.assertIn("中文.jar", self.cli(self.vid)["findings"][0]["title"])

    def test_invalid_target_never_falls_back_to_shared_folder(self):
        for vid in ("", ".", "..", "../other", "other\\test", "C:other", "missing"):
            self.assertFalse(doctor.diagnose(self.mc, vid)["ok"])
        self.assertFalse(self.cli("--delete-version")["ok"])
        self.assertTrue(self.directory.exists())

    def test_mods_directory_alone_does_not_prove_loader_is_installed(self):
        self.profile.write_text(json.dumps({"clientVersion": "1.21.1", "libraries": []}))
        self.jar("needs-fabric.jar", fabric("needs-fabric"))
        result = self.cli(self.vid)
        self.assertEqual(result["loader"], "Modded")
        self.assertEqual([f["code"] for f in result["findings"]], ["no_loader"])

    def test_inherited_client_version_used_for_mod_dependencies(self):
        parent = self.mc / "versions" / "custom Fabric profile"
        parent.mkdir()
        (parent / (parent.name + ".json")).write_bytes(self.profile.read_bytes())
        self.profile.write_text(json.dumps({"inheritsFrom": parent.name}))
        self.jar("addon.jar", fabric("addon", depends={"minecraft": ">=1.22"}))
        result = self.cli(self.vid)
        self.assertEqual([f["code"] for f in result["findings"]], ["version_mismatch"])
        self.assertIn("1.21.1", result["findings"][0]["advice"])

    def test_pack_inherits_grandparent_client_without_explicit_client_version(self):
        from ml2.health import version_gaps
        for name, metadata in (("1.21.1", {"id": "1.21.1", "libraries": [], "mainClass": "net.example.Main"}),
                               ("Fabric profile", {"id": "Fabric profile", "inheritsFrom": "1.21.1"})):
            folder = self.mc / "versions" / name
            folder.mkdir()
            (folder / (name + ".json")).write_text(json.dumps(metadata))
        client = self.mc / "versions/1.21.1/1.21.1.jar"
        client.write_bytes(b"client")
        self.profile.write_text(json.dumps({"inheritsFrom": "Fabric profile"}))
        instance = core.Version(self.mc, self.vid)
        self.assertEqual(instance.base_version, "1.21.1")
        self.assertIn(str(client), instance.classpath().split(";"))
        self.assertFalse([g for g in version_gaps(instance)["gaps"] if g["kind"] == "client"])

    def test_neoforge_version_preserves_prerelease_suffix(self):
        self.profile.write_text(json.dumps({"libraries": [{"name": "net.neoforged:neoforge:21.1.12-beta"}]}))
        self.assertEqual(core.Version(self.mc, self.vid).loader_version, "21.1.12-beta")
        self.profile.write_text(json.dumps({"libraries": [{"name": "net.minecraftforge:forge:1.20.1-47.2.0"}]}))
        self.assertEqual(core.Version(self.mc, self.vid).loader_version, "47.2.0")

    def test_each_mod_keeps_its_own_dependency_and_incompatibility_range(self):
        self.profile.write_text(json.dumps({"libraries": [{"name": "net.neoforged:neoforge:21.1.1"}]}))
        toml = "META-INF/neoforge.mods.toml"
        self.jar("lib.jar", {toml: '[[mods]]\nmodId="lib"\nversion="2.0"'})
        owners = ["first", "second"]
        descriptors = [f'[[mods]]\nmodId="{owner}"' for owner in owners]
        for owner, requires, breaks in zip(owners, ["[3,)", "[1,)"], ["[2]", "[1]"]):
            for kind, spec in [("required", requires), ("incompatible", breaks)]:
                descriptors.append(f'[[dependencies.{owner}]]\nmodId="lib"\ntype="{kind}"\nversionRange="{spec}"')
        self.jar("bundle.jar", {toml: "\n".join(descriptors)})
        result = self.cli(self.vid)
        self.assertCountEqual([f["code"] for f in result["findings"]], ["version_mismatch", "incompatible_mod"])

    def test_bad_profile_keeps_other_checks(self):
        self.profile.write_text("{")
        (self.mods / "failed.jar").write_bytes(b"truncated")
        self.assertEqual(self.codes(), ["profile", "unreadable_mod"])

    def test_fabric_requires_and_disabled(self):
        self.jar("main.jar", fabric("main", depends={"minecraft": ">=1.20 <1.22", "java": ">=17",
            "fabricloader": ">=0.16", "off": "*", "missing": [">=2", "1.2"]}, suggests={"extra": "*"}))
        self.jar("off.jar.off", fabric("off", depends={"ignored": "*"}))
        self.jar("other.jar.disabled", fabric("main"))
        (self.mods / "corrupt.jar.disabled").write_bytes(b"bad")
        report = self.report()
        self.assertEqual(report["enabled"], 1)
        self.assertEqual([r["code"] for r in report["findings"]], ["disabled_dependency", "missing_dependency"])
        self.assertIn("off.jar.off", report["findings"][0]["advice"])
        self.assertIn("missing", report["findings"][1]["title"])

    def test_duplicates_only_for_enabled_top_level_ids(self):
        self.jar("one.jar", fabric("foo"))
        self.jar("two.jar", fabric("foo"))
        self.jar("ignored.jar", fabric("foo", environment="server"))
        self.jar("nested.jar", {**fabric("nested", jars=[{"file": "foo.jar"}]),
                                "foo.jar": archive(fabric("foo"))})
        self.assertEqual(self.codes(), ["duplicate_mod"])

    def test_nested_and_provided_ids(self):
        self.jar("client.jar", fabric("client", depends={"lib": "*", "alias": "*", "unlisted": "*"}))
        self.jar("api.jar", {**fabric("api", provides=["alias"], jars=[{"file": "libs/lib.jar"}]),
                            "libs/lib.jar": archive(fabric("lib")), "other.jar": archive(fabric("unlisted"))})
        self.assertEqual(self.codes(), ["missing_dependency"])
        self.assertIn("unlisted", self.report()["findings"][0]["title"])

    def test_unsupported_archives_are_counted(self):
        self.jar("opaque.jar", {"META-INF/MANIFEST.MF": "Hello"})
        self.jar("oversize.jar", {"fabric.mod.json": b" " * (1024 * 1024 + 1)})
        self.jar("invalid.jar", {"fabric.mod.json": {"id": []}})
        self.jar("nested.jar", {**fabric("nested", jars=[{"file": "bad.jar"}]), "bad.jar": b"oops"})
        self.jar("fine.jar", fabric("fine", depends={"nested": "*"}))
        self.assertEqual(self.report()["skipped"], 4)
        self.assertEqual(self.codes(), ["unreadable_mod"] * 3)

    def test_minecraft_loader_and_dependency_versions(self):
        self.jar("old.jar", fabric("old", version="1.2.2"))
        self.jar("client.jar", fabric("client", depends={"old": ">=1.2.3", "minecraft": "1.20.1",
                                                          "fabricloader": ">=0.16.10"}))
        self.assertEqual(self.codes(), ["version_mismatch"] * 3)

    def test_conservative_version_ranges(self):
        self.assertTrue(_matches("1.20", ">=1.20.0 <1.21", False))
        self.assertTrue(_matches("1.20", "1.19 || 1.20", False))
        self.assertTrue(_matches("1.20.2", "1.20.x", False))
        self.assertFalse(_matches("1.20", "1.21.*", False))
        self.assertTrue(_matches("1.20", "[1.20]", True))
        self.assertFalse(_matches("1.20", "(1.20,)", True))
        self.assertTrue(_matches("1.20", "(,1.20]", True))
        self.assertFalse(_matches("1.21", "[1.20,1.21)", True))
        for v, spec, forge in [("1", "^1", False), ("1.0-dev", "2", False),
                               ("1", "2", True), ("1", "[1,2),[3,4)", True)]:
            self.assertIsNone(_matches(v, spec, forge))

    def test_fabric_api_stable_game_bounds(self):
        self.assertTrue(_matches("0.116.19+1.21.1", ">=0.116.19", False))
        self.assertFalse(_matches("0.116.19+1.21.1", ">=0.117", False))
        requirement = ">=1.21- <1.21.2-"
        for actual, expected in (("1.20.6", False), ("1.21", True), ("1.21.1", True),
                                 ("1.21.2", False), ("1.21.2-rc.1", None)):
            with self.subTest(actual=actual):
                self.assertIs(_matches(actual, requirement, False), expected)
        self.assertTrue(_matches("1.21", ">1.21-", False))
        self.assertFalse(_matches("1.21", "<=1.21-", False))

    def test_breaks_requires_a_positive_match(self):
        self.jar("main.jar", fabric("main", breaks={"a": ">=2", "b": "1.x", "c": "*", "d": "^1"},
                                    conflicts={"e": "*"}))
        for key in "abde":
            self.jar(f"{key}.jar", fabric(key))
        self.jar("c.jar.disabled", fabric("c"))
        self.assertEqual(self.codes(), ["incompatible_mod"])
        self.assertIn("b.jar", self.report()["findings"][0]["advice"])

    def test_neo_incompatible_vs_discouraged(self):
        self.profile.write_text(json.dumps({"libraries": [{"name": "net.neoforged:neoforge:21.1.1"}]}))
        toml = "META-INF/neoforge.mods.toml"
        self.jar("other.jar", {toml: '[[mods]]\nmodId="other"\nversion="2.0"'})
        self.jar("main.jar", {toml: """
[[mods]]
modId="main"
[[dependencies.main]]
modId="other"
type="incompatible"
versionRange="[2,3)"
[[dependencies.main]]
modId="unused"
type="discouraged"
"""})
        self.assertEqual(self.codes(), ["incompatible_mod"])

    def test_forge_multiple_mods_and_client_side_only(self):
        self.profile.write_text(json.dumps({"libraries": [{"name": "net.minecraftforge:forge:1.20.1-47.2.0"}]}))
        self.jar("one.jar", {"META-INF/mods.toml": """
[[mods]]
modId="one"
[[mods]]
modId="two"
[[dependencies.one]]
modId="two"
mandatory=true
[[dependencies.one]]
modId="server"
mandatory=true
side="SERVER"
[[dependencies.two]]
modId="extra"
mandatory=false
[[dependencies.two]]
modId="forge"
mandatory=true
versionRange="[48,)"
"""})
        self.assertEqual(self.codes(), ["version_mismatch"])

    def test_forge_jar_version_substitution(self):
        self.profile.write_text(json.dumps({"libraries": [{"name": "net.minecraftforge:forge:1.20.1-47.2.0"}]}))
        toml = "META-INF/mods.toml"
        self.jar("base.jar", {toml: '[[mods]]\nmodId="base"\nversion="${file.jarVersion}"',
                              "META-INF/MANIFEST.MF": "Manifest-Version: 1.0\r\nImplementation-Version: 1.2.3\r\n"})
        self.jar("addon.jar", {toml: """
[[mods]]
modId="addon"
[[dependencies.addon]]
modId="base"
mandatory=true
versionRange="[2,)"
"""})
        self.assertEqual(self.codes(), ["version_mismatch"])
        self.assertIn("1.2.3", self.report()["findings"][0]["advice"])

    def test_neoforge_jarjar_and_required(self):
        self.profile.write_text(json.dumps({"libraries": [{"name": "net.neoforged:neoforge:21.1.1"}]}))
        toml = "META-INF/neoforge.mods.toml"
        self.jar("forge.jar", {toml: """
[[mods]]
modId="example"
[[dependencies.example]]
modId="base"
type="required"
[[dependencies.example]]
modId="absent"
type="required"
[[dependencies.example]]
modId="optional"
type="optional"
""", "META-INF/jarjar/metadata.json": {"jars": [{"path": "base.jar"}]},
            "base.jar": archive({toml: '[[mods]]\nmodId="base"'})})
        self.assertEqual(self.codes(), ["missing_dependency"])
        self.assertIn("absent", self.report()["findings"][0]["title"])

    def test_quilt_and_universal_jar(self):
        quilt = {"quilt.mod.json": {"quilt_loader": {"id": "example", "depends": [
            "quilt_loader", "lib", {"id": "optional", "optional": True}, ["any", "alternative"], "required"]}}}
        self.jar("quilt.jar", quilt)
        self.jar("both.jar", {**fabric("lib"), "META-INF/mods.toml": "invalid"})
        self.assertEqual(self.codes(), ["loader_mismatch"])
        self.profile.write_text(json.dumps({"libraries": [{"name": "org.quiltmc:quilt-loader:0.25.0"}]}))
        self.assertEqual(self.codes(), ["missing_dependency"])

    def test_log_rules_are_deduplicated_and_do_not_echo_inputs(self):
        (self.logs / "latest.log").write_bytes(b"token=fake-secret \xff UnsupportedClassVersionError\n" * 4 +
            b"GLFW error 65542\nCaused by: java.lang.NoClassDefFoundError: private\n"
            b"java.lang.OutOfMemoryError: Java heap space\norg.spongepowered.asm.mixin.throwables.MixinApplyError")
        report = self.cli(self.vid)
        self.assertEqual({r["code"] for r in report["findings"]},
                         {"java_version", "heap", "graphics", "mixin", "class_missing"})
        self.assertEqual(report["total"], 5)
        for secret in ("fake-secret", "private", str(self.mc)):
            self.assertNotIn(secret, json.dumps(report, ensure_ascii=False))

    def test_choose_newest_evidence_and_bound_reads(self):
        crash = self.directory / "crash-reports/crash-1-client.txt"
        crash.parent.mkdir()
        crash.write_bytes(b"MixinApplyError" + b"x" * doctor._MAX_LOG)
        latest = self.logs / "latest.log"
        latest.write_bytes(b"GLFW error 65543" + b"x" * doctor._MAX_LOG + b"No space left on device")
        os.utime(crash, (1, 1))
        self.assertEqual(self.codes(), ["disk"])
        os.utime(latest, (0, 0))
        self.assertEqual(self.codes(), ["mixin"])

    def test_launcher_session_and_root_boundary(self):
        log = self.appdata / "MeowLauncher/logs" / (self.vid + ".log")
        log.parent.mkdir(parents=True)
        log.write_bytes(b"Unrecognized VM option\n" + core.launch_log_marker(self.mc) +
                        b"Could not reserve enough space")
        self.assertEqual(self.codes(), ["memory_reserve"])
        with log.open("ab") as stream:
            stream.write(core.launch_log_marker(self.appdata) + b"MixinApplyError")
        self.assertEqual(self.codes(), [])

    def test_horizon_uses_instance_even_when_isolation_off(self):
        self.profile.write_text(json.dumps({"meowLoader": "Horizon"}))
        self.enterContext(patch.object(isolation, "_resolver", lambda *_: False))
        (self.logs / "horizon-launch.log").write_bytes(b"MixinApplyError\n[MeowLauncher] stamp\nGLFW error 65542")
        self.assertFalse(self.report()["shared"])
        self.assertEqual(self.codes(), ["graphics"])

    def test_failed_launch_window_ignores_earlier_and_later_runs(self):
        latest = self.logs / "latest.log"
        latest.write_text("GLFW error 65543")
        os.utime(latest, (1700000200, 1700000200))
        vm = self.directory / "hs_err_pid123.log"
        vm.write_text("EXCEPTION_ACCESS_VIOLATION (0xc0000005)")
        os.utime(vm, (1700000100, 1700000100))
        self.assertEqual(self.codes(), ["graphics"])
        report = self.cli(self.vid, 1700000099000, 1700000101000)
        self.assertEqual([f["code"] for f in report["findings"]], ["vm_crash"])
        report = self.cli(self.vid, 1700000120000, 1700000130000)
        self.assertFalse(report["logSource"])
        self.assertEqual(report["total"], 0)

    def test_bounded_output(self):
        self.jar("main.jar", fabric("main", depends={f"need_{i}": "*" for i in range(120)}))
        report = self.report()
        self.assertEqual(report["total"], 120)
        self.assertEqual(len(report["findings"]), 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
