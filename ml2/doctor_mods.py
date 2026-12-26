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
    requires: list[tuple[str, str]] = field(default_factory=list)
    breaks: list[tuple[str, str]] = field(default_factory=list)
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
    for field_name, rules in (("depends", m.requires), ("breaks", m.breaks)):
        for key, spec in data.get(field_name, {}).items():
            rules.append((_id(key), " || ".join(spec) if isinstance(spec, list) else str(spec)))
    return m


def _quilt(data):
    q = data["quilt_loader"]
    m = Manifest("Quilt", {_id(q["id"]): str(q.get("version", ""))})
    m.server_only = data.get("minecraft", {}).get("environment") == "dedicated_server"
    for alias in q.get("provides", []):
        m.aliases.add(_id(alias["id"] if isinstance(alias, dict) else alias))
    m.nested = q.get("jars", [])
    for field_name, rules in (("depends", m.requires), ("breaks", m.breaks)):
        for dep in q.get(field_name, []):
            if isinstance(dep, str):
                rules.append((_id(dep), "*"))
            elif isinstance(dep, dict) and not (dep.get("optional") or dep.get("unless")):
                spec = dep.get("versions", "*")
                if isinstance(spec, str):
                    rules.append((_id(dep["id"]), spec))
            # Compound predicates may be conditional. Never assume they all apply.
    return m


def _forge(data, loader):
    m = Manifest(loader)
    for mod in data["mods"]:
        key = _id(mod["modId"])
        m.ids[key] = str(mod.get("version", ""))
        for dep in data.get("dependencies", {}).get(key, []):
            if str(dep.get("side", "BOTH")).upper() == "SERVER":
                continue
            kind = dep.get("type")
            if kind == "incompatible":
                m.breaks.append((_id(dep["modId"]), str(dep.get("versionRange") or "*")))
            elif kind == "required" or dep.get("mandatory", loader == "NeoForge" and not kind) is True:
                m.requires.append((_id(dep["modId"]), str(dep.get("versionRange", ""))))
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
        manifest = "META-INF/MANIFEST.MF"
        if "${file.jarVersion}" in m.ids.values() and manifest in z.NameToInfo:
            headers = _read(z, manifest).decode("utf-8", "replace").replace("\r\n", "\n")
            for line in headers.split("\n\n", 1)[0].replace("\n ", "").splitlines():
                key, _, value = line.partition(":")
                if key.lower() == "implementation-version":
                    for mod_id, version in m.ids.items():
                        if version == "${file.jarVersion}":
                            m.ids[mod_id] = value.strip()
                    break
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


def _maven_range(actual, spec):
    # A bare Maven version is a recommendation, not an exact requirement.
    spec = spec.replace(" ", "")
    exact = re.fullmatch(r"\[([\d.]+)\]", spec)
    if exact and (expected := _numeric(exact[1])) is not None:
        return actual == expected
    interval = re.fullmatch(r"([\[(])([\d.]*),([\d.]*)([\])])", spec)
    if not interval:
        return None
    left, lo, hi, right = interval.groups()
    lower, upper = _numeric(lo), _numeric(hi)
    if (lo and lower is None) or (hi and upper is None) or not (lo or hi):
        return None
    return ((not lo or (actual >= lower if left == "[" else actual > lower))
            and (not hi or (actual <= upper if right == "]" else actual < upper)))


def _fabric_term(actual, term):
    if term == "*":
        return True
    wildcard = re.fullmatch(r"(\d{1,9}(?:\.\d{1,9}){0,2})\.[xX*]", term)
    if wildcard:
        prefix = tuple(map(int, wildcard[1].split(".")))
        return actual[:len(prefix)] == prefix
    match = re.fullmatch(r"(>=|<=|>|<|=)?([\d.]+)(-?)", term)
    if not match or (expected := _numeric(match[2])) is None:
        return None
    # Fabric uses a trailing '-' as the earliest pre-release of this tuple.
    # For example a stable 1.21.2 is already outside the bound <1.21.2-.
    if match[3] and actual == expected:
        return match[1] in (">", ">=")
    return {">=": actual >= expected, "<=": actual <= expected,
            ">": actual > expected, "<": actual < expected}.get(match[1], actual == expected)


def _matches(version, spec, forge):
    """True / False / unknown. Do not guess for snapshots or unsupported predicates."""
    if spec == "*":
        return True
    if not forge:
        # SemVer build identifiers (e.g. 0.116.19+1.21.1) do not affect precedence.
        version = re.sub(r"\+[a-zA-Z0-9.-]+$", "", version)
    actual = _numeric(version)
    if actual is None:
        return None
    if forge:
        return _maven_range(actual, spec)
    unknown = False
    for clause in spec.split("||"):
        terms = [_fabric_term(actual, term) for term in clause.split()]
        if not terms or None in terms:
            unknown = True
        elif all(terms):
            return True
    return None if unknown else False


def _label(value):
    text = " ".join(value.split())[:120]
    return "".join(c if c.isprintable() else "?" for c in text)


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

    if active and loader in ("Vanilla", "OptiFine", "Horizon", "Modded"):
        add("no_loader", "当前实例可能无法加载这些 Mod", "请确认实例已安装对应的 Mod 加载器。")
    for key, entries in providers.items():
        if len(entries) > 1:
            names = "、".join(name for name, _ in entries[:4])
            add("duplicate_mod", f"{len(entries)} 个文件声明了 {key}", f"{names}。请核对后仅启用兼容的版本。")

    builtin = {"minecraft": minecraft, "java": "", "fabricloader": "", "quilt_loader": "",
               "forge": "", "neoforge": "", "minecraftforge": ""}
    if loader in _FORMATS:
        builtin[{"Fabric": "fabricloader", "Quilt": "quilt_loader"}.get(loader, loader.lower())] = loader_version
    for name, mod in active:
        forge = mod.loader in ("Forge", "NeoForge")
        # A hard incompatibility needs an actual match. Aliases and nested versions
        # can be selected dynamically by the loader, so don't guess their versions.
        for key, spec in dict.fromkeys(mod.breaks):
            entries = providers.get(key, [])
            if len(entries) != 1 or key in mod.ids:
                continue
            other, version = entries[0]
            if _matches(version, spec, forge) is True:
                add("incompatible_mod", f"{name} 声明与 {key} {_label(spec)} 不兼容",
                    f"检测到 {other}。请核对兼容版本，或仅启用其中一个。")
        for key, spec in dict.fromkeys(mod.requires):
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
            if _matches(version, spec, forge) is False:
                add("version_mismatch", f"{name} 需要 {label}", f"检测到 {key} {version}，请检查版本兼容性。")
    return enabled, skipped
