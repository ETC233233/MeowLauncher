"""Network helpers: Modrinth search/download, Mojang versions, Fabric meta."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

import ml2.version as _ver
from ml2 import mcim
from ml2.integrity import atomic_copy, safe_child, valid_file

UA = _ver.USER_AGENT
MODRINTH = "https://api.modrinth.com/v2"
MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
FABRIC_META = "https://meta.fabricmc.net/v2"


# ---------------------------------------------------------------- 下载源（官方 / BMCLAPI）
# 设置里 mirror 含 "bmcl" 时，Mojang / Fabric / Forge 的元数据与文件先走 BMCLAPI，失败再回官方。
BMCLAPI = "https://bmclapi2.bangbang93.com"
# 资源文件（assets）专用加速源：内容按 hash 寻址、可长期缓存，走境内边缘节点比 BMCLAPI 的
# 海外 302 快得多；调用方都是「镜像失败再回官方」，所以优先它不会让安装变脆。
ASSET_CDN = "https://assets.cdn.sadcgame.top"
# 备用加速源（腾讯 EdgeOne）。实测单文件 TTFB 比主源还快，但 5149 个对象并发抓取时
# 全量安装 102~104 秒，明显慢于主源的 37 秒，所以只在主源探测不通时兜底。
ASSET_CDN_ALT = "https://assets.cdn2.sadcgame.top"


def _is_asset_cdn(url: str) -> bool:
    """判断地址是不是「自家加速源」（主源或备用源）。"""
    return bool(url) and (url.startswith(ASSET_CDN) or url.startswith(ASSET_CDN_ALT))
# 压测旁路：MEOW_ASSET_SRC=official 时不走自建 CDN（用于对比不同网络下官方源与 CDN 谁快）。
_ASSET_SRC_OFFICIAL = os.environ.get("MEOW_ASSET_SRC", "").strip().lower() == "official"
_MIRROR_RULES = (
    ("https://launchermeta.mojang.com", BMCLAPI),
    ("https://piston-meta.mojang.com", BMCLAPI),
    ("https://piston-data.mojang.com", BMCLAPI),
    ("https://launcher.mojang.com", BMCLAPI),
    ("https://libraries.minecraft.net", BMCLAPI + "/maven"),
    ("https://resources.download.minecraft.net", BMCLAPI + "/assets"),
    ("https://meta.fabricmc.net", BMCLAPI + "/fabric-meta"),
    ("https://maven.fabricmc.net", BMCLAPI + "/maven"),
    ("https://maven.minecraftforge.net", BMCLAPI + "/maven"),
    # NeoForge 的库在 maven.neoforged.net/releases/…，BMCLAPI 对应 …/maven/…（去掉 releases 段）
    ("https://maven.neoforged.net/releases", BMCLAPI + "/maven"),
    ("https://maven.neoforged.net", BMCLAPI + "/maven"),
)
# 这类主机在国内基本连不上（实测 TCP 无响应 20 秒以上），无论「智能分配」测出什么，
# 都必须走镜像，否则装 NeoForge / Forge 会永远卡在最后一个库文件上。
_FORCE_MIRROR_HOSTS = ("https://maven.neoforged.net/", "https://maven.minecraftforge.net/")

# 自定义镜像（路径保持型）：只接管 Mojang 官方主机，其余（Fabric/Forge 元数据）仍走官方。
_MIRROR_HOSTS = (
    "https://launchermeta.mojang.com",
    "https://piston-meta.mojang.com",
    "https://piston-data.mojang.com",
    "https://launcher.mojang.com",
    "https://libraries.minecraft.net",
    "https://resources.download.minecraft.net",
)
_MIRROR_CACHE: list = [None, None, ""]  # [settings 文件 mtime, 生效的镜像基址（None=不走镜像）, 设置里的原始值]


def _mirror_base():
    """当前生效的镜像基址：含 bmcl → BMCLAPI；http(s) 开头 → 路径保持型自定义镜像；其它 → None。"""
    try:
        import os as _os
        base = _os.environ.get("APPDATA") or str(Path.home())
        sp = Path(base) / "MeowLauncher" / "settings4.json"
        mt = sp.stat().st_mtime
        if _MIRROR_CACHE[0] != mt:
            data = json.loads(sp.read_text(encoding="utf-8-sig"))
            raw = str(data.get("mirror") or "").strip()
            low = raw.lower()
            host = urllib.parse.urlsplit(raw).hostname
            _MIRROR_CACHE[2] = raw
            if host in {"gh-proxy.com", "gh-proxy.org"}:
                _MIRROR_CACHE[1] = None
            elif low == "auto":
                # 智能分配：先拿 BMCLAPI 当候选，每一类资源到底走官方还是镜像，
                # 由 auto_select_sources() 在启动联网时实测后按角色决定。
                _MIRROR_CACHE[1] = BMCLAPI
            elif "bmcl" in low:
                _MIRROR_CACHE[1] = BMCLAPI
            elif low.startswith("http://") or low.startswith("https://"):
                _MIRROR_CACHE[1] = raw.rstrip("/")
            else:
                _MIRROR_CACHE[1] = None
            _MIRROR_CACHE[0] = mt
        return _MIRROR_CACHE[1]
    except Exception:
        return None


def _download_mode() -> str:
    """设置里的下载渠道。

    auto     智能分配：启动联网时实测各类资源，各选更快的源（缺省值）
    official 全部走 Mojang 官方
    meow     资源文件走自建 CDN，清单、库、客户端走官方
    mirror   BMCLAPI 或自定义镜像（按地址判断）
    """
    _mirror_base()  # 顺便刷新 _MIRROR_CACHE[2]
    raw = str(_MIRROR_CACHE[2] or "").strip().lower()
    if not raw or raw == "auto":
        return "auto"
    if raw == "official":
        return "official"
    if raw == "meow":
        return "meow"
    return "mirror"


# ---------------------------------------------------------------- 下载引擎
# 以前：每个文件都新建一次 TCP + TLS 连接（小文件三千个就握手三千次，慢的时候一次要几十秒），
# 每个 IP 的连接超时 60 秒，库和客户端 jar 是单线程，大文件单连接，设置里的「下载线程数」根本没人读。
# 现在：
#   - 每个线程对每个主机保持一条 keep-alive 连接，小文件不再反复握手；连接失效（服务器关了空闲连接）自动换新的重试；
#   - 连接每个 IP 只等 CONNECT_TIMEOUT 秒，上次成功的 IP 排最前面；
#   - 大文件（≥ SEGMENT_MIN 且服务器支持 Range）用多线程领取小块；不支持就退回单连接；
#   - 先写 .part 临时文件，下完再改名：失败不会留下半截文件被当成已下载；
#   - 并发数读设置里的 dlThreads（1~32，默认 16）。
try:  # 小文件走 requests 的连接池会快一个数量级，没装就退回 urllib
    import requests as _requests  # noqa: WPS433
    HAS_REQUESTS = True
except Exception:  # noqa: BLE001
    _requests = None
    HAS_REQUESTS = False

CONNECT_TIMEOUT = 4
# 建连和读分开：连不上要快（4 秒就换源），读得慢可以多等（12 秒），
# 否则慢链路上下载大文件会被误判成失败。原来是建连 6 秒 / 读 8 秒，两头都不合适。
READ_TIMEOUT = 12
SEGMENT_MIN = 8 * 1024 * 1024
SEGMENTS = 4
_CHUNK = 262144
_SSL_CTX = ssl.create_default_context()
_GOOD_IP: dict = {}                 # 主机 → 上次握手成功的 IP
_TLS = threading.local()            # 每个线程自己的 keep-alive 连接池 {(scheme, host, port): conn}
_THREADS_CACHE: list = [None, 16]   # [settings 文件 mtime, 线程数]

# 统计口径：一次「建连」= 一次 TCP（+TLS）握手。分段下载到底有没有复用连接，看这两个数就行：
# opens 远小于 requests 说明 keep-alive 生效，近似 1:1 说明每块都在重握手。
_CONN_STATS = {"opens": 0, "requests": 0, "reused": 0}
_CONN_STATS_LOCK = threading.Lock()


def _stat(key: str, n: int = 1) -> None:
    with _CONN_STATS_LOCK:
        _CONN_STATS[key] = _CONN_STATS.get(key, 0) + n


def conn_stats(reset: bool = False) -> dict:
    """返回连接统计（opens/requests/reused），reset=True 时清零。"""
    with _CONN_STATS_LOCK:
        snap = dict(_CONN_STATS)
        if reset:
            for k in _CONN_STATS:
                _CONN_STATS[k] = 0
    return snap


def _dl_threads() -> int:
    """设置里的「下载线程数」（1~32，默认 16）。读不到就用 16。"""
    try:
        base = os.environ.get("APPDATA") or str(Path.home())
        sp = Path(base) / "MeowLauncher" / "settings4.json"
        mt = sp.stat().st_mtime
        if _THREADS_CACHE[0] != mt:
            data = json.loads(sp.read_text(encoding="utf-8"))
            try:
                n = int(data.get("dlThreads") or 16)
            except Exception:
                n = 16
            _THREADS_CACHE[1] = max(1, min(32, n))
            _THREADS_CACHE[0] = mt
        return _THREADS_CACHE[1]
    except Exception:
        return 16


def _ordered_addrs(host: str, port: int) -> list:
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    good = _GOOD_IP.get(host)
    if good:
        infos = sorted(infos, key=lambda i: 0 if i[4][0] == good else 1)
    return infos


def _connect(scheme: str, host: str, port: int, timeout: int = 60):
    """新建一条连接：逐个 IP 试，每个 IP 只等 CONNECT_TIMEOUT 秒（握手最多等两倍）。成功的 IP 记下来。"""
    last = None
    for fam, typ, proto, _, sa in _ordered_addrs(host, port):
        sock = None
        try:
            sock = socket.socket(fam, typ, proto)
            sock.settimeout(min(timeout, CONNECT_TIMEOUT))
            sock.connect(sa)
            if scheme == "https":
                sock.settimeout(min(timeout, CONNECT_TIMEOUT * 2))
                ssock = _SSL_CTX.wrap_socket(sock, server_hostname=host)
                ssock.settimeout(timeout)
                conn = http.client.HTTPSConnection(host, port, timeout=timeout)
                conn.sock = ssock
            else:
                sock.settimeout(timeout)
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
                conn.sock = sock
            _GOOD_IP[host] = sa[0]
            _stat("opens")
            return conn
        except Exception as e:  # 这个 IP 不通，换下一个
            last = e
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    raise last or RuntimeError(f"无法连接 {host}")


def _pool() -> dict:
    d = getattr(_TLS, "conns", None)
    if d is None:
        d = _TLS.conns = {}
    return d


def _drop(conn) -> None:
    try:
        conn.close()
    except Exception:
        pass


def _split(url: str):
    u = urllib.parse.urlsplit(url)
    scheme = u.scheme or "https"
    host = u.hostname or ""
    port = u.port or (443 if scheme == "https" else 80)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    return scheme, host, port, path


class _Resp:
    """一次已拿到响应头的请求：用完调 done(reuse) 把连接放回池里或关掉。"""

    def __init__(self, resp, conn, key):
        self.resp, self.conn, self.key = resp, conn, key

    def done(self, reuse: bool = True) -> None:
        if reuse and not self.resp.will_close and self.resp.isclosed():
            old = _pool().get(self.key)
            if old is not None and old is not self.conn:
                _drop(old)
            _pool()[self.key] = self.conn
        else:
            _drop(self.conn)


def _request(url: str, timeout: int = 60, extra: dict | None = None, redirects: int = 6):
    """发 GET 并自动跟 3xx，返回 (_Resp, 最终 url)。连接来自本线程的池；池里的连接失效会换新连接重试一次。"""
    headers = {"User-Agent": UA, "Accept": "*/*"}
    headers.update(extra or {})
    for _ in range(redirects):
        scheme, host, port, path = _split(url)
        key = (scheme, host, port)
        resp = conn = None
        for attempt in range(2):
            conn = _pool().pop(key, None)
            pooled = conn is not None
            if conn is None:
                conn = _connect(scheme, host, port, timeout)
            try:
                conn.request("GET", path, headers=headers)
                _stat("requests")
                resp = conn.getresponse()
                break
            except (OSError, http.client.HTTPException):   # 含 ssl.SSLError / ConnectionError
                _drop(conn)
                if not (pooled and attempt == 0):
                    raise
        assert resp is not None and conn is not None
        h = _Resp(resp, conn, key)
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.getheader("Location")
            if loc:
                try:
                    resp.read()
                except Exception:
                    h.done(False)
                    url = urllib.parse.urljoin(url, loc)
                    continue
                h.done(True)
                url = urllib.parse.urljoin(url, loc)
                continue
        return h, url
    raise RuntimeError(f"重定向次数过多：{url}")


class _NoRange(Exception):
    """服务器不支持 Range（回了 200 整个文件）：退回单连接下载。"""


def _final_url(url: str, timeout: float = 20.0) -> str:
    """跟随 3xx 拿到最终地址（BMCLAPI 会 302 到别的镜像；分段请求必须打到最终地址）。

    用 _request 而不是 _open_url：_request 自带重定向循环和连接池，_open_url 在
    302 → 302 或者跨主机时不一定能把最终地址给准。
    """
    try:
        resp, final = _request(url, timeout=int(timeout))
        try:
            resp.done(False)
        except Exception:
            pass
        return (final or url).strip()
    except Exception:
        return url


SEG_MAX = 6


def _seg_count(total: int) -> int:
    """一个文件切几段：按设置里的下载线程走，但每段至少 1 MB，避免小文件切碎。

    上限压到 6 段：一个文件切 16 段时，21 个大文件同时下会开三百多条连接，
    跟小文件抢带宽反而更慢（实测 21 个 8 MB+ 文件：16 段 19.9 s、6 段 15.2 s）。
    """
    try:
        want = int(_dl_threads())
    except Exception:
        want = SEGMENTS
    want = max(2, min(SEG_MAX, want))
    return max(2, min(want, max(2, total // (1024 * 1024))))


def _fetch_range(url: str, start: int, end: int, total: int) -> tuple[bytes, str]:
    handle, final = _request(url, timeout=READ_TIMEOUT, extra={"Range": f"bytes={start}-{end}"})
    reuse = False
    try:
        resp = handle.resp
        if resp.status == 200:
            raise _NoRange()
        if resp.status != 206:
            raise RuntimeError(f"HTTP {resp.status}")
        expected_range = f"bytes {start}-{end}"
        content_range = (resp.getheader("Content-Range") or "").strip().lower()
        if content_range not in (f"{expected_range}/{total}", f"{expected_range}/*"):
            raise RuntimeError(f"分段响应范围不符：{content_range}")
        size = end - start + 1
        data = resp.read(size + 1)
        if len(data) != size:
            raise RuntimeError("分段没下完整")
        reuse = True
        return data, final
    finally:
        if reuse:
            _stat("reused")
        handle.done(reuse)


def _download_segments(url: str, tmp: Path, total: int, on_progress=None) -> None:
    """线程连续领取 512 KiB 的块，并复用各自的连接。"""
    block_size = 512 * 1024
    blocks = iter(range(0, total, block_size))
    workers = min(_seg_count(total), (total + block_size - 1) // block_size)
    with open(tmp, "wb") as fh:
        fh.truncate(total)

    lock = threading.Lock()
    stopped = threading.Event()
    done = 0

    def worker() -> None:
        nonlocal done
        source = url
        try:
            with open(tmp, "r+b") as fh:
                while not stopped.is_set():
                    with lock:
                        start = next(blocks, None)
                    if start is None:
                        return
                    end = min(total, start + block_size) - 1
                    try:
                        data, source = _fetch_range(source, start, end, total)
                    except _NoRange:
                        raise
                    except Exception:
                        if stopped.is_set():
                            return
                        # 从原始地址重试，过期的 CDN 跳转地址可以重新解析。
                        data, source = _fetch_range(url, start, end, total)
                    fh.seek(start)
                    fh.write(data)
                    with lock:
                        done += len(data)
                        if on_progress:
                            on_progress(done, total)
        except Exception:
            stopped.set()
            raise
        finally:
            pool = _pool()
            for conn in pool.values():
                _drop(conn)
            pool.clear()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        tasks = [executor.submit(worker) for _ in range(workers)]
        for task in tasks:
            task.result()
    if done != total or tmp.stat().st_size != total:
        raise RuntimeError(f"分段下载不完整：{done}/{total} 字节")


def _fetch_to(url: str, tmp: Path, on_progress=None, *, allow_segments: bool = True) -> None:
    """下载到 tmp：先用池里的连接发 GET；文件很大且服务器给了 Content-Length 时改分段并发。"""
    h, final = _request(url, timeout=READ_TIMEOUT)
    resp = h.resp
    try:
        if resp.status != 200:
            h.done(False)
            raise RuntimeError(f"HTTP {resp.status}：{url}")
        total = int(resp.getheader("Content-Length") or 0)
        accept = (resp.getheader("Accept-Ranges") or "").lower()
        if (allow_segments and total >= SEGMENT_MIN and "none" not in accept
                and resp.getheader("Content-Encoding") is None):
            h.done(False)                               # 这条连接不再用：关掉，分段各自开新连接
            try:
                _download_segments(final, tmp, total, on_progress)
                return
            except _NoRange:
                h, final = _request(url, timeout=READ_TIMEOUT)    # 服务器不认 Range：老老实实单连接
                resp = h.resp
                if resp.status != 200:
                    h.done(False)
                    raise RuntimeError(f"HTTP {resp.status}：{url}")
                total = int(resp.getheader("Content-Length") or 0)
        done = 0
        with open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total)
        # http.client 用 read(amt) 读到连接被对方半路掐断时只返回空、不报错：必须自己核对长度，否则半截文件会被当成下载成功
        if total and done != total:
            raise RuntimeError(f"下载不完整：{done}/{total} 字节：{url}")
        h.done(True)
    except BaseException:
        h.done(False)
        raise


# ---------------------------------------------------------------- 源智能选择
# 联网时按当前网络实测一次：元数据 / 依赖库 / 资源对象各自该走官方还是镜像。
# 结果缓存 30 分钟，避免每次启动重测；任何探测失败都退回官方，不影响可用性。
_SRC_PREF: dict[str, str] = {}
_SRC_PREF_TS = 0.0
_PREF_TTL = 1800.0
_PREF_LOCK = threading.Lock()
_pref_ready = False
_pref_busy = False
_SRC_PREF_ROLES = ("meta", "maven", "assets")

# 哪些主机算「依赖库」：原来只认 libraries.minecraft.net，导致 fabric / forge / neoforge
# 的库全落到 meta 偏好上，maven 那一档测出来再准也用不上。
_MAVEN_HOSTS = (
    "libraries.minecraft.net",
    "maven.fabricmc.net",
    "maven.minecraftforge.net",
    "maven.neoforged.net",
    "files.minecraftforge.net",
    "maven.quiltmc.org",
)


def _url_role(url: str) -> str:
    """把地址归到 meta / maven / assets 三档里的一档。"""
    if url.startswith("https://resources.download.minecraft.net/"):
        return "assets"
    host = url.split("/")[2] if "://" in url else ""
    return "maven" if host in _MAVEN_HOSTS else "meta"


# 失败熔断：同一个源连续失败就先别排队，退避 30s → 2min → 10min，成功一次立刻清零。
# 按主机记而不是按 URL —— 一个域名不通，它下面所有文件都不通。
_HOST_FAIL: dict[str, list] = {}
_HOST_FAIL_LOCK = threading.Lock()


def _host_of(url: str) -> str:
    return url.split("/")[2] if "://" in url else url


def _host_cooling(url: str) -> bool:
    with _HOST_FAIL_LOCK:
        rec = _HOST_FAIL.get(_host_of(url))
        return bool(rec and rec[1] > time.time())


def _mark_host(url: str, ok: bool) -> None:
    host = _host_of(url)
    with _HOST_FAIL_LOCK:
        if ok:
            _HOST_FAIL.pop(host, None)
            return
        rec = _HOST_FAIL.get(host) or [0, 0.0]
        rec[0] += 1
        rec[1] = time.time() + min(600.0, 30.0 * (2 ** (rec[0] - 1)))
        _HOST_FAIL[host] = rec


def _order_candidates(cands: list[str]) -> list[str]:
    """熔断中的源挪到队尾，但保留做兜底：全都不通时仍然能尝试。"""
    fresh = [u for u in cands if not _host_cooling(u)]
    cooling = [u for u in cands if _host_cooling(u)]
    return fresh + cooling


def _pref_file() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "MeowLauncher" / "src_pref.json"


def _load_pref() -> bool:
    global _SRC_PREF, _SRC_PREF_TS
    try:
        raw = json.loads(_pref_file().read_text("utf-8"))
        ts = float(raw.get("ts", 0))
        if time.time() - ts > _PREF_TTL:
            return False
        got = {k: v for k, v in raw.items() if k in _SRC_PREF_ROLES and v in ("official", "mirror", "primary", "backup")}
        if not got:
            return False
        _SRC_PREF = got
        _SRC_PREF_TS = ts
        return True
    except Exception:
        return False


def _save_pref() -> None:
    global _SRC_PREF_TS
    _SRC_PREF_TS = time.time()
    try:
        p = _pref_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"ts": _SRC_PREF_TS, **_SRC_PREF}), "utf-8")
    except OSError:
        pass


def _probe_many(pairs: list[tuple[str, str, str]]) -> dict[str, str]:
    """几组「官方 / 镜像」同时开测，选快的那个。

    pairs 是 (角色, 官方地址, 镜像地址)。镜像要快 30% 以上才换，避免抖动来回切；
    两边都没测出速度时不改结论（保留原偏好），只有镜像全挂才退回官方。
    """
    rates: dict[tuple[int, str], float] = {}
    lock = threading.Lock()

    def run(key: tuple[int, str], u: str) -> None:
        try:
            r = _probe_rate(u)
        except Exception:
            r = 0.0
        with lock:
            rates[key] = r

    ts = []
    for i, (_, official, mirror) in enumerate(pairs):
        ts.append(threading.Thread(target=run, args=((i, "o"), official), daemon=True))
        ts.append(threading.Thread(target=run, args=((i, "m"), mirror), daemon=True))
    for t in ts:
        t.start()
    for t in ts:
        # 探测只用于排优先级：超过 2 秒还没结果的源，本来就该排到后面去。
        t.join(timeout=4.0)
    out: dict[str, str] = {}
    for i, (name, _, _) in enumerate(pairs):
        o, m = rates.get((i, "o"), 0.0), rates.get((i, "m"), 0.0)
        prev = _SRC_PREF.get(name)
        if o <= 0 and m <= 0:
            # 两边都没结果：探测失败不等于官方更快，保留上次结论。
            out[name] = prev if prev in ("official", "mirror") else "official"
        elif m <= 0:
            out[name] = "official"
        elif o <= 0:
            out[name] = "mirror"
        else:
            out[name] = "mirror" if m > o * 1.30 else "official"
    return out


def _probe_assets(official: str, primary: str, backup: str) -> str:
    """三个候选（官方 / 主加速源 / 备用加速源）同时测速，返回角色名。

    主源默认优先：官方要快 8% 以上才退回官方。备用源只在主源完全探测不到时启用
    ——边速赢不代表并发批量抓取快（EO 单文件 90ms vs 105ms，全量安装却 104s vs 37s）。
    全部探测失败时退回主源。
    """
    rates: dict[str, float] = {}
    lock = threading.Lock()

    def run(name: str, u: str) -> None:
        try:
            r = _probe_rate(u)
        except Exception:
            r = 0.0
        with lock:
            rates[name] = r

    ts = [threading.Thread(target=run, args=(n, u), daemon=True)
          for n, u in (("official", official), ("primary", primary), ("backup", backup))]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=4.0)
    o, p, b = rates.get("official", 0.0), rates.get("primary", 0.0), rates.get("backup", 0.0)
    best = "primary"
    if p <= 0 and b > 0:
        best = "backup"
    elif p > 0 and o > p * 1.08:
        best = "official"
    return best


def auto_select_sources(force: bool = False) -> None:
    """给三种资源各选一个源：可能先问官方，也可能先问镜像。"""
    if not force and _load_pref():
        return
    # 以前这里有一条「没配镜像就直接把 meta/maven 写死 official」的短路，
    # 等于把分流整个关掉：自动档下 BMCLAPI 本来就是默认候选，必须照测。
    # 各档的胜负由 _probe_many 决定，探测不到才退回官方。
    # 样本要够大才量得准：几十 KB 的 jar 在一秒内就下完，测出的其实是握手耗时。
    # manifest 279 KB、lwjgl 700 KB 量级，能看出持续吞吐的差别。
    lib = "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3.jar"
    _SRC_PREF.update(_probe_many([
        ("meta", MOJANG_MANIFEST, BMCLAPI + "/mc/game/version_manifest_v2.json"),
        ("maven", "https://libraries.minecraft.net/" + lib, BMCLAPI + "/maven/" + lib),
    ]))
    _save_pref()


def _ensure_pref() -> None:
    """首次联网时懒加载：先看磁盘缓存，缓存过期才真的测速。"""
    global _pref_ready, _pref_busy
    if _pref_ready or _pref_busy:
        return
    _pref_busy = True
    try:
        auto_select_sources()
    except Exception:
        pass
    finally:
        _pref_ready = True
        _pref_busy = False


def _mirrored(url: str, require_pref: bool = True):
    """启用镜像且该地址有对应映射时返回镜像地址，否则 None。

    require_pref=False 时忽略「实测偏好」，只按渠道能力给候选地址。
    下载候选列表要用这个：偏好只能决定先后顺序，不能把备用源整个删掉。
    """
    # 资源文件单独走自建 CDN：BMCLAPI 对 assets 只是 302 到境外节点，小文件每次多等 1~2 秒；
    # 自家 CDN 是境内边缘节点且按 hash 长缓存。失败时调用方会回退官方，两条路都通。
    _ensure_pref()
    if url.startswith("https://resources.download.minecraft.net/"):
        if _ASSET_SRC_OFFICIAL:
            return None
        tail = url[len("https://resources.download.minecraft.net"):]
        mode = _download_mode()
        if mode == "official":
            return None
        if mode == "meow":
            # 固定走自建 CDN，不再实测：用户手动选了这条渠道。
            return ASSET_CDN + tail
        if mode == "auto":
            # 智能分配：启动时没测过（要等拿到 assetIndex 才有样本），默认走主加速源。
            _pick = _SRC_PREF.get("assets")
            if _pick == "official" and require_pref:
                return None
            if _pick == "backup":
                return ASSET_CDN_ALT + tail
            return ASSET_CDN + tail
        # 用户选了具体镜像：资源文件也跟着走同一个镜像，保证渠道是「纯」的。
        base = _mirror_base()
        return (base + "/assets" + tail) if base else None
    base = _mirror_base()
    if base is None and _download_mode() == "auto":
        # 自动档没配自定义镜像时，BMCLAPI 就是默认候选：谁快交给实测，
        # 不能因为「没配镜像」就把 meta/maven 整档钉死在官方。
        base = BMCLAPI
    forced = url.startswith(_FORCE_MIRROR_HOSTS)
    if not base:
        return None
    if require_pref and not forced and _SRC_PREF.get(_url_role(url)) == "official":
        return None
    rules = _MIRROR_RULES if base == BMCLAPI else tuple((src, base) for src in _MIRROR_HOSTS)
    for src, dst in rules:
        if url.startswith(src):
            return dst + url[len(src):]
    return None


def _get_raw(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _get(url: str, timeout: int = 20):
    if url.startswith(mcim.MODRINTH_API + "/"):
        return mcim.modrinth_json(url, timeout=timeout)
    alt = _mirrored(url)
    if alt:
        # 元数据都很小，镜像和官方同时问、谁先回来用谁：
        # 镜像慢的时候不必白等一轮超时，官方抽风时也不至于整页转圈。
        return _race_json([alt, url], timeout)
    return _get_raw(url, timeout)


def _race_json(urls: list[str], timeout: int = 20):
    """并发请求几个等价的元数据地址，第一个成功解析的胜出。"""
    first: list = [None, None]  # [json, error]
    got = threading.Event()
    lock = threading.Lock()

    def run(target: str) -> None:
        try:
            value = _get_raw(target, timeout)
        except Exception as exc:  # noqa: BLE001
            with lock:
                if first[1] is None:
                    first[1] = exc
            return
        with lock:
            if first[0] is None:
                first[0] = value
        got.set()

    for target in urls:
        threading.Thread(target=run, args=(target,), daemon=True).start()
    got.wait(timeout=timeout)
    with lock:
        if first[0] is not None:
            return first[0]
        if first[1] is not None:
            raise first[1]
    raise TimeoutError("元数据请求超时")


def _proxy_for_url(url: str) -> str | None:
    """按启动器下发的统一策略解析这个地址该走的代理（或 None = 直连）。

    MEOW_PROXY_MODE=direct 由启动器「不使用代理」明确下发，优先级最高；
    否则看 HTTP(S)_PROXY（自定义代理会写进环境变量；跟随系统时由 urllib 读取系统配置）；
    NO_PROXY 仍按 urllib 的规则生效。所有网络入口都走这里，不允许隐式裸连。
    """
    mode = (os.environ.get("MEOW_PROXY_MODE") or "").strip().lower()
    if mode == "direct":
        return None
    no_proxy = (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "").strip()
    if no_proxy == "*":
        return None
    parts = urllib.parse.urlsplit(url)
    try:
        if urllib.request.proxy_bypass(parts.netloc):
            return None
    except Exception:
        pass
    try:
        proxies = urllib.request.getproxies()
    except Exception:
        proxies = {}
    proxy = proxies.get(parts.scheme) or proxies.get("all")
    return str(proxy).strip() or None


def _open_url(url: str, timeout: int = 60, proxy: str | None = None):
    """打开 URL 返回 http 响应对象（自动跟 3xx 跳转）。

    国内访问 forgecdn 这类 CDN 时，DNS 会返回多个 IP，其中一部分握手就被 RST；
    urllib 在 TLS 阶段失败后不会换下一个 IP，所以这里逐 IP 重试握手。
    """
    active_proxy = proxy if proxy else _proxy_for_url(url)
    for _ in range(6):
        resp = _open_once(url, timeout, active_proxy)
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.getheader("Location")
            if loc:
                try:
                    resp.close()
                except Exception:
                    pass
                url = urllib.parse.urljoin(url, loc)
                active_proxy = proxy if proxy else _proxy_for_url(url)
                continue
        return resp
    raise RuntimeError(f"重定向次数过多：{url}")


def _open_once(url: str, timeout: int = 60, proxy: str | None = None):
    if proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        return opener.open(req, timeout=timeout)

    u = urllib.parse.urlsplit(url)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    host = u.hostname or ""
    port = u.port or (443 if u.scheme == "https" else 80)
    if u.scheme != "https":
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.request("GET", path, headers={"User-Agent": UA, "Accept": "*/*"})
        resp = conn.getresponse()
        resp._mc_conn = conn
        return resp

    ctx = _SSL_CTX
    last: Exception | None = None
    for fam, typ, proto, _, sa in _ordered_addrs(host, port):
        sock = None
        try:
            sock = socket.socket(fam, typ, proto)
            sock.settimeout(min(timeout, CONNECT_TIMEOUT))          # 每个 IP 只等几秒，不通就换下一个
            sock.connect(sa)
            sock.settimeout(min(timeout, CONNECT_TIMEOUT * 2))
            ssock = ctx.wrap_socket(sock, server_hostname=host)
            ssock.settimeout(timeout)
            _GOOD_IP[host] = sa[0]
            conn = http.client.HTTPSConnection(host, port, timeout=timeout)
            conn.sock = ssock
            conn.request("GET", path, headers={"User-Agent": UA, "Accept": "*/*"})
            resp = conn.getresponse()
            resp._mc_conn = conn
            return resp
        except Exception as e:  # 这个 IP 不通，换下一个
            last = e
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    raise last or RuntimeError(f"无法连接 {url}")


RACE_MIN = 4 * 1024 * 1024


def _download_temp_path(dest: Path) -> Path:
    """A private staging filename on the destination filesystem.

    Different sidecars can download the same shared library/object at once.
    Never let one writer truncate or unlink another writer's partial file.
    """
    return dest.parent / f".meow-download-{uuid.uuid4().hex}.part"


def _stream_race(urls: list[str], dest: Path,
                 on_progress: Callable[[int, int], None] | None = None, *,
                 verify: Callable[[Path], None] | None = None) -> Path:
    """Race sources for first data, then download with normal verified fallback.

    Probing first data avoids retaining another source's partial file. A fast
    source can fail midway, return 404, or fail the hash; try the remaining
    sources with their own private staging files before declaring failure.
    """
    best = _race_source(urls, timeout=3.0)
    last = None
    for url in list(dict.fromkeys([best, *urls])):
        try:
            result = _stream_to_raw(url, dest, on_progress, verify=verify)
            _mark_host(url, True)
            return result
        except Exception as exc:
            _mark_host(url, False)
            last = exc
    raise last or RuntimeError("下载失败")


def _stream_to(url: str, dest: Path, on_progress: Callable[[int, int], None] | None = None,
               proxy: str | None = None, *, verify: Callable[[Path], None] | None = None,
               prefer_raw: bool = False) -> Path:
    # prefer_raw：大文件（客户端 jar 之类）先直连官方。BMCLAPI 对大文件限速很凶
    # （2026-11-17 实测同一客户端 jar：BMCLAPI 0.06 MB/s，官方 4.5 MB/s），
    # 小文件仍走镜像（镜像对小文件更快更稳）。
    if prefer_raw:
        try:
            return _stream_to_raw(url, dest, on_progress, proxy, verify=verify)
        except (OSError, RuntimeError, http.client.HTTPException):
            pass
    if mirror := mcim.file_mirror(url):
        first, second = mcim.candidates(url, mirror)
        try:
            return _stream_to_raw(first, dest, on_progress, proxy, verify=verify)
        except (OSError, RuntimeError, http.client.HTTPException):
            return _stream_to_raw(second, dest, on_progress, proxy, verify=verify)
    alt = _mirrored(url)
    # BMCLAPI 这类公共镜像对某些路径会「200 但极慢」：实测 piston-meta 的 resource index
    # 映射到 /v1/packages/... 后只有 7 KB/s，583 KB 要 14~126 秒。所以非自家 CDN 的
    # 镜像先赛一手谁先吐数据（最多多花 3 秒），不再盲信镜像。
    # 自家 CDN 按 hash 长缓存、边缘在境内，保持直接优先。
    if alt and not _is_asset_cdn(alt):
        try:
            best = _race_source([url, alt], timeout=3.0)
            spare = alt if best == url else url
            try:
                return _stream_to_raw(best, dest, on_progress, proxy, verify=verify)
            except (OSError, RuntimeError, http.client.HTTPException):
                return _stream_to_raw(spare, dest, on_progress, proxy, verify=verify)
        except Exception:
            pass
    elif alt:
        try:
            return _stream_to_raw(alt, dest, on_progress, proxy, verify=verify)
        except Exception:
            pass
    return _stream_to_raw(url, dest, on_progress, proxy, verify=verify)


def _stream_to_raw(url: str, dest: Path, on_progress: Callable[[int, int], None] | None = None,
                   proxy: str | None = None, *, verify: Callable[[Path], None] | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not proxy:
        proxy = _proxy_for_url(url)
    if proxy:
        return _stream_to_proxy(url, dest, on_progress, proxy, verify=verify)
    # 先写 .part，下完再改名：失败 / 中断不会留下半截文件被当成「已下载」
    tmp = _download_temp_path(dest)
    try:
        _fetch_to(url, tmp, on_progress)
        if verify is not None:
            verify(tmp)
        os.replace(tmp, dest)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    return dest


def _stream_to_proxy(url: str, dest: Path, on_progress: Callable[[int, int], None] | None, proxy: str, *,
                     verify: Callable[[Path], None] | None = None) -> Path:
    """走代理的老路径（urllib）：代理场景保持原来的行为。"""
    r = _open_url(url, timeout=60, proxy=proxy)
    tmp = _download_temp_path(dest)
    try:
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status}：{url}")
        total = int(r.getheader("Content-Length") or 0)
        done = 0
        with open(tmp, "wb") as fh:
            while True:
                chunk = r.read(_CHUNK)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total)
        if total and done != total:
            raise RuntimeError(f"下载不完整：{done}/{total} 字节：{url}")
        if verify is not None:
            verify(tmp)
        os.replace(tmp, dest)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    finally:
        try:
            r.close()
        except Exception:
            pass
    return dest


def probe_size(url: str) -> int:
    """问出文件总大小（用 Range: bytes=0-0，拿 Content-Range 的总长）。拿不到返回 0。"""
    try:
        r = _open_url(url, timeout=30)
        try:
            cr = r.getheader("Content-Range") or ""
            if "/" in cr:
                tail = cr.rsplit("/", 1)[1].strip()
                if tail.isdigit():
                    return int(tail)
            return int(r.getheader("Content-Length") or 0)
        finally:
            try:
                r.close()
            except Exception:
                pass
    except Exception:
        return 0


def _race_source(urls: list[str], timeout: float = 3.0) -> str:
    """同时问几个源谁先回第一块数据，返回最快的那个 URL（拿不到就回第一个）。

    只要有一个源回了数据就立刻返回，不等慢的那个——之前每个线程都 join，
    碰上被墙的源会白等十几秒，用户看到的就是「下载前先愣一下」。
    """
    best: list[str] = []
    lock = threading.Lock()
    won = threading.Event()

    def probe(u: str) -> None:
        try:
            r = _open_url(u, timeout=timeout)
            try:
                chunk = r.read(1024) if r.status == 200 else b""
            finally:
                try:
                    r.close()
                except Exception:
                    pass
            if chunk:
                with lock:
                    if not best:
                        best.append(u)
                        won.set()
        except Exception:
            pass

    for u in urls:
        threading.Thread(target=probe, args=(u,), daemon=True).start()
    won.wait(timeout=timeout)
    return best[0] if best else urls[0]


def _probe_rate(url: str, window: float = 0.4, limit: int = 2 * 1024 * 1024) -> float:
    """下载 window 秒，返回实测字节/秒。

    首字节快不等于持续快：bmclapi 有时 302 到一个喷得很快的镜像、有时落到慢的，只用
    「谁先回第一个 chunk」选源会选错（实测同一 30 MB jar 官方 10~15 MB/s、镜像 2 MB/s）。
    所以真的下一小段、量实际速度再决定。
    """
    got = [0]
    t0 = time.time()
    try:
        if _proxy_for_url(url):
            # 代理模式下不能用原生 socket 连目标（那等于绕过代理）；走统一的 _open_url。
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*",
                                                       "Range": f"bytes=0-{limit - 1}"})
            proxy = _proxy_for_url(url)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
            r = opener.open(req, timeout=max(3, int(window) + 4))
            try:
                if r.status not in (200, 206):
                    return 0.0
                t0 = time.time()
                read = getattr(r, "read1", None) or r.read
                while time.time() - t0 < window:
                    chunk = read(_CHUNK)
                    if not chunk:
                        break
                    got[0] += len(chunk)
                    if got[0] >= limit:
                        break
            finally:
                try:
                    r.close()
                except Exception:
                    pass
            dt = max(0.05, time.time() - t0)
            return got[0] / dt
        u = _final_url(url)
        scheme, host, port, path = _split(u)
        conn = _connect(scheme, host, port, 3)
        try:
            conn.request("GET", path, headers={"User-Agent": UA, "Accept": "*/*",
                                               "Range": f"bytes=0-{limit - 1}"})
            resp = conn.getresponse()
            if resp.status not in (200, 206):
                return 0.0
            # 计时从「开始收数据」算起：建连 + 握手常常就要一秒，把它算进窗口的话
            # 循环进来时窗口已经过去，一个字节都读不到，速率会被算成 0。
            t0 = time.time()
            # read() 会一直等到凑满 _CHUNK 字节才返回；慢速链路上单次调用就能超过窗口，
            # 于是一个字节都没记到、速率被算成 0。read1() 只返回当前可用的数据。
            read = getattr(resp, "read1", None) or resp.read
            while time.time() - t0 < window:
                chunk = read(_CHUNK)
                if not chunk:
                    break
                got[0] += len(chunk)
                if got[0] >= limit:
                    break
        finally:
            _drop(conn)
    except Exception:
        return 0.0
    dt = max(0.05, time.time() - t0)
    return got[0] / dt


# 源速率缓存：主机 -> (字节/秒, 采样时刻)。同一次安装里几十个大文件都问同一批源，
# 每个文件都重新探一遍纯属浪费（0.35 秒 × 21 个文件 = 7 秒），所以按主机缓存 5 分钟。
_RATE_CACHE: dict[str, tuple[float, float]] = {}
_RATE_TTL = 300.0


def _probe_rate_cached(url: str) -> float:
    host = url.split("/")[2] if "://" in url else url
    now = time.time()
    hit = _RATE_CACHE.get(host)
    if hit is not None and now - hit[1] < _RATE_TTL:
        return hit[0]
    rate = _probe_rate(url)
    _RATE_CACHE[host] = (rate, now)
    return rate


def _rank_sources(urls: list[str]) -> list[str]:
    """按实测速度给源排序（0 字节的排后面，保留原顺序做兜底）。"""
    if len(urls) < 2:
        return list(urls)
    scored = [(_probe_rate_cached(u), i, u) for i, u in enumerate(urls)]
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [u for _, _, u in scored]


def _download_big(urls: list[str], dest: Path, size: int,
                  on_progress=None, verify=None) -> Path:
    """大文件按实测速度选源后分段下载，当前来源失败后再试下一个。

    官方 10 MB/s、BMCLAPI 落到 CERNET 镜像 16 MB/s、落到境外节点 0.06 MB/s——
    同一时刻不同源的差距能到两个数量级，所以先量 0.35 秒再决定用谁，而不是按配置顺序盲下。
    """
    if len(urls) > 1:
        try:
            urls = _rank_sources(urls)
        except Exception:
            pass
    last: Exception | None = None
    for u in urls:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = _download_temp_path(dest)
        try:
            try:
                _download_segments(u, tmp, int(size), on_progress)
            except _NoRange:
                _fetch_to(u, tmp, on_progress, allow_segments=False)
            if verify is not None:
                verify(tmp)
            os.replace(tmp, dest)
            _mark_host(u, True)
            return dest
        except Exception as exc:  # noqa: BLE001
            last = exc
            _mark_host(u, False)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    raise last or RuntimeError("下载失败")


def _download_via_proxy(cands: list[str], dest: Path, on_progress, proxy: str,
                        verify) -> Path:
    """有系统代理时：候选顺序照旧，逐个走代理试，失败换下一个源。

    代理只影响「怎么连」，不影响「连谁」——以前这里整块跳过镜像，
    结果一开代理就退化成只连官方，NeoForge 那种官方连不上的场景直接卡死。
    """
    last: Exception | None = None
    for u in cands:
        try:
            r = _stream_to_raw(u, dest, on_progress, proxy, verify=verify)
            _mark_host(u, True)
            return r
        except Exception as exc:  # noqa: BLE001
            last = exc
            _mark_host(u, False)
    raise last or RuntimeError("下载失败")


def github_candidates(url: str) -> tuple[str, ...]:
    """与 WinUI UrlAccel 一致。只对明确的公开文件地址展开一次，保留原址兜底。"""
    prefix = os.environ.get("MEOW_GITHUB_MIRROR", "").strip()
    if not prefix:
        return (url,)
    try:
        mirror = urllib.parse.urlsplit(prefix)
        source = urllib.parse.urlsplit(url)
        if (mirror.scheme not in ("http", "https") or not mirror.hostname or mirror.username is not None
                or mirror.query or mirror.fragment or source.scheme != "https" or source.username is not None
                or url.lower().startswith(prefix.lower())):
            return (url,)
        if ((source.hostname == "github.com" and "/releases/download/" in source.path)
                or source.hostname in ("raw.githubusercontent.com", "objects.githubusercontent.com")):
            return (prefix.rstrip("/") + "/" + url, url)
    except ValueError:
        pass
    return (url,)


def verify_download(path: Path, label: str, *, sha1: str = "", sha256: str = "", sha512: str = "",
                    size: int = 0) -> None:
    if size > 0 and path.stat().st_size != size:
        raise RuntimeError(f"文件大小校验失败：{label}")
    for algorithm, expected in (("sha1", sha1), ("sha256", sha256), ("sha512", sha512)):
        if expected:
            with path.open("rb") as fh:
                if hashlib.file_digest(fh, algorithm).hexdigest() != expected.lower():
                    raise RuntimeError(f"文件哈希校验失败：{label}")


def _download(url: str, dest: Path, on_progress: Callable[[int, int], None] | None = None, *,
              sha1: str = "", sha256: str = "", sha512: str = "", size: int = 0, force_segments: bool = False,
              official_only: bool = False):
    # 校验放在落盘前，镜像文件损坏时可直接回退，不会先覆盖原文件。
    def verify(path: Path) -> None:
        verify_download(path, dest.name, sha1=sha1, sha256=sha256, sha512=sha512, size=size)

    proxy = _proxy_for_url(url)
    ver = verify if sha1 or sha256 or sha512 or size > 0 else None
    if official_only:
        # 资源索引这类「必须和官方一致」的清单：BMCLAPI 的索引内容可能落后（实测 26.3 的
        # 34.json 有 86 个语言文件 hash 与官方不同），而且它压根没有 /assets/<id>.json 路径。
        return _stream_to_raw(url, dest, on_progress, proxy, verify=ver)
    threshold = 1024 * 1024 if force_segments else SEGMENT_MIN
    if resource_mirror := mcim.file_mirror(url):
        if proxy is None and size >= threshold:
            return _download_big(list(mcim.candidates(url, resource_mirror)), dest, int(size), on_progress, ver)
        return _stream_to(url, dest, on_progress, proxy, verify=ver)

    # require_pref=False：偏好只影响先后顺序，镜像永远留在候选里兜底。
    # 以前是「偏好 official 就返回 None」，等于把备用源整个删掉，官方不通时就直接卡死。
    alt = _mirrored(url, require_pref=False)
    pref = _SRC_PREF.get(_url_role(url))
    mirror_first = bool(alt) and (pref != "official" or _is_asset_cdn(alt) or url.startswith(_FORCE_MIRROR_HOSTS))
    if alt and mirror_first:
        cands = [alt, url]
    else:
        cands = [url] + ([alt] if alt and alt != url else [])
    uniq: list[str] = []
    for u in cands:
        if u and u not in uniq:
            uniq.append(u)
    cands = _order_candidates(uniq)
    # 以前这里有 `if proxy is None:`：只要系统配了代理就整块跳过镜像。
    # 代理只决定「怎么连」，不该决定「连谁」——候选顺序不变，只是换代理通道下载。
    if proxy is not None:
        return _download_via_proxy(cands, dest, on_progress, proxy, ver)
    if size >= threshold:
        return _download_big(cands, dest, int(size), on_progress, ver)
    if size >= RACE_MIN and len(cands) > 1:
        return _stream_race(cands, dest, on_progress, verify=ver)
    return _stream_to(url, dest, on_progress, None, verify=ver,
                      prefer_raw=size >= SEGMENT_MIN)


# ---------------------------------------------------------------- CurseForge
CURSEFORGE = "https://api.curseforge.com/v1"
CF_GAME_ID = 432
CF_CLASS_MOD = 6
CF_LOADER_IDS = {"forge": 1, "fabric": 4, "quilt": 5, "neoforge": 6}
CF_DEFAULT_KEY = "$2a$10$QoZr0CYq2JMI4PLIwgmiCOQG/YBR2WGt6Qk2Sz0pz1Igg1eOHXUpG"
_CF_KEY_CACHE: dict[str, str] = {}

# CurseForge 官方 API 在国内经常被墙（连接会挂到超时），mod.mcimirror.top 是社区镜像（同结构、免 key）。
# 镜像优先，官方兜底；成功过的源记下来，后续请求直接用它。
# 顺序：社区镜像 MCIM → 自建代理 Meow-CFMI（服务端持有 key，客户端免 key）→ 官方直连（需 key）。
# Meow-CFMI 的地址可用环境变量 MEOW_CFMI 覆盖，方便换部署。
import os as _os
MEOW_CFMI = (_os.environ.get("MEOW_CFMI") or "https://cf-api.sadcgame.top/v1").rstrip("/")
# 同一个代理挂一层腾讯 EdgeOne：实测搜索接口 1088ms → 128ms（命中缓存 89ms 首字节）。
MEOW_CFMI_EO = (_os.environ.get("MEOW_CFMI_EO") or "https://cf-api.cdn2.sadcgame.top/v1").rstrip("/")
MEOW_CFMI_ORDER = {"mcim": 0, "cfmi": 2, "official": 3}
CF_API_BASES = (mcim.BASE + "/curseforge/v1", MEOW_CFMI_EO, MEOW_CFMI, mcim.CURSEFORGE_API)
_CF_BASE_CACHE: dict[str, str] = {}
_CF_PREF: dict[str, str | None] = {"src": os.environ.get("MEOW_CF_SOURCE") or None}


def set_cf_source(src: str | None) -> None:
    """固定 CurseForge 源：mcim（社区镜像）/ cfmi（自建代理）/ official（直连，需 key）/ None（自动）。"""
    v = (src or "").strip().lower()
    _CF_PREF["src"] = v if v in ("mcim", "cfmi", "official") else None

# 文件 CDN(edge.forgecdn.net) 直连多半不通；本机若跑着 v2rayN/Clash 之类，走它的 HTTP 端口。
CF_PROXY_PORTS = (10808, 10809, 7890, 2080, 1080, 8889)
_PROXY_CACHE: dict[str, object] = {}


def cf_api_key(explicit: str | None = None) -> str:
    key = (explicit or "").strip()
    if key:
        return key
    import os
    env = (os.environ.get("MEOW_CF_KEY") or "").strip()
    if env:
        return env
    cfg = _CF_KEY_CACHE.get("key")
    if cfg:
        return cfg
    try:
        import ml2.core as _core  # type: ignore
        p = _core.user_dir() / "settings4.json"
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            k = (data.get("cfApiKey") or "").strip()
            if k:
                _CF_KEY_CACHE["key"] = k
                return k
    except Exception:
        pass
    return CF_DEFAULT_KEY


def cf_loader_id(loader: str | None) -> int | None:
    if not loader:
        return None
    return CF_LOADER_IDS.get(loader.strip().lower())


def _cf_bases() -> list[str]:
    """按可用性排序的 CurseForge API 根地址（缓存在进程内）。"""
    pref = _CF_PREF.get("src")
    if pref in ("mcim", "cfmi", "official"):
        order = MEOW_CFMI_ORDER[pref]
        head = CF_API_BASES[order]
        return [head] + [b for b in CF_API_BASES if b != head]
    cached = _CF_BASE_CACHE.get("base")
    if cached:
        return [cached] + [b for b in CF_API_BASES if b != cached]
    return list(mcim.candidates(mcim.CURSEFORGE_API, CF_API_BASES[0]))


def _cf_get(path: str, params: dict | None = None, key: str | None = None, timeout: int = 20):
    q = ("?" + urllib.parse.urlencode(params)) if params else ""
    last_err: Exception | None = None
    cached = None
    # 镜像一条搜索要 500KB 上下，不发 Accept-Encoding 能慢到十几秒；发上就当服务端愿意压
    for base in _cf_bases():
        headers = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"}
        # 官方 API 需要 key；mcimirror 镜像带上 key 反而 500，所以只给官方源加。
        if base.startswith("https://api.curseforge.com"):
            headers["x-api-key"] = cf_api_key(key)
        req = urllib.request.Request(base + path + q, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    import gzip as _gzip
                    raw = _gzip.decompress(raw)
                data = json.loads(raw.decode("utf-8", "replace"))
                if not isinstance(data, dict) or "data" not in data:
                    raise ValueError("CurseForge response did not contain data")
                if base == CF_API_BASES[0] and path.endswith("/files") and (
                        not data["data"] or mcim.version_cache_stale(r.headers)):
                    cached = data
                    continue
            _CF_BASE_CACHE["base"] = base
            return data
        except Exception as e:  # 换下一个源
            last_err = e
            continue
    if cached is not None:
        return cached
    if not cf_api_key(key):
        raise RuntimeError(
            "CurseForge 镜像暂时不可用。可以在「设置 → 下载与网络 → CurseForge Key」里填一个自己的 key，"
            "让请求能直连官方接口。"
        ) from last_err
    raise last_err if last_err else RuntimeError("curseforge api unreachable")


def _cf_post(path: str, payload: dict, key: str | None = None, timeout: int = 20):
    """CF API 的 POST（指纹反查用）：镜像优先、官方兜底，逻辑与 _cf_get 一致。"""
    body = json.dumps(payload).encode("utf-8")
    last_err: Exception | None = None
    for base in _cf_bases():
        headers = {"User-Agent": UA, "Accept": "application/json",
                   "Content-Type": "application/json", "Accept-Encoding": "gzip"}
        if base.startswith("https://api.curseforge.com"):
            headers["x-api-key"] = cf_api_key(key)
        req = urllib.request.Request(base + path, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    import gzip as _gzip
                    raw = _gzip.decompress(raw)
                data = json.loads(raw.decode("utf-8", "replace"))
            _CF_BASE_CACHE["base"] = base
            return data
        except Exception as e:  # 换下一个源
            last_err = e
            continue
    raise last_err if last_err else RuntimeError("curseforge api unreachable")


def cf_fingerprints(fingerprints: list[int], key: str | None = None) -> dict[int, dict]:
    """Murmur2 指纹反查 CurseForge：{指纹: {modId, fileId, fileName}}。

    POST /fingerprints（gameId=432），每批 100 个；镜像挂掉会自动落回官方源。
    """
    fps = [int(f) for f in (fingerprints or []) if f]
    out: dict[int, dict] = {}
    for i in range(0, len(fps), 100):
        chunk = fps[i:i + 100]
        data = _cf_post("/fingerprints", {"gameId": CF_GAME_ID, "fingerprints": chunk}, key) or {}
        for m in ((data.get("data") or {}).get("exactMatches") or []):
            f = m.get("file") or {}
            fp = f.get("fileFingerprint")
            if fp is None:
                continue
            out[int(fp)] = {
                "modId": int(f.get("modId") or m.get("id") or 0),
                "fileId": int(f.get("id") or 0),
                "fileName": f.get("fileName") or "",
            }
    return out


def cf_mod(mod_id: int, key: str | None = None) -> dict:
    """CurseForge 项目详情（/mods/{id}）。"""
    data = _cf_get(f"/mods/{int(mod_id)}", None, key) or {}
    return data.get("data") or {}


def cf_mod_description(mod_id: int, key: str | None = None) -> str:
    """CurseForge 项目长简介（/mods/{id}/description，HTML）。"""
    try:
        data = _cf_get(f"/mods/{int(mod_id)}/description", None, key) or {}
        return str(data.get("data") or "")
    except Exception:
        return ""


def _find_local_proxy() -> str | None:
    """探测本机常见的 HTTP 代理端口（v2rayN 10808/10809、Clash 7890 …），返回可用代理 URL。"""
    if "proxy" in _PROXY_CACHE:
        return _PROXY_CACHE["proxy"]  # type: ignore[return-value]
    import os
    # 启动器设置里选了「不使用代理」时会给 sidecar 传 NO_PROXY=*：这时不要再自作主张探测本机代理端口。
    if (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "").strip() == "*":
        _PROXY_CACHE["proxy"] = None
        return None
    env = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or "").strip()
    cands = [env] if env else []
    cands += [f"http://127.0.0.1:{p}" for p in CF_PROXY_PORTS]
    for proxy in cands:
        if not proxy:
            continue
        try:
            op = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
            req = urllib.request.Request("https://www.google.com/generate_204",
                                         headers={"User-Agent": UA})
            with op.open(req, timeout=6) as r:
                if r.status in (200, 204):
                    _PROXY_CACHE["proxy"] = proxy
                    return proxy
        except Exception:
            continue
    _PROXY_CACHE["proxy"] = None
    return None


def _download_via(url: str, dest: Path, on_progress=None, proxy: str | None = None):
    return _stream_to_raw(url, dest, on_progress, proxy=proxy)


# ------------------------------------------------------------------ 搜索互备
def _cf_hit_to_mr(h: dict) -> dict:
    """把 CurseForge 命中翻译成 Modrinth 的字段形状（跨源回退时用）。"""
    return {"project_id": str(h.get("id") or ""), "title": h.get("name") or "",
            "description": h.get("summary") or "", "author": h.get("author") or "",
            "downloads": int(h.get("downloads") or 0), "categories": [],
            "icon_url": h.get("icon") or "", "source": "curseforge"}


def _mr_hit_to_cf(h: dict) -> dict:
    """把 Modrinth 命中翻译成 CurseForge 的字段形状（跨源回退时用）。"""
    pid = str(h.get("project_id") or "")
    return {"id": pid, "name": h.get("title") or "", "summary": h.get("description") or "",
            "author": h.get("author") or "", "downloads": int(h.get("downloads") or 0),
            "icon": h.get("icon_url") or "",
            "url": ("https://modrinth.com/project/" + pid) if pid else "",
            "source": "modrinth"}


def cf_search_page(query: str, loader: str | None = None, mc_version: str | None = None,
                   limit: int = 20, offset: int = 0, key: str | None = None,
                   _fallback: bool = True, category_id: int | None = None) -> dict:
    params = {
        "gameId": str(CF_GAME_ID),
        "classId": str(CF_CLASS_MOD),
        "index": str(max(0, offset)),
        "pageSize": str(max(1, min(50, limit))),
        "sortField": "2",
        "sortOrder": "desc",
    }
    if category_id:
        params["categoryId"] = str(int(category_id))
    if query:
        params["searchFilter"] = query
    if mc_version:
        params["gameVersion"] = mc_version
    lid = cf_loader_id(loader)
    if lid:
        params["modLoaderType"] = str(lid)
    try:
        data = _cf_get("/mods/search", params, key) or {}
    except Exception as e:
        if not _fallback:
            raise
        try:
            mr = modrinth_search_page(query, loader=loader, mc_version=mc_version,
                                      limit=limit, offset=offset, _fallback=False)
        except Exception:
            raise e
        hits = [_mr_hit_to_cf(h) for h in (mr.get("hits") or [])]
        return {"hits": hits, "total_hits": int(mr.get("total_hits") or len(hits)),
                "offset": offset, "limit": limit,
                "source": "modrinth", "fallback": "modrinth"}
    hits = []
    for m in data.get("data") or []:
        hits.append({
            "id": m.get("id"),
            "slug": m.get("slug") or "",
            "name": m.get("name") or "",
            "summary": m.get("summary") or "",
            "author": ((m.get("authors") or [{}])[0] or {}).get("name") or "",
            "downloads": int(m.get("downloadCount") or 0),
            "icon": ((m.get("logo") or {}) or {}).get("thumbnailUrl") or "",
            "url": ((m.get("links") or {}) or {}).get("websiteUrl") or "",
            "updated": m.get("dateModified") or "",
            "source": "curseforge",
        })
    total = (data.get("pagination") or {}).get("totalCount") or len(hits)
    return {"hits": hits, "total_hits": int(total or 0), "offset": offset,
            "limit": limit, "source": "curseforge"}


def cf_mod_file(mod_id: int, file_id: int, key: str | None = None) -> dict:
    result = _cf_get(f"/mods/{int(mod_id)}/files/{int(file_id)}", None, key) or {}
    return result.get("data") or {}


def cf_mod_files(mod_id: int, mc_version: str | None = None, loader: str | None = None,
                 limit: int = 50, key: str | None = None) -> list[dict]:
    params = {"pageSize": str(max(1, min(50, limit)))}
    if mc_version:
        params["gameVersion"] = mc_version
    lid = cf_loader_id(loader)
    if lid:
        params["modLoaderType"] = str(lid)
    data = _cf_get(f"/mods/{int(mod_id)}/files", params, key) or {}
    return data.get("data") or []


def cf_pick_file(files: list[dict], mc_version: str | None = None, loader: str | None = None) -> dict | None:
    """从文件列表里挑一个：先按 MC 版本/加载器过滤，再优先正式版，最后取最新。"""
    lid = cf_loader_id(loader)
    cands: list[dict] = []
    for f in files or []:
        if mc_version and mc_version not in (f.get("gameVersions") or []):
            continue
        if lid:
            names = [str(x).lower() for x in (f.get("gameVersions") or [])]
            want = {1: ("forge",), 4: ("fabric",), 5: ("quilt",), 6: ("neoforge",)}.get(lid, ())
            if want and not any(w in names for w in want):
                continue
        cands.append(f)
    if not cands:
        return None
    cands.sort(key=lambda f: int(f.get("id") or 0), reverse=True)  # 新的在前
    for f in cands:
        if f.get("releaseType") == 1:
            return f
    return cands[0]


def cf_file_download_url(f: dict) -> str:
    url = (f.get("downloadUrl") or "").strip()
    if url:
        return url
    fid = int(f.get("id") or 0)
    name = urllib.parse.quote(f.get("fileName") or "mod.jar")
    return f"https://edge.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{name}"


def cf_file_urls(f: dict) -> list[str]:
    """按首选源下载，只有受 MCIM 支持的官方地址才参与改写。"""
    fid = int(f.get("id") or 0)
    name = urllib.parse.quote(f.get("fileName") or "mod.jar")
    u = cf_file_download_url(f)
    urls: list[str] = []
    if u:
        urls.extend(mcim.candidates(u, mcim.file_mirror(u)))
    if fid:
        for host in ("edge.forgecdn.net", "mediafilez.forgecdn.net"):
            cand = f"https://{host}/files/{fid // 1000}/{fid % 1000}/{name}"
            if cand not in urls:
                urls.append(cand)
    return urls


def resource_filename(name: str) -> str:
    """Reject filenames that can escape or alias another entry on Windows."""
    if (not name or name in (".", "..") or name.endswith((" ", "."))
            or any(ord(ch) < 32 or ch in '/\\:*?"<>|' for ch in name)):
        raise ValueError("资源文件名无效")
    stem = name.split(".", 1)[0].rstrip(" ").upper()
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    reserved.update(prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³")
    if stem in reserved:
        raise ValueError("资源文件名无效")
    return name


def _resource_dest(root: Path, name: str) -> Path:
    return safe_child(root, resource_filename(name))


def curseforge_file_checks(f: dict) -> dict:
    sha1 = next((str(h.get("value") or "") for h in (f.get("hashes") or [])
                 if str(h.get("algo")) == "1"), "")
    return {"sha1": sha1, "size": int(f.get("fileLength") or 0)}


def install_curseforge_file(f: dict, dest_dir: Path,
                            on_progress: Callable[[int, int], None] | None = None,
                            on_log: Callable[[str], None] | None = None) -> Path:
    name = str(f.get("fileName") or f"curseforge-{f.get('id')}.jar")
    dest = _resource_dest(dest_dir, name)
    checks = curseforge_file_checks(f)
    urls = cf_file_urls(f)
    errors: list[str] = []
    # 与其它下载完全一致：先按启动器下发的统一代理策略走，不在这里裸直连，也不再猜本机端口。
    for url in urls:
        try:
            return _download(url, dest, on_progress, **checks)
        except Exception as e:
            errors.append(f"{urllib.parse.urlsplit(url).hostname or '未知来源'}: {e}")
    raise RuntimeError("CurseForge 下载失败（" + "; ".join(errors[:3]) + "）")


# ------------------------------------------------------------------ Modrinth
def modrinth_search_page(query: str, loader: str | None = None, kinds=("mod",), limit: int = 20,
                        mc_version: str | None = None, sort: str = "relevance",
                        offset: int = 0, _fallback: bool = True,
                        category: str | None = None) -> dict:
    """Modrinth 搜索，返回完整响应（hits / total_hits / offset / limit）。

    category 是 Modrinth 的分类 slug（adventure / technology / …），和加载器共用
    categories 这个 facet 字段——两个同时给就是 AND 条件。
    """
    parts = []
    if kinds:
        parts.append("[" + ",".join(f'"project_type:{k}"' for k in kinds) + "]")
    if loader and loader.lower() not in ("vanilla", "?", ""):
        parts.append(f'["categories:{loader.lower()}"]')
    if category:
        parts.append(f'["categories:{str(category).strip().lower()}"]')
    if mc_version:
        parts.append(f'["versions:{mc_version}"]')
    params = {"query": query, "limit": str(limit), "index": sort}
    if offset:
        params["offset"] = str(offset)
    if parts:
        params["facets"] = "[" + ",".join(parts) + "]"
    url = f"{MODRINTH}/search?" + urllib.parse.urlencode(params)
    try:
        data = _get(url) or {}
    except Exception as e:
        if not _fallback:
            raise
        try:
            cf = cf_search_page(query, loader=loader, mc_version=mc_version,
                                limit=limit, offset=offset, _fallback=False)
        except Exception:
            raise e
        hits = [_cf_hit_to_mr(h) for h in (cf.get("hits") or [])]
        return {"hits": hits, "total_hits": int(cf.get("total_hits") or len(hits)),
                "offset": offset, "limit": limit,
                "source": "curseforge", "fallback": "curseforge"}
    if isinstance(data, dict) and "hits" in data:
        data.setdefault("source", "modrinth")
    return data


def modrinth_search(query: str, loader: str | None = None, kinds=("mod",), limit: int = 20,
                    mc_version: str | None = None, sort: str = "relevance",
                    offset: int = 0):
    return modrinth_search_page(query, loader, kinds, limit, mc_version, sort, offset).get("hits", [])


def modrinth_project(project_id: str):
    """Modrinth 项目详情（/v2/project/{id}）。"""
    return _get(f"{MODRINTH}/project/{project_id}") or {}


def modrinth_versions(project_id: str, loaders=None, game_versions=None):
    params = []
    if loaders:
        params.append("loaders=" + urllib.parse.quote(json.dumps(loaders)))
    if game_versions:
        params.append("game_versions=" + urllib.parse.quote(json.dumps(game_versions)))
    url = f"{MODRINTH}/project/{project_id}/version"
    if params:
        url += "?" + "&".join(params)
    return _get(url)


def modrinth_version(version_id: str) -> dict:
    return _get(f"{MODRINTH}/version/{urllib.parse.quote(version_id, safe='')}") or {}


def modrinth_primary_file(version: dict) -> dict:
    files = version.get("files") or []
    return next((item for item in files if item.get("primary")), files[0] if files else {})


def modrinth_file_checks(file: dict) -> dict:
    hashes = file.get("hashes") or {}
    return {"sha1": str(hashes.get("sha1") or ""), "sha512": str(hashes.get("sha512") or ""),
            "size": int(file.get("size") or 0)}


def install_modrinth_version(version: dict, dest_dir: Path,
                             on_progress: Callable[[int, int], None] | None = None) -> list[Path]:
    file = modrinth_primary_file(version)
    url = file.get("url")
    if not url:
        return []
    name = str(file.get("filename") or "mod.jar")
    return [_download(url, _resource_dest(dest_dir, name), on_progress, **modrinth_file_checks(file))]


def resolve_dependencies(version: dict, history: set[str] | None = None,
                         depth: int = 0) -> list[dict]:
    """Return required dependency versions (recursively, best-effort)."""
    out: list[dict] = []
    if depth > 3:
        return out
    history = history or set()
    for dep in version.get("dependencies") or []:
        if dep.get("dependency_type") != "required":
            continue
        pid = dep.get("project_id")
        if not pid or pid in history:
            continue
        history.add(pid)
        try:
            vers = modrinth_versions(pid, game_versions=[version.get("game_versions", [""])[0]]
                                     if version.get("game_versions") else None)
        except Exception:
            vers = []
        if not vers:
            continue
        v = vers[0]
        out.append(v)
        out.extend(resolve_dependencies(v, history, depth + 1))
    return out


# -------------------------------------------------------------------- Mojang
_MANIFEST_CACHE_TTL = 30 * 60  # 30 分钟；点「刷新」会绕过缓存


def manifest_cache_path() -> Path:
    import ml2.core as _core  # 延迟导入，避免循环
    return _core.user_dir() / "cache" / "mojang_versions.json"


def mojang_versions(force: bool = False, *, cache_only: bool = False):
    """Mojang 版本清单：默认走 30 分钟磁盘缓存，force=True 时强制联网刷新。

    清单 2 万多行，BMCL / 官方实测都要 3 秒左右，所以平时读缓存；
    用户点「刷新」时传 force，避免新版本发布后半小时内看不到。
    """
    import time as _t
    cache = manifest_cache_path()
    try:
        if cache.is_file() and (cache_only or (
                not force and (_t.time() - cache.stat().st_mtime) < _MANIFEST_CACHE_TTL)):
            data = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
    except Exception:
        pass
    if cache_only:
        return []
    data = _get(MOJANG_MANIFEST).get("versions", [])
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass
    return data


def mojang_version_json(url: str) -> dict:
    return _get(url)


class ByteMeter:
    """线程安全的字节计数 + 最近几秒的速度（给安装进度显示「xx MB/s」用）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self.total = 0
        self._samples: list[tuple[float, int]] = []

    def add(self, n: int) -> None:
        if n <= 0:
            return
        now = time.monotonic()
        with self._lock:
            self.total += n
            self._samples.append((now, self.total))
            cut = now - 4.0
            while len(self._samples) > 2 and self._samples[0][0] < cut:
                self._samples.pop(0)

    def speed(self) -> float:
        with self._lock:
            if len(self._samples) < 2:
                return 0.0
            (t0, b0), (t1, b1) = self._samples[0], self._samples[-1]
            return (b1 - b0) / (t1 - t0) if t1 > t0 else 0.0

    def file_cb(self):
        """给单个文件的 on_progress(done, total) 用：把累计值换算成增量。"""
        last = [0]

        def cb(done: int, total: int) -> None:
            self.add(done - last[0])
            last[0] = done
        return cb


