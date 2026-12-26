"""Java 运行时发现及按用户选择的位置安装。"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ml2 import java_install
import ml2.core as core

import ml2.version as _ver

ADOPTIUM = (
    "https://api.adoptium.net/v3/binary/latest/{major}/ga/windows/x64/jre/hotspot/normal/eclipse"
)
ZULU_API = (
    "https://api.azul.com/metadata/v1/zulu/packages/?java_version={major}&os=windows&arch=x64"
    "&archive_type=zip&java_package_type=jre&latest=true&release_status=ga&availability_types=CA"
    "&page_size=5&javafx_bundled=false"
)
MICROSOFT = "https://aka.ms/download-jdk/microsoft-jdk-{major}-windows-x64.zip"
# 下载厂商：默认 Zulu（实测 CDN 国内最快），Temurin/Microsoft 做备选。
VENDORS = {
    "zulu": "Azul Zulu",
    "temurin": "Eclipse Temurin",
    "microsoft": "Microsoft OpenJDK",
}
UA = {"User-Agent": _ver.USER_AGENT}


def java_root() -> Path:
    root = core.user_dir() / "java"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _java_exe(dirpath: Path) -> Path | None:
    for cand in dirpath.rglob("java.exe"):
        if cand.parent.name.lower() == "bin":
            return cand
    return None


def installed() -> list[dict]:
    """返回已下载的 Java 列表 [{major, path, version}]"""
    out = []
    root = java_root()
    dirs = list(sorted(root.iterdir() if root.exists() else []))
    pf = Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "Zulu"
    if pf.exists():
        try:
            dirs += sorted(d for d in pf.iterdir() if d.is_dir())
        except Exception:
            pass
    for d in dirs:
        if not d.is_dir():
            continue
        exe = _java_exe(d)
        if not exe:
            continue
        try:
            major = int("".join(ch for ch in d.name if ch.isdigit()) or 0)
        except ValueError:
            major = 0
        out.append({"major": major, "path": str(exe), "version": d.name})
    return out


def _download(url: str, dest: Path, on_progress=None) -> Path:
    # 走 ml2.net 的下载引擎：连接复用、大文件分段并发、先写 .part、核对长度
    from ml2 import net as _net

    return _net._download(url, dest, on_progress)


def _registered_paths() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return []
    prefs = Path(local) / "MeowLauncher.WinUI" / "app.json"
    try:
        data = json.loads(prefs.read_text(encoding="utf-8-sig"))
        paths = data.get("JavaRuntimePaths")
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(paths, list):
        return []
    return [
        path for entry in paths if isinstance(entry, str)
        for path in [Path(entry)]
        if path.is_absolute() and path.name.lower() in {"java.exe", "javaw.exe"} and path.is_file()
    ]


def runtime_inventory() -> list[dict]:
    """Return system, launcher-installed and registered Java runtimes without running them."""
    candidates = [(path, 0, True) for path in core.java_candidates()]
    candidates.extend((Path(item["path"]), item["major"], True) for item in installed())
    candidates.extend((path, 0, False) for path in _registered_paths())
    rows = []
    seen = set()
    for path, fallback_major, infer_from_path in candidates:
        key = os.path.normcase(os.path.abspath(path))
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        major = core.java_major(path, infer_from_path=infer_from_path and not fallback_major) or fallback_major
        rows.append({"path": str(path), "major": major, "version": core.java_release_version(path)})
    return rows


def find_java_any(major: int) -> list[Path]:
    """Return installed or registered runtimes matching the requested major version exactly."""
    if major <= 0:
        return []
    return [Path(item["path"]) for item in runtime_inventory() if item["major"] == major]


def vendor_label(vendor: str) -> str:
    return VENDORS.get(str(vendor or "").strip().lower(), "Azul Zulu")


def _vendor_url(major: int, vendor: str) -> str:
    v = str(vendor or "zulu").strip().lower()
    if v == "temurin":
        return ADOPTIUM.format(major=int(major))
    if v == "microsoft":
        return MICROSOFT.format(major=int(major))
    # zulu：先问官方 metadata API 要最新 GA JRE 的 zip 直链
    import json
    import urllib.request

    req = urllib.request.Request(ZULU_API.format(major=int(major)), headers=UA)
    with urllib.request.urlopen(req, timeout=40) as resp:
        rows = json.loads(resp.read().decode("utf-8", "ignore") or "[]")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"Zulu 没有找到 Java {major} 的 Windows x64 JRE")
    for row in rows:
        url = str((row or {}).get("download_url") or "")
        name = str((row or {}).get("name") or "").lower()
        if url and "-fx-" not in name:
            return url
    return str(rows[0].get("download_url") or "")


def ensure_java(major: int, vendor: str = "zulu", *, scope: str, directory: str = "", on_log=None, on_progress=None) -> str:
    v = str(vendor or "zulu").strip().lower()
    if v not in VENDORS:
        v = "zulu"

    def fetch(path):
        if on_log:
            on_log(f"正在从 {vendor_label(v)} 获取 Java {major}…")
        _download(_vendor_url(major, v), path, on_progress=on_progress)

    return java_install.install(int(major), v, scope, directory, fetch, on_log)


def version_of(java_exe: str | Path) -> str:
    """跑一次 java -version 拿版本串（失败返回空串）"""
    try:
        flags = 0
        if os.name == "nt":
            flags = 0x08000000  # CREATE_NO_WINDOW
        from .java_path import executable_argument
        p = subprocess.run([executable_argument(java_exe), "-version"], capture_output=True, text=True, timeout=20,
                           creationflags=flags)
        return (p.stderr or p.stdout or "").strip().splitlines()[0]
    except Exception:
        return ""
