"""Instance identities are a game root plus a single Windows-safe directory name."""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_DEVICE = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$', re.I)


def valid_id(name: str) -> bool:
    """Reject traversal, Windows aliases/devices and ambiguous trailing characters."""
    return (isinstance(name, str) and bool(name)
            and name not in (".", "..") and not _BAD.search(name)
            and not name.endswith((" ", "."))
            and not _DEVICE.fullmatch(name.split(".", 1)[0]))


def root_key(root: Path | str) -> str:
    # Settings written by older versions used abspath; use physical paths for
    # comparisons so junctions/aliases do not create a second running identity.
    return os.path.normcase(str(Path(root).resolve()))


def same_root(a: Path | str, b: Path | str) -> bool:
    try:
        return root_key(a) == root_key(b)
    except (OSError, ValueError, RuntimeError):
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def same_id(a: str, b: str) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


NESTED_GAME_DIR = "NESTED_GAME_DIR"
NESTED_GAME_DIR_HINT = ("此实例包含嵌套的游戏目录，无法直接启动。请将包含该 .minecraft 的文件夹"
                        "移至其他目录，再在实例管理中添加其中的 .minecraft 游戏目录。")


class NestedGameDirectoryError(ValueError):
    pass


def contains_nested_game_dir(candidate: Path) -> bool:
    """Inspect just the direct marker, never traverse into the imported game."""
    try:
        info = (candidate / ".minecraft").lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return (stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def instance_dir(root: Path | str, name: str) -> Path:
    """Return only a direct instance child; never follow a linked instance."""
    if not valid_id(name):
        raise ValueError("实例名无效。")
    base = Path(root) / "versions"
    candidate = base / name
    # Allow the configured game root itself to be an alias, but don't follow
    # a selected instance into an unrelated directory or another instance.
    if (linked(base) or linked(candidate)
            or candidate.resolve() != base.resolve() / name):
        raise ValueError("实例目录是链接或不在游戏目录中。")
    if contains_nested_game_dir(candidate):
        raise NestedGameDirectoryError(NESTED_GAME_DIR_HINT)
    return candidate


def linked(path: Path) -> bool:
    """Detect symlinks (including dangling ones) and Windows junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def regular_entry(path: Path) -> bool:
    return not linked(path) and path.is_file()
