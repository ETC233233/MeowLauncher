"""Horizon (horizon-rust/horizon) 官方 Launch API 接入。

只用官方发布的可执行文件与 prepare/launch 接口：下载、账号、进度和实例仍由 MeowLauncher 负责。
"""
from __future__ import annotations

from contextlib import ExitStack, nullcontext
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from ml2.filelock import writer_lock

HORIZON_VERSION_LABEL = "Launch API 0.1.1"
HORIZON_MC_VERSION = "26.3"
HORIZON_JAVA_MAJOR = 25
TAG = "nightly"
ASSET_NAME = "horizon-windows-x64.zip"
# https://github.com/horizon-rust/horizon/blob/main/crates/horizon-release-sign/release-keys.txt
RELEASE_PUBLIC_KEYS = (
    "MU4oiIQcCxkZvbwSjjXs7SySCuM6ywRQ3nGaJYZG0gw=",
    "m++JJAsVOqwwVfOArWR4yvwctB7mxJbeapvFs2ZcUfw=",
)
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# ---------------------------------------------------------------- Ed25519 (RFC 8032) 校验
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = x * _I % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BY = 4 * pow(5, _P - 2, _P) % _P
_BX = _xrecover(_BY)
_B = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)


def _ed_add(P, Q):
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _P
    B = (P[1] + P[0]) * (Q[1] + Q[0]) % _P
    C = 2 * _D * P[3] * Q[3] % _P
    D = 2 * P[2] * Q[2] % _P
    E = B - A
    F = D - C
    G = D + C
    H = B + A
    return (E * F % _P, G * H % _P, F * G % _P, E * H % _P)


def _ed_mul(P, e: int):
    Q = (0, 1, 1, 0)
    R = P
    while e:
        if e & 1:
            Q = _ed_add(Q, R)
        R = _ed_add(R, R)
        e >>= 1
    return Q


def _ed_decode(raw: bytes):
    if len(raw) != 32:
        raise ValueError("ed25519 point length")
    v = int.from_bytes(raw, "little")
    y = v & ((1 << 255) - 1)
    sign = v >> 255
    if y >= _P:
        raise ValueError("ed25519 y out of range")
    x = _xrecover(y)
    if (x & 1) != sign:
        x = _P - x
    if (-x * x + y * y - 1 - _D * x * x * y * y) % _P != 0:
        raise ValueError("ed25519 point not on curve")
    return (x, y, 1, x * y % _P)


def verify_ed25519(public_key: bytes, message: bytes, signature: bytes) -> bool:
    try:
        if len(public_key) != 32 or len(signature) != 64:
            return False
        A = _ed_decode(public_key)
        R = _ed_decode(signature[:32])
        S = int.from_bytes(signature[32:], "little")
        if S >= _L:
            return False
        h = int.from_bytes(hashlib.sha512(signature[:32] + public_key + message).digest(), "little") % _L
        lhs = _ed_mul(_B, S)
        rhs = _ed_add(R, _ed_mul(A, h))
        return ((lhs[0] * rhs[2] - rhs[0] * lhs[2]) % _P == 0
                and (lhs[1] * rhs[2] - rhs[1] * lhs[2]) % _P == 0)
    except Exception:
        return False


def release_message(sums_bytes: bytes, tag: str = TAG) -> bytes:
    return ("horizon release " + tag + "\n").encode("utf-8") + sums_bytes


def verify_release_sums(sums_bytes: bytes, signature: bytes, tag: str = TAG) -> bool:
    msg = release_message(sums_bytes, tag)
    sig = signature
    if len(sig) != 64:
        try:
            sig = base64.b64decode(b"".join(signature.split()), validate=False)
        except Exception:
            return False
    for b64 in RELEASE_PUBLIC_KEYS:
        try:
            pub = base64.b64decode(b64)
        except Exception:
            continue
        if verify_ed25519(pub, msg, sig):
            return True
    return False


