"""Publish a validated Windows JRE only at the explicitly chosen destination."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile

from .net import resource_filename
from .java_path import executable_argument

VENDOR_DIR = {"zulu": "Zulu", "temurin": "Eclipse Adoptium", "microsoft": "Microsoft"}


class InstallError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def system_parent(vendor):
    if os.name != "nt":
        return Path(os.environ.get("ProgramFiles", "C:/Program Files")) / VENDOR_DIR[vendor]
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x26, None, 0, buf) != 0:  # CSIDL_PROGRAM_FILES
        raise InstallError("permission", "无法确定系统程序目录。")
    return Path(buf.value) / VENDOR_DIR[vendor]


def _linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _verify(root, major):
    # No executing files found in a pre-existing folder. Accept vendor release
    # metadata AND the machine type in the actual PE executable.
    candidates = [root / "bin" / "java.exe"]
    candidates += [d / "bin" / "java.exe" for d in root.iterdir() if d.is_dir() and not _linked(d)]
    exes = [p for p in candidates if p.is_file()]
    if len(exes) != 1:
        raise InstallError("invalid_runtime", "运行时中没有唯一的 bin/java.exe。")
    exe = exes[0]
    release = exe.parent.parent / "release"
    if _linked(root) or _linked(exe) or _linked(exe.parent) or not release.is_file() or _linked(release):
        raise InstallError("invalid_runtime", "Java 运行时目录或 release 文件无效。")
    with release.open("rb") as f:
        metadata = f.read(65537).decode("utf-8", errors="replace")
    version = re.search(r'^JAVA_VERSION="(?:1\.)?(\d+)(?:[.+"_-])', metadata, re.M)
    if not version or int(version[1]) != major:
        raise InstallError("wrong_version", f"运行时不是所需的 Java {major}。")
    with exe.open("rb") as f:
        head = f.read(64)
        if len(head) != 64 or head[:2] != b"MZ":
            raise InstallError("invalid_runtime", "java.exe 不是有效的 Windows 程序。")
        f.seek(int.from_bytes(head[60:64], "little"))
        pe = f.read(6)
    if pe[:4] != b"PE\0\0":
        raise InstallError("invalid_runtime", "java.exe 缺少有效的程序标头。")
    if pe[4:] != b"\x64\x86":
        raise InstallError("wrong_arch", "需要 Windows x64 运行时，安装包架构不匹配。")
    arch = re.search(r'^OS_ARCH="([^"]+)"', metadata, re.M)
    if arch and arch[1].lower() not in ("amd64", "x86_64", "x64"):
        raise InstallError("wrong_arch", "Java release 声明的架构不是 x64。")
    return exe


def _probe_vendor_runtime(path, major):
    # Always run the inspected vendor archive as the current user, never elevated.
    # Strip JVM option injection and keep CI/session secrets out of this subprocess.
    allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "USERPROFILE",
               "HOMEDRIVE", "HOMEPATH", "COMSPEC", "NUMBER_OF_PROCESSORS",
               "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    argument = executable_argument(path)
    bin_path = Path(argument).parent
    env["JAVA_HOME"] = str(bin_path.parent)
    env["PATH"] = os.pathsep.join([str(bin_path), str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32")])
    try:
        proc = subprocess.run([argument, "-XshowSettings:properties", "-version"], cwd=bin_path, env=env,
                              capture_output=True, text=True, errors="replace", timeout=20,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InstallError("invalid_runtime", f"运行时自检未通过：{exc}") from exc
    output = proc.stdout + proc.stderr
    if proc.returncode:
        code = proc.returncode & 0xffffffff
        # Do not include a raw properties/environment dump. Keep the short Java
        # launcher diagnostic, if present, and never log arbitrary option values.
        diagnostic = next((line.strip() for line in proc.stderr.splitlines() if re.match(
            r"^\s*(?:Error:.*(?:java\.dll|jvm\.cfg|JVM DLL|Java Runtime Environment|Java Virtual Machine)"
            r"|Error occurred during initialization of VM|Could not reserve enough space)", line, re.I)), "")
        diagnostic = "".join(c if c.isprintable() else " " for c in diagnostic)[:240]
        if "://" in diagnostic or re.search(r"(?i)(token|secret|password|authorization|api[_ -]?key)\s*[=:]", diagnostic):
            diagnostic = ""
        if not diagnostic:
            diagnostic = {0xc0000135: "缺少 DLL 依赖", 0xc000007b: "DLL 架构不兼容",
                          0xc0000142: "DLL 初始化失败"}.get(code, "Java 无法正常启动")
        if os.name == "nt" and argument == str(path):
            diagnostic += "。若运行时不支持当前目录字符，请改选较短且无需特殊字符的文件夹"
        raise InstallError("invalid_runtime", f"运行时自检未通过（退出码 {proc.returncode} / 0x{code:08X}）：{diagnostic}")
    version = re.search(r"^\s*java\.version\s*=\s*(?:1\.)?(\d+)", output, re.M)
    if not version or int(version[1]) != major:
        raise InstallError("wrong_version", f"运行时实际报告的版本不是 Java {major}。")
    if not re.search(r"^\s*os\.arch\s*=\s*(?:amd64|x86_64|x64)\s*$", output, re.M | re.I):
        raise InstallError("wrong_arch", "运行时实际报告的架构不是 x64。")


def _extract(archive, dest):
    try:
        with zipfile.ZipFile(archive) as z:
            entries = z.infolist()
            if len(entries) > 65536 or sum(i.file_size for i in entries) > 2 * 1024**3:
                raise ValueError("安装包展开后过大")
            seen = set()
            for i in entries:
                name = i.orig_filename
                # The elevated publisher uses .NET ZIP; accept only unambiguous,
                # ordinary directory/file entries interpreted the same by both.
                parts = name.removesuffix("/").split("/")
                if (not name.isascii() or "\\" in name or "\0" in name or
                        stat.S_ISLNK(i.external_attr >> 16) or i.external_attr & 0x400):
                    raise ValueError("安装包包含不支持的路径")
                for part in parts:
                    resource_filename(part)
                key = tuple(p.casefold() for p in parts)
                if key in seen:
                    raise ValueError("安装包路径重复")
                seen.add(key)
                out = dest.joinpath(*parts)
                if i.is_dir():
                    out.mkdir(parents=True, exist_ok=True)
                else:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(i) as src, out.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
    except PermissionError:
        raise
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        raise InstallError("unpack", f"解压 Java 安装包失败：{exc}") from exc


# No user-provided path is used as an elevated destination. Use a fresh protected
# staging directory and verified snapshot of the already inspected archive; no
# administrator process ever executes the downloaded Java or replaces a target.
_SYSTEM_PUBLISH = r"""
$ErrorActionPreference = 'Stop'
$env:PSModulePath = [IO.Path]::Combine($PSHOME, 'Modules')
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$d = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__DATA__')) | ConvertFrom-Json
$vendors = @{zulu='Zulu';temurin='Eclipse Adoptium';microsoft='Microsoft'}
if (!$vendors.ContainsKey($d.vendor) -or [int]$d.major -lt 1 -or [int]$d.major -gt 99) { exit 13 }
$base = [Environment]::GetFolderPath('ProgramFiles')
$parent = [IO.Path]::Combine($base,$vendors[$d.vendor])
$target = [IO.Path]::Combine($parent,("$($d.vendor)-$([int]$d.major)"))
$stage = $null
$rc = 0
try {
    if ([IO.File]::Exists($parent)) { exit 11 }
    [void][IO.Directory]::CreateDirectory($parent)
    if (([IO.File]::GetAttributes($parent) -band [IO.FileAttributes]::ReparsePoint) -ne 0) { exit 11 }
    if ([IO.Directory]::Exists($target) -or [IO.File]::Exists($target)) { exit 11 }
    $tmp = [IO.Path]::Combine($parent,('.ml-java-' + [Guid]::NewGuid().ToString('N')))
    [void](New-Item -ItemType Directory -Path $tmp -ErrorAction Stop)
    $stage = $tmp
    $zip = [IO.Path]::Combine($stage,'package.zip')
    [IO.File]::Copy($d.archive,$zip,$false)
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $d.digest) { throw 'archive changed' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $tree = [IO.Path]::Combine($stage,'runtime')
    [IO.Compression.ZipFile]::ExtractToDirectory($zip,$tree)
    [IO.Directory]::Move($tree,$target)
} catch [UnauthorizedAccessException] { $rc = 12 }
catch { if ([IO.Directory]::Exists($target) -or [IO.File]::Exists($target)) { $rc=11 } else { $rc=13 } }
finally { if ($stage) { try { [IO.Directory]::Delete($stage,$true) } catch {} } }
exit $rc
"""


@contextmanager
def _pinned_archive(path):
    """On Windows deny writes and renames until the checked archive is published."""
    if os.name != "nt":
        with path.open("rb") as stream:
            yield stream
        return
    import ctypes as c
    from ctypes import wintypes as w
    import msvcrt
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    handle = kernel.CreateFileW(str(path), 0x80000000, 1, None, 3, 0x80, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except Exception:
        kernel.CloseHandle.argtypes = [w.HANDLE]
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "rb") as stream:
        yield stream


def _authorization_error(error):
    if error == 1223:  # ERROR_CANCELLED from the consent dialog
        return InstallError("cancelled", "已取消管理员授权。未安装 Java，可以改选自定义目录。")
    return InstallError("permission", f"无法获得系统目录写入权限（Windows 错误 {error}）。")


def _publish_system(archive, digest, vendor, major):
    if os.name != "nt":
        raise InstallError("permission", "系统目录安装仅支持 Windows。")
    import ctypes as c
    from ctypes import wintypes as w
    from ctypes import POINTER as ptr
    class ExecuteInfo(c.Structure):
        _fields_ = [
            ("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR),
            ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR),
            ("nShow", c.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", c.c_void_p),
            ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
            ("hIcon", w.HANDLE), ("hProcess", w.HANDLE)]
    kernel = c.WinDLL("kernel32", use_last_error=True)
    shell = c.WinDLL("shell32", use_last_error=True)
    kernel.GetSystemDirectoryW.argtypes = [w.LPWSTR, w.UINT]
    buf = c.create_unicode_buffer(32768)
    if not 0 < kernel.GetSystemDirectoryW(buf, len(buf)) < len(buf):
        raise InstallError("permission", "无法定位系统 PowerShell。")
    program = str(Path(buf.value) / "WindowsPowerShell/v1.0/powershell.exe")
    data = json.dumps(dict(archive=str(archive), digest=digest, vendor=vendor, major=major)).encode()
    script = _SYSTEM_PUBLISH.replace("__DATA__", base64.b64encode(data).decode())
    args = "-NoLogo -NoProfile -NonInteractive -EncodedCommand " + base64.b64encode(script.encode("utf-16le")).decode()
    req = ExecuteInfo()
    req.cbSize, req.fMask, req.lpVerb, req.lpFile, req.lpParameters = c.sizeof(req), 0x40 | 0x100, "runas", program, args
    req.lpDirectory = str(Path(program).parent)
    shell.ShellExecuteExW.argtypes = [ptr(ExecuteInfo)]
    if not shell.ShellExecuteExW(c.byref(req)):
        raise _authorization_error(c.get_last_error())
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, ptr(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    try:
        code = w.DWORD()
        if kernel.WaitForSingleObject(req.hProcess, 0xffffffff) != 0 or not kernel.GetExitCodeProcess(req.hProcess, c.byref(code)):
            raise InstallError("install", "无法确认管理员安装进程的结果。")
    finally:
        kernel.CloseHandle(req.hProcess)
    if code.value == 11:
        raise InstallError("collision", "系统目标已存在或不可用，未覆盖任何文件。")
    if code.value == 12:
        raise InstallError("permission", "无法写入系统目录，请选择可写的自定义目录。")
    if code.value:
        raise InstallError("install", "系统目录安装未完成。请检查磁盘空间和文件权限。")


def install(major, vendor, scope, directory, fetch, on_log=None):
    if vendor not in VENDOR_DIR or not 1 <= major <= 99:
        raise InstallError("invalid_request", "不支持的 Java 版本或发行商。")
    if scope == "system" and not directory:
        parent = system_parent(vendor)
    elif scope == "custom" and directory and Path(directory).is_absolute() and Path(directory).is_dir():
        parent = Path(directory).resolve()
    else:
        raise InstallError("choice_required", "请先选择系统目录或有效的自定义目录。")
    target = parent / f"{vendor}-{major}"
    if os.path.lexists(target):
        try:
            if not target.is_dir() or _linked(target):
                raise ValueError()
            existing = _verify(target, major)
        except (OSError, ValueError, InstallError):
            raise InstallError("collision", f"目标已存在且不是匹配的 Java，未更改：{target}")
        # The user explicitly selected this directory, and it is structurally a
        # matching JRE. Check that it really runs before reporting a successful reuse.
        _probe_vendor_runtime(existing, major)
        return str(existing)
    try:
        with tempfile.TemporaryDirectory(prefix=".ml-java-", dir=parent if scope == "custom" else None) as tmp:
            work = Path(tmp).resolve()
            archive, tree = work / "package.zip", work / "runtime"
            try:
                fetch(archive)
            except OSError as exc:
                if isinstance(exc, PermissionError):
                    raise
                raise InstallError("download", f"获取 Java 安装包失败：{exc}") from exc
            except Exception as exc:
                raise InstallError("download", f"获取 Java 安装包失败：{exc}") from exc
            if on_log:
                on_log(f"正在校验 Java {major} 并安装到 {target}")
            with _pinned_archive(archive) as sealed:
                digest = hashlib.file_digest(sealed, "sha256").hexdigest() if scope == "system" else None
                tree.mkdir()
                _extract(sealed, tree)
                exe = _verify(tree, major).relative_to(tree)
                _probe_vendor_runtime(tree / exe, major)
                if scope == "system":
                    _publish_system(archive, digest, vendor, major)
                else:
                    if os.path.lexists(target):
                        raise InstallError("collision", f"目标已存在，未覆盖：{target}")
                    tree.rename(target)  # Same-volume; Windows refuses an existing destination.
            actual = _verify(target, major)
            if actual != target / exe:
                raise InstallError("invalid_runtime", "安装后的 Java 路径与已验证的路径不一致。")
            _probe_vendor_runtime(actual, major)
            return str(actual)
    except PermissionError as exc:
        raise InstallError("permission", f"没有写入权限：{target}。请改选可写目录。") from exc
    except FileExistsError as exc:
        raise InstallError("collision", f"目标已存在，未覆盖：{target}") from exc
