# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""The nodes, as their MQTT topics tell (docs/mqtt-contract.md).

- announce (retained, every minute): who a node is — the latest per MAC.
  An empty retained message (the topic cleared) forgets the node.
- event: a node's answer to a command, matched to the command by its id: an
  answer to a command this instance did not send (another instance on the
  same broker, a late one) is recorded as such and changes nothing.
- status (retained birth/will, configured nodes): offline is believed at once;
  online still needs a fresh announcement, so a stale retained `online`
  cannot keep a node alive. A retained announcement (what the broker kept,
  delivered on (re)subscribing) tells who a node is, never that it is alive.
- <component>/<object_id>/state: a configured node's entities. Kept in
  memory only (they are live values, not history).
- log: a configured node's log lines (warnings by default; the log_level
  command raises it for a while). The last LOG_LINES per node, in memory.
- a restart is noticed from the announcement (its boot counter grew, or its
  uptime went back): `node.restarted`, with why it started (`reset`).

What happens to a node (first seen, announce changes, answers, status) goes to
`on_history(kind, mac, fields)` — the service's history (app/history.py) —
and the registry tells its listeners what changed, for the live page.
"""
from __future__ import annotations

import ipaddress
import json
import logging
from collections import deque
import re
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .firmware import SLACK_S, build_time

logger = logging.getLogger(__name__)
_MAC = r"([0-9a-fA-F]{12})"
_ANNOUNCE_RE = re.compile(rf"^mbg/nodes/{_MAC}/announce$")
_EVENT_RE = re.compile(rf"^mbg/nodes/{_MAC}/event$")
_STATUS_RE = re.compile(rf"^mbg/nodes/{_MAC}/status$")
# an object id as ESPHome makes it: lower case, digits, "_" and "-"
_STATE_RE = re.compile(rf"^mbg/nodes/{_MAC}/([a-z_]+)/([a-z0-9_-]+)/state$")
_LOG_RE = re.compile(rf"^mbg/nodes/{_MAC}/log$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_FIELDS = ("mac", "name", "chip", "image", "ip", "firmware", "esphome", "build", "build_ts", "build_id", "rssi", "uptime",
           "commands", "heap", "heap_min", "reset", "boots")
LOG_LINES = 300               # log lines kept per node (memory only)
STATE_CHARS = 200             # an entity's state kept: a value, not a document
REPORT_CHARS = 8192           # a 1-Wire bus's report: ~50 chars a sensor, far more sensors than a bus carries
STATE_KEYS = 512              # entity states kept per node: a node with ever-new ids cannot fill memory
PENDING_TIMEOUT_S = 300       # a command with no answer by then is reported as unanswered
# ours, not the node's: an announcement keeps them
_KEEP = ("first_seen", "label", "site", "tags", "last_event", "pending", "status", "status_at")
# announcement fields whose change is worth a line in the history
_NOTED = ("image", "firmware", "build", "ip", "esphome")


def parse_announce(topic: str, payload: bytes) -> Optional[Dict]:
    """The announcement's fields, or None to forget the node (empty payload).
    Raises ValueError on a topic or payload this service does not speak."""
    m = _ANNOUNCE_RE.match(topic or "")
    if not m:
        raise ValueError(f"not an announcement topic: {topic!r}")
    if not payload:
        return None
    data = json.loads(payload.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("announcement is not a JSON object")
    out = {k: v for k, v in ((k, _clean(k, data.get(k))) for k in _FIELDS if k in data) if v is not None}
    out["mac"] = m.group(1).lower()           # the topic is the identity
    return out


_TEXT = {"name": 64, "image": 64, "build_id": 64, "firmware": 16, "esphome": 32, "build": 40, "commands": 200, "reset": 32,
         "chip": 16}
_SHAPE = {"chip": re.compile(r"^[a-z0-9]{2,16}$"), "image": re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$"),
          "firmware": re.compile(r"^[a-z]{1,16}$"), "commands": re.compile(r"^[a-z0-9_,]{0,200}$"),
          # the identity of the build it runs (empty: a build not made by this service)
          "build_id": re.compile(r"^(?:[0-9a-f]{64})?$")}


def _clean(key: str, v):
    """An announced value as this service shows it: numbers as numbers, an IP
    as an IP literal (it becomes a link), short texts of the expected shape.
    Anything else is dropped: a node's payload is never trusted (a stolen
    node account can publish any announcement)."""
    if key == "ip":
        try:
            return str(ipaddress.ip_address(str(v)))
        except ValueError:
            return None
    if key in ("rssi", "uptime", "build_ts", "heap", "heap_min", "boots"):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    if key == "mac":
        return None
    if not isinstance(v, str):
        return None
    v = "".join(c for c in v if c.isprintable())[:_TEXT.get(key, 64)]
    shape = _SHAPE.get(key)
    return v if (shape is None or shape.match(v)) else None


class Registry:
    def __init__(self, path: Path, offline_after_s: int = 200):
        self.path = path
        self.offline_after_s = offline_after_s
        self._nodes: Dict[str, Dict] = {}
        self._states: Dict[str, Dict[str, Dict]] = {}       # mac → "switch/relay_1" → {value, at}
        self._logs: Dict[str, deque] = {}                    # mac → the last LOG_LINES {at, level, line}
        self._lock = threading.Lock()
        self._save_lock = threading.Lock()      # one write at a time (the periodic one, a backup, shutdown)
        self._changes = 0                       # bumped by every change; saved up to _saved
        self._saved = 0
        self._sent: Dict[str, deque] = {}       # mac → ids of the commands this instance sent lately
        self._listeners: List[Callable[[str, str, Dict], None]] = []
        self._was_online: Dict[str, bool] = {}
        self.on_history: Optional[Callable[[str, str, Dict], None]] = None
        self.mqtt_connected = False
        self.mqtt_error = ""
        try:
            self._nodes = json.loads(path.read_text())
        except (OSError, ValueError):
            self._nodes = {}
        for n in self._nodes.values():
            n.pop("history", None)          # kept in the registry before 2026-10-11; now the service's history

    # ── listeners (the live page) ────────────────────────────────────────────
    def subscribe(self, fn: Callable[[str, str, Dict], None]) -> Callable[[], None]:
        """fn(kind, mac, data) after every change: kind node | state | gone.
        Called on the MQTT thread — it must only hand the change over."""
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def _tell(self, kind: str, mac: str, data: Optional[Dict] = None) -> None:
        for fn in list(self._listeners):
            try:
                fn(kind, mac, data or {})
            except Exception:  # noqa: BLE001 — a listener never breaks the registry
                logger.exception("registry listener failed")

    # ── what arrives ─────────────────────────────────────────────────────────
    def handle(self, topic: str, payload: bytes, now: Optional[float] = None, retained: bool = False) -> None:
        topic = topic or ""
        if _EVENT_RE.match(topic):
            self.handle_event(topic, payload, now)
        elif _STATUS_RE.match(topic):
            self.handle_status(topic, payload, now)
        elif _STATE_RE.match(topic):
            self.handle_state(topic, payload, now)
        elif _LOG_RE.match(topic):
            self.handle_log(topic, payload, now)
        else:
            self.handle_announce(topic, payload, now, retained)

    def handle_announce(self, topic: str, payload: bytes, now: Optional[float] = None,
                        retained: bool = False) -> None:
        """`retained`: what the broker kept, not a node speaking now — it
        updates who the node is, but not when it was last seen, and it neither
        completes an update nor counts as a restart."""
        try:
            info = parse_announce(topic, payload)
        except (ValueError, UnicodeDecodeError) as e:
            logger.debug("ignored %s: %s", topic, e)
            return
        mac = _ANNOUNCE_RE.match(topic).group(1).lower()
        now = now if now is not None else time.time()
        notes = []
        with self._lock:
            if info is None:
                self._nodes.pop(mac, None)
                self._states.pop(mac, None)
                self._changes += 1
            else:
                old = self._nodes.get(mac) or {}
                info["last_seen"] = float(old.get("last_seen") or 0) if retained else now
                for k in _KEEP:
                    if k in old:
                        info[k] = old[k]
                info.setdefault("first_seen", now)
                if not old:
                    notes.append(("node.announced", {"first": True, **{k: info.get(k) for k in ("chip", "image", "ip", "build")}}))
                    logger.info("new node %s (%s, %s)", mac, info.get("chip"), info.get("ip"))
                else:
                    changed = {k: [old.get(k), info.get(k)] for k in _NOTED if k in info and old.get(k) != info.get(k)}
                    if changed:
                        notes.append(("node.announced", {"changed": changed}))
                restarted = None if retained else _restarted(old, info)
                if restarted:
                    notes.append(("node.restarted", restarted))
                pend = info.get("pending")
                if not retained and pend and pend.get("action") == "update":
                    result = _update_outcome(pend, old, info)
                    if result:
                        status, detail = result
                        info["last_event"] = {"id": pend.get("id"), "action": "update", "status": status,
                                              "detail": detail, "at": now}
                        notes.append(("deploy.result", {"status": status, "command_id": pend.get("id"),
                                                        "configuration": pend.get("configuration"),
                                                        "build": info.get("build"),
                                                        **({"detail": detail} if status != "done" else {})}))
                        info.pop("pending", None)
                self._nodes[mac] = info
                self._changes += 1
        self._emit(mac, notes)
        self._tell("gone" if info is None else "node", mac)

    def handle_event(self, topic: str, payload: bytes, now: Optional[float] = None) -> None:
        """A node's answer to a command (non-retained JSON)."""
        mac = _EVENT_RE.match(topic).group(1).lower()
        try:
            data = json.loads((payload or b"{}").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(data, dict):
            return
        ev = {k: str(data.get(k) or "")[:200] for k in ("id", "action", "status", "detail")}
        ev["at"] = now if now is not None else time.time()
        notes = []
        with self._lock:
            node = self._nodes.get(mac)
            if node is None:
                return
            pend = node.get("pending") or {}
            answer = {"command_id": ev["id"], "action": ev["action"], "status": ev["status"], "detail": ev["detail"]}
            mine = bool(ev["id"]) and ev["id"] == pend.get("id") and ev["action"] == pend.get("action")
            if not mine and not (ev["id"] and ev["id"] in self._sent.get(mac, ())):
                # not an answer to anything this instance sent: noted, nothing changes
                notes.append(("node.command", {"answer": True, "unsolicited": True, **answer}))
            else:
                node["last_event"] = ev
                if mine and ev["action"] == "update" and ev["status"] in ("failed", "refused"):
                    notes.append(("deploy.result", answer))
                elif ev["action"] != "update" or ev["status"] != "started":
                    notes.append(("node.command", {"answer": True, **answer}))
                # an update is done only when the new build announces itself
                finished = ev["status"] in ("failed", "refused") or (ev["status"] == "done" and ev["action"] != "update")
                if mine and finished:
                    node.pop("pending", None)
                self._changes += 1
        self._emit(mac, notes)
        self._tell("node", mac)

    def handle_status(self, topic: str, payload: bytes, now: Optional[float] = None) -> None:
        """A configured node's birth/will (retained): `online` / `offline`."""
        mac = _STATUS_RE.match(topic).group(1).lower()
        value = (payload or b"").decode("utf-8", "replace").strip().lower()
        now = now if now is not None else time.time()
        notes = []
        with self._lock:
            node = self._nodes.get(mac)
            if node is None or value not in ("online", "offline", ""):
                return
            if value:
                if node.get("status") != value:
                    notes.append(("node.status", {"status": value}))
                node["status"], node["status_at"] = value, now
            else:
                node.pop("status", None)
                node.pop("status_at", None)
            self._changes += 1
        self._emit(mac, notes)
        self._tell("node", mac)

    def handle_state(self, topic: str, payload: bytes, now: Optional[float] = None) -> None:
        """A configured node's entity state: live, in memory only."""
        m = _STATE_RE.match(topic)
        mac, key = m.group(1).lower(), f"{m.group(2)}/{m.group(3)}"
        # a 1-Wire report lists every sensor of its bus as JSON: cut at 200 it no
        # longer parses past four sensors, and the page said "not found" (ONEWIRE-TRUNC-1)
        cap = REPORT_CHARS if key.startswith("onewire/") else STATE_CHARS
        st = {"value": (payload or b"").decode("utf-8", "replace")[:cap], "at": now if now is not None else time.time()}
        with self._lock:
            if mac not in self._nodes:
                return
            states = self._states.setdefault(mac, {})
            if key not in states and len(states) >= STATE_KEYS:
                states.pop(min(states, key=lambda k: states[k]["at"]))     # the longest unheard
            states[key] = st
        self._tell("state", mac, {"key": key, **st})

    def handle_log(self, topic: str, payload: bytes, now: Optional[float] = None) -> None:
        """A line of a configured node's log: memory only, the last LOG_LINES."""
        mac = _LOG_RE.match(topic).group(1).lower()
        text = _ANSI_RE.sub("", (payload or b"").decode("utf-8", "replace")).strip()[:1000]
        if not text:
            return
        m = re.match(r"^\[([EWIDVC])\]", text)
        line = {"at": now if now is not None else time.time(), "level": {"E": "error", "W": "warn", "I": "info", "D": "debug",
                "V": "verbose", "C": "config"}.get(m.group(1), "") if m else "", "line": text}
        with self._lock:
            if mac not in self._nodes:
                return
            self._logs.setdefault(mac, deque(maxlen=LOG_LINES)).append(line)
        self._tell("log", mac, line)

    def logs(self, mac: str) -> List[Dict]:
        with self._lock:
            return list(self._logs.get(mac.lower()) or [])

    def _emit(self, mac: str, notes) -> None:
        """Hand what happened to the history — outside the lock: it writes a file."""
        if not self.on_history:
            return
        for kind, fields in notes:
            try:
                self.on_history(kind, mac, fields)
            except Exception:  # noqa: BLE001 — a failing history never breaks the registry
                logger.exception("history for %s failed", mac)

    # ── what the service asks ────────────────────────────────────────────────
    def get(self, mac: str) -> Optional[Dict]:
        with self._lock:
            n = self._nodes.get(mac.lower())
            return dict(n) if n else None

    def states(self, mac: str) -> Dict[str, Dict]:
        with self._lock:
            return {k: dict(v) for k, v in (self._states.get(mac.lower()) or {}).items()}

    def notify(self, mac: str) -> None:
        """Something about a node changed outside the registry (its
        configuration was saved or retired): the live page re-reads it."""
        if (mac or "").lower() in self._nodes:
            self._tell("node", mac.lower())

    def all_states(self) -> Dict[str, Dict[str, Dict]]:
        with self._lock:
            return {mac: {k: dict(v) for k, v in st.items()} for mac, st in self._states.items()}

    def sent(self, mac: str, cmd_id: str) -> None:
        """A command this instance sent: its answer is ours, though it is not
        the pending one (a log level while an update runs)."""
        with self._lock:
            self._sent.setdefault(mac.lower(), deque(maxlen=20)).append(cmd_id)

    def mark(self, mac: str, **fields) -> None:
        """Set our own fields on a node (label, pending command)."""
        mac = mac.lower()
        with self._lock:
            n = self._nodes.get(mac)
            if n is None:
                return
            for k, v in fields.items():
                if v is None:
                    n.pop(k, None)
                else:
                    n[k] = v
            self._changes += 1
        self._tell("node", mac)

    def forget(self, mac: str) -> bool:
        mac = mac.lower()
        with self._lock:
            gone = self._nodes.pop(mac, None) is not None
            self._states.pop(mac, None)
            self._changes += gone
        if gone:
            self._tell("gone", mac)
        return gone

    def _view(self, n: Dict, now: float) -> Dict:
        d = dict(n)
        fresh = (now - float(n.get("last_seen") or 0)) < self.offline_after_s
        # the will says offline at once; an announcement after it says online again
        went = n.get("status") == "offline" and float(n.get("status_at") or 0) >= float(n.get("last_seen") or 0)
        d["online"] = fresh and not went
        pend = d.get("pending")
        if pend and now - float(pend.get("at") or 0) > PENDING_TIMEOUT_S:
            d["pending"] = {**pend, "expired": True}     # no answer: say so, keep the record
        return d

    def list(self, now: Optional[float] = None) -> List[Dict]:
        now = now if now is not None else time.time()
        with self._lock:
            out = [self._view(n, now) for n in self._nodes.values()]
        return sorted(out, key=lambda n: (not n["online"], -(n.get("last_seen") or 0)))

    def one(self, mac: str, now: Optional[float] = None) -> Optional[Dict]:
        """One node as list() shows it, plus its live entity states."""
        now = now if now is not None else time.time()
        with self._lock:
            n = self._nodes.get(mac.lower())
            if n is None:
                return None
            d = self._view(n, now)
            d["states"] = {k: dict(v) for k, v in (self._states.get(mac.lower()) or {}).items()}
        return d

    def tick(self, now: Optional[float] = None) -> List[str]:
        """Tell the listeners about nodes whose online flag changed with time
        alone (announcements stopped: no message says so). Call it every few
        seconds; returns the MACs it told about."""
        now = now if now is not None else time.time()
        with self._lock:
            flags = {mac: self._view(n, now)["online"] for mac, n in self._nodes.items()}
        changed = [mac for mac, on in flags.items() if self._was_online.get(mac, on) != on]
        self._was_online = flags
        for mac in changed:
            self._tell("node", mac)
        return changed

    def save(self) -> None:
        """Write the nodes if anything changed. A change made while writing,
        or a write that fails (a full disk), is written by the next save: what
        is marked saved is only what reached the file."""
        with self._save_lock:
            with self._lock:
                if self._changes == self._saved:
                    return
                data, upto = json.dumps(self._nodes, indent=2), self._changes
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(data)
            tmp.replace(self.path)
            self._saved = upto


def _built_at(n: Dict) -> Optional[float]:
    return float(n["build_ts"]) if isinstance(n.get("build_ts"), (int, float)) else build_time(n.get("build"))


def _update_outcome(pend: Dict, old: Dict, new: Dict) -> Optional[tuple]:
    """What a node's announcement says about the update it was sent: (status,
    detail), or None while it says nothing yet. Done only when it runs what it
    was sent — that image, built no earlier than that build (`expect`, set when
    the command went); another build is a failure, not a success."""
    before = pend.get("from", old.get("build"))
    changed = bool(new.get("build")) and new.get("build") != before
    if not changed and not _restarted(old, new):
        return None
    exp = pend.get("expect") or {}
    if exp.get("image") and new.get("image") != exp["image"]:
        return "failed", f"it came back running {new.get('image') or 'an unnamed image'}, not {exp['image']}"
    if exp.get("identity") and "build_id" in new:
        # it says what it runs: that build, or not
        if new["build_id"] != exp["identity"]:
            return "failed", (f"it came back running build {(new['build_id'] or 'made elsewhere')[:12]}, "
                              f"not the one sent ({exp['identity'][:12]})")
        return "done", (f"running the build of {new.get('build')}" if changed else "it already ran this build")
    if exp.get("after") is not None:
        at = _built_at(new)
        if at is None or at < float(exp["after"]) - SLACK_S:
            return "failed", (f"it came back on the build of {new.get('build') or '?'}, older than the one sent"
                              if changed else "it restarted on the build it ran before: the update did not take")
    elif not changed:
        return "failed", "it restarted on the build it ran before: the update did not take"
    return "done", (f"running the build of {new.get('build')}" if changed else "it already ran this build")


_UPTIME_WRAP_S = 2 ** 32 // 1000        # an older core's uptime wraps here (millis() / 1000)


def _restarted(old: Dict, new: Dict) -> Optional[Dict]:
    """A restart between two announcements: the boot counter changed (cores
    from 2026-10-11; one that went back is a restart too: an ESP8266 keeps it
    in RTC memory, lost on a power cut), or the uptime went back (older
    cores; not when it wrapped at 2^32 ms)."""
    if not old or old.get("build") != new.get("build"):
        return None                       # first seen, or an update (its own event)
    ob, nb = old.get("boots"), new.get("boots")
    if isinstance(ob, int) and isinstance(nb, int):
        if nb == ob:
            return None
    else:
        ou, nu = old.get("uptime"), new.get("uptime")
        if not (isinstance(ou, (int, float)) and isinstance(nu, (int, float)) and nu < ou):
            return None
        if ou >= _UPTIME_WRAP_S - 120:
            return None                   # millis() wrapped (49.7 days), it did not restart
    return {"reset": new.get("reset") or "unknown", "boots": nb, "uptime_before": old.get("uptime")}


def start_listener(registry: Registry, settings) -> Optional[object]:
    """Subscribe to the nodes' topics (a paho thread). Never raises: without a
    broker the service still flashes — the list just stays empty."""
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        registry.mqtt_error = "paho-mqtt is not installed"
        return None
    # unique per instance: the broker keeps one connection per client id, so
    # two instances (two copies on one broker) would keep throwing each
    # other off with a fixed one
    client_id = f"mbg-esphome-{socket.gethostname()[:20]}-{secrets.token_hex(3)}"
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    if settings.mqtt_username:
        c.username_pw_set(settings.mqtt_username, settings.mqtt_password)

    def on_connect(client, _u, _f, rc, _p=None):
        registry.mqtt_connected = not rc.is_failure if hasattr(rc, "is_failure") else rc == 0
        registry.mqtt_error = "" if registry.mqtt_connected else f"broker refused: {rc}"
        if registry.mqtt_connected:
            client.subscribe([(settings.announce_topic, 1), (settings.event_topic, 1),
                              (settings.status_topic, 1), (settings.state_topic, 0), (settings.log_topic, 0)])

    def on_disconnect(_c, _u, _f, rc, _p=None):
        registry.mqtt_connected = False
        registry.mqtt_error = f"disconnected: {rc}"

    c.on_connect = on_connect
    c.on_disconnect = on_disconnect
    c.on_message = lambda _c, _u, msg: registry.handle(msg.topic, msg.payload, retained=bool(msg.retain))
    try:
        c.connect_async(settings.mqtt_host, settings.mqtt_port, 30)
        c.loop_start()
    except Exception as e:  # noqa: BLE001
        registry.mqtt_error = f"cannot reach {settings.mqtt_host}:{settings.mqtt_port}: {e}"
        return None
    return c
