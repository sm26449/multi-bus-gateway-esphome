# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Is the gateway's login on? Asked before the proxy starts (docker-compose.yml).

A gateway whose login is off answers forwardAuth with "admin" for everyone, so
publishing /nodes behind it would publish it to anyone. This asks as a visitor
without a session and exits 0 only when the gateway refuses.

    python -m app.check_login        (MBG_URL; WAIT_S: how long to wait for it, 60)
"""
from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def verdict(url: str, timeout_s: float = 5.0) -> tuple:
    """(True: refused as it should / False: let in / None: no usable answer, why)"""
    req = urllib.request.Request(url.rstrip("/") + "/api/auth/forward", headers={"Accept": "application/json"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout_s) as r:
            return False, f"the gateway let a visitor without a session in (HTTP {r.status}): its login is off"
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (301, 302, 303, 307, 401, 403):
            return True, f"the gateway asks for a login (HTTP {e.code})"
        return None, f"HTTP {e.code}: not a gateway with /api/auth/forward"
    except (urllib.error.URLError, OSError, ValueError) as e:
        return None, str(getattr(e, "reason", e))


def main() -> int:
    url = os.environ.get("MBG_URL") or "http://multi-bus-gateway:8080"
    end = time.monotonic() + float(os.environ.get("WAIT_S") or 60)
    while True:
        ok, why = verdict(url)
        if ok is not None or time.monotonic() >= end:
            break
        time.sleep(2)
    print(f"{url}: {why}", flush=True)
    if ok is False:
        print("Turn it on in the gateway (Settings → Security), then start again. The proxy is not started.", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