def phase_pool(many: bool = False) -> tuple[int, int]:
    """给「一个阶段」分配 (进程数, 每进程线程数)。

    版本安装是「按内容类型并发」：依赖库 / 主文件 / 资源各自一条流水线，
    阶段之间的并发数由用户设置的「同时下载」管；阶段内部的小文件并发由
    「下载线程」管——16 线程就是同时开 16 个 1MB 文件，而不是每进程开 16 条。

    这里把线程额度拆成 2 个进程去跑（子进程能绕开 GIL，实测小文件更快），
    总连接数仍然等于设置里的线程数。
    """
    total = max(2, _dl_threads())
    try:
        forced = int(os.environ.get("MEOW_DL_CONC") or 0)
    except Exception:  # noqa: BLE001
        forced = 0
    if forced > 0:
        # 压测用的旁路：直接指定总连接数（8~256），不动用户设置。
        total = max(2, min(256, forced))
    elif many:
        # 成百上千个小文件的瓶颈是「每个文件一次往返」而不是带宽：连接数上去，
        # 每秒能完成的文件数才上得去（实测 16 条约 110 个/秒，48 条翻倍以上）。
        total = max(total, 48)
    procs = 2 if total >= 4 else 1
    return procs, max(1, total // procs)


def _proc_count() -> int:
    """下载用几个进程：默认跟核数走，环境变量 MEOW_DL_PROCS 可以强制。"""
    try:
        forced = int(os.environ.get("MEOW_DL_PROCS") or 0)
    except Exception:
        forced = 0
    if forced > 0:
        return max(1, min(8, forced))
    # 默认 8 路并发下载，设置页可以改（写入环境变量 MEOW_DL_PROCS 一并带下来）。
    # 用户口径：安装新版本时所有内容都要并发，8 个任务同时最舒服。
    return 8


MANY_FILES = 100


def job_urls(job: dict) -> list[str]:
    candidates = job.get("urls") or []
    if isinstance(candidates, str):
        candidates = [candidates]
    return list(dict.fromkeys(url for url in [job.get("url"), *candidates] if isinstance(url, str) and url))


def download_jobs_auto(jobs: list, on_bytes=None, on_file=None, on_fail=None,
                       many: int = MANY_FILES) -> int:
    """按数量选策略：少量文件（普通 mod）只开线程池，成百上千个（整合包）才拆多进程。

    用户口径：「下载 mod 时只需要多线程，如果一次性下载很多 mod（成百上千个）再走 8 任务同时」。
    这里统一成 jobs 的 dict 形式：{"url","dest","sha1","size"}。
    """
    items = [j if isinstance(j, dict) else {"url": j[0], "dest": j[1]} for j in jobs]
    if not items:
        return 0
    if len(items) >= many:
        return download_jobs_multi(items, on_bytes, on_file, procs=_proc_count(),
                                   threads_per=4, on_fail=on_fail)

    failed = [0]
    lock = threading.Lock()

    def _one(job: dict) -> None:
        dest = Path(str(job["dest"]))
        # on_bytes is a delta protocol, not a per-file cumulative counter.
        last = 0

        def progress(done: int, total: int) -> None:
            nonlocal last
            if job.get("size"):
                done = min(done, int(job["size"]))
            if on_bytes and done > last:
                on_bytes(done - last)
                last = done

        try:
            urls = job_urls(job)
            if not urls:
                raise ValueError("没有下载地址")
            error = None
            for url in urls:
                try:
                    _download(url, dest, progress if on_bytes else None,
                              sha1=str(job.get("sha1") or ""), sha512=str(job.get("sha512") or ""),
                              size=int(job.get("size") or 0))
                    error = None
                    break
                except Exception as exc:
                    error = exc
            if error is not None:
                raise error
            if on_file:
                on_file(str(dest))
        except Exception as exc:  # noqa: BLE001
            with lock:
                failed[0] += 1
            if on_fail:
                on_fail(str(dest), str(exc))

    workers = min(len(items), max(2, _dl_threads()))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(_one, items))
    return failed[0]


