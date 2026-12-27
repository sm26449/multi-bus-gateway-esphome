# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""The nodes' health, and the alerts it raises (docs/health-and-alerts.md).

What it keeps, per node (data/health.json):
- a sample every SAMPLE_S (Wi-Fi signal, free memory), the last day;
- its restarts (when, why: the announcement's `reset`), the last RESTARTS;
- its going offline (when), the last day (by time: older ones are not shown).

What it raises, through alertd's POST /v1/fire (ALERTD_URL + ALERTD_API_KEY;
without them nothing is sent, and the page still shows it all):

| type                  | when |
|-----------------------|------|
| mbg_node_offline      | a configured node offline for ALERT_OFFLINE_S (5 min) |
| mbg_node_online       | that node back (only after an offline alert) |
| mbg_node_flapping     | FLAP_COUNT times offline within FLAP_WINDOW_S (30 min); at most hourly |
| mbg_node_crashed      | a restart after a panic, a watchdog or a brownout; at most every 30 min |
| mbg_node_restarting   | RESTART_COUNT restarts within RESTART_WINDOW_S (30 min); at most hourly |

A node with the basic image only is not alerted on: it is being set up.

An outage starts when the node goes offline (its will, or silence seen by a
tick), not at its last announcement, and is kept across restarts; every
going offline counts toward flapping, however short. An alert
counts as sent only once alertd took it: one it did not is tried again after
RETRY_S, and "online" follows only an offline alert that was delivered.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

SAMPLE_S = 600                 # one sample every 10 minutes …
SAMPLES = 144                  # … for a day
DAY_S = 86400                  # samples and outages older than a day are not "the last day"
RESTARTS = 20
FLAP_WINDOW_S = 1800
FLAP_COUNT = 3
RESTART_WINDOW_S = 1800
RESTART_COUNT = 3
CRASHES = ("panic", "watchdog", "brownout")
REPEAT_S = {"mbg_node_flapping": 3600, "mbg_node_restarting": 3600, "mbg_node_crashed": 1800}
RETRY_S = 300                  # an alert alertd did not take is tried again after this, while it still holds
TYPES = ("mbg_node_offline", "mbg_node_online", "mbg_node_flapping", "mbg_node_crashed", "mbg_node_restarting")


