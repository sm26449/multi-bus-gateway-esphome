# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Updating several nodes, safely (docs/health-and-alerts.md#6-staged-updates).

One node at a time. Each must come back running its new build before the
next one starts, so the first is the canary, and every one after it is too.
A node that refuses or fails the update, or does not come back within
NODE_TIMEOUT_S, stops the rollout: the others keep what they run.

Skipped, without stopping: a node offline when its turn comes, one already
up to date, one with no newer build to install (its state unknown, or its
configuration not built since it changed), one already being updated.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Awaitable, Callable, Dict, List, Optional

NODE_TIMEOUT_S = 420          # download (a minute on a slow link) + restart + the first announcement
POLL_S = 2.0


class Rollout:
    def __init__(self, macs: List[str], by: str):
        self.id = uuid.uuid4().hex[:8]
        self.by = by
        self.started = time.time()
        self.ended: Optional[float] = None
        self.status = "running"            # running | done | stopped | cancelled
        self.reason = ""
        self.cancel_asked = False
        self.nodes = [{"mac": m, "status": "waiting", "detail": "", "at": None} for m in macs]

    def view(self) -> Dict:
        return {"id": self.id, "by": self.by, "started": self.started, "ended": self.ended, "status": self.status,
                "reason": self.reason, "nodes": [dict(n) for n in self.nodes]}

    async def run(self, node: Callable[[str], Optional[Dict]], send: Callable[[Dict], Awaitable[str]],
                  timeout_s: float = NODE_TIMEOUT_S, poll_s: float = POLL_S) -> None:
        """node(mac) → the node's view now (or None); send(node) → the
        command's id, raising ValueError("why") when it cannot be sent."""
        for n in self.nodes:
            if self.cancel_asked:
                self._end("cancelled", "cancelled: the nodes after it were not updated")
                return
            n["at"] = time.time()
            cur = node(n["mac"])
            if cur is None or not cur.get("online"):
                n.update(status="skipped", detail="offline")
                continue
            fw = cur.get("firmware_state") or {}
            if fw.get("state") == "up_to_date":
                n.update(status="skipped", detail="already up to date")
                continue
            if fw.get("state") != "update_available":
                # unknown or build needed: an update would install what it may
                # already run, and could never be confirmed
                n.update(status="skipped", detail=f"no update to install: {fw.get('detail') or fw.get('state') or 'its state is unknown'}")
                continue
            try:
                cmd_id = await send(cur)
            except ValueError as e:
                n.update(status="skipped", detail=str(e))
                continue
            n.update(status="updating", detail="downloading and restarting")
            outcome, detail = await self._wait(node, n["mac"], cmd_id, timeout_s, poll_s)
            n.update(status=outcome, detail=detail, at=time.time())
            if outcome != "done":
                self._end("stopped", f"stopped at {n['mac']}: {detail}; the nodes after it were not updated")
                for rest in self.nodes:
                    if rest["status"] == "waiting":
                        rest.update(status="not started")
                return
        self._end("done", "")

    async def _wait(self, node, mac: str, cmd_id: str, timeout_s: float, poll_s: float):
        until = time.monotonic() + timeout_s
        while time.monotonic() < until:
            await asyncio.sleep(poll_s)
            cur = node(mac) or {}
            ev = cur.get("last_event") or {}
            if ev.get("id") == cmd_id and not cur.get("pending"):
                if ev.get("status") == "done":
                    if not cur.get("online"):
                        continue                # done, but the next one waits until it is seen running it

                    return "done", ev.get("detail") or "running its new build"
                return "failed", f"{ev.get('status')}: {ev.get('detail') or 'no detail'}"
        return "failed", f"did not come back within {int(timeout_s // 60)} min"

    def _end(self, status: str, reason: str) -> None:
        self.status, self.reason, self.ended = status, reason, time.time()

    def summary(self) -> Dict:
        count = {}
        for n in self.nodes:
            count[n["status"]] = count.get(n["status"], 0) + 1
        return {"rollout": self.id, "status": self.status, "reason": self.reason or None, "count": count,
                "nodes": [{k: n[k] for k in ("mac", "status", "detail")} for n in self.nodes]}
