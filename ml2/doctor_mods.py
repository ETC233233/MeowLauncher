"""Read-only client Mod checks. Never import, extract or execute archive contents."""
from __future__ import annotations

import io
import json
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib
except ImportError:  # Source builds using Python < 3.11
    tomllib = None


@dataclass
class Manifest:
    loader: str
    ids: dict[str, str] = field(default_factory=dict)
    aliases: set[str] = field(default_factory=set)
    requires: dict[str, str] = field(default_factory=dict)
    nested: list[str] = field(default_factory=list)
    server_only: bool = False


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value):
        raise ValueError("Invalid Mod ID")
    return value


def _read(z, name, limit=1024 * 1024):
    if z.getinfo(name).file_size > limit:
        raise ValueError("Entry too large")
    with z.open(name) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Entry too large")
    return data


def _fabric(data):
    m = Manifest("Fabric", {_id(data["id"]): str(data.get("version", ""))})
    m.server_only = data.get("environment") == "server"
    m.aliases.update(_id(x) for x in data.get("provides", []))
    m.nested = [x["file"] for x in data.get("jars", [])]
    for key, spec in data.get("depends", {}).items():
        m.requires[_id(key)] = " || ".join(spec) if isinstance(spec, list) else str(spec)
    return m


def _quilt(data):
    q = data["quilt_loader"]
    m = Manifest("Quilt", {_id(q["id"]): str(q.get("version", ""))})
    m.server_only = data.get("minecraft", {}).get("environment") == "dedicated_server"
    for alias in q.get("provides", []):
        m.aliases.add(_id(alias["id"] if isinstance(alias, dict) else alias))
    m.nested = q.get("jars", [])
    for dep in q.get("depends", []):
        if isinstance(dep, str):
            m.requires[_id(dep)] = "*"
        elif isinstance(dep, dict) and not (dep.get("optional") or dep.get("unless")):
            spec = dep.get("versions", "*")
            m.requires[_id(dep["id"])] = spec if isinstance(spec, str) else "*"
        # Arrays represent alternatives, not a list of mandatory dependencies.
    return m


def _forge(data, loader):
    m = Manifest(loader)
    for mod in data["mods"]:
        key = _id(mod["modId"])
        m.ids[key] = str(mod.get("version", ""))
        for dep in data.get("dependencies", {}).get(key, []):
            if str(dep.get("side", "BOTH")).upper() == "SERVER":
                continue
            if dep.get("type") == "required" or dep.get("mandatory") is True:
                m.requires[_id(dep["modId"])] = str(dep.get("versionRange", ""))
    if not m.ids:
        raise ValueError("Empty mods table")
    return m


_FORMATS = {"Fabric": "fabric.mod.json", "Quilt": "quilt.mod.json",
            "NeoForge": "META-INF/neoforge.mods.toml", "Forge": "META-INF/mods.toml"}


def _manifest(z, loader):
    # Universal JARs may carry several descriptors. Prefer the active loader's.
    order = [loader]
    if loader == "Quilt":
        order.append("Fabric")
    if loader == "NeoForge":
        order.append("Forge")
    for kind in [*order, *_FORMATS]:
        name = _FORMATS.get(kind)
        if name not in z.NameToInfo:
            continue
        raw = _read(z, name).decode("utf-8-sig")
        if kind == "Fabric":
            return _fabric(json.loads(raw))
        if kind == "Quilt":
            return _quilt(json.loads(raw))
        if tomllib is None:
            raise ValueError("TOML unavailable")
        m = _forge(tomllib.loads(raw), kind)
        jarjar = "META-INF/jarjar/metadata.json"
        if jarjar in z.NameToInfo:
            m.nested = [x["path"] for x in json.loads(_read(z, jarjar))["jars"]]
        return m
    return None


def _compatible(kind, loader):
    # Older NeoForge also uses mods.toml. Compatibility bridges can exist.
    return (loader not in _FORMATS or kind == loader or
            (kind, loader) in {("Fabric", "Quilt"), ("Forge", "NeoForge")})


def _bundled(z, manifest, loader, budget, depth=0):
    """Only declared nested libraries count as providers, never as duplicate top-level mods."""
    providers = set()
    for name in manifest.nested:
        size = z.getinfo(name).file_size
        if depth >= 3 or size > budget[0] or not budget[1]:
            raise ValueError("Nested JAR scan limit")
        budget[0] -= size
        budget[1] -= 1
        with zipfile.ZipFile(io.BytesIO(_read(z, name, size))) as nested:
            inner = _manifest(nested, loader)
            if inner and not inner.server_only and _compatible(inner.loader, loader):
                providers.update(inner.ids)
                providers.update(inner.aliases)
                providers.update(_bundled(nested, inner, loader, budget, depth + 1))
    return providers


