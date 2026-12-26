"""Resolve the launch options shared by the instance editor and game launcher."""

from dataclasses import dataclass, replace
import os
from pathlib import Path
from typing import Callable

from ml2.instance_paths import root_key, same_root, valid_id


@dataclass(frozen=True)
class LaunchProfile:
    use_global: bool
    memory_mb: int
    automatic_memory: bool
    java_path: str
    jvm: str
    jvm_auto: bool = True


def instance_key(root: Path, version_id: str) -> str:
    return _root_key(root) + "|" + os.path.normcase(version_id)


def normalize_instance_table(table: dict, default_root: Path, *, timestamps: bool = False) -> dict:
    """Migrate old absolute path/name-only keys to physical root identities.

    A direct canonical record wins conflicting legacy settings. Preserve any
    non-conflicting fields; for times retain the newer actual timestamp.
    """
    rows = []
    for key, value in table.items():
        raw_root, sep, vid = key.rpartition("|")
        if sep and raw_root and valid_id(vid):
            canonical = instance_key(Path(raw_root), vid)
            priority = 2 if canonical == key else 1
        elif valid_id(key):
            canonical = instance_key(default_root, key)
            priority = 0
        else:
            canonical, priority = key, 2
        rows.append((priority, canonical, value))
    result = {}
    for _, canonical, value in sorted(rows, key=lambda row: row[0]):
        if canonical in result and timestamps:
            try:
                value = max(result[canonical], value, key=lambda item: float(item or 0))
            except (ValueError, TypeError):
                pass
        elif isinstance(value, dict) and isinstance(result.get(canonical), dict):
            value = {**result[canonical], **value}
        result[canonical] = value
    return result


def instance_record(settings: dict, version_id: str, root: Path | None = None) -> dict:
    instances = settings.get("perInstance")
    if not isinstance(instances, dict):
        return {}
    if root is not None:
        record = instances.get(instance_key(root, version_id))
        if isinstance(record, dict):
            return dict(record)
        owner = settings.get("mcDir") or settings.get("gameDir")
        if not owner or not same_root(root, owner):
            return {}
    record = instances.get(version_id)
    return dict(record) if isinstance(record, dict) else {}


def _memory_mb(value, default: int = 4096) -> int:
    try:
        value = int(value or default)
    except (TypeError, ValueError, OverflowError):
        value = default
    return max(1024, min(65536, value))


def _root_key(root: Path) -> str:
    try:
        return root_key(root)
    except (OSError, ValueError, RuntimeError):
        return os.path.normcase(os.path.abspath(root))


def save_instance_java(record: dict, root: Path, java_path: str) -> None:
    choices = record.get("javaByRoot")
    if not isinstance(choices, dict):
        choices = record["javaByRoot"] = {}
    choices[_root_key(root)] = java_path


def instance_java(record: dict, root: Path) -> str:
    choices = record.get("javaByRoot")
    key = _root_key(root)
    if isinstance(choices, dict):
        if key in choices:
            return str(choices[key] or "").strip()
        for old_root, choice in choices.items():
            if same_root(old_root, root):
                return str(choice or "").strip()
    return str(record.get("javaPath") or "").strip()


def resolve_launch_profile(settings: dict, version_id: str, root: Path,
                           *, use_global: bool | None = None) -> LaunchProfile:
    record = instance_record(settings, version_id, root)
    global_memory = _memory_mb(settings.get("mem"))
    if use_global is None:
        use_global = bool(record.get("useGlobal", True))
    if use_global:
        return LaunchProfile(True, global_memory, bool(settings.get("memAuto")),
                             "", str(settings.get("jvm") or ""),
                             bool(settings.get("jvmAuto", True)))
    return LaunchProfile(
        False,
        _memory_mb(record.get("mem"), global_memory),
        str(record.get("memMode") or "").lower() == "auto",
        instance_java(record, root),
        str(record.get("jvm") or ""),
        bool(record.get("jvmAuto", True)),
    )


def apply_memory_estimate(profile: LaunchProfile, version_id: str,
                          estimate_memory: Callable[[str], dict]) -> LaunchProfile:
    if profile.automatic_memory:
        try:
            estimate = estimate_memory(version_id)
            if estimate.get("ok") and int(estimate.get("mem") or 0) > 0:
                return replace(profile, memory_mb=_memory_mb(estimate["mem"]))
        except Exception:
            # An unavailable estimate leaves the configured fallback in effect.
            pass
    return profile


def recommended_java_major(metadata: dict, version_id: str = "") -> int:
    declared = metadata.get("javaVersion") or {}
    try:
        if int(declared.get("majorVersion") or 0) > 0: return int(declared["majorVersion"])
    except (TypeError, ValueError): pass
    import re
    import datetime
    version_id = version_id or str(metadata.get("clientVersion") or metadata.get("inheritsFrom") or metadata.get("id") or "")
    match = re.match(r"^1\.(\d+)(?:\.(\d+))?(?:$|[-_])", version_id)
    if match:
        minor, patch = int(match[1]), int(match[2] or 0)
        return 8 if minor <= 16 else 16 if minor == 17 else 17 if (minor < 20 or minor == 20 and patch <= 4) else 21
    if re.match(r"^(?:[ab]\d|rd-|inf-)", version_id): return 8
    # Old snapshots lack javaVersion; use their official release timestamp when available.
    try:
        date = datetime.datetime.fromisoformat(str(metadata.get("releaseTime") or "").replace("Z", "+00:00")).date()
        if date < datetime.date(2021, 6, 8): return 8
        if date < datetime.date(2021, 11, 30): return 16
        if date < datetime.date(2024, 4, 23): return 17
    except ValueError: pass
    return 0


def jvm_defaults(java_major: int, memory_mb: int) -> list[str]:
    """按 Java 大版本与分配内存给一组保守的 JVM 参数。

    只放"没有争议、且确实影响体验"的几条：
    - Java 8 的默认回收器是 Parallel，客户端要 G1 必须显式开；
    - Java 11/17/21 默认就是 G1，不要再加任何 GC 参数（加了常见的是变慢）；
    - 堆 >= 4G 时预触内存，减少开局第一次扩张带来的卡顿；
    - 旧版本（1.12 及更早）读系统编码，UTF-8 能避免中文路径与日志乱码。
    """
    out: list[str] = []
    if 0 < java_major <= 8:
        out.append("-XX:+UseG1GC")
    if memory_mb >= 4096:
        out.append("-XX:+AlwaysPreTouch")
    out.append("-Dfile.encoding=UTF-8")
    return out


def merge_jvm_defaults(extra_jvm: str, java_major: int, memory_mb: int) -> str:
    """把推荐参数并进用户的额外参数：用户写过的同名项优先，不会被覆盖。"""
    auto = jvm_defaults(java_major, memory_mb)
    mine = [x.split("=")[0] for x in (extra_jvm or "").split()]
    auto = [a for a in auto if a.split("=")[0] not in mine]
    if not auto:
        return extra_jvm or ""
    return " ".join(auto + ([extra_jvm] if extra_jvm else []))
