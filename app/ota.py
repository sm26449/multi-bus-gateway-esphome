# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Updates a node pulls.

A node may sit behind NAT, where nothing can reach it to push firmware; it
can always reach the broker and this host. So an update is a command over
MQTT carrying a URL, and the node downloads the image itself.

The download is served by a second, minimal server on its own port: one
route, no login (an ESP cannot do the gateway's), guarded by a random token
that is valid for a few minutes. The main app trusts role headers set by
Traefik and must never be reachable directly — this one trusts nothing.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
from typing import Dict, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response

TOKEN_TTL_S = 900          # time for the node to start the download
MAX_IMAGES = 8             # each one is ~1 MB in memory
logger = logging.getLogger(__name__)


class OtaStore:
    def __init__(self, ttl_s: int = TOKEN_TTL_S):
        self.ttl_s = ttl_s
        self._items: Dict[str, Tuple[bytes, float, str]] = {}
        self._lock = threading.Lock()

    def put(self, data: bytes, label: str = "") -> Tuple[str, str]:
        """Keep an image for download. Returns (token, md5 hex)."""
        token = secrets.token_urlsafe(24)
        md5 = hashlib.md5(data).hexdigest()  # noqa: S324 — ESPHome's integrity check, not a signature
        with self._lock:
            self._prune_locked()
            self._items[token] = (data, time.time() + self.ttl_s, label)
            while len(self._items) > MAX_IMAGES:
                self._items.pop(min(self._items, key=lambda k: self._items[k][1]))
        return token, md5

    def get(self, token: str) -> Optional[bytes]:
        with self._lock:
            self._prune_locked()
            item = self._items.get(token)
            return item[0] if item else None

    def _prune_locked(self) -> None:
        now = time.time()
        for k in [k for k, v in self._items.items() if v[1] < now]:
            del self._items[k]


def ota_app(store: OtaStore) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/ota/{token}.bin")
    def download(token: str):
        data = store.get(token)
        # the token is a password for 15 min: only its start reaches the log
        logger.info("update download %s… %s", token[:6], "sent" if data is not None else "unknown or expired")
        if data is None:
            raise HTTPException(status_code=404, detail="unknown or expired")
        return Response(content=data, media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store"})

    return app


def make_server(store: OtaStore, port: int):
    """The download server, to run inside this process (server.serve() as an
    asyncio task)."""
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(ota_app(store), host="0.0.0.0", port=port,
                                           log_level="info", access_log=False, lifespan="off"))
    server.install_signal_handlers = lambda: None      # the main server owns the signals
    return server
