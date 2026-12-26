"""Offline installer regressions through the actual sidecar CLI, without real UAC."""
import base64
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml2 import java, java_install as install, java_path, loaders
spec = importlib.util.spec_from_file_location("sidecar_java", ROOT / "MeowLauncher.WinUI/Backend/sidecar.py")
sidecar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sidecar)


def executable(machine=b"\x64\x86"):
    head = bytearray(64)
    head[:2] = b"MZ"
    head[60] = 64
    return head + b"PE\0\0" + machine


class JavaInstaller(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.parent = self.root / "我的 Java Runtimes"
        self.parent.mkdir()
        self.system = self.root / "Program Files" / "Zulu"
        self.jar = {"vendor-17/release": 'JAVA_VERSION="17.0.11"\nOS_ARCH="amd64"',
                    "vendor-17/bin/java.exe": executable()}
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root), APPDATA=str(self.root)))
        self.enterContext(patch.object(sidecar, "load_settings", return_value={}))
        self.enterContext(patch.object(install, "system_parent", return_value=self.system))
        self.enterContext(patch.object(java, "_vendor_url", return_value="fixture"))
        self.download = self.enterContext(patch.object(java, "_download", side_effect=self.fetch))
        self.probe = self.enterContext(patch.object(install, "_probe_vendor_runtime"))
        self.elevate = self.enterContext(patch.object(install, "_publish_system",
                                     side_effect=AssertionError("custom choice must not request UAC")))
        self.target = self.parent / "zulu-17"

    def fetch(self, url, dest, **_):
        with zipfile.ZipFile(dest, "w") as archive:
            for name, data in self.jar.items():
                archive.writestr(name, data)

    def cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(sidecar.main(list(args)), 0)
        return json.loads(output.getvalue().strip().splitlines()[-1])

    def choose(self, scope="custom", directory=None):
        data = dict(scope=scope, directory=str(self.parent if directory is None else directory), vendor="zulu")
        blob = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
        return self.cli("--java-install", "17", blob, "--progress")

    def test_normal_user_exact_custom_location_and_no_reinstall(self):
        self.assertEqual(Path(self.cli("--java-install-plan", "17")["system"]), self.system / "zulu-17")
        r = self.choose()
        self.assertTrue(r["ok"], r)
        exe = Path(r["path"])
        self.assertEqual(exe, self.target / "vendor-17/bin/java.exe")
        self.assertEqual(exe.read_bytes(), executable())
        self.assertEqual(self.probe.call_count, 2)
        self.elevate.assert_not_called()
        self.assertFalse(self.system.exists())
        self.assertEqual(self.choose()["path"], str(exe))
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(sorted(self.parent.iterdir()), [self.target])

        # A fresh sidecar process reads the persisted WinUI registration, not a
        # previous process's scan cache. The settings writer is tested separately.
        prefs = self.root / "MeowLauncher.WinUI" / "app.json"
        prefs.parent.mkdir(exist_ok=True)
        prefs.write_text(json.dumps({"JavaRuntimePaths": [str(exe)]}), encoding="utf-8")
        code = "from ml2.java import _registered_paths; import json; print(json.dumps(list(map(str,_registered_paths()))))"
        readback = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT)
        self.assertEqual(json.loads(readback), [str(exe)])

    def test_existing_collision_never_replaced(self):
        self.target.mkdir()
        note = self.target / "dont-delete.txt"
        note.write_text("saved")
        self.assertEqual(self.choose()["code"], "collision")
        self.assertEqual(note.read_text(), "saved")
        self.download.assert_not_called()

    def test_late_collision_not_replaced(self):
        def race(*args, **kwargs):
            self.fetch(*args, **kwargs)
            self.target.mkdir()
            (self.target / "new").write_text("other installer")
        self.download.side_effect = race
        self.assertEqual(self.choose()["code"], "collision")
        self.assertEqual((self.target / "new").read_text(), "other installer")

    def test_no_choice_or_cancelled_picker_never_fetch(self):
        self.assertEqual(self.cli("--java-install", "17")["code"], "choice_required")
        self.assertEqual(self.choose(directory="")["code"], "choice_required")
        self.download.assert_not_called()
        self.elevate.assert_not_called()

    def test_restricted_custom_parent_does_not_request_uac_or_fallback(self):
        with patch.object(install.tempfile, "TemporaryDirectory", side_effect=PermissionError("denied")):
            r = self.choose()
        self.assertEqual(r["code"], "permission")
        self.assertFalse(self.target.exists())
        self.assertFalse(self.system.exists())
        self.elevate.assert_not_called()
        self.download.assert_not_called()

    def test_cancelled_system_authorization_never_touches_target(self):
        def deny(archive, digest, vendor, major):
            self.assertFalse(self.system.exists(), "must not mkdir in Program Files before UAC")
            self.assertTrue(archive.is_file())
            raise install._authorization_error(1223)
        self.elevate.side_effect = deny
        r = self.choose(scope="system", directory="")
        self.assertEqual(r["code"], "cancelled")
        self.assertFalse(self.system.exists())
        self.assertFalse(any(self.parent.iterdir()))
        self.elevate.assert_called_once()
        self.assertEqual(install._authorization_error(5).code, "permission")

    def test_system_result_requires_success_and_verified_final_file(self):
        def publish(archive, digest, vendor, major):
            import hashlib
            self.assertEqual(digest, hashlib.sha256(archive.read_bytes()).hexdigest())
            self.assertFalse(self.system.exists())
            dest = self.system / "zulu-17"
            dest.mkdir(parents=True)
            install._extract(archive, dest)
        self.elevate.side_effect = publish
        r = self.choose(scope="system", directory="")
        self.assertTrue(r["ok"], r)
        self.assertEqual(Path(r["path"]), self.system / "zulu-17/vendor-17/bin/java.exe")
        self.assertFalse(any(self.parent.iterdir()))

    def test_download_archive_version_arch_and_probe_failures_are_distinct(self):
        self.download.side_effect = RuntimeError("network")
        self.assertEqual(self.choose()["code"], "download")
        self.download.side_effect = lambda url, path, **kw: path.write_bytes(b"not a zip")
        self.assertEqual(self.choose()["code"], "unpack")
        self.download.side_effect = self.fetch
        self.jar["vendor-17/release"] = 'JAVA_VERSION="11.0.1"'
        self.assertEqual(self.choose()["code"], "wrong_version")
        self.jar["vendor-17/release"] = 'JAVA_VERSION="17"'
        self.jar["vendor-17/bin/java.exe"] = executable(b"\x4c\x01")
        self.assertEqual(self.choose()["code"], "wrong_arch")
        self.jar["vendor-17/bin/java.exe"] = executable()
        self.probe.side_effect = install.InstallError("invalid_runtime", "无法运行")
        self.assertEqual(self.choose()["code"], "invalid_runtime")
        self.assertFalse(any(self.parent.iterdir()))

    def test_final_runtime_also_requires_a_successful_jvm(self):
        self.probe.side_effect = [None, install.InstallError("invalid_runtime", "无法启动")]
        r = self.choose()
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], "invalid_runtime")
        self.assertEqual(self.probe.call_args.args[0], self.target / "vendor-17/bin/java.exe")
        self.assertTrue(self.target.is_dir())
        # Reopening the chooser must not accept the failed runtime based on metadata alone.
        self.probe.side_effect = install.InstallError("invalid_runtime", "无法启动")
        self.assertFalse(self.choose()["ok"])

    def test_loader_cannot_bypass_choice(self):
        with patch.object(java, "find_java_any", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "Java 管理"):
                loaders._java_for_installer("1.20.1", lambda _: None)
        self.download.assert_not_called()
        self.elevate.assert_not_called()