def _numeric(version):
    if re.fullmatch(r"\d{1,9}(?:\.\d{1,9}){0,3}", version):
        parts = tuple(map(int, version.split(".")))
        return parts + (0,) * (4 - len(parts))
    return None


def _matches(version, spec, forge):
    """True / False / unknown. Do not guess for snapshots or unsupported predicates."""
    actual = _numeric(version)
    if actual is None:
        return None
    if forge:
        # A bare Maven version is a recommendation, not an exact requirement.
        match = re.fullmatch(r"([\[(])([\d.]*),([\d.]*)([\])])", spec.replace(" ", ""))
        if not match:
            return None
        left, lo, hi, right = match.groups()
        if lo and _numeric(lo) is None or hi and _numeric(hi) is None:
            return None
        return ((not lo or (actual >= _numeric(lo) if left == "[" else actual > _numeric(lo)))
                and (not hi or (actual <= _numeric(hi) if right == "]" else actual < _numeric(hi))))
    if not spec.strip():
        return None
    for clause in spec.split("||"):
        if not clause.strip():
            return None
        valid = True
        for term in clause.split():
            if term == "*":
                continue
            match = re.fullmatch(r"(>=|<=|>|<|=)?([\d.]+)", term)
            if not match or (expected := _numeric(match[2])) is None:
                return None
            valid &= {">=": actual >= expected, "<=": actual <= expected,
                      ">": actual > expected, "<": actual < expected}.get(match[1], actual == expected)
        if valid:
            return True
    return False


def _label(value):
    return " ".join(value.split())[:120]


def check_mods(folder: Path, loader: str, minecraft: str, loader_version: str, add):
    loader = loader.split("+")[0]
    active = []
    disabled = {}
    providers = defaultdict(list)
    bundled = set()
    enabled = skipped = 0
    try:
        files = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
    except FileNotFoundError:
        return 0, 0
    except OSError:
        add("mods_unreadable", "无法读取 mods 目录", "检查文件夹权限后重试。")
        return 0, 0

    for path in files:
        low = path.name.lower()
        if not low.endswith((".jar", ".jar.disabled", ".jar.off")) or not path.is_file():
            continue
        name = _label(path.name)
        on = low.endswith(".jar")
        enabled += int(on)
        try:
            with zipfile.ZipFile(path) as z:
                m = _manifest(z, loader)
                if not m:
                    skipped += int(on)
                    continue
                if m.server_only:
                    continue
                if not _compatible(m.loader, loader):
                    if on:
                        add("loader_mismatch", f"{name} 声明使用 {m.loader}",
                            f"当前为 {loader}，请确认已安装兼容桥或改用对应版本。")
                    continue
                if not on:
                    for key in m.ids.keys() | m.aliases:
                        disabled[key] = name
                    continue
                active.append((name, m))
                for key, version in m.ids.items():
                    providers[key].append((name, version))
                bundled.update(m.aliases)
                if m.nested:
                    bundled.update(_bundled(z, m, loader, [32 * 1024 * 1024, 128]))
        except Exception:
            # One unreadable descriptor or nested archive must not abort the pack.
            if on:
                skipped += 1
                add("unreadable_mod", f"未能完整读取 {name}",
                    "检查 JAR 和内嵌依赖是否完整。过大或格式不支持的文件也会跳过。")

    if active and loader in ("Vanilla", "OptiFine", "Horizon"):
        add("no_loader", "当前实例可能无法加载这些 Mod", "请确认实例已安装对应的 Mod 加载器。")
    for key, entries in providers.items():
        if len(entries) > 1:
            names = "、".join(name for name, _ in entries[:4])
            add("duplicate_mod", f"{len(entries)} 个文件声明了 {key}", f"{names}。请核对后仅启用兼容的版本。")

    builtin = {"minecraft": minecraft, "java": "", "fabricloader": "", "quilt_loader": "",
               "forge": "", "neoforge": "", "minecraftforge": "", "buildin": ""}
    if loader in _FORMATS:
        builtin[{"Fabric": "fabricloader", "Quilt": "quilt_loader"}.get(loader, loader.lower())] = loader_version
    for name, mod in active:
        for key, spec in mod.requires.items():
            if key in bundled:
                continue
            label = f"{key} {_label(spec)}".strip()
            if key in builtin:
                version = builtin[key]
            elif key in providers:
                if len(providers[key]) != 1:
                    continue
                version = providers[key][0][1]
            elif key in disabled:
                add("disabled_dependency", f"{name} 需要 {label}", f"发现已禁用的 {disabled[key]}，请核对版本后启用。")
                continue
            else:
                add("missing_dependency", f"{name} 需要 {label}",
                    "未在已识别的 Mod 中找到此依赖。请核对整合包或补装匹配版本。")
                continue
            if _matches(version, spec, mod.loader in ("Forge", "NeoForge")) is False:
                add("version_mismatch", f"{name} 需要 {label}", f"检测到 {key} {version}，请检查版本兼容性。")
    return enabled, skipped
