"""File locks and atomic JSON replacement shared by short-lived sidecar processes."""
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import tempfile
import time


class BusyError(Exception):
    pass


@contextmanager
def lock_file(path: Path, timeout: float = 8):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lockfile itself: unlinking can let two processes lock different inodes.
    with path.open("a+b") as fp:
        if os.name == "nt":
            import msvcrt
            def acquire():
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        until = time.monotonic() + timeout
        while True:
            try:
                acquire()
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= until:
                    raise BusyError("另一项操作正在使用这个目录，请稍后再试。") from exc
                time.sleep(.04)
        yield  # Closing releases the OS lock, including on exceptions / process exit.


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix="." + path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(value, fp, ensure_ascii=False, indent=2)
        os.replace(name, path)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def merge_edits(latest: dict, before: dict, after: dict) -> dict:
    """Apply just this caller's changed fields; unrelated concurrent edits survive."""
    result = dict(latest)
    for key in before.keys() - after.keys():
        result.pop(key, None)
    for key, value in after.items():
        if key not in before or value != before[key]:
            if isinstance(value, dict) and isinstance(before.get(key, {}), dict) and isinstance(result.get(key, {}), dict):
                result[key] = merge_edits(result.get(key, {}), before.get(key, {}), value)
            else:
                result[key] = value
    return result