def download_jobs_multi(jobs: list, on_bytes, on_file, procs: int | None = None,
                        threads_per: int = 2, on_fail=None) -> int:
    """把 (url, dest) 清单拆给几个下载进程并行跑，返回失败个数。

    on_bytes(delta)  —— 又下好了多少字节（父进程用它累加 ByteMeter）
    on_file(dest)    —— 某个文件下完了
    on_fail(dest, err)—— 某个文件失败了（可选）
    多进程而不是多线程：CPython 的 GIL 会让大一批线程互相等，拆进程后每个进程
    都有独立的下载流水线，磁盘和 CPU 都能吃满。
    """
    if not jobs:
        return 0
    procs = max(1, min(int(procs or _proc_count()), len(jobs)))
    tmpdir = Path(tempfile.mkdtemp(prefix="meowdl-"))
    worker = Path(__file__).with_name("dlworker.py")
    procs_list = []
    failed = [0]
    lock = threading.Lock()
    try:
        for i in range(procs):
            chunk = jobs[i::procs]
            job_file = tmpdir / f"jobs{i}.json"
            norm = []
            for it in chunk:
                if isinstance(it, dict):
                    norm.append({
                        "url": str(it.get("url") or ""),
                        "urls": job_urls(it),
                        "dest": str(it.get("dest") or ""),
                        "sha1": str(it.get("sha1") or ""),
                        "sha512": str(it.get("sha512") or ""),
                        "size": int(it.get("size") or 0),
                    })
                else:
                    u, d = it
                    norm.append({"url": str(u), "dest": str(d), "sha1": "", "size": 0})
            job_file.write_text(json.dumps(norm, ensure_ascii=False), encoding="utf-8")
            procs_list.append(subprocess.Popen(
                [sys.executable, "-u", str(worker), str(job_file), str(threads_per)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", bufsize=1))

        def pump(proc) -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                if line[0] == "+" and line[1:].isdigit():
                    if on_bytes is not None:
                        on_bytes(int(line[1:]))
                elif line[0] == "=":
                    # 子进程会把一批完成文件用制表符拼在一条消息里。
                    if on_file is not None:
                        for _d in line[1:].split("\t"):
                            if _d:
                                on_file(_d)
                elif line[0] == "!":
                    with lock:
                        failed[0] += 1
                    if on_fail is not None:
                        body = line[1:]
                        dest_part, _, err_part = body.partition("|")
                        try:
                            on_fail(dest_part, err_part)
                        except Exception:
                            pass

        pumps = [threading.Thread(target=pump, args=(p,), daemon=True) for p in procs_list]
        for t in pumps:
            t.start()
        for t in pumps:
            t.join()
        for p in procs_list:
            if code := p.wait():
                failed[0] += 1
                if on_fail is not None:
                    on_fail("下载进程", f"退出码 {code}")
    finally:
        for p in procs_list:
            try:
                p.stdout and p.stdout.close()
            except Exception:
                pass
        shutil.rmtree(tmpdir, ignore_errors=True)
    return failed[0]


@contextmanager
def preserve_asset_index(mc_dir: Path, metadata: dict):
    """Horizon 需要固定版本的同名索引。准备完成或失败时恢复原版已有索引。"""
    info = metadata.get("assetIndex") or {}
    expected = info.get("sha1")
    if not expected:
        yield
        return
    path = safe_child(mc_dir / "assets/indexes", info["id"] + ".json")
    if not path.is_file() or valid_file(path, expected):
        yield
        return
    original = path.read_bytes()
    digest = hashlib.sha1(original).hexdigest()
    saved = safe_child(mc_dir / "assets/.meow-indexes", digest + ".json")
    if not valid_file(saved, digest):
        atomic_copy(path, saved)
    if not valid_file(saved, digest):
        raise RuntimeError("资源索引正在被其他任务更新，请稍后重试。")
    try:
        yield
    finally:
        # 别覆盖安装期间其他任务写入的新索引。
        if valid_file(path, expected):
            atomic_copy(saved, path)


def install_vanilla(mc_dir: Path, version_json: dict, on_log: Callable[[str], None] | None = None,
                    on_progress: Callable[[str, int, int], None] | None = None, *,
                    preserve_profile: bool = False):
    """Download libraries + client jar + assets index for a vanilla version.

    on_progress(phase, done, total, info)：phase 取 libraries/client/index/assets，
    info = {"name": 当前文件, "bytes": 已下载字节, "speed": 字节/秒, "fbytes": 当前文件已下, "fsize": 当前文件大小}；
    给安装进度条用；每处理完一项（客户端 jar 是边下边报）就报一次，由调用方自行节流。
    """
    log = on_log or (lambda s: None)
    _rep = on_progress or (lambda *_: None)
    meter = ByteMeter()

    def report(phase, done, total, name="", fbytes=0, fsize=0, *, message=""):
        info = {"name": name, "bytes": meter.total, "speed": meter.speed(), "fbytes": fbytes, "fsize": fsize,
                "message": message}
        try:
            _rep(phase, done, total, info)
        except TypeError:
            _rep(phase, done, total)
    vid = version_json["id"]
    vdir = mc_dir / "versions" / vid
    vdir.mkdir(parents=True, exist_ok=True)
    profile = vdir / f"{vid}.json"
    if not (preserve_profile and profile.is_file()):
        profile.write_text(json.dumps(version_json, indent=2), encoding="utf-8")
        log(f"[安装] {vid} 版本 JSON 已写入")

    # 依赖库清单只依赖版本 JSON，和资源索引没有关系：先把它算出来，库和客户端 jar
    # 就能立刻开跑，不必为了等几百 KB 的索引把上百 MB 的下载全堵在后面。
    from ml2.core import Version
    _selected = list(Version(mc_dir, vid).selected_libraries())

    # 已有索引时只盘点一次。索引缺失时先让游戏主文件和依赖库开跑。
    ai = version_json.get("assetIndex")
    asset_bytes = 0
    idx_path = None
    _index_ready = False
    if ai:
        idx_path = safe_child(mc_dir / "assets" / "indexes", f"{ai['id']}.json")
        try:
            # 同一索引编号可能对应不同内容，不能仅凭文件大小判断。
            index_valid = valid_file(idx_path, str(ai.get("sha1") or ""), int(ai.get("size") or 0)) and isinstance(json.loads(idx_path.read_text(encoding="utf-8")).get("objects"), dict)
        except (OSError, ValueError, AttributeError):
            index_valid = False
        _index_ready = bool(index_valid)
        if _index_ready:
            # 索引本来就在本地：顺手扫一遍缺失对象，进度条的分母一次算准。
            _missing_assets = assets_missing(mc_dir, ai["id"])
            log(f"[安装] 需要补 {len(_missing_assets)} 个资源文件，开始统计大小")
            asset_bytes = sum(int(o.get("size") or 0) for o in _missing_assets)
        else:
            # 索引不在本地时不在这里等：几百 KB 的资源连接换不来几十 MB 的库和 jar，
            # 交给资源线程自己一边下索引一边起下载，库和客户端 jar 同时已经在跑。
            log(f"[安装] 资源索引 {ai['id']} 交由资源线程下载")

    selected = _selected
    total = len(selected)
    jobs = [(art, dest) for _, art, dest, _ in selected
            if not valid_file(dest, str(art.get("sha1") or ""), int(art.get("size") or 0), quick=True)]

    lib_bytes = sum(int(art.get("size") or 0) for art, _ in jobs)
    client = (version_json.get("downloads") or {}).get("client")
    client_path = vdir / f"{vid}.jar"
    client_bytes = int((client or {}).get("size") or 0)
    need_client = client and not valid_file(client_path, str(client.get("sha1") or ""), client_bytes, quick=True)
    if not need_client:
        client_bytes = 0
    # 只统计本次需要传输的文件。0 表示索引未就绪，不能用残缺的分母计算总进度。
    total_box = [0 if ai and not _index_ready else max(lib_bytes + client_bytes + asset_bytes, 1)]

    # 三条线并发，各自只记自己已经下到多少；总进度 = 三块分别封顶后相加。
    # 直接用 meter.total 会把「重试/重复计入」的字节也算进去，出现「总进度 98% 但 jar 才 47%」。
    lib_got = [0]
    client_got = [0]
    asset_got = [0]
    asset_meter = ByteMeter()

    def overall_bytes() -> int:
        return (min(lib_got[0], lib_bytes)
                + min(client_got[0], client_bytes)
                + min(asset_got[0], asset_bytes))

    def breport(step_index: int, step_done: int, step_total: int, name: str = "", *, complete=False):
        """分项随下载更新，资源清单确定后再报告总量。"""
        # step_total 为 0 表示这一步这次没有文件要下（早就有了）——那就是 100%，不是 0%。
        info = {"name": name, "speed": meter.speed(), "step": step_index, "complete": complete,
                "steppct": (100.0 * step_done / step_total) if step_total > 0 else 100.0}
        try:
            _rep("bytes", int(overall_bytes()), int(total_box[0]), info)
        except TypeError:
            pass

    finished = [total - len(jobs)]
    lock = threading.Lock()

    # 依赖库、客户端 jar、资源文件三块互不依赖：并发跑，总下载时间取最长的那块，
    # 而不是三块相加。进度仍按字节汇总到同一个 meter，界面看到的是同一条总进度。
    def _do_libs() -> None:
        if not jobs:
            report("libraries", total, total)
            breport(0, lib_bytes, lib_bytes, complete=True)
            return
        report("libraries", finished[0], total)
        breport(0, 0, lib_bytes)

        def _lib_bytes(delta: int) -> None:
            lib_got[0] += delta
            meter.add(delta)

        def _lib_done(dest: str) -> None:
            with lock:
                finished[0] += 1
                n = finished[0]
            name = Path(dest).name
            if n % 10 == 0:
                log(f"[安装] 库 {n}/{total}")
            report("libraries", n, total, name)
            breport(0, min(lib_got[0], lib_bytes), lib_bytes, name)

        errors = []
        failed = download_jobs_multi([dict(url=art["url"], dest=dest, sha1=art.get("sha1", ""), size=art.get("size", 0)) for art, dest in jobs], _lib_bytes, _lib_done,
                                     on_fail=lambda dest, error: errors.append(f"{Path(dest).name}: {error}"),
                                     procs=phase_pool()[0], threads_per=phase_pool()[1])
        if failed:
            raise RuntimeError(f"{failed} 个依赖库下载失败：{'; '.join(errors[:3])}")
        if finished[0] != total:
            raise RuntimeError(f"依赖库下载未完成（{finished[0]}/{total}）")
        lib_got[0] = lib_bytes
        breport(0, lib_bytes, lib_bytes, complete=True)

    def _do_client() -> None:
        if not need_client:
            breport(1, 0, 0, complete=True)
            return
        report("client", 0, 1)
        breport(1, 0, client_bytes)
        dest = client_path
        csize = int(client.get("size") or 0)
        fcb = meter.file_cb()
        tick = [0.0]

        def client_cb(done, tot):
            client_got[0] = min(int(done), int(tot or csize or done))
            fcb(done, tot)
            now = time.monotonic()
            if now - tick[0] >= 0.25:
                tick[0] = now
                report("client", 0, 1, f"{vid}.jar", done, tot or csize)
                breport(1, done, tot or csize, f"{vid}.jar")

        try:
            _download(client["url"], dest, client_cb, size=client_bytes, sha1=str(client.get("sha1") or ""))
        except Exception:
            # 2026-11-25 实测 piston-data 上的客户端 jar 会 404（blob does not exist），
            # 换 BMCLAPI 直取同一个版本文件。它给的是同一份 jar，sha1 校验仍然生效。
            log("[安装] 官方客户端 jar 下载失败，改走 BMCLAPI")
            source_id = version_json.get('clientVersion') or vid
            _download(f"{BMCLAPI}/version/{source_id}/client", dest, client_cb,
                      size=client_bytes, sha1=str(client.get("sha1") or ""))
        client_got[0] = client_bytes
        breport(1, client_bytes, client_bytes, complete=True)

    def _do_assets() -> None:
        nonlocal asset_bytes
        if not ai:
            breport(2, 0, 0, complete=True)
            return
        if not _index_ready:
            # 索引不在本地：本线程先把索引下下来，库和客户端 jar 那边同时已经在跑。
            log(f"[安装] 下载资源索引 {ai['id']}")
            sha1 = str(ai.get("sha1") or "")
            size = int(ai.get("size") or 0)
            # Horizon 的准备工具需要固定的原始清单，保留按摘要缓存的副本供下次复用。
            dest = safe_child(mc_dir / "assets" / ".meow-indexes", sha1 + ".json") if preserve_profile and sha1 else idx_path
            if dest == idx_path or not valid_file(dest, sha1, size):
                _download(ai["url"], dest,
                          lambda d, t: report("index", d, t, f"indexes/{ai['id']}.json"),
                          sha1=sha1, size=size, official_only=True)
            if dest != idx_path:
                atomic_copy(dest, idx_path)
            log(f"[安装] 资源索引 {ai['id']} 完成")
            _miss = assets_missing(mc_dir, ai["id"])
            log(f"[安装] 需要补 {len(_miss)} 个资源文件，开始统计大小")
            asset_bytes = sum(int(o.get("size") or 0) for o in _miss)
            total_box[0] = max(lib_bytes + client_bytes + asset_bytes, 1)
        else:
            _miss = _missing_assets
        if _miss:
            report("assets", 0, len(_miss))
            breport(2, 0, asset_bytes)

        last_asset = [0]

        def _asset_bytes(delta: int) -> None:
            meter.add(delta)

        def on_asset(done: int, count: int, name: str) -> None:
            delta = asset_meter.total - last_asset[0]
            if delta > 0:
                last_asset[0] = asset_meter.total
                asset_got[0] += delta
                _asset_bytes(delta)
            report("assets", done, count, name)
            breport(2, asset_got[0], max(asset_bytes, 1), name)

        _, failed = ensure_assets(mc_dir, ai["id"], on_log=on_log, meter=asset_meter,
                                  on_item=on_asset, missing=_miss)
        if failed:
            raise RuntimeError(f"{failed} 个游戏资源下载失败")
        asset_got[0] = asset_bytes
        breport(2, asset_bytes, asset_bytes, complete=True)

    def run_download(index, action):
        try:
            action()
        except Exception as exc:
            exc.install_stage = ("下载依赖库", "下载游戏主文件", "下载资源文件")[index]
            report("failed", index, 3, message=str(exc))
            raise

    with ThreadPoolExecutor(max_workers=3) as pool:
        downloads = [pool.submit(run_download, i, action)
                     for i, action in enumerate((_do_libs, _do_client, _do_assets))]
        for download in as_completed(downloads):
            download.result()
    log("[安装] 基础游戏文件已就绪")


ASSET_BASE = "https://resources.download.minecraft.net"


def assets_missing(mc_dir: Path, index_id: str) -> list[dict]:
    """返回缺失的资源对象（assets/indexes/<id>.json 里的 objects）。"""
    idx = Path(mc_dir) / "assets" / "indexes" / f"{index_id}.json"
    if not idx.is_file():
        raise RuntimeError("资源索引缺失，请先获取索引。")
    try:
        data = json.loads(idx.read_text(encoding="utf-8"))
        objs = data["objects"]
        if not isinstance(objs, dict): raise ValueError("objects")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("资源索引损坏，请先修复索引。") from exc
    root = Path(mc_dir) / "assets" / "objects"
    missing = []
    hashes = set()
    for name, info in objs.items():
        h = str(info.get("hash", "")) if isinstance(info, dict) else ""
        if len(h) != 40 or any(ch not in "0123456789abcdef" for ch in h.lower()):
            raise RuntimeError("资源索引包含无效的对象哈希，请重新获取索引。")
        if h in hashes: continue
        hashes.add(h)
        if not valid_file(root / h[:2] / h, h, int(info.get("size") or 0), quick=True):
            missing.append({"name": name, "hash": h, "size": int(info.get("size") or 0)})
    return missing


def ensure_assets(mc_dir: Path, index_id: str, on_log: Callable[[str], None] | None = None,
                  workers: int | None = None,
                  on_item: Callable[[int, int, str], None] | None = None,
                  meter: "ByteMeter | None" = None, *, missing: list[dict] | None = None) -> tuple[int, int]:
    """下载缺失的资源对象（Minecraft 自己不会补，必须启动器下载）。返回 (下载数, 失败数)。

    on_item(done, total, name) 每完成一个资源回调一次（启动进度条用）。
    """
    log = on_log or (lambda s: None)
    mc_dir = Path(mc_dir)
    if missing is None:
        missing = assets_missing(mc_dir, index_id)
    if not missing:
        return (0, 0)
    total = len(missing)
    # 资源对象走自建 CDN 还是官方：拿到索引后用其中最小的一个对象实测一次。
    # 只在大批量时测，几十个文件的补全不值得多花这一秒。
    if total >= 500 and _download_mode() == "auto":
        _ensure_pref()
        if "assets" not in _SRC_PREF:
            try:
                # 样本取 64~512 KB 的中间档：太小量不出吞吐，太大拖慢探测。
                _pool = [it for it in missing if 64 * 1024 <= int(it.get("size") or 0) <= 512 * 1024]
                _sample = (_pool or missing)[0] if not _pool else min(
                    _pool, key=lambda _it: int(_it.get("size") or 0))
                _h = _sample["hash"]
                _SRC_PREF["assets"] = _probe_assets(f"{ASSET_BASE}/{_h[:2]}/{_h}",
                                                    f"{ASSET_CDN}/{_h[:2]}/{_h}",
                                                    f"{ASSET_CDN_ALT}/{_h[:2]}/{_h}")
                _save_pref()
            except Exception:
                pass
    workers = max(1, int(workers or _dl_threads()))
    log(f"[资源] 缺少 {total} 个资源文件，开始补全（{workers} 个线程）…")
    root = mc_dir / "assets" / "objects"
    for prefix in {item["hash"][:2] for item in missing}:
        (root / prefix).mkdir(parents=True, exist_ok=True)
    done = 0
    failed = 0
    lock = threading.Lock()
    # 已确认落盘的对象路径：下载进程边写边算 sha1，回报成功即已校验过。
    # 收尾复检时直接跳过它们，否则要把 5000 多个文件（几百 MB）重新读一遍算 sha1。
    ok_all: set = set()

    def present(item: dict) -> bool:
        dest = root / item["hash"][:2] / item["hash"]
        try:
            return valid_file(dest, item["hash"], item["size"], quick=True)
        except OSError:
            return False

    def fetch(item: dict) -> bool:
        h = item["hash"]
        dest = root / h[:2] / h
        if present(item):
            return True
        try:
            _download(f"{ASSET_BASE}/{h[:2]}/{h}", dest,
                      meter.file_cb() if meter else None, sha1=h, size=item["size"])
            return True
        except Exception as exc:
            log(f"[资源] {item['name']}：{exc}")
            return False

    def recover() -> tuple[int, int]:
        # 大批下载收尾时只重试失败对象，降低并发，避免单次连接抖动使整个安装失败。
        remaining = [item for item in missing
                     if str(root / item["hash"][:2] / item["hash"]) not in ok_all
                     and not present(item)]
        for attempt in range(1, 4):
            if not remaining:
                break
            log(f"[资源] 重试 {len(remaining)} 个失败文件（{attempt}/3）…")
            time.sleep(0.5 * attempt)
            with ThreadPoolExecutor(max_workers=min(4, workers)) as pool:
                results = list(pool.map(fetch, remaining))
            remaining = [item for item, ok in zip(remaining, results) if not ok]
            if on_item:
                on_item(total - len(remaining), total, "正在补全资源文件")
        completed = total - len(remaining)
        log(f"[资源] 完成：成功 {completed}，失败 {len(remaining)}")
        return completed, len(remaining)

    if total >= 120:
        # 大批小文件：拆成几个下载进程，别让 GIL 把它们排成一队。
        def _asset_bytes(delta: int) -> None:
            if meter:
                meter.add(delta)

        def _asset_done(dest: str) -> None:
            nonlocal done
            with lock:
                done += 1
                cur = done
                ok_all.add(dest)
            if on_item:
                try:
                    on_item(cur, total, Path(dest).name)
                except Exception:
                    pass

        jobs = [{"url": f"{ASSET_BASE}/{it['hash'][:2]}/{it['hash']}",
                 "dest": root / it["hash"][:2] / it["hash"], "sha1": it["hash"], "size": it["size"]}
                for it in missing if not present(it)]
        # 大的先下：一批文件的完工时间由「最后一个大文件」决定，把大文件挪到队列头，
        # 小文件自然填进各线程的空档，尾部就不会剩下几个 17 MB 的 jar 慢慢拉。
        jobs.sort(key=lambda _j: -(_j.get("size") or 0))
        # 资源是几千个几十 KB 的小文件，瓶颈是「每个文件一次连接」的延迟，不是带宽：
        # 每个进程只开 2 条连接时实测每秒仅 3 个文件。这里按
        # 「进程数 × 每进程 8 线程」放开，小文件排队，连接数上去速度才起得来；
        # 进程额度跟另外两块平分，别让三块并发变成偷偷翻三倍。
        _ap = phase_pool(many=True)
        failed += download_jobs_multi(jobs, _asset_bytes, _asset_done,
                                      procs=_ap[0], threads_per=_ap[1])
        return recover()

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch, it): it for it in missing}
        for fu in as_completed(futs):
            item = futs.get(fu) or {}
            ok = False
            try:
                ok = fu.result()
            except Exception:
                ok = False
            with lock:
                if ok:
                    done += 1
                else:
                    failed += 1
                finished = done + failed
            if on_item:
                try:
                    on_item(done, total, str(item.get("name") or item.get("hash", "")[:8]))
                except Exception:
                    pass
            if finished % 200 == 0:
                log(f"[资源] {finished}/{total}…")
    return recover()


def version_is_isolated(mc_dir: Path, vid: str) -> bool:
    """版本隔离：显式设置优先，否则走自动探测。统一走 ml2.isolation。"""
    from ml2 import isolation
    return isolation.effective_isolated(mc_dir, vid)


def ensure_version_gamedir(mc_dir: Path, vid: str,
                           on_log: Callable[[str], None] | None = None) -> bool:
    """给加载器版本准备独立的游戏目录（版本隔离）。

    MC 只从游戏目录的 mods 读 Mod，所以隔离版本必须让 versions/<vid> 能当游戏目录用，
    否则装在版本目录里的 API Mod 永远不会被加载。
    """
    log = on_log or (lambda s: None)
    mc_dir = Path(mc_dir)
    vdir = mc_dir / "versions" / vid
    if not vdir.is_dir():
        return False
    if version_is_isolated(mc_dir, vid):
        return True
    for name in ("logs", "saves", "resourcepacks", "config"):
        (vdir / name).mkdir(parents=True, exist_ok=True)
    root_opt = mc_dir / "options.txt"
    if root_opt.exists() and not (vdir / "options.txt").exists():
        try:
            (vdir / "options.txt").write_bytes(root_opt.read_bytes())
        except Exception:
            (vdir / "options.txt").write_text("", encoding="utf-8")
    else:
        (vdir / "options.txt").touch(exist_ok=True)
    log(f"[隔离] {vid} 使用独立游戏目录（versions/{vid}）")
    return True


def mods_dir_for(mc_dir: Path, vid: str) -> Path:
    """该版本实际会被加载的 mods 目录。"""
    from ml2 import isolation
    return isolation.mods_dir_for(mc_dir, vid)


def maven_rel_path(name: str) -> str | None:
    """group:artifact:version[:classifier] → maven 相对路径。"""
    parts = (name or "").split(":")
    if len(parts) < 3:
        return None
    group, artifact, ver = parts[0], parts[1], parts[2]
    cls = parts[3] if len(parts) > 3 else ""
    fname = f"{artifact}-{ver}" + (f"-{cls}" if cls else "") + ".jar"
    return "/".join(group.split(".") + [artifact, ver, fname])


def install_profile_libraries(mc_dir: Path, profile: dict,
                              on_log: Callable[[str], None] | None = None) -> int:
    """下载 profile 里自带的库（Fabric/Quilt 的 maven 布局）。返回实际下载数。

    Fabric/Quilt 的 profile 只写 "name" + "url"，没有 Mojang 的 downloads.artifact，
    以前只落了 json 没下库，导致启动时 ClassNotFoundException: KnotClient。
    """
    log = on_log or (lambda s: None)
    libs = profile.get("libraries") or []
    jobs = []
    total = 0
    for lib in libs:
        rel = None
        url = None
        size = -1
        art = (lib.get("downloads") or {}).get("artifact")
        if art:
            rel, url = art.get("path"), art.get("url")
            size = art.get("size", -1)
        elif lib.get("url"):
            rel = maven_rel_path(lib.get("name", ""))
            if rel:
                url = lib["url"].rstrip("/") + "/" + rel
        if not rel or not url:
            continue
        total += 1
        dest = mc_dir / "libraries" / rel
        if dest.exists() and (size < 0 or dest.stat().st_size == size):
            continue
        jobs.append((rel, url, dest))

    got = [0]
    lock = threading.Lock()

    def fetch_lib(job):
        rel, url, dest = job
        try:
            _download(url, dest)
        except Exception as e:
            log(f"[警告] 库下载失败 {rel}: {e}")
            return
        with lock:
            got[0] += 1
            n = got[0]
        if n % 8 == 0:
            log(f"[安装] 加载器库 {total} 个，已下载 {n}")

    if jobs:
        with ThreadPoolExecutor(max_workers=min(_dl_threads(), len(jobs))) as ex:
            list(ex.map(fetch_lib, jobs))
    if total:
        log(f"[安装] 加载器库完成（{got[0]}/{total} 个需要下载）")
    return got[0]


# ------------------------------------------------------------------- Fabric
def fabric_loaders(game_version: str):
    return _get(f"{FABRIC_META}/versions/loader/{game_version}")


def latest_fabric_loader() -> str | None:
    try:
        data = _get(f"{FABRIC_META}/versions/loader")
        return data[0]["version"] if data else None
    except Exception:
        return None


def install_fabric(mc_dir: Path, game_version: str, loader_version: str | None = None,
                   on_log: Callable[[str], None] | None = None) -> str:
    """Create a <game>-Fabric_<loader> version by merging base + fabric profile."""
    log = on_log or (lambda s: None)
    loader_version = loader_version or latest_fabric_loader()
    if not loader_version:
        raise RuntimeError("无法获取 Fabric loader 版本")
    profile = _get(f"{FABRIC_META}/versions/loader/{game_version}/{loader_version}/profile/json")
    vid = f"{game_version}-Fabric_{loader_version}"
    vdir = mc_dir / "versions" / vid
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / f"{vid}.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    log(f"[Fabric] 已创建版本 {vid}")
    install_profile_libraries(mc_dir, profile, on_log=log)
    ensure_version_gamedir(mc_dir, vid, on_log=log)
    return vid


def async_call(fn, on_done, on_error=None, *args, **kwargs):
    def run():
        try:
            r = fn(*args, **kwargs)
            on_done(r)
        except Exception as e:  # pragma: no cover
            if on_error:
                on_error(e)
    threading.Thread(target=run, daemon=True).start()