def parse_sums(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and len(parts[0]) == 64:
            out[parts[1].lstrip("*")] = parts[0].lower()
    return out


# ---------------------------------------------------------------- 路径与文件
def horizon_root() -> Path:
    env = os.environ.get("MEOW_HORIZON_DIR")
    if env:
        return Path(env)
    base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    return base / "MeowLauncher" / "horizon"


def _stream_sha256(stream) -> str:
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
    return h.hexdigest()


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return _stream_sha256(stream)


def _extract_zip(archive, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    # 发布包里有很长的测试文件名，Windows 普通路径可能超过 MAX_PATH。
    if os.name == "nt" and not str(root).startswith("\\\\"):
        root = Path("\\\\?\\" + str(root))
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if not parts:
                continue
            if name.startswith("/") or ".." in parts or ":" in parts[0]:
                raise RuntimeError("Horizon 安装包包含非法路径，已拒绝解压。")
            target = root.joinpath(*parts)
            if info.is_dir() or name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _find_tools(build_dir: Path) -> tuple[Path, Path]:
    tools = build_dir / "horizon-windows-x64"
    if (tools / "horizon-client.exe").is_file() and (tools / "horizon-prepare.exe").is_file():
        return tools / "horizon-client.exe", tools / "horizon-prepare.exe"
    hits = list(build_dir.rglob("horizon-client.exe"))
    if not hits:
        raise RuntimeError("Horizon 安装包中缺少 horizon-client.exe")
    tool_dir = hits[0].parent
    prep = tool_dir / "horizon-prepare.exe"
    if not prep.is_file():
        found = list(build_dir.rglob("horizon-prepare.exe"))
        if not found:
            raise RuntimeError("Horizon 安装包中缺少 horizon-prepare.exe")
        prep = found[0]
    return tool_dir / "horizon-client.exe", prep


def _run_json(exe: Path, timeout: int = 40) -> dict:
    try:
        r = subprocess.run([str(exe), "--launch-api"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=_CREATE_NO_WINDOW)
    except Exception as exc:
        raise RuntimeError(f"无法运行 {exe.name}：{exc}") from exc
    if r.returncode != 0:
        raise RuntimeError(f"{exe.name} --launch-api 失败（退出码 {r.returncode}）：{(r.stderr or r.stdout or '').strip()[:300]}")
    text = (r.stdout or "").strip()
    try:
        return json.loads(text)
    except Exception as exc:
        raise RuntimeError(f"{exe.name} --launch-api 输出不是有效 JSON。") from exc


def verified_asset_sha256(sums_bytes: bytes, signature: bytes) -> str:
    if not verify_release_sums(sums_bytes, signature):
        raise RuntimeError("Horizon 发布清单 Ed25519 签名校验失败。")
    expected = parse_sums(sums_bytes.decode("utf-8", "replace")).get(ASSET_NAME, "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise RuntimeError("Horizon 发布清单缺少有效的 Windows 构建。")
    return expected


def _probe_staged_build(stage, key, expected):
    client, prepare = _find_tools(stage)
    hashes = {"client": _sha256_file(client), "prepare": _sha256_file(prepare)}
    cinfo, pinfo = _run_json(client), _run_json(prepare)
    if any(not isinstance(info, dict) or info.get("minecraft") != HORIZON_MC_VERSION
           or info.get("launch_api") != "0.1.1" for info in (cinfo, pinfo)):
        raise RuntimeError(f"Horizon 构建与 Minecraft {HORIZON_MC_VERSION} 或 {HORIZON_VERSION_LABEL} 不兼容。")
    meta = {
        "buildKey": key,
        "tag": TAG,
        "assetSha256": expected,
        "toolSha256": hashes,
        "horizon": str(cinfo.get("horizon") or ""),
        "horizonPrepare": str(pinfo.get("horizon") or ""),
        "launchApi": cinfo["launch_api"],
        "minecraft": cinfo["minecraft"],
        "javaMajor": int(pinfo.get("java_major") or HORIZON_JAVA_MAJOR),
        "installedAt": int(time.time() * 1000),
    }
    (stage / "build.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _tools_match_archive(cached, archive):
    # Do not use the mutable extracted cache as the source of truth on reinstall.
    with zipfile.ZipFile(archive) as zf:
        for field in ("client", "prepare"):
            name = Path(cached[field]).relative_to(cached["buildDir"]).as_posix()
            try:
                with zf.open(name) as member:
                    if _stream_sha256(member) != cached["toolSha256"][field]:
                        return False
            except KeyError:
                return False
    return True


def release_cache_lock(release: Path):
    # External local packages are read-only inputs. Only coordinate the managed cache.
    if release.resolve() == (horizon_root() / "release").resolve():
        return writer_lock(release / ".meow-publish.lock", timeout=240)
    return nullcontext()


def install_build(zip_path: Path, on_log=None, *, pinned_key=None) -> dict:
    """Install only from a verified local package; never swap to a new nightly on repair."""
    log = on_log or (lambda s: None)
    release = zip_path.parent
    with ExitStack() as build_transaction:
        # A publisher may replace a whole release. Read its manifest and zip as one
        # generation; close the archive and drop this lock before launching native probes.
        with release_cache_lock(release), zip_path.open("rb") as archive:
            expected = verified_asset_sha256((release / "SHA256SUMS").read_bytes(),
                                             (release / "SHA256SUMS.sig").read_bytes())
            key = f"{TAG}-{expected[:12]}"
            if pinned_key is not None and pinned_key != key:
                raise RuntimeError("本地发布包不是该实例固定的 Horizon 构建，不能用于修复。")
            build_dir = horizon_root() / "builds" / key
            build_dir.parent.mkdir(parents=True, exist_ok=True)
            previous = build_dir.with_suffix(".previous")
            build_transaction.enter_context(writer_lock(build_dir.with_suffix(".lock"), timeout=240))
            if _stream_sha256(archive) != expected:
                raise RuntimeError("Horizon 安装包 SHA-256 与签名清单不一致。")
            if not build_dir.exists() and previous.exists():
                os.replace(previous, build_dir)
            try:
                cached = _read_build(build_dir, key)
                if (cached.get("assetSha256") == expected and cached.get("toolSha256")
                        and _tools_match_archive(cached, archive)):
                    log("复用本地 Horizon 构建。")
                    return cached
            except (OSError, ValueError, RuntimeError):
                pass
            stage = Path(build_transaction.enter_context(tempfile.TemporaryDirectory(
                prefix=".stage-", dir=build_dir.parent)))
            _extract_zip(archive, stage)

        _probe_staged_build(stage, key, expected)
        if previous.exists():
            shutil.rmtree(previous)
        if build_dir.exists():
            os.replace(build_dir, previous)
        try:
            os.replace(stage, build_dir)
        except OSError:
            if previous.exists():
                os.replace(previous, build_dir)
            raise
        if previous.exists():
            shutil.rmtree(previous, ignore_errors=True)
        return _read_build(build_dir, key)


def locate_build(build_key: str) -> dict:
    if not re.fullmatch(r"nightly-[0-9a-f]{12}", build_key):
        raise RuntimeError("Horizon 实例的构建标识无效。")
    build_dir = horizon_root() / "builds" / build_key
    if not build_dir.exists() and build_dir.with_suffix(".previous").exists():
        # Finish rollback if a repairing process exited in the publication window.
        with writer_lock(build_dir.with_suffix(".lock"), timeout=240):
            previous = build_dir.with_suffix(".previous")
            if not build_dir.exists() and previous.exists():
                os.replace(previous, build_dir)
    return _read_build(build_dir, build_key)


def _read_build(build_dir, build_key):
    build_json = build_dir / "build.json"
    if not build_json.is_file():
        raise RuntimeError("Horizon 运行时缺失，请重新安装该实例。")
    meta = json.loads(build_json.read_text(encoding="utf-8"))
    if (not isinstance(meta, dict) or meta.get("buildKey") != build_key or meta.get("minecraft") != HORIZON_MC_VERSION
            or meta.get("launchApi") != "0.1.1"):
        raise RuntimeError("Horizon 构建配置不兼容，请重新安装。")
    client, prepare = _find_tools(build_dir)
    # Legacy installs did not record tool hashes. Preserve their pinned offline
    # launches; installing the original verified package again upgrades the metadata.
    if "toolSha256" in meta:
        hashes = meta["toolSha256"]
        if not isinstance(hashes, dict) or any(
                hashes.get(field) != _sha256_file(path) for field, path in (("client", client), ("prepare", prepare))):
            raise RuntimeError("Horizon 运行时文件已损坏，请修复该实例。")
    meta["buildDir"] = str(build_dir)
    meta["client"] = str(client)
    meta["prepare"] = str(prepare)
    return meta


def resources_dir(build_key: str) -> Path:
    if not re.fullmatch(r"nightly-[0-9a-f]{12}", build_key):
        raise RuntimeError("Horizon 实例的构建标识无效。")
    return horizon_root() / "resources" / build_key


def find_java_home(major: int = HORIZON_JAVA_MAJOR) -> Path:
    try:
        from . import java as _java

        paths = _java.find_java_any(int(major))
    except Exception:
        paths = []
    for exe in paths:
        p = Path(exe)
        home = p.parent.parent if p.parent.name.lower() == "bin" else p.parent
        if home.is_dir():
            return home
    raise RuntimeError(f"Horizon 需要 Java {major} 进行资源准备。请先安装 Java {major} 后重试。")


def check(prepared: Path, prepare_exe: Path | str, timeout: int = 120) -> tuple[bool, str]:
    if not Path(prepared).is_dir():
        return False, "资源目录不存在"
    try:
        r = subprocess.run([str(prepare_exe), "--check", "--output", str(prepared)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=_CREATE_NO_WINDOW)
    except Exception as exc:
        return False, str(exc)
    msg = (r.stdout or r.stderr or "").strip()
    return r.returncode == 0, msg


def prepare(build: dict, mc: Path, manifest: Path, server_jar: Path, on_log=None, on_progress=None) -> dict:
    """调用官方 horizon-prepare 生成并校验启动资源（按构建共享，多实例复用）。"""
    key = str(build["buildKey"])
    out_dir = resources_dir(key)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    # Different instances of the same nightly share one --output directory.
    # Recheck inside the writer lock before the native preparer starts.
    with writer_lock(out_dir.with_suffix(".lock"), timeout=600):
        return _prepare_locked(build, mc, manifest, server_jar, on_log, on_progress, out_dir)


def _prepare_locked(build, mc, manifest, server_jar, on_log, on_progress, out_dir):
    log = on_log or (lambda s: None)
    prep_exe = Path(build["prepare"])
    key = build["buildKey"]
    ok, msg = check(out_dir, prep_exe)
    if ok:
        log("Horizon 资源已就绪，直接复用。")
        if on_progress:
            on_progress(1.0)
        return {"prepared": str(out_dir), "buildKey": key, "reused": True}
    out_dir.mkdir(parents=True, exist_ok=True)
    java_home = find_java_home(int(build.get("javaMajor") or HORIZON_JAVA_MAJOR))
    if not manifest.is_file():
        raise RuntimeError("缺少原版版本清单，请重试安装。")
    if not server_jar.is_file():
        raise RuntimeError("缺少服务端文件，请重试安装。")
    cmd = [str(prep_exe), "--prepare", "--server-jar", str(server_jar), "--minecraft-dir", str(mc),
           "--version-json", str(manifest), "--java-home", str(java_home),
           "--output", str(out_dir), "--complete", "--progress", "json"]
    log("正在准备 Horizon 资源（首次需要一些时间）…")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", bufsize=1, creationflags=_CREATE_NO_WINDOW)
    err_lines: list[str] = []
    last_err = [""]
    last_msg = [0.0]

    def _read_err() -> None:
        try:
            for line in proc.stderr:
                line = (line or "").rstrip()
                if line:
                    err_lines.append(line)
                    if len(err_lines) > 80:
                        del err_lines[:-80]
        except Exception:
            pass

    th = threading.Thread(target=_read_err, daemon=True)
    th.start()
    try:
        for line in proc.stdout:
            line = (line or "").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                log(line[:200])
                continue
            if not isinstance(msg, dict):
                continue
            if "error" in msg:
                last_err[0] = str(msg.get("error") or "")
            if "message" in msg:
                text = str(msg.get("message") or "").strip()
                now = time.time()
                if text and now - last_msg[0] > 1.5:
                    last_msg[0] = now
                    log(text[:200])
            if "fraction" in msg and on_progress:
                try:
                    on_progress(max(0.0, min(1.0, float(msg.get("fraction") or 0.0))))
                except Exception:
                    pass
        code = proc.wait()
    finally:
        th.join(timeout=3)
    if code != 0:
        detail = last_err[0] or ("\n".join(err_lines[-5:]) if err_lines else "")
        raise RuntimeError(f"Horizon 资源准备失败（退出码 {code}）" + (f"：{detail}" if detail else ""))
    ok, msg = check(out_dir, prep_exe)
    if not ok:
        raise RuntimeError("Horizon 资源准备后校验未通过：" + (msg[:300] or "未知原因"))
    if on_progress:
        on_progress(1.0)
    return {"prepared": str(out_dir), "buildKey": key, "reused": False}


def write_instance(mc: Path, result_id: str, build: dict) -> Path:
    vdir = Path(mc) / "versions" / result_id
    vdir.mkdir(parents=True, exist_ok=True)
    profile = {
        "id": result_id,
        "inheritsFrom": HORIZON_MC_VERSION,
        "type": "release",
        "meowLoader": "horizon",
        "horizon": {
            "buildKey": build["buildKey"],
            "launchApi": build.get("launchApi") or HORIZON_VERSION_LABEL,
            "build": build.get("horizon") or "",
        },
    }
    target = vdir / f"{result_id}.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


def instance_build_key(version) -> str:
    raw = getattr(version, "raw", {}) or {}
    info = raw.get("horizon") if isinstance(raw, dict) else None
    key = str(info.get("buildKey") or "") if isinstance(info, dict) else ""
    if not re.fullmatch(r"nightly-[0-9a-f]{12}", key):
        raise RuntimeError("Horizon 实例配置的 buildKey 无效，请重新安装。")
    return key


def instance_build(version) -> dict:
    """Resolve the pinned build only. A new nightly may use different prepared assets."""
    return locate_build(instance_build_key(version))


def cached_package_for(version) -> Path | None:
    """A matching local signed manifest is a repair candidate, not proof of archive health."""
    release = horizon_root() / "release"
    package = release / ASSET_NAME
    if not release.is_dir():
        return None
    try:
        with release_cache_lock(release):
            if not package.is_file():
                return None
            digest = verified_asset_sha256((release / "SHA256SUMS").read_bytes(),
                                           (release / "SHA256SUMS.sig").read_bytes())
            if f"{TAG}-{digest[:12]}" == instance_build_key(version):
                return package
    except (ValueError, RuntimeError, OSError):
        pass
    return None


def launch(vid: str, mc: Path, version, acc: dict, *, on_ready=None) -> dict:
    """用官方 Launch API 启动已安装实例；session 仅通过 stdin 传入，不落盘、不进命令行。"""
    build = instance_build(version)
    key = build["buildKey"]
    prepared = resources_dir(key)
    ok, msg = check(prepared, build["prepare"])
    if not ok:
        raise RuntimeError("Horizon 资源不完整：" + (msg[:240] or "请重新安装该实例。"))
    if not acc or not acc.get("access_token") or not acc.get("uuid"):
        raise RuntimeError("Horizon 需要已登录的正版 Microsoft 账户。")
    if on_ready:
        on_ready()
    vdir = Path(version.dir)
    logs = vdir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / "horizon-launch.log"
    cmd = [build["client"], "--resources", str(prepared), "--game-dir", str(vdir), "--home", str(vdir),
           "--width", "1280", "--height", "720", "--session-stdin"]
    session = {"name": str(acc.get("name") or "Player"), "uuid": str(acc.get("uuid") or ""),
               "access_token": str(acc.get("access_token") or ""), "user_type": "msa"}
    if acc.get("xuid"):
        session["xuid"] = str(acc["xuid"])
    logf = open(log_path, "ab")
    try:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        logf.write(f"[MeowLauncher] {stamp} Horizon Launch API 启动 {vid}\n".encode("utf-8"))
        logf.flush()
        proc = subprocess.Popen(cmd, cwd=build["buildDir"], stdin=subprocess.PIPE, stdout=logf,
                                stderr=subprocess.STDOUT, creationflags=_CREATE_NO_WINDOW)
        try:
            proc.stdin.write((json.dumps(session, ensure_ascii=False) + "\n").encode("utf-8"))
            proc.stdin.flush()
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
    except Exception as exc:
        logf.close()
        raise RuntimeError(f"启动 Horizon 失败：{exc}") from exc
    logf.close()
    return {"pid": int(proc.pid), "log_path": str(log_path), "buildKey": key}
