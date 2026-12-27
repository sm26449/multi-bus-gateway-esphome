# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Our own ESPHome components (firmware/components/<name>/).

The service ships them to the compiler's shared /config as
.mbg-components/<name>/, like the node core: one source (this image), and
Device Builder sees them too. A configuration loads them with an
`external_components` block of `type: local`, a path relative to /config.

A build's identity includes the hash of every component its YAML loads, so a
changed component asks for a new build of exactly the configurations using it.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import yaml

ROOT = Path(__file__).resolve().parent.parent / "firmware" / "components"
CONFIG_DIR = ".mbg-components"
FILE_RE = re.compile(r"^[a-z0-9_]+\.(py|h|cpp)$")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


def names() -> List[str]:
    return sorted(d.name for d in ROOT.iterdir() if d.is_dir() and NAME_RE.match(d.name)) if ROOT.is_dir() else []


def files(name: str) -> Dict[str, str]:
    d = ROOT / name
    return {f.name: f.read_text(encoding="utf-8") for f in sorted(d.iterdir()) if FILE_RE.match(f.name)}


def files_hash(fs: Dict[str, str]) -> str:
    """The same hash the compiler reports for what it holds."""
    h = hashlib.sha256()
    for fn in sorted(fs):
        h.update(fn.encode() + b"\0" + fs[fn].encode() + b"\0")
    return h.hexdigest()[:16]


_sha_cache: Dict[str, Tuple[Tuple, str]] = {}


def sha(name: str) -> str:
    """files_hash(files(name)), read again only when a file of it changed."""
    d = ROOT / name
    stamp = tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in sorted(d.iterdir()) if FILE_RE.match(f.name))
    hit = _sha_cache.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    h = files_hash(files(name))
    _sha_cache[name] = (stamp, h)
    return h


class _AnyTag(yaml.SafeLoader):
    """ESPHome's YAML with its tags (!secret, !include, !lambda…) read as plain
    values: only the structure is looked at, nothing is resolved."""


_AnyTag.add_multi_constructor("!", lambda loader, suffix, node: None)


def used_in(text: str) -> List[str]:
    """Our components a configuration's YAML loads: every external_components
    source of `type: local` on our folder, with its `components` list in any
    YAML form, or all of ours when it lists none."""
    ours = set(names())
    try:
        doc = yaml.load(text or "", Loader=_AnyTag)  # noqa: S506 — a SafeLoader that ignores tags
    except yaml.YAMLError:
        doc = None
    found = set()
    for ext in (doc.get("external_components") if isinstance(doc, dict) else None) or []:
        if not isinstance(ext, dict):
            continue
        src = ext.get("source")
        local = src.get("path") if isinstance(src, dict) and src.get("type") == "local" else \
            (src if isinstance(src, str) and not re.match(r"^(github|https?)://", src) else None)
        if str(local or "").rstrip("/").split("/")[-1] != CONFIG_DIR:
            continue
        listed = ext.get("components")
        found |= set(map(str, listed)) if isinstance(listed, list) else ours
    return sorted(found & ours)


def identity(used: Iterable[str]) -> str:
    """The part of a build's identity that comes from our components."""
    return " ".join(f"{n}={sha(n)}" for n in sorted(used))


def yaml_block(used: Iterable[str]) -> str:
    used = sorted(used)
    if not used:
        return ""
    return ("\n# our components (firmware/components/), shipped by the service next to this file\n"
            "external_components:\n  - source:\n      type: local\n"
            f"      path: {CONFIG_DIR}\n    components: [{', '.join(used)}]\n")