class RuntimeInvocation(unittest.TestCase):
    def test_short_path_requires_exact_file_identity(self):
        actual = r"C:\我的 Java\bin\java.exe"
        alias = r"C:\JAVA~1\bin\java.exe"
        with patch.object(java_path, "_windows_short_path", return_value=alias), \
             patch.object(java_path, "_needs_ansi_alias", return_value=False), \
             patch.object(java_path.os.path, "samefile", return_value=True) as same:
            self.assertEqual(java_path._verified_short_alias(actual), alias)
            same.assert_called_once_with(actual, alias)
            same.return_value = False
            self.assertEqual(java_path._verified_short_alias(actual), actual)
            same.side_effect = OSError("missing")
            self.assertEqual(java_path._verified_short_alias(actual), actual)

    def test_failed_probe_reports_exit_and_specific_error_without_env(self):
        from types import SimpleNamespace
        # This class does not mock the runtime verifier.
        with patch.dict(os.environ, JAVA_HOME="wrong", JAVA_TOOL_OPTIONS="-javaagent:bad.jar",
                        GITHUB_TOKEN="not-a-value-to-copy"):
            failed = SimpleNamespace(returncode=2, stdout="",
                     stderr="Error: could not find java.dll\nGITHUB_TOKEN=not-a-value-to-copy\n")
            with patch.object(install.subprocess, "run", return_value=failed) as run, \
                 patch.object(install, "executable_argument", return_value=str(Path.cwd() / "bin/java.exe")):
                with self.assertRaisesRegex(install.InstallError, r"退出码 2.*could not find java.dll") as failure:
                    install._probe_vendor_runtime(Path.cwd() / "bin/java.exe", 17)
                self.assertNotIn("not-a-value-to-copy", str(failure.exception))
                env = run.call_args.kwargs["env"]
                self.assertNotIn("GITHUB_TOKEN", env)
                self.assertNotIn("JAVA_TOOL_OPTIONS", env)
                self.assertEqual(env["JAVA_HOME"], str(Path.cwd()))


