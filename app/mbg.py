# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""A node in the gateway (MBG): its template, made from its spec, and the
device that reads it. docs/mbg-integration.md.

The gateway reads a node over MQTT with no code of its own for nodes: a
template maps each entity's topic (…/switch/relay_1/state) to a register, the
node's ~/status says whether it is alive (protocol.availability), and the
device reads the gateway's own broker (broker "@gateway", no password copied).

Who owns the template now, as with a configuration (specs.py):
- managed:  what this service last sent — it may send a new one;
- edited:   someone changed it in MBG since — not overwritten unless told to;
- foreign:  a template with that id this service never sent — never touched;
- missing:  sent once, gone from MBG now — sent again.

The record of what was sent is data/mbg/<mac>.json: the template's hash as
MBG returned it, the device's id, and each entity's register address, so an
entity keeps its address (and its history) when others come and go. An
address belongs to the entity's id (`switch:pump`), not its topic: renamed,
it keeps its address and what the user set on it in MBG. Records from
before keyed by topic are taken over on the next send.

Writing (docs/adr/0012): each output's register also says where MBG publishes
its command (…/switch/relay_1/command) and the template has a command per
output, verified by the entity's state. MBG runs one only once an operator
enabled it on the device, behind its own write gates.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import nodespec

log = logging.getLogger(__name__)

AUTHOR = "multi-bus-gateway-esphome"
GATEWAY_BROKER = "@gateway"               # MBG: the broker the gateway itself publishes to
AVAILABILITY = {"topic": "~/status", "online": "online", "offline": "offline"}
# the announcement's numbers worth a register (docs/mqtt-contract.md)
_DIAGNOSTICS = (("rssi", "Wi-Fi signal", "dBm", 0), ("uptime", "Uptime", "s", 0))
_CATEGORY = {"switch": "outputs", "number": "outputs", "select": "outputs", "binary_sensor": "inputs",
             "sensor": "measurements"}
# a node's own outputs that report as binary sensors (a buzzer's muted state)
_OUTPUT_KINDS = ("buzzer_muted",)
_CATEGORIES = {"outputs": {"label": "Outputs", "order": 1}, "inputs": {"label": "Inputs", "order": 2},
               "measurements": {"label": "Measurements", "order": 3}, "buses": {"label": "Buses", "order": 4},
               "diagnostics": {"label": "Diagnostics", "order": 5}}
ON_OFF = {"0": "OFF", "1": "ON"}
# docs/adr/0012: MBG publishes an output's ESPHome command and reads
# its state back; how long it waits for the read-back
SETTLE_S = 3


class GatewayError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def template_id(mac: str) -> str:
    return f"esphome_node_{mac}"


def topic_of(e: Dict) -> str:
    return f"~/{e['component']}/{e['object_id']}/state"


def key_of(e: Dict) -> str:
    """What an entity's register address belongs to: its id, kept across renames."""
    return f"{e['component']}:{e['id']}"


def _tolerance(step: float) -> float:
    return round(float(step) / 2, 6)


