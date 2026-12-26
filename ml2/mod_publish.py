"""Publish a verified, staged Mod transaction without overwriting dependencies."""
import filecmp
import os
from pathlib import Path

from ml2.filelock import writer_lock


def publish(staging: Path, dest: Path, dependencies: list[str], installed: dict, main: str):
    from ml2.net import verify_download
    with writer_lock(dest / ".meow-install.lock", timeout=10):
        for name, checks in installed.items():
            if not (dest / name).is_file():
                raise RuntimeError(f"已安装的前置 {name} 有变化，请重新确认。")
            verify_download(dest / name, name, **checks)
        for name in [*dependencies, main]:
            if not (staging / name).is_file():
                raise RuntimeError(f"缺少已确认的安装文件：{name}")
        created = []
        try:
            for name in dependencies:
                staged, target = staging / name, dest / name
                if any((dest / (name + suffix)).is_file() for suffix in (".disabled", ".off")):
                    raise RuntimeError(f"前置 {name} 已禁用，请重新确认。")
                identity = staged.stat()
                try:
                    # NT's rename does not overwrite; Unix rename would.
                    if os.name == "nt":
                        os.rename(staged, target)
                    else:
                        os.link(staged, target)
                except FileExistsError:
                    if not target.is_file() or not filecmp.cmp(staged, target, shallow=False):
                        raise RuntimeError(f"已有不同内容的同名前置 {name}，未覆盖。")
                else:
                    created.append((target, identity))
            os.replace(staging / main, dest / main)
        except BaseException as exc:
            leftovers = []
            for target, identity in reversed(created):
                try:
                    current = target.stat(follow_symlinks=False)
                    # Never remove a different file that the user moved into this spot.
                    if (os.path.samestat(identity, current) and current.st_size == identity.st_size
                            and current.st_mtime_ns == identity.st_mtime_ns):
                        target.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    leftovers.append(target.name)
            if leftovers:
                raise RuntimeError(f"安装未完成；请检查未能撤回的前置：{', '.join(leftovers)}") from exc
            raise
