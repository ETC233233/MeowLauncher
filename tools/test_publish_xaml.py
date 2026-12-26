"""Run the production publish-copy MSBuild target against disposable compiled-resource fixtures."""
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "MeowLauncher.WinUI"
sys.path.insert(0, str(ROOT / "tools"))
from package_update import app_xbf_paths, package


class PublishXaml(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.build = self.root / "build"
        self.publish = self.root / "publish"
        self.xbf = app_xbf_paths()
        self.resources = self.xbf | {"MeowLauncher.WinUI.pri"}
        for relative in self.xbf:
            source = (self.root / relative).with_suffix(".xaml")
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text("<fixture/>", encoding="utf8")
        for relative in self.resources:
            file = self.build / relative
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(relative.encode())
        # Copy the *production* target, not a parallel imitation of its item
        # transformations, into a project runnable without the Windows SDK.
        app = ET.parse(APP / "MeowLauncher.WinUI.csproj")
        target = app.find("Target[@Name='CopyAppXamlResourcesToPublish']")
        self.assertIsNotNone(target)
        project = ET.Element("Project")
        project.append(target)
        self.project = self.root / "fixture.proj"
        ET.ElementTree(project).write(self.project, encoding="utf-8")

    def invoke(self):
        dotnet = shutil.which("dotnet")
        if not dotnet:
            self.skipTest(".NET SDK not available")
        return subprocess.run([dotnet, "msbuild", str(self.project), "-nologo", "-v:minimal",
                               "-t:CopyAppXamlResourcesToPublish", f"-p:TargetDir={self.build}/",
                               f"-p:PublishDir={self.publish}/"], cwd=self.root, capture_output=True,
                              text=True, timeout=30)

    def test_preserves_exact_paths_and_rejects_missing_compile_output(self):
        # A stale compiler artifact not associated with a source XAML file is not published.
        (self.build / "Obsolete.xbf").write_bytes(b"stale")
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({p.relative_to(self.publish).as_posix() for p in self.publish.rglob("*") if p.is_file()},
                         self.resources)
        for relative in self.resources:
            self.assertEqual((self.publish / relative).read_bytes(), (self.build / relative).read_bytes())
        (self.build / "Themes" / "AppTheme.xbf").unlink()
        result = self.invoke()  # an old good publish on disk must not mask a failed current build
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("WinUI publish is missing compiled resource", result.stdout + result.stderr)

    def package_source(self):
        extras = {"MeowLauncher.WinUI.exe", "MeowLauncher.WinUI.dll", "Backend/sidecar.py",
                  "MeowLauncher.Updater.exe", "MeowLauncher.Updater.dll"}
        for relative in self.resources | extras:
            path = self.publish / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(relative.encode())

    def test_package_owns_all_compiled_resources_exactly(self):
        self.package_source()
        output = self.root / "packages"
        package(self.publish, output, "1.0.0", "stable")
        with ZipFile(next(output.glob("*.zip"))) as z:
            self.assertTrue(self.resources.issubset(z.namelist()))
            for relative in self.resources:
                self.assertEqual(z.read(relative), (self.publish / relative).read_bytes())

    def test_package_rejects_missing_empty_or_unexpected_compiled_resource(self):
        self.package_source()
        resource = self.publish / "Views" / "HomePage.xbf"
        resource.unlink()
        with self.assertRaisesRegex(ValueError, "Missing program files"):
            package(self.publish, self.root / "packages", "1.0.0", "stable")
        resource.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Empty compiled XAML"):
            package(self.publish, self.root / "packages", "1.0.0", "stable")
        resource.write_bytes(b"restored")
        (self.publish / "Themes" / "user.txt").write_bytes(b"unowned")
        with self.assertRaisesRegex(ValueError, "Unexpected program directory"):
            package(self.publish, self.root / "packages", "1.0.0", "stable")


if __name__ == "__main__":
    unittest.main(verbosity=2)