def writes_of(e: Dict, name: str) -> Tuple[Dict, Optional[Dict]]:
    """What MBG writes to an entity (docs/adr/0012): the register's
    write fields and its command, or ({}, None) for an entity the node only
    publishes (inputs, sensors, buses). Nothing is invented: the payload is
    ESPHome's own command for that component, the bounds are the entity's
    own, the read-back is its state; the node's interlocks and fail-safe stay
    the guard. A command is named like its register, so its channel (MBG
    derives one per written register) is the register's name too."""
    comp, oid = e["component"], e["object_id"]
    if e.get("thermostat"):
        # a local thermostat's relay: its mode select is what MBG writes (docs/adr/0013)
        return {}, None
    value = {"label": e["name"], "required": True}
    cmd: Dict[str, Any] = {"label": e["name"], "writes": [{"register": name, "value": "${value}"}],
                           "settle_s": SETTLE_S, "verify": [{"read": name, "expect": "${value}"}],
                           "confirm": True}
    if comp == "switch":                      # a relay or an output: OFF/ON
        reg = {"write_topic": f"~/switch/{oid}/command", "write_payload": "${label}", "writable": True,
               "write_allowed": [0, 1]}
        cmd.update(params={"value": {**value, "min": 0, "max": 1}}, on="${value} == 1")
    elif comp == "select":                    # a buzzer's pattern or a thermostat's mode, by its option's text
        top = len(e["options"]) - 1
        reg = {"write_topic": f"~/select/{oid}/command", "write_payload": "${label}", "writable": True,
               "write_allowed": list(range(top + 1))}
        cmd["params"] = {"value": {**value, "min": 0, "max": top}}
    elif comp == "number":                    # a PWM or DAC level, within the number's own range
        reg = {"write_topic": f"~/number/{oid}/command", "write_payload": "${value}", "writable": True,
               "write_min": e["min"], "write_max": e["max"]}
        cmd["params"] = {"value": {**value, "unit": e["unit"], "min": e["min"], "max": e["max"]}}
        cmd["verify"][0]["tolerance"] = _tolerance(e["step"])
    elif e.get("button"):                     # a buzzer muted by its button: a press, not a value
        # no verify: muted reads ON only while a pattern sounds, so a press at
        # pattern off changes nothing MBG can read back; a press is a pulse,
        # never folded into another (MBG ADR-0018); muting needs no confirmation
        reg = {"write_topic": f"~/button/{e['button']['object_id']}/command", "write_payload": "PRESS",
               "write_allowed": [1]}
        cmd = {"label": e["button"]["name"], "writes": [{"register": name, "value": 1}], "settle_s": 0, "confirm": False, "coalesce": False}
    else:
        return {}, None
    return reg, cmd


def make_template(spec: Dict, profiles: Dict[str, Dict], addresses: Optional[Dict[str, int]] = None,
                  version: int = 1) -> Tuple[Dict, Dict[str, int]]:
    """The node's MBG template, and each register's address by its key.

    A register is named by its entity's meaning (a canonical or user field of
    MBG) when it has one, else by its id. ``addresses`` are the ones sent
    before: an entity keeps its address, a new one takes the next free. A
    record keyed by topic (as before) gives its address to the entity on
    that topic, once."""
    board = profiles[spec["board"]]
    addresses = dict(addresses or {})
    nxt = max(addresses.values(), default=0) + 1
    rows, used = [], {}
    commands: Dict[str, Dict] = {}
    claimed = {v for k, v in addresses.items() if not k.startswith("~/")}

    def address(key: str, legacy: str) -> int:
        nonlocal nxt
        if key not in addresses:
            old = addresses.get(legacy)
            if old is not None and old not in claimed:
                addresses[key] = old
            else:
                addresses[key] = nxt
                nxt += 1
            claimed.add(addresses[key])
        used[key] = addresses[key]
        return addresses[key]

    for e in nodespec.entities(spec, profiles):
        topic = topic_of(e)
        bus = e["kind"] in ("can_signal", "bridge_client")
        r: Dict[str, Any] = {
            "address": address(key_of(e), topic),
            "name": e["meaning"] or (f"{e['id']}_client" if e["kind"] == "bridge_client" else e["id"]),
            "label": e["name"], "topic": topic, "poll_group": "push",
            "category": "buses" if bus else "outputs" if e["kind"] in _OUTPUT_KINDS else _CATEGORY[e["component"]],
            "description": f"{e['component']} '{e['name']}' ({e['kind']}), published by the node on change",
        }
        if e["binary"]:
            r.update(data_type="uint16", enum=dict(ON_OFF))
        elif e.get("options"):              # a select: its options by index (a buzzer's pattern)
            r.update(data_type="uint16", enum={str(n): o for n, o in enumerate(e["options"])})
        else:
            r["data_type"] = "float"
            if e["unit"]:
                r["unit"] = e["unit"]
            if e["decimals"] is not None:
                r["suggested_display_precision"] = int(e["decimals"])
        write, cmd = writes_of(e, r["name"])
        r.update(write)
        if cmd:
            commands[r["name"]] = cmd
        rows.append(r)
    for key, label, unit, dec in _DIAGNOSTICS:
        rows.append({"address": address(f"announce:{key}", f"~/announce#{key}"), "name": f"node_{key}", "label": label,
                     "unit": unit, "data_type": "float", "topic": "~/announce", "json_path": key,
                     "poll_group": "push", "category": "diagnostics", "suggested_display_precision": dec,
                     "description": f"the node's announcement ({key}), every 60 s"})
    name = spec.get("friendly_name") or spec["name"]
    tpl = {"device_template": {
        "schema_version": 1, "id": template_id(spec["mac"]), "name": f"{name} (ESPHome node)",
        "vendor": "ESPHome node", "model": board.get("name") or board["id"],
        "version": f"1.0.{int(version)}", "author": AUTHOR,
        "description": (f"Made by the nodes service from the configuration '{spec['name']}' on "
                        f"{board.get('name') or board['id']} (MAC {spec['mac']}). Change the node at /nodes and "
                        "send it to MBG again from there; an edit made here stops those updates."),
        "source_document": "docs/mbg-integration.md (multi-bus-gateway-esphome)",
        "protocol": {"transports": ["mqtt"], "availability": dict(AVAILABILITY)},
        "poll_groups": {"push": {"interval": 60, "description": "the node publishes on change; nothing is polled"}},
        "categories": {k: v for k, v in _CATEGORIES.items() if any(r["category"] == k for r in rows)},
        "display": {"glance": [r["name"] for r in rows if r["category"] != "diagnostics"][:6]},
        "notes": [{"level": "info", "text": "Generated from the node's configuration: edit the node at /nodes, "
                                            "not this template, or its updates stop."}],
        "registers": rows,
    }}
    if commands:                             # a node with no outputs: the template it always had
        tpl["device_template"]["commands"] = commands
    if not tpl["device_template"]["display"]["glance"]:
        del tpl["device_template"]["display"]
    return tpl, used


