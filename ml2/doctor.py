"""Meow Doctor: local, read-only instance diagnostics with no raw log output."""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from ml2 import core, isolation
from ml2.doctor_mods import check_mods
from ml2.integrity import safe_child

_MAX_LOG = 1024 * 1024
_MAX_FINDINGS = 100

# Only fixed descriptions leave the log reader. A matched line may contain
# command-line arguments, session tokens, player names or local paths.
_RULES = (
    ("java_version", r"UnsupportedClassVersionError|compiled by a more recent version of the Java",
     "Java 版本过低", "在实例设置中检查 Java 版本，或切回自动选择。"),
    ("java_options", r"Unrecognized VM option|Invalid (?:maximum|initial) heap size|Unrecognized option:",
     "JVM 参数无效", "检查实例和全局的额外 JVM 参数，尝试恢复默认设置。"),
    ("memory_reserve", r"Could not reserve enough space|Native memory allocation .* failed|"
                       r"OutOfMemoryError: (?:unable to create native thread|Direct buffer memory)",
     "系统可用内存可能不足", "关闭占用内存的程序，检查虚拟内存和分配给游戏的内存上限。"),
    ("heap", r"OutOfMemoryError: (?:Java heap space|GC overhead limit exceeded)",
     "Java 堆内存耗尽", "在系统内存允许时适当调高实例内存，或减少资源包和 Mod。"),
    ("vm_crash", r"EXCEPTION_ACCESS_VIOLATION \(0xc0000005\)|A fatal error has been detected by the Java Runtime Environment",
     "Java 虚拟机发生本地崩溃", "查看 hs_err_pid 日志的 Problematic frame，检查显卡驱动、Java 运行时与本地库。"),
    ("graphics", r"GLFW error 6554[23]|Pixel format not accelerated|does not support OpenGL",
     "OpenGL 初始化失败", "更新显卡厂商驱动，确认游戏使用支持该版本 OpenGL 的显卡。"),
    ("disk", r"No space left on device|not enough space on the disk|磁盘空间不足",
     "磁盘剩余空间不足", "检查游戏目录、系统盘和临时目录所在磁盘的可用空间。"),
    ("loader", r"Incompatible mod set|Incompatible mods found|ModResolutionException|"
               r"Missing or unsupported mandatory dependencies|ModLoadingException",
     "加载器报告 Mod 加载失败", "对照下方依赖检查与加载器日志，核对近期添加的 Mod 和前置版本。"),
    ("mixin", r"MixinApplyError|MixinTransformerError|InjectionError: Critical injection failure|"
              r"InvalidMixinException",
     "Mixin 注入失败", "检查近期更新的 Mod 是否兼容游戏和加载器，分批禁用以定位冲突。"),
    ("class_missing", r"(?:Caused by: |Exception in thread [^\n]{0,80})java\.lang\.(?:NoClassDefFoundError|ClassNotFoundException):",
     "启动时缺少 Java 类", "检查 Mod 依赖和加载器版本，再尝试校验游戏文件。"),
    ("native", r"java\.lang\.UnsatisfiedLinkError|Failed to load library: (?:lwjgl|glfw)",
     "本地库加载失败", "检查 Java 位数与系统架构是否匹配，并校验游戏文件。"),
)


def _latest_log(mc, vid, run, horizon, window):
    """Read the newest applicable evidence, ignoring unmarked shared Java logs."""
    candidates = [(run / "logs/latest.log", "latest.log")]
    if horizon:
        candidates.append((run / "logs/horizon-launch.log", "Horizon 启动日志"))
    else:
        candidates.extend((path, "JVM 崩溃报告") for path in run.glob("hs_err_pid*.log"))
        parent = Path(os.environ.get("APPDATA") or Path.home()) / core.APP_NAME
        candidates.append((parent / "logs" / (vid + ".log"), "Java 启动日志"))
    reports = run / "crash-reports"
    candidates.extend((path, "崩溃报告") for path in reports.glob("crash-*.txt"))
    ordered = []
    for path, source in candidates:
        try:
            if path.is_file():
                stamp = path.stat().st_mtime_ns
                if window is None or window[0] <= stamp // 1_000_000 <= window[1]:
                    ordered.append((stamp, path, source))
        except FileNotFoundError:
            continue
    for stamp, path, source in sorted(ordered, reverse=True):
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            if source.endswith("崩溃报告"):
                # The exception is near the top, above long lists of installed mods.
                stream.seek(0)
            else:
                stream.seek(max(0, size - _MAX_LOG))
            raw = stream.read(_MAX_LOG)
        if source == "Java 启动日志":
            offset = raw.rfind(b"[MeowLauncher] Java launch ")
            if offset < 0 or not raw.startswith(core.launch_log_marker(mc), offset):
                continue
            raw = raw[offset:]
        elif source == "Horizon 启动日志":
            raw = raw.rsplit(b"[MeowLauncher] ", 1)[-1]
        when = datetime.fromtimestamp(stamp / 1e9).strftime("%Y-%m-%d %H:%M")
        return f"{source} · {when}", raw.decode("utf-8", "replace")
    return "", ""


def diagnose(mc: Path, vid: str, window: tuple[int, int] | None = None) -> dict:
    """A failed launch task limits eligible log mtimes to its own [start, end] in Unix ms."""
    if not vid.strip() or vid in (".", "..") or any(c in vid for c in '/\\:"\0'):
        return {"ok": False, "message": "请选择有效的实例。"}
    try:
        directory = safe_child(mc / "versions", vid)
        if not directory.is_dir():
            return {"ok": False, "message": "在当前游戏目录中找不到此实例，请刷新实例列表。"}
    except (ValueError, OSError, RuntimeError):
        return {"ok": False, "message": "无法访问实例目录。"}

    findings = []
    total = 0

    def add(code, title, advice):
        nonlocal total
        total += 1
        if len(findings) < _MAX_FINDINGS:
            findings.append(dict(code=code, title=title, advice=advice))

    loader = minecraft = loader_version = ""
    try:
        version = core.Version(mc, vid)
        loader = version.loader
        minecraft = version.base_version
        loader_version = version.loader_version
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        add("profile", "无法解析实例或父版本配置", "请检查版本 JSON 是否完整，确认依赖的基础版本已经安装。")

    horizon = loader == "Horizon"
    run = directory if horizon else isolation.run_dir_for(mc, vid)
    source = ""
    try:
        source, log = _latest_log(mc, vid, run, horizon, window)
        for code, pattern, title, advice in _RULES:
            if re.search(pattern, log, re.IGNORECASE):
                add(code, title, advice)
    except (OSError, ValueError, OverflowError):
        add("log_unreadable", "未能读取游戏日志", "请检查日志目录的访问权限。")

    enabled, skipped = check_mods(run / "mods", loader, minecraft, loader_version, add)
    return dict(ok=True, shared=run == mc, loader=loader, enabled=enabled, skipped=skipped,
                logSource=source, total=total, findings=findings)
