# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Firmware builds, run by the ESPHome dashboard, watched from here.

A build is one `compile` of one configuration. Its log is kept in memory so
the page can follow it (and pick it up again after a reload); its outcome is
remembered on disk with the configuration's content and the ESPHome version,
so a basic image that has not changed is not built twice.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .esphome import EsphomeError

logger = logging.getLogger(__name__)
MAX_LINES = 5000
# terminal colours, real (ESC) and as the literal text "\033" some tools print
_ANSI = re.compile(r"(?:\x1b|\\033)\[[0-9;]*[A-Za-z]")


class BuildJob:
    def __init__(self, config: str):
        self.id = uuid.uuid4().hex[:12]
        self.config = config
        self.status = "running"          # running | success | failed
        self.lines: List[str] = []
        self.dropped = 0                 # lines dropped from the front (very long logs)
        self.started = time.time()
        self.ended: Optional[float] = None
        self.code: Optional[int] = None
        self.error = ""
        self.step = ""                   # validate | compile

    def add(self, line: str) -> None:
        self.lines.append(_ANSI.sub("", line).rstrip("\n"))
        if len(self.lines) > MAX_LINES:
            cut = len(self.lines) - MAX_LINES
            del self.lines[:cut]
            self.dropped += cut

    def view(self, since: int = 0) -> Dict:
        start = max(0, since - self.dropped)
        return {"id": self.id, "config": self.config, "status": self.status, "step": self.step, "code": self.code,
                "error": self.error, "started": self.started, "ended": self.ended,
                "next": self.dropped + len(self.lines), "lines": self.lines[start:]}


class Builds:
    def __init__(self, client: Callable, state_path: Path, timeout_s: float = 2700):
        self._client = client            # () -> EsphomeDashboard
        self._state_path = state_path
        self.timeout_s = timeout_s       # a step longer than this is stopped
        self._jobs: Dict[str, BuildJob] = {}
        self._by_config: Dict[str, str] = {}
        self._tasks: set = set()         # the running builds' tasks, ended on shutdown
        self._lock = threading.Lock()
        self._state = self._load()
        # async fn(job, content, esphome_version) after every build (the history)
        self.on_finished = None
        self.by: Dict[str, str] = {}      # job id → who started it

    # ── what was built ──────────────────────────────────────────────────────
    def _load(self) -> Dict:
        try:
            return json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2))
        tmp.replace(self._state_path)

    def built(self, config: str) -> Dict:
        return dict(self._state.get(config) or {})

    def last_ok(self, config: str) -> Optional[Dict]:
        """The last successful build: when it started and ended, its content.
        A record from before 2026-10-10 has no start time: a good build is then
        taken to have started 5 minutes before it ended (a build takes 1–3),
        until the configuration's next build writes the full record."""
        rec = self._state.get(config) or {}
        if rec.get("last_ok"):
            return dict(rec["last_ok"])
        if rec.get("ok") and rec.get("at"):
            return {"started": float(rec["at"]) - 300, "ended": rec["at"], "content": rec.get("content")}
        return None

    def is_current(self, config: str, content: str, esphome_version: str) -> bool:
        b = self._state.get(config) or {}
        return bool(b.get("ok") and b.get("content") == content and b.get("esphome") == esphome_version)

    # ── running ──────────────────────────────────────────────────────────────
    def get(self, job_id: str) -> Optional[BuildJob]:
        return self._jobs.get(job_id)

    def running_for(self, config: str) -> Optional[BuildJob]:
        jid = self._by_config.get(config)
        job = self._jobs.get(jid) if jid else None
        return job if job and job.status == "running" else None

    def start(self, config: str, content: str = "", esphome_version: str = "",
              spawn: Optional[Dict] = None, notes: Optional[List[str]] = None) -> BuildJob:
        """Start a build (or join the one already running for this config).
        `spawn`: what the compile step is given besides the file (the build's
        identity, the files it was made of); `notes`: lines the new build's log
        starts with (what the user must know about what is built)."""
        with self._lock:
            job = self.running_for(config)
            if job:
                return job
            job = BuildJob(config)
            for line in notes or []:
                job.add(line)
            self._jobs[job.id] = job
            self._by_config[config] = job.id
            # keep the memory bounded: the last 20 builds
            for old in sorted(self._jobs.values(), key=lambda j: j.started)[:-20]:
                self._jobs.pop(old.id, None)
        task = asyncio.get_running_loop().create_task(self._run(job, content, esphome_version, spawn or {}))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def shutdown(self) -> None:
        """The service stops: every running build ends now, recorded as
        stopped (its history says so), not left without a verdict."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=10)

    async def _step(self, job: BuildJob, step: str, extra: Dict) -> None:
        async for msg in self._client().stream_command(step, job.config, extra=extra or None):
            if msg.get("event") == "line":
                job.add(str(msg.get("data", "")))
            elif msg.get("event") == "exit":
                job.code = int(msg.get("code", 1))

    async def _run(self, job: BuildJob, content: str, esphome_version: str, spawn: Dict) -> None:
        try:
            # ESPHome's own check first: its errors, in words, before minutes of compiling
            for step in ("validate", "compile"):
                job.step = step
                job.code = None              # each step's own verdict: validate's 0 never carries over
                job.add(f"── {step} ──")
                try:
                    # a step that never ends holds the compiler's only slot: stopped (closing
                    # the stream stops the compiler's process)
                    await asyncio.wait_for(self._step(job, step, spawn if step == "compile" else {}), self.timeout_s)
                except asyncio.TimeoutError:
                    job.code = None
                    job.error = f"the {step} took longer than {int(self.timeout_s // 60)} min: stopped"
                    break
                if job.code == 3 and step == "compile" and spawn.get("expect"):
                    job.error = "the configuration changed while the build waited: build it again"
                    break
                if job.code is None:
                    # the stream ended without the compiler saying how the step
                    # ended (it restarted, the connection dropped): not a success
                    job.error = f"the compiler stopped answering during {step}: the outcome is unknown"
                    break
                if job.code != 0:
                    job.error = job.error or ("the configuration is not valid — see the log" if step == "validate"
                                              else "")
                    break
        except EsphomeError as e:
            job.error = str(e)
        except asyncio.CancelledError:
            job.code = None
            job.error = f"the service stopped during the {job.step or 'build'}: build it again"
        except Exception as e:  # noqa: BLE001 — a build must always end with a verdict
            logger.exception("build %s failed", job.config)
            job.error = f"{type(e).__name__}: {e}"
        job.status = "success" if job.code == 0 and not job.error else "failed"
        job.ended = time.time()
        prev = self._state.get(job.config) or {}
        rec = {"ok": job.status == "success", "content": content, "esphome": esphome_version, "at": job.ended}
        # the last good build survives a failed one: it is what the nodes can be
        # updated to, and what "update available" compares with
        if job.status == "success":
            rec["last_ok"] = {"started": job.started, "ended": job.ended, "content": content}
        elif prev.get("last_ok"):
            rec["last_ok"] = prev["last_ok"]
        self._state[job.config] = rec
        self._save()
        logger.info("build %s: %s", job.config, job.status)
        if self.on_finished:
            try:
                await self.on_finished(job, content, esphome_version)
            except Exception:  # noqa: BLE001 — recording a build never fails it
                logger.exception("recording build %s failed", job.config)
