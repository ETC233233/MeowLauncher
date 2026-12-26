"""Nonpublishing rehearsal on an actual staged WinUI publish. No mocked executables."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from package_update import app_xbf_paths


def verify(source, out, version):
    subprocess.run([sys.executable, str(ROOT / "tools/package_update.py"), str(source), "--output", str(out),
                    "--version", version, "--channel", "beta"], check=True)
    archive, = out.glob("*.zip")
    offer = json.loads(archive.with_suffix(".zip.launcher.json").read_text(encoding="utf8"))["beta"]
    with archive.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if offer["package"]["sha256"] != digest or offer["package"]["size"] != archive.stat().st_size or offer["version"] != version:
        raise ValueError("Offer metadata does not match local archive")
    with ZipFile(archive) as z:
        names = z.namelist()
        manifest = json.loads(z.read("meow-update.json"))
        required = {"Assets/Onboarding/oobe.html", "Backend/ml2/core.py", "Backend/sidecar.py",
                    "MeowLauncher.WinUI.pri", "MeowLauncher.WinUI.exe", "MeowLauncher.WinUI.dll",
                    "MeowLauncher.WinUI.runtimeconfig.json", "MeowLauncher.Updater.exe", "MeowLauncher.Updater.dll"} | app_xbf_paths()
        if (len(set(names)) != len(names) or sorted(names) != manifest["files"] or manifest["version"] != version
                or not required.issubset(names) or z.testzip() is not None):
            raise ValueError("Portable contents, CRC or ownership manifest mismatch")
        for name in names:
            with (source / name).open("rb") as file, z.open(name) as member:
                if hashlib.file_digest(file, "sha256").digest() != hashlib.file_digest(member, "sha256").digest():
                    raise ValueError("Archive file differs from publish output: " + name)
    print(f"{len(names)} candidate files checked against actual publish; archive SHA-256 {digest}. No upload.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
