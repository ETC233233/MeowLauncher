#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ml2.net 下载引擎自测：本地起一个 HTTP/1.1 服务（不联网），验证
   keep-alive 复用、失效连接自动重试、Range 分段并发、服务器不认 Range 时退回单连接、
   重定向、404 / 半截响应不留文件、.part 清理、线程数设置读取。

用法（在 mclauncher/ 下）：python tools/dl_selftest.py
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ml2 import net  # noqa: E402

failed = 0


def T(name: str, ok: bool, info: str = "") -> None:
    global failed
    print(("PASS " if ok else "FAIL ") + name + (" | " + info if info else ""))
    if not ok:
        failed += 1


BIG = os.urandom(20 * 1024 * 1024)                  # 20 MB，超过分段阈值
SMALL = [os.urandom(2000 + i) for i in range(40)]
stats = {"conns": 0, "reqs": 0, "ranges": 0, "interrupted": 0}
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        with lock:
            stats["conns"] += 1

    def log_message(self, *a):  # 安静
        pass

    def _send(self, code, body, extra=None):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            # 分段探测后，客户端可以主动关闭单连接响应。
            pass

    def handle(self):
        try:
            super().handle()
        except ConnectionError:
            # On Windows aborted range requests may also reset the next header read.
            pass

    def do_GET(self):
        with lock:
            stats["reqs"] += 1
        p = self.path
        if p.startswith("/small/"):
            self._send(200, SMALL[int(p.split("/")[-1])])
        elif p in {"/big", "/big-retry", "/big-broken"}:
            rng = self.headers.get("Range")
            if rng:
                with lock:
                    stats["ranges"] += 1
                a, b = rng.split("=")[1].split("-")
                a, b = int(a), int(b)
                with lock:
                    interrupt = a == 0 and (p == "/big-broken" or (p == "/big-retry" and stats["interrupted"] == 0))
                    if interrupt:
                        stats["interrupted"] += 1
                content_range = f"bytes {a}-{b}/{len(BIG)}"
                if interrupt:
                    self.send_response(206)
                    self.send_header("Content-Length", str(b - a + 1))
                    self.send_header("Content-Range", content_range)
                    self.end_headers()
                    self.wfile.write(BIG[a:a + (b - a + 1) // 2])
                    self.close_connection = True
                else:
                    self._send(206, BIG[a:b + 1], {"Content-Range": content_range, "Accept-Ranges": "bytes"})
            else:
                self._send(200, BIG, {"Accept-Ranges": "bytes"})
        elif p == "/big-norange":
            self._send(200, BIG)                    # 不认 Range：永远回整个文件
        elif p == "/redir":
            self._send(302, b"", {"Location": "/small/3"})
        elif p == "/404":
            self._send(404, b"not found")
        elif p == "/short":
            self.send_response(200)
            self.send_header("Content-Length", "100000")
            self.end_headers()
            self.wfile.write(b"x" * 10)             # 声称 100000 字节，只发 10 字节就断
            self.close_connection = True
        elif p == "/idle-close":
            self._send(200, SMALL[5])
            self.close_connection = True            # 响应没带 Connection: close，却把连接关了（服务器空闲超时的样子）
        else:
            self._send(404, b"?")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
srv.daemon_threads = True
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{port}"
# All test URLs belong to this loopback fixture. Exercise the direct connection
# pool in this process and its dlworker subprocesses, even with a system proxy.
os.environ["MEOW_PROXY_MODE"] = "direct"
workspace = tempfile.TemporaryDirectory(prefix="dl-selftest-")
tmp = Path(workspace.name)

# 1) 单线程连下 30 个小文件：应该复用同一条连接
stats.update(conns=0, reqs=0)
ok = True
for i in range(30):
    d = net._download(f"{base}/small/{i}", tmp / "s" / f"{i}.bin")
    ok = ok and d.read_bytes() == SMALL[i]
T("30 small files downloaded intact", ok)
T("keep-alive: 30 requests reused one connection", stats["conns"] == 1, f"connections={stats['conns']} requests={stats['reqs']}")

# 2) 并发：8 个线程各下 5 个：连接数不超过线程数（不是每个文件一条）
stats.update(conns=0, reqs=0)
from concurrent.futures import ThreadPoolExecutor
def grab(i):
    return net._download(f"{base}/small/{i}", tmp / "p" / f"{i}.bin").read_bytes() == SMALL[i]
with ThreadPoolExecutor(8) as ex:
    res = list(ex.map(grab, range(40)))
T("40 small files with 8 threads intact", all(res))
T("8 threads used at most 8 connections for 40 files", stats["conns"] <= 8, f"connections={stats['conns']}")

# 3) 服务器悄悄关了空闲连接：下一次复用失败，要自动换新连接重试
net._download(f"{base}/idle-close", tmp / "idle1.bin")
d = net._download(f"{base}/small/7", tmp / "idle2.bin")
T("stale pooled connection is retried transparently", d.read_bytes() == SMALL[7])

# 4) 重定向
d = net._download(f"{base}/redir", tmp / "redir.bin")
T("redirect followed", d.read_bytes() == SMALL[3])

# 5) 404：抛错，不留文件，也不留 .part
dest = tmp / "e" / "missing.bin"
try:
    net._download(f"{base}/404", dest)
    raised = False
except Exception as e:
    raised = "404" in str(e)
T("404 raises, no file and no .part left", raised and not dest.exists() and not dest.with_name(dest.name + ".part").exists())

# 6) 半截响应：抛错，不留文件
dest = tmp / "e" / "short.bin"
try:
    net._download(f"{base}/short", dest)
    raised = False
except Exception:
    raised = True
T("truncated response raises, no half file left", raised and not dest.exists() and not dest.with_name(dest.name + ".part").exists())

# 摘要校验失败时，即使大小匹配也不能覆盖已有文件。
dest = tmp / "hash.bin"
dest.write_bytes(b"existing")
try:
    net._download(f"{base}/small/1", dest, sha256="0" * 64, size=len(SMALL[1]))
    raised = False
except RuntimeError:
    raised = True
T("bad SHA-256 preserves destination and clears partial file",
  raised and dest.read_bytes() == b"existing" and not dest.with_name(dest.name + ".part").exists())
net._download(f"{base}/small/1", dest, sha256=hashlib.sha256(SMALL[1]).hexdigest())
T("valid SHA-256 replaces the old file", dest.read_bytes() == SMALL[1])

# 7) 大文件按块下载，下载线程复用连接。
stats.update(conns=0, reqs=0, ranges=0)
seen = []
dest = tmp / "big.bin"
t = time.time()
with patch.object(net, "_dl_threads", return_value=16):
    net._download(f"{base}/big", dest, on_progress=lambda a, b: seen.append((a, b)), size=len(BIG))
T("20 MiB by 512 KiB blocks is byte-identical", dest.read_bytes() == BIG, f"{time.time() - t:.2f}s")
T("40 Range requests reuse up to 16 connections", stats["ranges"] == 40 and 1 <= stats["conns"] <= 16,
  f"ranges={stats['ranges']} connections={stats['conns']}")
T("progress reached 100%", bool(seen) and seen[-1] == (len(BIG), len(BIG)))
T("no .part left after success", not dest.with_name(dest.name + ".part").exists())

# 8) 不支持 Range、单块失败重试、失败后回镜像。
dest = tmp / "big2.bin"
net._download(f"{base}/big-norange", dest, size=len(BIG))
T("server ignoring Range falls back to single stream, identical", dest.read_bytes() == BIG)

stats.update(interrupted=0)
seen = []
dest = tmp / "big-retry.bin"
net._download(f"{base}/big-retry", dest, on_progress=lambda a, b: seen.append(a), size=len(BIG))
T("a truncated block retries without double-counting progress",
  stats["interrupted"] == 1 and dest.read_bytes() == BIG and seen == sorted(seen) and seen[-1] == len(BIG))

stats.update(interrupted=0)
dest = tmp / "big-fail.bin"
dest.write_bytes(b"existing file")
try:
    net._download(f"{base}/big-broken", dest, size=len(BIG))
    raised = False
except RuntimeError:
    raised = True
T("persistent block failure reports error and preserves destination",
  raised and stats["interrupted"] == 2 and dest.read_bytes() == b"existing file"
  and not dest.with_name(dest.name + ".part").exists())

stats.update(interrupted=0)
dest = tmp / "big-mirror.bin"
with (patch.dict(net._SRC_PREF, {"meta": "official"}),
      patch.object(net, "_probe_rate_cached", return_value=1.0),
      patch.object(net, "_mirrored", return_value=f"{base}/big")):
    net._download(f"{base}/big-broken", dest, size=len(BIG), force_segments=True)
T("official source retries before the installer falls back to mirror",
  stats["interrupted"] == 2 and dest.read_bytes() == BIG)

# 9) 线程数设置：读得到、夹在 1~32
n = net._dl_threads()
T("download threads setting readable and within 1..32", 1 <= n <= 32, f"threads={n}")

# 10) 库并发下载：install_vanilla 用的并发逻辑——直接用 ensure 式并发验证不丢文件
import json
mc = tmp / "mc"
libs = [{"downloads": {"artifact": {"path": f"lib/{i}.jar", "url": f"{base}/small/{i}", "size": len(SMALL[i])}}} for i in range(25)]
vj = {"id": "t", "libraries": libs}
prog = []
net.install_vanilla(mc, vj, on_progress=lambda ph, d, t: prog.append((ph, d, t)))
ok = all((mc / "libraries" / "lib" / f"{i}.jar").read_bytes() == SMALL[i] for i in range(25))
T("install_vanilla downloads 25 libraries in parallel, all intact", ok)
T("library progress ends at total", any(p == ("libraries", 25, 25) for p in prog), str(prog[-3:]))

# 下载子进程的清理逻辑也应只操作 .part，不得删除之前的目标文件。
target = tmp / "worker" / "旧文件.jar"
target.parent.mkdir()
target.write_bytes(b"previous version")
events = []
completed = []
errors = []
job = dict(url=f"{base}/small/3", dest=target, size=len(SMALL[3]), sha1="0" * 40)
with patch.dict(os.environ, PYTHONIOENCODING="ascii"):
    failed_jobs = net.download_jobs_multi([job], events.append, completed.append,
                                          procs=1, on_fail=lambda path, err: errors.append(path))
T("failed worker preserves existing file and reports the correct path",
  failed_jobs == 1 and not completed and errors == [str(target)] and target.is_file()
  and target.read_bytes() == b"previous version" and not target.with_name(target.name + ".part").exists())
job["sha1"] = hashlib.sha1(SMALL[3]).hexdigest().upper()
with patch.dict(os.environ, PYTHONIOENCODING="ascii"):
    failed_jobs = net.download_jobs_multi([job], events.append, completed.append, procs=1)
T("worker publishes a verified replacement exactly once",
  failed_jobs == 0 and completed == [str(target)] and target.read_bytes() == SMALL[3])

srv.shutdown()
srv.server_close()
workspace.cleanup()
print("ALL PASS" if failed == 0 else f"{failed} FAILED")
sys.exit(0 if failed == 0 else 1)