class Alertd:
    """alertd's POST /v1/fire, off the caller's thread; failures are logged."""

    def __init__(self, url: str, api_key: str, timeout_s: float = 10.0):
        self.url = (url or "").rstrip("/")
        self.api_key = api_key or ""
        self.timeout_s = timeout_s
        self.last_error = ""
        self.sent = 0

    @property
    def configured(self) -> bool:
        return bool(self.url and self.api_key)

    def fire(self, type_: str, context: Dict, done: Optional[Callable[[bool, str], None]] = None) -> None:
        if not self.configured:
            if done:
                done(False, "alertd is not set up (ALERTD_URL, ALERTD_API_KEY)")
            return
        threading.Thread(target=self._post, args=(type_, context, done), daemon=True, name="alertd").start()

    def _post(self, type_: str, context: Dict, done) -> None:
        body = json.dumps({"type": type_, "context": context, "source": "mbg-esphome"}).encode()
        req = urllib.request.Request(self.url + "/v1/fire", data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("X-API-Key", self.api_key)
        ok, detail = False, ""
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                ok = 200 <= r.status < 300
                detail = json.loads(r.read() or b"{}").get("status", "") if ok else f"HTTP {r.status}"
        except urllib.error.HTTPError as e:
            detail = f"HTTP {e.code}"
            e.close()
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as e:
            detail = str(getattr(e, "reason", e))
        if ok:
            self.sent += 1
            self.last_error = ""
        else:
            self.last_error = f"{type_}: {detail}"
            logger.warning("alertd: %s not delivered: %s", type_, detail)
        if done:
            done(ok, str(detail)[:200])


class Health:
    def __init__(self, path: Path, alertd: Alertd, offline_after_s: int = 300,
                 on_history: Optional[Callable[[str, str, Dict], None]] = None):
        self.path = path
        self.alertd = alertd
        self.offline_after_s = offline_after_s
        self.on_history = on_history
        self._lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._changes = 0                   # bumped by every change; saved up to _saved (a failed write retries)
        self._saved = 0
        self._nodes: Dict[str, Dict] = {}
        self._online: Dict[str, bool] = {}
        try:
            for mac, h in json.loads(path.read_text()).items():
                self._nodes[mac] = self._blank(h)
        except (OSError, ValueError, AttributeError):
            self._nodes = {}

    @staticmethod
    def _blank(h: Optional[Dict] = None) -> Dict:
        h = h or {}
        return {"samples": deque(h.get("samples") or [], maxlen=SAMPLES),
                "restarts": deque(h.get("restarts") or [], maxlen=RESTARTS),
                "offline": deque(h.get("offline") or [], maxlen=50),
                "alerted": dict(h.get("alerted") or {}),      # type → when last sent (delivered)
                "retry": dict(h.get("retry") or {}),          # type → not before (a delivery failed)
                "down_since": h.get("down_since"),            # offline since … (the change, not the last announcement)
                "down_alert": h.get("down_alert"),            # an offline alert is open since …
                "down_sent": bool(h.get("down_sent"))}        # … and alertd took it

    def _node(self, mac: str) -> Dict:
        return self._nodes.setdefault(mac, self._blank())

    # ── what the registry tells ─────────────────────────────────────────────
    def observe(self, kind: str, mac: str, fields: Dict, node: Optional[Dict] = None, now: Optional[float] = None) -> None:
        """A history event of the registry: a restart is kept, and alerted on;
        a status change (the node's will or birth) is an outage's start or end,
        when it happens — not at the next tick."""
        now = now if now is not None else time.time()
        if kind == "node.status" and fields.get("status") in ("online", "offline"):
            self._went(mac, fields["status"] == "online", node, now)
            return
        if kind != "node.restarted":
            return
        with self._lock:
            h = self._node(mac)
            h["restarts"].append([round(now), fields.get("reset") or "unknown"])
            self._changes += 1
            recent = [t for t, _ in h["restarts"] if now - t <= RESTART_WINDOW_S]
        if not self._alertable(node):
            return
        ctx = self._context(mac, node, reset=fields.get("reset") or "unknown", restarts=len(recent))
        if fields.get("reset") in CRASHES:
            self._fire("mbg_node_crashed", mac, ctx, now)
        if len(recent) >= RESTART_COUNT:
            self._fire("mbg_node_restarting", mac, ctx, now)

    def _went(self, mac: str, online: bool, node: Optional[Dict], now: float) -> None:
        """A node's online state changed: an outage starts (counted toward
        flapping) or ends."""
        flaps = 0
        with self._lock:
            h = self._node(mac)
            if online:
                if h["down_since"] is not None:
                    h["down_since"] = None
                    self._changes += 1
                return
            if h["down_since"] is not None:
                return                              # the same outage, told twice (its will, then the tick)
            h["down_since"] = round(now)
            h["offline"].append(round(now))
            self._changes += 1
            flaps = sum(1 for t in h["offline"] if now - t <= FLAP_WINDOW_S)
        if flaps >= FLAP_COUNT and self._alertable(node):
            self._fire("mbg_node_flapping", mac, self._context(mac, node, times=flaps, minutes=FLAP_WINDOW_S // 60), now)

    def tick(self, nodes: List[Dict], now: Optional[float] = None) -> None:
        """Every few seconds, with the registry's list: samples, an outage
        seen by silence (no message says so), the offline alert's deadline."""
        now = now if now is not None else time.time()
        for n in nodes:
            mac = n["mac"]
            online = bool(n.get("online"))
            first = mac not in self._online
            self._online[mac] = online
            with self._lock:
                h = self._node(mac)
                if online and (not h["samples"] or now - h["samples"][-1][0] >= SAMPLE_S):
                    h["samples"].append([round(now), n.get("rssi"), n.get("heap")])
                    self._changes += 1
                if first and not online and h["down_since"] is None:
                    # offline when the service started, the outage's start unknown: its last word
                    h["down_since"] = round(float(n.get("last_seen") or now))
                    self._changes += 1
            if online or h["down_since"] is None:
                self._went(mac, online, n, now)
            with self._lock:
                down_since, open_alert, sent = h["down_since"], h["down_alert"], h["down_sent"]
            if not self._alertable(n):
                continue
            if down_since is not None and not open_alert and now - down_since >= self.offline_after_s:
                with self._lock:
                    h["down_alert"] = round(now)
                    self._changes += 1

                def offline_done(ok: bool, mac=mac) -> None:
                    with self._lock:
                        hh = self._node(mac)
                        if ok:
                            hh["down_sent"] = True
                        elif self.alertd.configured:
                            hh["down_alert"] = None     # not taken: tried again (after RETRY_S)
                        self._changes += 1
                self._fire("mbg_node_offline", mac, self._context(mac, n, minutes=round((now - down_since) / 60)),
                           now, offline_done)
            elif down_since is None and open_alert:
                with self._lock:
                    h["down_alert"], h["down_sent"] = None, False
                    self._changes += 1
                if sent:                                # only after an offline alert that was delivered
                    self._fire("mbg_node_online", mac,
                               self._context(mac, n, minutes=round((now - open_alert) / 60)), now)

    # ── alerts ──────────────────────────────────────────────────────────────
    @staticmethod
    def _alertable(node: Optional[Dict]) -> bool:
        return bool(node) and node.get("firmware") == "configured"

    @staticmethod
    def _context(mac: str, node: Optional[Dict], **extra) -> Dict:
        n = node or {}
        name = ((n.get("config") or {}).get("friendly_name")) or n.get("label") or n.get("name") or mac
        return {"node": name, "mac": mac, "ip": n.get("ip") or "", "image": n.get("image") or "", **extra}

    def _fire(self, type_: str, mac: str, ctx: Dict, now: float,
              then: Optional[Callable[[bool], None]] = None) -> None:
        with self._lock:
            h = self._node(mac)
            last = h["alerted"].get(type_)
            if type_ in REPEAT_S and last is not None and now - last < REPEAT_S[type_]:
                return
            waiting = now < float(h["retry"].get(type_) or 0)
            if not waiting:
                h["alerted"][type_] = round(now)
                self._changes += 1
        if waiting:                                   # bounded: not before the retry time
            if then:
                then(False)
            return

        def done(ok: bool, detail: str) -> None:
            with self._lock:
                hh = self._node(mac)
                if ok:
                    hh["retry"].pop(type_, None)
                elif self.alertd.configured:
                    # not taken: it is not "sent", and is tried again later
                    if hh["alerted"].get(type_) == round(now):
                        if last is None:
                            hh["alerted"].pop(type_, None)
                        else:
                            hh["alerted"][type_] = last
                    hh["retry"][type_] = round(now) + RETRY_S
                self._changes += 1
            if then:
                then(ok)
            if self.on_history:
                try:
                    self.on_history("node.alert", mac, {"alert": type_, "sent": ok, "detail": detail, **ctx})
                except Exception:  # noqa: BLE001 — the history never breaks an alert
                    logger.exception("history of an alert failed")
        logger.info("node %s: %s", mac, type_)
        self.alertd.fire(type_, ctx, done)

    # ── what the page asks ──────────────────────────────────────────────────
    def of(self, mac: str, now: Optional[float] = None) -> Dict:
        """Its last day (by time, not by count: a node offline for a week has
        no samples of today), its last restarts, its alerts."""
        since = (now if now is not None else time.time()) - DAY_S
        with self._lock:
            h = self._nodes.get(mac)
            if not h:
                return {"samples": [], "restarts": [], "offline": [], "alerted": {}, "down_alert": None,
                        "down_since": None}
            return {"samples": [x for x in h["samples"] if x[0] >= since], "restarts": list(h["restarts"]),
                    "offline": [x for x in h["offline"] if x >= since],
                    "alerted": dict(h["alerted"]), "down_alert": h["down_alert"], "down_since": h["down_since"]}

    def forget(self, mac: str) -> None:
        with self._lock:
            self._changes += self._nodes.pop(mac, None) is not None
            self._online.pop(mac, None)

    def save(self) -> None:
        with self._save_lock:
            with self._lock:
                if self._changes == self._saved:
                    return
                data = json.dumps({m: {k: list(v) if isinstance(v, deque) else v for k, v in h.items()}
                                   for m, h in self._nodes.items()}, separators=(",", ":"))
                upto = self._changes
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(data)
            tmp.replace(self.path)
            self._saved = upto
