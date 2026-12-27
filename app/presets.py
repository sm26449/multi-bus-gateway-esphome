# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""IO presets: a named group of IO added to a configuration in one go ("a
pump circuit": a relay and its temperatures). docs/presets.md.

A preset says what, never where: no pins (the wizard picks free ones, or takes
over a board's own terminal of that kind still unused), no 1-Wire addresses
(those are one node's own sensors). Built-in presets ship in presets/; the
user's own are on the service's volume (data/presets/) and can be exported
and imported like board profiles.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Tuple

PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{1,47}$")
# what a preset may say about each kind of IO: the wizard's own fields
OPTIONS = {
    "relay": ("interlock",),
    "output": ("interlock", "restore_mode", "inverted"),
    "input": ("pull", "debounce_ms", "inverted", "device_class"),
    "onewire": ("update_s",),
    "adc": ("attenuation", "update_s", "multiply", "offset", "unit", "decimals"),
    "pulse": ("update_s", "multiply", "unit", "decimals"),
    "pwm": ("frequency_hz",),
    "dac": (),
}
COMMON = ("kind", "name", "meaning", "note")
MAX_IO = 32


class PresetError(ValueError):
    pass


def clean(p: Dict) -> Dict:
    """A preset as kept: its own fields only, each IO with its kind's. What a
    preset does not carry is left out, not refused: an IO saved from a
    configuration brings its pin, id and the board's facts (inverted…)."""
    if not isinstance(p, dict):
        raise PresetError("a preset is a JSON object")
    errs = check(p)
    if errs:
        raise PresetError("; ".join(errs))
    io = []
    for x in p["io"]:
        keep = COMMON + OPTIONS[x["kind"]]
        io.append({k: x[k] for k in keep if k in x and x[k] not in (None, "")})
    return {"id": p["id"], "name": str(p["name"]).strip(), "description": str(p.get("description") or "").strip(),
            "io": io}


def check(p: Dict) -> List[str]:
    errs = []
    if not _ID_RE.match(str(p.get("id") or "")):
        errs.append("id: 2–48 of a–z, 0–9, _ (it is the file name)")
    if not str(p.get("name") or "").strip() or len(str(p.get("name"))) > 60:
        errs.append("name: 1–60 characters")
    io = p.get("io")
    if not isinstance(io, list) or not io or len(io) > MAX_IO:
        return errs + [f"io: 1–{MAX_IO} items"]
    names = set()
    for i, x in enumerate(io):
        label = f"io #{i + 1}"
        if not isinstance(x, dict) or x.get("kind") not in OPTIONS:
            errs.append(f"{label}: kind is one of {', '.join(OPTIONS)} (buses belong to a board, not a preset)")
            continue
        nm = str(x.get("name") or "").strip()
        if not nm or len(nm) > 60:
            errs.append(f"{label}: a name of 1–60 characters")
        elif nm.lower() in names:
            errs.append(f"{label}: the name {nm!r} is used twice")
        names.add(nm.lower())
        if x.get("meaning") and not re.match(r"^[a-z][a-z0-9_]{0,63}$", str(x["meaning"])):
            errs.append(f"{label}: meaning {x['meaning']!r} is not a field name")
    return errs


class Presets:
    def __init__(self, user_root: Path, root: Path = PRESETS_DIR):
        self.root, self.user_root = root, user_root

    def all(self) -> Tuple[Dict[str, Dict], Dict[str, str]]:
        """{id: preset with source builtin | custom}, {file: error} for the user's broken ones."""
        out, errors = {}, {}
        for f in sorted(self.root.glob("*.json")):
            p = clean(json.loads(f.read_text()))          # ours: broken raises (a test loads them)
            if p["id"] != f.stem:
                raise PresetError(f"{f.name}: id must match the file name")
            out[p["id"]] = {**p, "source": "builtin"}
        if self.user_root.exists():
            for f in sorted(self.user_root.glob("*.json")):
                try:
                    p = clean(json.loads(f.read_text()))
                    out[p["id"]] = {**p, "source": "custom"}
                except (ValueError, OSError) as e:
                    errors[f.name] = str(e)
        return out, errors

    def save(self, p: Dict) -> Dict:
        p = clean(p)
        if (self.root / f"{p['id']}.json").exists():
            raise PresetError(f"{p['id']} is a built-in preset: save yours under another id")
        self.user_root.mkdir(parents=True, exist_ok=True)
        tmp = self.user_root / f".{p['id']}.tmp"
        tmp.write_text(json.dumps(p, indent=1, ensure_ascii=False))
        tmp.replace(self.user_root / f"{p['id']}.json")
        return {**p, "source": "custom"}

    def delete(self, pid: str) -> bool:
        f = self.user_root / f"{pid}.json"
        if not _ID_RE.match(pid) or not f.exists():
            return False
        f.unlink()
        return True
