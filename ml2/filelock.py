"""Short-lived, cross-process writer exclusion. The OS releases locks on exit."""
from contextlib import contextmanager
import errno
import os
import time
from pathlib import Path


@contextmanager
def writer_lock(path: Path, *, timeout: float = 0):
    """Lock the first byte or flock the file, waiting at most timeout seconds."""
    # Never unlink this file: a waiting/open descriptor could refer to a different inode.
    with path.open("a+b") as handle:
        handle.seek(0)
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("另一个安装任务正在写入同一目录，请稍后重试。") from exc
                time.sleep(min(0.1, remaining))
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)