def rows_sha(spec: Dict, profiles: Dict[str, Dict], rec: Optional[Dict] = None) -> str:
    """What the node's registers would be now, as a hash (records sent before
    content_sha)."""
    tpl, _ = make_template(spec, profiles, (rec or {}).get("addresses"))
    rows = tpl["device_template"]["registers"]
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16]


def content_sha(spec: Dict, profiles: Dict[str, Dict], rec: Optional[Dict] = None) -> str:
    """The whole template the node would get now but its version: its name,
    model, categories and registers. A friendly name changed alone is a change
    too."""
    tpl, _ = make_template(spec, profiles, (rec or {}).get("addresses"))
    t = dict(tpl["device_template"])
    t.pop("version", None)
    return hashlib.sha256(json.dumps(t, sort_keys=True).encode()).hexdigest()[:16]


def outdated(spec: Dict, profiles: Dict[str, Dict], rec: Optional[Dict]) -> bool:
    """The node changed since it was sent to MBG."""
    if not rec or not spec:
        return False
    if rec.get("content_sha"):
        return rec["content_sha"] != content_sha(spec, profiles, rec)
    return rec.get("rows_sha") != rows_sha(spec, profiles, rec)


def template_sha(tpl: Dict) -> str:
    """The template as MBG keeps it, for comparing (MBG's export, minus the
    read-only flag it adds)."""
    t = dict((tpl or {}).get("device_template") or {})
    t.pop("builtin", None)
    return hashlib.sha256(json.dumps(t, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Gateway:
    """MBG's API, with this service's token (Authorization: Bearer)."""

    def __init__(self, url: str, token: str, timeout_s: float = 15.0):
        u = urllib.parse.urlparse(url or "")
        if u.scheme not in ("http", "https") or not u.netloc:
            raise GatewayError(f"MBG_URL is not a URL: {url!r}", 503)
        self.base = f"{u.scheme}://{u.netloc}"
        self.token = token
        self.timeout_s = timeout_s

    def call(self, method: str, path: str, body: Any = None, ok=(200,)) -> Tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.build_opener(_NoRedirect()).open(req, timeout=self.timeout_s) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as e:
            try:
                status, raw = e.code, e.read()
            finally:
                e.close()
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise GatewayError(f"MBG unreachable at {self.base}: {getattr(e, 'reason', e)}")
        try:
            doc = json.loads(raw) if raw else None
        except ValueError:
            doc = raw.decode("utf-8", "replace")[:300]
        if status in (401, 403):
            raise GatewayError("MBG refused this service's token (MBG_TOKEN): make one in MBG → Settings → "
                               "Security → Service tokens, role admin", 502)
        if status not in ok:
            detail = doc.get("detail") if isinstance(doc, dict) else doc
            if isinstance(detail, dict) and detail.get("errors"):
                detail = "; ".join(map(str, detail["errors"]))
            raise GatewayError(f"MBG {method} {path}: {status} {detail}", 502)
        return status, doc

    def get(self, path: str) -> Optional[Any]:
        """A GET that may find nothing (404 → None)."""
        status, doc = self.call("GET", path, ok=(200, 404))
        return None if status == 404 else doc


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class Link:
    """Nodes in the gateway: the records of what was sent, and sending."""

    def __init__(self, root: Path, gateway_factory):
        self.root = root
        self._gw = gateway_factory           # () -> Gateway, or raises GatewayError (not configured)
        self._lock = threading.Lock()

    # ── records ─────────────────────────────────────────────────────────────
    def _path(self, mac: str) -> Path:
        return self.root / f"{mac}.json"

    def record(self, mac: str) -> Optional[Dict]:
        try:
            return json.loads(self._path(mac).read_text())
        except (OSError, ValueError):
            return None

    def _save(self, mac: str, rec: Dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self._path(mac).with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, indent=1))
        tmp.replace(self._path(mac))

    # ── state ───────────────────────────────────────────────────────────────
    def status(self, mac: str) -> Dict:
        """Where the node stands in MBG: its template's owner, its device and
        how MBG sees it. Read live from MBG."""
        rec = self.record(mac)
        gw = self._gw()
        tid = (rec or {}).get("template_id") or template_id(mac)
        tpl = gw.get(f"/api/device-templates/{urllib.parse.quote(tid)}")
        if tpl is None:
            owner = "missing" if rec else "none"
        elif not rec:
            owner = "foreign"
        else:
            owner = "managed" if template_sha(tpl) == rec.get("template_sha") else "edited"
        out: Dict[str, Any] = {"template_id": tid, "template": owner, "record": rec}
        did = (rec or {}).get("device_id")
        if did:
            devices = (gw.get("/api/devices") or {}).get("devices") or []
            d = next((x for x in devices if x.get("id") == did), None)
            out["device"] = None if d is None else {
                "id": did, "name": d.get("name"), "enabled": d.get("enabled"),
                "health": d.get("data_health") or d.get("health"), "connected": d.get("connected")}
        return out

    def fields(self) -> Dict[str, Dict]:
        """MBG's canonical and user fields (name → {unit, description, user})."""
        doc = self._gw().get("/api/canonical-fields") or {}
        return {n: {"unit": f.get("unit") or "", "description": f.get("description") or "",
                    "user": bool(f.get("user"))}
                for n, f in (doc.get("fields") or {}).items()}

    # ── sending ─────────────────────────────────────────────────────────────
    def send(self, spec: Dict, profiles: Dict[str, Dict], by: str, device_id: str = "",
             force: bool = False) -> Dict:
        """Send the node's template to MBG, and make its device the first
        time (disabled: the user turns it on in MBG). A template edited in
        MBG, or one this service did not make, is not overwritten unless
        ``force``. An existing device gets the new registers, keeping what
        the user set on the ones it had."""
        mac = spec["mac"]
        with self._lock:
            gw = self._gw()
            st = self.status(mac)
            rec = st["record"] or {}
            if rec.get("spec") and (rec.get("retired") or rec["spec"] != spec["name"]) and not force:
                # a node configured anew must not inherit, unseen, the device of the one it had
                raise GatewayError(
                    f"MBG still reads this node as device {rec.get('device_id')!r}, sent from the configuration "
                    f"{rec['spec']!r}" + (" (retired)" if rec.get("retired") else "")
                    + f": sending {spec['name']!r} would take that device over. Remove it in MBG, or send with "
                      "force to take it over", 409)
            if st["template"] in ("edited", "foreign") and not force:
                raise GatewayError(
                    f"the template {st['template_id']} was "
                    + ("edited in MBG since it was sent" if st["template"] == "edited"
                       else "not made by this service")
                    + ": sending would overwrite it (send again with force to do so)", 409)
            did = rec.get("device_id") or device_id or spec["name"]
            # every refusal before anything is written: a refused send changes nothing in MBG
            devices = (gw.get("/api/devices") or {}).get("devices") or []
            existing = next((x for x in devices if x.get("id") == did), None)
            # ours: the device this record names, or the one a send that broke off was making
            ours = did in (rec.get("device_id"), rec.get("pending_device"))
            if existing is not None and not ours:
                raise GatewayError(f"MBG already has a device '{did}' this service did not make: "
                                   "choose another id", 409)
            version = int(rec.get("version", 0)) + 1
            tpl, used = make_template(spec, profiles, rec.get("addresses"), version)
            # every address still reserved (gone entities' too: never given to another);
            # a key by topic whose address an id took over goes
            addresses = {k: v for k, v in (rec.get("addresses") or {}).items()
                         if not (k.startswith("~/") and v in used.values())}
            addresses.update(used)
            gw.call("POST", "/api/device-templates", tpl)
            sent = gw.get(f"/api/device-templates/{urllib.parse.quote(template_id(mac))}")
            new = {"template_id": template_id(mac), "template_sha": template_sha(sent or tpl),
                   "device_id": rec.get("device_id"), "addresses": addresses, "version": version,
                   "spec": spec["name"], "rows_sha": rows_sha(spec, profiles, {"addresses": addresses}),
                   "content_sha": content_sha(spec, profiles, {"addresses": addresses}),
                   "sent_at": time.time(), "by": by}
            if existing is None:
                # the template is in MBG: recorded now, with the device being made, so a
                # send that breaks off after this point can be sent again
                self._save(mac, {**new, "pending_device": did})
                gw.call("POST", "/api/devices", {
                    "id": did, "name": spec.get("friendly_name") or spec["name"], "enabled": False,
                    "template": template_id(mac),
                    "connection": {"protocol": "mqtt", "broker": GATEWAY_BROKER, "port": 1883,
                                   "topic": f"mbg/nodes/{mac}"}})
                created = True
            else:
                self._save(mac, {**new, "device_id": did})
                self._sync_registers(gw, did, tpl)
                created = False
            self._save(mac, {**new, "device_id": did})
            return {"status": "created" if created else "updated", "device_id": did,
                    "template_id": template_id(mac), "registers": len(used)}

    def retire(self, mac: str) -> Optional[Dict]:
        """Its configuration was retired: MBG still has its template and device
        (removing a device is MBG's to do), and the record says so."""
        with self._lock:
            rec = self.record(mac)
            if rec and not rec.get("retired"):
                rec.update(retired=True, retired_at=time.time())
                self._save(mac, rec)
            return rec

    def _sync_registers(self, gw: Gateway, did: str, tpl: Dict) -> None:
        """A device's registers follow its node: rows of entities still there
        keep what the user set (dashboard, InfluxDB, thresholds) and take the
        template's new description; new entities are added, gone ones dropped.
        A row is its entity's by address, which a rename keeps; by topic
        for rows without one. What the template generates (names, topic,
        category) follows the template; what the user set stays."""
        q = urllib.parse.quote(did)
        cur = [r for r in (gw.get(f"/api/registers/selected?device={q}") or {}).get("registers") or []
               if isinstance(r, dict)]
        by_addr = {r.get("address"): r for r in cur if r.get("address") is not None}
        by_topic = {(r.get("topic"), r.get("json_path") or ""): r for r in cur}
        rows = []
        for t in tpl["device_template"]["registers"]:
            row = dict(by_addr.get(t["address"]) or by_topic.get((t["topic"], t.get("json_path") or "")) or {})
            row.update({k: t[k] for k in ("address", "name", "label", "data_type", "topic", "poll_group",
                                          "description", "category") if k in t})
            row["json_path"] = t.get("json_path", "")
            row["unit"] = t.get("unit", "")
            row["enum"] = t.get("enum")
            row["suggested_display_precision"] = t.get("suggested_display_precision")
            rows.append(row)
        gw.call("POST", f"/api/registers/selected?device={q}", rows)
