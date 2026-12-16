"""版本安装的用户可见阶段。下载线程只推进各自的明细，不改写主标题。"""
from __future__ import annotations

from contextlib import contextmanager
import threading
import time


class InstallProgress:
    # 顺序对应 net.install_vanilla 的 bytes / failed 回调编号。
    PARTS = ("libraries", "client", "assets")

    def __init__(self, emit, loader: str, api: str):
        self.emit = emit or (lambda _: None)
        self.lock = threading.Lock()
        self.last = {}
        self.finished = set()
        self.counts = {}
        self.overall = 0.0
        self.transferring = False
        self.title = ""
        self.names = {
            "check": "检查安装目录", "metadata": "获取版本信息",
            "client": "下载游戏主文件", "libraries": "下载依赖库", "assets": "下载资源文件",
        }
        if loader in ("Forge", "NeoForge", "Horizon"):
            self.names["package"] = f"下载 {loader} 安装包"
        if loader == "Horizon":
            self.names["server"] = "下载服务端文件"
        elif loader in ("Forge", "NeoForge"):
            self.names["dependencies"] = f"准备 {loader} 依赖"
        if api:
            self.names["api"] = f"下载 {api}"
        if loader:
            self.names["install"] = f"安装 {loader}"
        if loader == "Horizon":
            self.names["resources"] = "准备 Horizon 资源"
        if api:
            self.names["copy"] = f"安装 {api}"
        self.names["instance"] = "保存实例"
        if loader != "Horizon":
            self.names["verify"] = "检查游戏文件"
        self.indices = {key: i for i, key in enumerate(self.names)}
        self.emit("@steps|" + ";".join(self.names.values()))

    def log(self, text: str):
        self.emit("@log|" + str(text).strip())

    def stage(self, pct: int, title: str):
        if self.title == title and pct <= self.overall:
            return
        self.title = title
        self.overall = max(self.overall, pct)
        self.emit(f"{int(self.overall)}|{title}")

    def step(self, key, state=1, pct=-1, detail=""):
        if key in self.finished:
            return
        if state != 1:
            self.finished.add(key)
        pct = 100 if state == 2 else min(99, pct)
        self.emit(f"@step|{self.indices[key]}|{state}|{pct:.0f}|{detail}")

    @contextmanager
    def phase(self, key, pct=None):
        if pct is not None:
            self.stage(pct, self.names[key])
        self.step(key)
        try:
            yield
        except Exception as exc:
            self.step(key, 3)
            exc.install_stage = self.names[key]
            raise
        else:
            self.step(key, 2)

    def file(self, key, done, total):
        # 大文件的分段回调可能每几毫秒来一次。
        with self.lock:
            if self._due(key):
                self.step(key, pct=100 * done / total if total else -1)

    def resources(self, fraction):
        pct = max(0, min(100, fraction * 100))
        self.file("resources", pct, 100)
        value = 85 + int(pct * 0.12)
        if value > self.overall:
            self.overall = value
            self.emit(f"@stat|{value}|0|0|")

    def _due(self, key):
        now = time.monotonic()
        if now - self.last.get(key, -1) < 0.15:
            return False
        self.last[key] = now
        return True

    def download(self, phase, done, total, info=None):
        info = info or {}
        with self.lock:
            if phase == "failed":
                self.step(self.PARTS[done], 3)
                return
            if phase in ("libraries", "assets"):
                if total:
                    self.counts[phase] = f"{done} / {total}"
                return
            if phase not in ("index", "bytes"):
                return
            complete = info.get("complete", False)
            if not complete and not self.transferring:
                self.stage(6, "下载游戏文件")
                self.transferring = True
            if phase == "index":
                if self._due("index"):
                    self.step("assets", detail="获取资源索引")
                return
            key = self.PARTS[info["step"]]
            if not complete and not self._due(key):
                return
            self.step(key, 2 if complete else 1, info.get("steppct", -1),
                      "" if complete else self.counts.get(key, ""))
            # 资源索引尚未到达时，总量未知，只更新分项和速度。
            if total > 0:
                self.overall = max(self.overall, 6 + 69 * min(1, done / total))
            if self._due("stats"):
                self.emit(f"@stat|{self.overall:.2f}|{int(info.get('speed') or 0)}|0|")
