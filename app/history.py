# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""The history: everything that changes, recorded (docs/history.md).

Two stores on the service's volume:

- events: append-only JSON Lines, one file per month (data/history/2026-10.jsonl).
  Every line is {id, at, by, role, kind, subject, ...}. The shape stays close
  to the gateway's audit.jsonl, so both read alike.
- blobs: content-addressed files (data/blobs/<sha256>): a configuration's YAML
  and spec, a build log, a board profile. The same content is stored once.
  Firmware images for rollback live in data/firmware/<build identity>.bin,
  the last FIRMWARE_KEEP per configuration.

Nothing here is ever rewritten. Reads scan the month files newest first:
fine for years of a fleet's events (thousands of lines a month).
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, Iterator, List, Optional

KINDS = (
    "config.saved", "config.retired", "config.advanced",     # a restore is a config.saved with restored_from
    "build.finished",
    "deploy.sent", "deploy.result",
    "node.command", "node.status", "node.announced", "node.forgotten", "node.label",
    "profile.saved", "profile.deleted",
    "auth.sensitive",
    "mbg.sent",
    "node.restarted", "node.alert", "node.log_level", "rollout.finished",
    "preset.saved", "preset.deleted",
)
FIRMWARE_KEEP = 5               # firmware images kept per configuration, for rollback
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class History:
    def __init__(self, root: Path):
        self.root = root
        self.events_dir = root / "history"
        self.blobs_dir = root / "blobs"
        self.firmware_dir = root / "firmware"
        self._lock = threading.Lock()

    # ── blobs ────────────────────────────────────────────────────────────────
    def put_blob(self, data, compress: bool = True) -> str:
        """Store content once; returns its SHA-256. Text is stored gzipped."""
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        sha = hashlib.sha256(raw).hexdigest()
        path = self.blobs_dir / sha
        if not path.exists():
            self.blobs_dir.mkdir(parents=True, exist_ok=True)
            # a name of its own: two threads storing the same blob never share a temporary file
            tmp = path.with_name(f".{sha}.{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_bytes(gzip.compress(raw) if compress else raw)
            tmp.replace(path)
        return sha

    def get_blob(self, sha: str) -> Optional[bytes]:
        if not _SHA_RE.match(sha or ""):
            return None
        path = self.blobs_dir / sha
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return None
        return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data

    def get_text(self, sha: str) -> Optional[str]:
        b = self.get_blob(sha)
        return b.decode("utf-8", "replace") if b is not None else None

    # ── events ───────────────────────────────────────────────────────────────
    def record(self, kind: str, subject: str, by: str = "", role: str = "", **fields) -> Dict:
        """Append one event. `kind` from KINDS; `subject` a node MAC, a
        configuration or a profile id; the rest are the event's own fields."""
        if kind not in KINDS:
            raise ValueError(f"unknown history kind {kind!r}")
        ev = {"id": uuid.uuid4().hex[:12], "at": round(time.time(), 3), "by": by or "", "role": role or "",
              "kind": kind, "subject": subject or "", **{k: v for k, v in fields.items() if v is not None}}
        line = json.dumps(ev, separators=(",", ":"), ensure_ascii=False)
        month = time.strftime("%Y-%m", time.gmtime(ev["at"]))
        with self._lock:
            self.events_dir.mkdir(parents=True, exist_ok=True)
            with open(self.events_dir / f"{month}.jsonl", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        return ev

    def _lines_newest_first(self) -> Iterator[Dict]:
        if not self.events_dir.exists():
            return
        for path in sorted(self.events_dir.glob("*.jsonl"), reverse=True):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                try:
                    yield json.loads(line)
                except ValueError:
                    continue            # a torn last line after a crash: skip it

    def query(self, kind: str = "", subject: str = "", by: str = "", prefix: str = "",
              before: Optional[float] = None, limit: int = 100) -> List[Dict]:
        """Newest first. `kind` may end with '.' to match a family ("config.")."""
        out = []
        for ev in self._lines_newest_first():
            if before is not None and ev.get("at", 0) >= before:
                continue
            if kind and not (ev.get("kind") == kind or (kind.endswith(".") and str(ev.get("kind", "")).startswith(kind))):
                continue
            if subject and ev.get("subject") != subject:
                continue
            if by and ev.get("by") != by:
                continue
            if prefix and not str(ev.get("kind", "")).startswith(prefix):
                continue
            out.append(ev)
            if len(out) >= limit:
                break
        return out

    def get(self, event_id: str) -> Optional[Dict]:
        return next((ev for ev in self._lines_newest_first() if ev.get("id") == event_id), None)

    # ── firmware kept for rollback ───────────────────────────────────────────
    def keep_firmware(self, config: str, identity: str, data: bytes, keep_also=()) -> Path:
        """Keep a build's app image under its identity; prune the configuration's
        older ones beyond FIRMWARE_KEEP, except those in `keep_also` (images
        still running on a node)."""
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", config)
        d = self.firmware_dir / safe
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{identity}.bin"
        if not path.exists():
            tmp = path.with_name(f".{identity}.{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        images = sorted(d.glob("*.bin"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in images[FIRMWARE_KEEP:]:
            if old.stem not in keep_also:
                old.unlink(missing_ok=True)
        return path

    def firmware(self, config: str, identity: str) -> Optional[bytes]:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", config)
        if not re.match(r"^[0-9a-f]{8,64}$", identity or ""):
            return None
        try:
            return (self.firmware_dir / safe / f"{identity}.bin").read_bytes()
        except FileNotFoundError:
            return None
