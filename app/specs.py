# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""The saved node specs: data/specs/<name>.json.

Each holds the spec, the content hash of the YAML it was rendered to, when
and by whom. Comparing that hash with the file on the dashboard says who owns
the configuration now:

- managed:  the file is what the wizard wrote — the wizard may rewrite it;
- edited:   someone changed it since (ESPHome Builder, by hand) — the wizard
            shows it read-only and rewrites it only when told to (force);
- missing:  the file is gone from the dashboard.
- unknown:  the compiler cannot be read now (never taken for missing).
- advanced: someone chose to keep their edits (the ESPHome Builder round
            trip): the file is theirs from then on; the wizard shows it
            read-only, never regenerates it, and takes it back only when told.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

from . import bootstrap


class Specs:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.Lock()
        self._gen = 0                       # bumped by every write here: the cache below is read again
        self._cache = None                  # ((gen, folder mtime), {name: record})

    def _path(self, name: str) -> Path:
        return self.root / f"{name}.json"

    def get(self, name: str) -> Optional[Dict]:
        try:
            return json.loads(self._path(name).read_text())
        except (OSError, ValueError):
            return None

    def save(self, name: str, spec: Dict, yaml_text: str, by: str) -> Dict:
        rec = {"spec": spec, "content": bootstrap.content_hash(yaml_text), "file_sha256": file_hash(yaml_text),
               "file_now": file_hash(yaml_text), "saved_at": time.time(), "by": by}
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self._path(name).with_suffix(".tmp")
            tmp.write_text(json.dumps(rec, indent=1))
            tmp.replace(self._path(name))
            self._gen += 1
        return rec

    def keep_edits(self, name: str, yaml_text: str, by: str) -> Dict:
        """The file as it is now becomes the configuration's own ("advanced"):
        the spec stays, for the record and for taking it back."""
        with self._lock:
            rec = json.loads(self._path(name).read_text())
            rec.update(advanced=True, advanced_at=time.time(), advanced_by=by, file_sha256=file_hash(yaml_text),
                       file_now=file_hash(yaml_text))
            tmp = self._path(name).with_suffix(".tmp")
            tmp.write_text(json.dumps(rec, indent=1))
            tmp.replace(self._path(name))
            self._gen += 1
        return rec

    def note_file(self, name: str, yaml_text: str) -> None:
        """The file as the service just read it (`file_now`): what a node's
        firmware state compares with when it is edited or advanced.
        Written only when it changed."""
        sha = file_hash(yaml_text)
        with self._lock:
            try:
                rec = json.loads(self._path(name).read_text())
            except (OSError, ValueError):
                return
            if rec.get("file_now", rec.get("file_sha256")) == sha:
                return
            rec["file_now"] = sha
            tmp = self._path(name).with_suffix(".tmp")
            tmp.write_text(json.dumps(rec, indent=1))
            tmp.replace(self._path(name))
            self._gen += 1

    def records(self) -> Dict[str, Dict]:
        """Every saved record by name, read from disk once per change, not on
        every tick, node event and page. Not to be changed by callers."""
        try:
            stamp = (self._gen, self.root.stat().st_mtime_ns)
        except OSError:
            return {}
        cached = self._cache
        if cached and cached[0] == stamp:
            return cached[1]
        out = {}
        for name in self.names():
            rec = self.get(name)
            if rec is not None:
                out[name] = rec
        self._cache = (stamp, out)          # a write meanwhile changed the stamp: read again next time
        return out

    def for_mac(self, mac: str) -> Optional[str]:
        """The saved configuration of a node, by its MAC (one at most)."""
        mac = (mac or "").lower()
        for name, rec in self.records().items():
            if str((rec.get("spec") or {}).get("mac") or "").lower() == mac:
                return name
        return None

    def delete(self, name: str) -> None:
        with self._lock:
            try:
                self._path(name).unlink()
            except FileNotFoundError:
                pass
            self._gen += 1

    def names(self) -> List[str]:
        if not self.root.exists():
            return []
        return sorted(p.stem for p in self.root.glob("*.json"))


def diff_stats(old: str, new: str) -> Dict[str, int]:
    """Lines added and removed between two versions of a file."""
    import difflib
    added = removed = 0
    for line in difflib.unified_diff((old or "").splitlines(), (new or "").splitlines(), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return {"added": added, "removed": removed}


def file_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


def ownership(rec: Optional[Dict], current_yaml: Optional[str]) -> str:
    """managed | edited | advanced | missing | foreign (a file the wizard never wrote).

    The whole file is compared, not the content hash in its header: an edit in
    ESPHome Builder leaves the header as it was."""
    if current_yaml is None:
        return "missing"
    if rec is None:
        return "foreign"
    if rec.get("advanced"):
        return "advanced"
    return "managed" if file_hash(current_yaml) == rec.get("file_sha256") else "edited"
