"""Preserve physical Java registrations; adapt only Windows process paths."""
from pathlib import Path
import os


def _needs_ansi_alias(path: str) -> bool:
    if len(path) >= 240:
        return True
    try:
        path.encode("mbcs", errors="strict")
    except UnicodeEncodeError:
        return True
    return False


def _windows_short_path(path: str) -> str:
    import ctypes as c
    from ctypes import wintypes as w
    api = c.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    api.argtypes = [w.LPCWSTR, w.LPWSTR, w.DWORD]
    api.restype = w.DWORD
    size = api(path, None, 0)
    if not size:
        return path
    buf = c.create_unicode_buffer(size)
    length = api(path, buf, size)
    return buf.value if 0 < length < size else path


def executable_argument(path: str | Path) -> str:
    """Older Java launchers use the Windows ANSI codepage for their own location.

    A pre-existing short name can point to the same file without creating a
    link, copying the JDK or changing the user's registration. If there is no
    usable short name, retain the real path (modern JDKs may support it).
    """
    real = str(path)
    if os.name != "nt" or not Path(real).is_absolute() or not _needs_ansi_alias(real):
        return real
    return _verified_short_alias(real)


def _verified_short_alias(real: str) -> str:
    try:
        alias = _windows_short_path(real)
        if alias != real and not _needs_ansi_alias(alias) and os.path.samefile(real, alias):
            return alias
    except OSError:
        pass
    return real