@unittest.skipUnless(os.name == "nt" and os.environ.get("JAVA_HOME_17_X64"),
                     "requires the Windows runner's installed Java 17 x64")
class WindowsJavaSmoke(unittest.TestCase):
    def test_real_vendor_runtime_via_sidecar_custom_install(self):
        # Package the runner's real JDK instead of relying on the vendor CDN,
        # then exercise the same zip validation, Windows staging and JVM probe.
        jdk = Path(os.environ["JAVA_HOME_17_X64"])
        self.assertTrue((jdk / "bin/java.exe").is_file())
        install._probe_vendor_runtime(jdk / "bin/java.exe", 17)
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp).resolve() / "我的 Java 安装位置"
            parent.mkdir()
            def local_package(url, dest, **kw):
                with zipfile.ZipFile(dest, "w") as archive:
                    for path in jdk.rglob("*"):
                        if path.is_file():
                            archive.write(path, ("jdk17/" + path.relative_to(jdk).as_posix()))
            with patch.object(java, "_download", side_effect=local_package), patch.object(java, "_vendor_url", return_value="fixture"), \
                 patch.object(sidecar, "load_settings", return_value={}), patch.object(install, "_publish_system") as elevated:
                r = sidecar.install_java(17, {"vendor": "zulu", "scope": "custom", "directory": str(parent)})
                self.assertTrue(r["ok"], r)
                exe = parent / "zulu-17/jdk17/bin/java.exe"
                self.assertTrue(Path(r["path"]).samefile(exe))
                # This is the same OS process path rule used by the game and
                # Forge, not a skip or a substitute ASCII installation.
                argument = install.executable_argument(exe)
                self.assertTrue(Path(argument).samefile(exe))
                verified = subprocess.run([argument, "-version"], capture_output=True, timeout=20)
                self.assertEqual(verified.returncode, 0, verified.stderr)
                self.assertIn(b'"17', verified.stderr)
                elevated.assert_not_called()


if __name__ == "__main__":
    unittest.main()
