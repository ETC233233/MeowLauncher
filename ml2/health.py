"""Collect missing or damaged files using the same selection rules as launch."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from ml2.integrity import valid_file, safe_child


def _asset_gap(job):
    # 对象路径由已验证的 SHA-1 唯一确定。一次打开完成内容校验，避免逐个解析真实路径。
    name, path, h, size = job
    try:
        with path.open("rb") as stream:
            digest = hashlib.sha1()
            length = 0
            for block in iter(lambda: stream.read(256 * 1024), b""):
                digest.update(block)
                length += len(block)
        if (not size or length == size) and digest.hexdigest() == h.lower():
            return None
    except OSError:
        pass
    return dict(kind="asset", name=name, path=str(path), sha1=h, size=size,
                url=f"https://resources.download.minecraft.net/{h[:2]}/{h}")


def version_gaps(ver):
    gaps = []
    checked = set()
    def check(kind, name, path, metadata):
        key = str(path.resolve())
        if key in checked: return
        checked.add(key)
        if not valid_file(path, str(metadata.get("sha1") or ""), int(metadata.get("size") or 0)):
            gaps.append(dict(kind=kind, name=name, path=str(path), url=str(metadata.get("url") or ""),
                             sha1=str(metadata.get("sha1") or ""), size=int(metadata.get("size") or 0)))
    client = ver.mc / "versions" / ver.base_version / (ver.base_version + ".jar")
    if not client.is_file() and (ver.dir / (ver.id + ".jar")).is_file():
        client = ver.dir / (ver.id + ".jar")
    check("client", client.name, client, (ver.data.get("downloads") or {}).get("client") or {})
    for lib, art, path, native in ver.selected_libraries():
        check("library", str(lib.get("name") or path.name), path, art)
    index = ver.data.get("assetIndex") or {}
    index_id = str(index.get("id") or ver.data.get("assets") or "")
    if index_id:
        path = safe_child(ver.mc / "assets" / "indexes", index_id + ".json")
        before = len(gaps)
        check("asset-index", index_id, path, index)
        if len(gaps) == before:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                objects = data["objects"]
                if not isinstance(objects, dict):
                    raise ValueError("资源索引 objects 类型无效")
                jobs = {}
                base = ver.mc / "assets" / "objects"
                for name, info in objects.items():
                    h = str(info["hash"])
                    if len(h) != 40 or any(c not in "0123456789abcdef" for c in h.lower()):
                        raise ValueError("资源哈希无效")
                    if h not in jobs:
                        jobs[h] = (name, base / h[:2] / h, h, int(info.get("size") or 0))
                with ThreadPoolExecutor(max_workers=4) as pool:
                    gaps.extend(gap for gap in pool.map(_asset_gap, jobs.values()) if gap)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                gaps.append(dict(kind="asset-index", name=index_id, path=str(path), url=str(index.get("url") or ""),
                                 sha1=str(index.get("sha1") or ""), size=int(index.get("size") or 0)))
    return {"version": ver, "gaps": gaps}
