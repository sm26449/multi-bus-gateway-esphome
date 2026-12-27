# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Is a node running the latest build of its configuration?

A node announces the image it runs (`image`, the configuration's name) and,
from the cores of 2026-10-12, the identity of the build it runs (`build_id`,
given by the service when it compiles). The build state keeps, per
configuration, its last successful build: its identity and when it started.

- A node that announces an identity runs the latest build when it is that
  build's identity, and nothing else counts: a later build of other
  content, flashed over USB or pushed from Device Builder, is not it.
- An older core announces only when it was compiled: compiled at or after the
  last good build started, it is taken to run it.

A configuration saved since its last build needs a build first.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional

SLACK_S = 2          # the compilation time is stamped a moment after the build starts


def build_time(s: Optional[str]) -> Optional[float]:
    """ESPHome's compilation time ("2026-10-10 22:48:53 +0100") as a timestamp."""
    try:
        return datetime.strptime(str(s or ""), "%Y-%m-%d %H:%M:%S %z").timestamp()
    except ValueError:
        return None


def state(node: Dict, last_ok: Optional[Dict], saved_sha: Optional[str] = None) -> Dict:
    """{state, detail}: up_to_date | update_available | build_needed | unknown.

    `saved_sha` is the SHA-256 of the configuration the wizard last saved (or
    None): when the last good build is of another content, the saved one was
    never built."""
    if not node.get("image"):
        return {"state": "unknown", "detail": "the node does not say which image it runs"}
    if not last_ok:
        return {"state": "unknown", "detail": f"no build of {node['image']}.yaml yet"}
    if saved_sha and last_ok.get("content") and last_ok["content"] != saved_sha:
        return {"state": "build_needed", "detail": "the configuration changed since its last build"}
    if "build_id" in node:
        if node["build_id"] and node["build_id"] == last_ok.get("content"):
            return {"state": "up_to_date", "detail": "runs the latest build"}
        return {"state": "update_available",
                "detail": "a newer build is ready" if node["build_id"] else
                "it runs a build not made by this service (Device Builder, USB): the latest build is ready"}
    # an older core: the build time it announces (ESPHome 2026.8+ core), else its build string
    running = float(node["build_ts"]) if isinstance(node.get("build_ts"), (int, float)) else build_time(node.get("build"))
    if running is None:
        return {"state": "unknown", "detail": "the node's build time cannot be read"}
    if running >= float(last_ok.get("started") or 0) - SLACK_S:
        return {"state": "up_to_date", "detail": "runs the latest build"}
    return {"state": "update_available", "detail": "a newer build is ready"}
