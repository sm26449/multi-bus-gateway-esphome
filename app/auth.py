# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Who is asking. The gateway's login is the only login: the reverse
proxy asks the gateway (forwardAuth) before a request reaches this service, and
passes the user and role it answered with, in place of anything the client sent.
The service publishes no port of its own, so nothing outside its docker network
can set those headers; PROXY_SECRET, which only the proxy and this service hold,
keeps the other containers on that network from it (docs/reverse-proxy.md).

AUTH_MODE=none (tests, a bench) treats everyone as admin.
"""
from __future__ import annotations

import hmac
from typing import Callable

from fastapi import HTTPException, Request

ROLES = ("viewer", "operator", "admin")
PROXY_HEADER = "X-Mbg-Proxy-Secret"


def _from_the_proxy(request: Request, secret: str) -> bool:
    """The request carries the proxy's secret. Bytes, so that a header that is not
    ASCII is a wrong one and not an error; compared in constant time."""
    sent = (request.headers.get(PROXY_HEADER) or "").encode("latin-1", "replace")
    return hmac.compare_digest(sent, secret.encode("utf-8"))


def who(request: Request, settings) -> dict:
    if settings.auth_mode == "none":
        return {"user": "local", "role": "admin"}
    if settings.proxy_secret and not _from_the_proxy(request, settings.proxy_secret):
        raise HTTPException(status_code=401, detail=f"not from the reverse proxy: {PROXY_HEADER} is missing or wrong "
                                                    "(docs/reverse-proxy.md)")
    role = (request.headers.get("x-mbg-role") or "").strip().lower()
    user = (request.headers.get("x-mbg-user") or "").strip()
    if role not in ROLES:
        raise HTTPException(status_code=401, detail="log in to the gateway first")
    return {"user": user or "?", "role": role}


def need(role: str, settings) -> Callable:
    """A FastAPI dependency: at least this role."""
    want = ROLES.index(role)

    def dep(request: Request) -> dict:
        me = who(request, settings)
        if ROLES.index(me["role"]) < want:
            raise HTTPException(status_code=403, detail=f"needs the {role} role")
        return me
    return dep
