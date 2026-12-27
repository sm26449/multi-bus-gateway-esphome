# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""A node's spec — a board and a list of IO — and the ESPHome YAML made from it.

The spec is the wizard's model (docs/node-spec.md). `check(spec)` says what is
wrong (errors: nothing is written) and what to watch (warnings: written
anyway; ESPHome's `validate` is the final word). `render(spec)` writes plain,
deterministic ESPHome YAML: the same spec always gives the same bytes, so the
content hash says whether a build is current and whether someone edited the
file by hand since.

Entity topics follow ESPHome's own convention under the node's prefix
mbg/nodes/<mac>: …/switch/<id>/state and …/command, …/sensor/<id>/state, and
so on; …/status is online/offline (birth and will). docs/mqtt-contract.md.
"""
from __future__ import annotations

import functools
import hashlib
import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

import yaml

from . import boards as boards_mod
from . import bootstrap, components

SPEC_VERSION = 1
KINDS = ("relay", "output", "status_led", "input", "onewire", "adc", "pulse", "pwm", "dac", "serial_bridge", "can",
         "buzzer")
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")          # ESPHome name; the node keeps it literally
# names a configuration may never take: the compiler's own files beside them
RESERVED_NAMES = frozenset({"secrets"})
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_MAC_RE = re.compile(r"^[0-9a-f]{12}$")
_ADDR_RE = re.compile(r"^0x[0-9a-f]{16}$")
_ATTENUATIONS = ("0db", "2.5db", "6db", "12db")
_FAILSAFE_RANGE = (10, 3600)
# what each kind needs from its pin
_NEEDS = {
    "relay": ("output",), "output": ("output",), "status_led": ("output",), "pwm": ("output", "pwm"),
    "input": ("input",), "onewire": ("output",), "adc": ("adc",), "pulse": ("input", "interrupt"), "dac": ("dac",),
    "buzzer": ("output",),
}
# a board's fixed IO kind → the spec kinds that may use it
_FIXED_KINDS = {"relay": {"relay", "output"}, "output": {"relay", "output"}, "status_led": {"status_led", "led"},
                "led": {"status_led", "output"}, "button": {"input"}, "input": {"input"}, "analog_in": {"adc"},
                "dac": {"dac"}, "onewire_port": {"onewire"}, "buzzer": {"buzzer"}}
# an expander chip: its ESPHome hub, and the key its pins are written under
_HUB = {"pcf8574": "pcf8574", "pcf8575": "pcf8574", "mcp23017": "mcp23017", "74hc595": "sn74hc595",
        "pca9685": "pca9685", "gp8403": "gp8403"}
_PIN_KEY = {"pcf8574": "pcf8574", "pcf8575": "pcf8574", "mcp23017": "mcp23xxx", "74hc595": "sn74hc595"}
# a serial bridge: the UARTs a chip has beside its log port (UART0), and the line settings
_UARTS = {"esp32": 2, "esp32s3": 2, "esp32s2": 1, "esp32c3": 1, "esp32c6": 1, "esp8266": 0}
_BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
_PARITY = ("NONE", "EVEN", "ODD")
_BUSY_PORTS = {3232: "OTA", 6053: "the ESPHome API", 8266: "OTA"}
BRIDGE_PORT = 4196                      # a transparent converter's usual port: MBG's LAN find probes it
CAN_PORT = 4296                         # a CAN bus's SLCAN port (no standard one)
CAN_RATES = ("10KBPS", "20KBPS", "50KBPS", "100KBPS", "125KBPS", "250KBPS", "500KBPS", "800KBPS", "1000KBPS")
# a DAC terminal's full scale: the wizard sets volts, not a percentage
_MEANING_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_DAC_FULL = {"0-10V": (10, "V"), "0-5V": (5, "V"), "0-3.3V": (3.3, "V")}
# a buzzer (docs/adr/0011): its patterns, in the select's order, and its limits
BUZZER_PATTERNS = ("off", "warning", "critical")
_COMMS_LOSS_RANGE = (60, 86400)
_TONE_RANGE = (100, 20000)
_GUARD_RANGE = (-40, 60)                # °C: a frost guard's thresholds
GUARD_MODES = ("failsafe", "always")    # a guard: only while MQTT is lost, or a local thermostat (docs/adr/0013)
THERMOSTAT_MODES = ("auto", "on", "off")  # an "always" guard's mode select: its sensors, or forced
_FORCE_RANGE = (60, 86400)              # s: a forced on/off returns to auto after this
FORCE_S = 43200


# ── a small YAML writer: deterministic, quoting every free text ──────────────
# a word from a profile or a spec written as it is (a clock, a rate, an
# address): one short token, never a newline, a tag (!include…) or YAML syntax
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:+-]{1,40}$")
_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _tok(v: Any) -> "Raw":
    s = str(v)
    if not _TOKEN_RE.match(s):
        raise ValueError(f"{s[:40]!r} is not a plain value")
    return Raw(s)


def one_line(v: Any) -> str:
    """Text for a comment (YAML or C++): one line, printable only."""
    return " ".join("".join(c for c in str(v) if c.isprintable() or c in "\n\t").split())


class Raw(str):
    """Written as is: tags (!include, !lambda, !secret) and literal numbers."""


class Block(str):
    """A multi-line literal (C++ for a lambda), written as a `|-` block."""


_PLAIN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-/]*$")
_YAML_WORDS = {"y", "n", "yes", "no", "on", "off", "true", "false", "null", "~"}


def _scalar(v: Any) -> str:
    if isinstance(v, Raw):
        return str(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    s = str(v)
    if _PLAIN_RE.match(s) and s.lower() not in _YAML_WORDS:
        return s
    return json.dumps(s, ensure_ascii=False)        # a JSON string is a valid YAML double-quoted scalar


def dump(obj: Any, indent: int = 0) -> str:
    pad = "  " * indent
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not _KEY_RE.match(str(k)):       # a key from a profile (an Ethernet block) is a word, nothing more
                raise ValueError(f"{str(k)[:40]!r} is not a key")
            if isinstance(v, Block):
                body = "".join(f"{pad}  {line}\n" if line else "\n" for line in str(v).splitlines())
                out.append(f"{pad}{k}: |-\n{body}")
            elif isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{k}:\n{dump(v, indent + 1)}")
            elif isinstance(v, (dict, list)):
                out.append(f"{pad}{k}: {'{}' if isinstance(v, dict) else '[]'}\n")
            else:
                out.append(f"{pad}{k}: {_scalar(v)}\n")
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict) and item:
                first = dump(item, indent + 1)
                out.append(f"{pad}- {first[len(pad) + 2:]}")
            else:
                out.append(f"{pad}- {_scalar(item)}\n")
    return "".join(out)


# ── checking ─────────────────────────────────────────────────────────────────
def _num(v, lo=None, hi=None) -> Optional[float]:
    """A number (JSON's: not a string, not true/false), finite, within lo–hi;
    else None. A string or NaN that passed here failed later as a 500."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    x = float(v)
    if lo is not None and x < lo or hi is not None and x > hi:
        return None
    return x


def _take_group(b: Dict, label: str, seen: Dict) -> List[str]:
    """A board bus in an exclusive group (one transceiver, two uses): the
    first to take the group has it, a UART or a CAN alike."""
    grp = b.get("exclusive_group")
    if not grp:
        return []
    other = seen.get(("group", grp))
    if other:
        return [f"{label}: bus {b['id']} shares {grp!r} with {other}'s: only one at a time"]
    seen[("group", grp)] = label
    return []


def check(spec: Dict, profiles: Dict[str, Dict], chips: Dict[str, Dict]) -> Tuple[List[str], List[str]]:
    """(errors, warnings) in words. Errors stop the save; warnings do not."""
    errs: List[str] = []
    warns: List[str] = []
    name = str(spec.get("name") or "")
    if name in RESERVED_NAMES:
        errs.append(f"name: {name!r} is reserved (a file of the compiler's own)")
    elif not _NAME_RE.match(name):
        errs.append("name: 1–24 lower-case letters, digits or '-', starting with a letter or digit "
                    "(it becomes the node's network name)")
    if not _MAC_RE.match(str(spec.get("mac") or "")):
        errs.append("mac: the node's MAC, 12 hex digits — from the node list or Connect & identify "
                    "(its topics are mbg/nodes/<mac>/…)")
    board = profiles.get(str(spec.get("board") or ""))
    if board is None:
        return errs + [f"board: unknown {spec.get('board')!r}"], warns
    fs = spec.get("failsafe_s", 60)
    if fs is None or isinstance(fs, bool) or (fs != 0 and _num(fs, *_FAILSAFE_RANGE) is None):
        errs.append(f"failsafe_s: 0 (off) or {_FAILSAFE_RANGE[0]}–{_FAILSAFE_RANGE[1]} seconds")
    pins = {p["gpio"]: p for p in boards_mod.pins_of(board, chips)}
    fixed = {f["gpio"]: f for f in board.get("fixed") or [] if "gpio" in f}
    seen_ids, seen_names, seen_pins = set(), set(), {}
    io_list = spec.get("io") or []
    if not isinstance(io_list, list):
        return errs + ["io: a list"], warns
    guarded = _guard_sensors(io_list)
    for i, io in enumerate(io_list):
        if not isinstance(io, dict):
            errs.append(f"IO #{i + 1}: an object (kind, id, name…)")
            continue
        for k in ("sensors", "signals"):
            if k in io and not (isinstance(io[k], list) and all(isinstance(x, dict) for x in io[k])):
                errs.append(f"{io.get('name') or f'IO #{i + 1}'}: {k} is a list of objects")
                io = {x: y for x, y in io.items() if x != k}
        kind = io.get("kind")
        label = io.get("name") or io.get("id") or f"IO #{i + 1}"
        if kind not in KINDS:
            errs.append(f"{label}: kind must be one of {', '.join(KINDS)}")
            continue
        iid = str(io.get("id") or "")
        if not _ID_RE.match(iid) or iid.startswith("mbg_"):
            errs.append(f"{label}: id must be 1–32 of a–z, 0–9, _ starting with a letter (not mbg_…)")
        elif iid in seen_ids:
            errs.append(f"{label}: id {iid!r} is used twice")
        elif kind != "status_led" and boards_mod.name_clash(iid):     # a status LED's id is never written
            errs.append(f"{label}: {boards_mod.name_clash(iid)}")
        seen_ids.add(iid)
        if kind != "status_led":
            nm = str(io.get("name") or "").strip()
            if not nm or len(nm) > 60:
                errs.append(f"{iid}: a name of 1–60 characters")
            elif nm.lower() in seen_names:
                errs.append(f"{iid}: the name {nm!r} is used twice (it makes the topic)")
            seen_names.add(nm.lower())
        if kind == "can":
            e, w = _check_can(io, label, board, pins, seen_pins, seen_ids, seen_names)
            errs.extend(e)
            warns.extend(w)
            continue
        if kind == "serial_bridge":
            e, w = _check_bridge(io, label, board, pins, seen_pins, spec)
            errs.extend(e)
            warns.extend(w)
            continue
        if "expander" in io:
            e, w = _check_expander(io, kind, label, board, seen_pins)
            errs.extend(e)
            warns.extend(w)
            continue
        g = io.get("gpio")
        if kind == "adc" and board["family"] == "esp8266":
            # the ESP8266's one ADC is its own pin, A0 — not a GPIO
            if g != "A0":
                errs.append(f"{label}: the ESP8266 measures on A0 only (gpio: \"A0\")")
            elif "A0" in seen_pins:
                errs.append(f"{label}: A0 is already {seen_pins['A0']}")
            seen_pins["A0"] = label
            errs.extend(_check_kind(kind, io, label, {"gpio": "A0"}, board))
            continue
        pin = pins.get(g) if isinstance(g, int) else None
        if pin is None:
            errs.append(f"{label}: GPIO{g} is not a pin of this board's chip")
            continue
        if g in seen_pins:
            errs.append(f"{label}: GPIO{g} is already {seen_pins[g]}")
            continue
        seen_pins[g] = label
        if pin["state"] == "unusable":
            errs.append(f"{label}: GPIO{g} is not usable ({pin.get('why')})")
            continue
        if pin["state"] == "reserved":
            errs.append(f"{label}: GPIO{g} is reserved on this board ({pin.get('why')})")
            continue
        if pin["state"] == "fixed":
            f = fixed[g]
            if kind not in _FIXED_KINDS.get(f["kind"], set()):
                errs.append(f"{label}: GPIO{g} is the board's {f['name']} ({f['kind']}), not a {kind}")
                continue
            if inverted(io, board) != bool(f.get("inverted", False)):
                errs.append(f"{label}: GPIO{g} is wired {'active-low' if f.get('inverted') else 'active-high'} "
                            "on this board")
            warns.extend(_board_says(f, label))
        for need in _NEEDS[kind]:
            if need == "adc" and not pin.get("adc"):
                errs.append(f"{label}: GPIO{g} has no ADC")
            elif need == "dac" and not pin.get("dac"):
                errs.append(f"{label}: GPIO{g} has no DAC (only the ESP32's 25/26 and the S2's 17/18 do)")
            elif need not in ("adc", "dac") and not pin.get(need, True):
                errs.append(f"{label}: GPIO{g} cannot be {('an ' if need[0] in 'aeiou' else 'a ')}{need} pin")
        errs.extend(_check_kind(kind, io, label, pin, board, guarded))
        # the pin's caveats that concern this use of it: ADC ones only for an ADC
        warns.extend(f"{label} on GPIO{g}: {w}" for w in pin.get("warnings") or []
                     if (kind == "adc" or "ADC" not in w)
                     and not (w.startswith("input only") and kind in ("input", "adc", "pulse")))
    errs.extend(_check_meanings([x for x in io_list if isinstance(x, dict)]))
    e, w = _check_local(spec, [x for x in io_list if isinstance(x, dict)])
    errs.extend(e)
    warns.extend(w)
    if not errs:
        errs.extend(_check_entities(spec, profiles))
    return errs, warns


def guard_sensor_ids(g: Dict) -> List[str]:
    """The sensors a guard reads: its `sensor`, then `more_sensors` (the
    coldest of them decides; docs/adr/0013)."""
    more = g.get("more_sensors") if isinstance(g.get("more_sensors"), list) else []
    return [str(g.get("sensor"))] + [str(m) for m in more]


def guard_mode(x: Dict) -> str:
    """A relay's guard: "failsafe" (only while MQTT is lost, ADR 0011), "always"
    (a local thermostat, ADR 0013), or "" (none)."""
    g = x.get("guard")
    return (g.get("mode") or "failsafe") if isinstance(g, dict) else ""


def _guard_sensors(io_list: List) -> frozenset:
    """The sensor ids the spec's frost guards read."""
    return frozenset(sid for x in io_list if isinstance(x, dict) and isinstance(x.get("guard"), dict)
                     for sid in guard_sensor_ids(x["guard"]))


def _check_local(spec: Dict, io_list: List[Dict]) -> Tuple[List[str], List[str]]:
    """What the node does by itself (docs/adr/0011): one buzzer, its mute
    input; a frost guard's sensor, thresholds and the fail-safe it rides on."""
    errs: List[str] = []
    warns: List[str] = []
    enabled = [x for x in io_list if x.get("enabled", True)]
    buzzers = [x for x in enabled if x.get("kind") == "buzzer"]
    for x in buzzers[1:]:
        errs.append(f"{x.get('name') or x.get('id')}: one buzzer per node ({buzzers[0].get('name')} is it)")
    inputs = {x.get("id") for x in enabled if x.get("kind") == "input"}
    for x in buzzers:
        mi = x.get("mute_input")
        if mi is not None and mi not in inputs:
            errs.append(f"{x.get('name') or x.get('id')}: mute_input: {mi!r} is not an input of this node")
    sensors = {}
    for x in enabled:
        if x.get("kind") == "onewire":
            for s in x.get("sensors") or []:
                if isinstance(s, dict):
                    sensors[str(s.get("id"))] = s
    fs = spec.get("failsafe_s", 60)
    for x in io_list:
        if "guard" not in x:
            continue
        label = x.get("name") or x.get("id")
        g = x["guard"]
        if x.get("kind") not in ("relay", "output"):
            errs.append(f"{label}: a guard is for a relay or an output")
            continue
        if not isinstance(g, dict):
            errs.append(f"{label}: guard: {{sensor, on_below, off_above}}")
            continue
        sid = g.get("sensor")
        mode = g.get("mode") or "failsafe"
        lo, hi = _num(g.get("on_below"), *_GUARD_RANGE), _num(g.get("off_above"), *_GUARD_RANGE)
        if mode not in GUARD_MODES:
            errs.append(f"{label}: guard: mode is one of {', '.join(GUARD_MODES)}")
        more = g.get("more_sensors", [])
        if not isinstance(more, list):
            errs.append(f"{label}: guard: more_sensors is a list of 1-Wire sensor ids")
            more = []
        ids = guard_sensor_ids({**g, "more_sensors": more})
        if len(set(ids)) != len(ids):
            errs.append(f"{label}: guard: a sensor is named twice")
        for one in ids:
            if one not in sensors:
                errs.append(f"{label}: guard: {one!r} is not a 1-Wire sensor of this node (add it to a bus's "
                            "sensors; its address may come later)")
        if lo is None or hi is None:
            errs.append(f"{label}: guard: on_below and off_above are °C, {_GUARD_RANGE[0]} to {_GUARD_RANGE[1]}")
        elif lo >= hi:
            errs.append(f"{label}: guard: on_below must be below off_above (the band between them holds the relay "
                        "as it is)")
        if mode == "always":
            if "force_s" in g and _num(g.get("force_s"), *_FORCE_RANGE) is None:
                errs.append(f"{label}: guard: force_s is {_FORCE_RANGE[0]}–{_FORCE_RANGE[1]} s")
            if not fs:
                # the fail-safe is what returns a forced OFF to auto when the gateway is gone
                errs.append(f"{label}: guard: a local thermostat needs the fail-safe (set failsafe_s): it returns a "
                            "forced mode to auto when MQTT is lost")
        else:
            if "force_s" in g:
                errs.append(f"{label}: guard: force_s is for mode always (a forced on/off returns to auto)")
            if more:
                errs.append(f"{label}: guard: more_sensors is for mode always (the fail-safe guard reads one sensor)")
            if not fs:
                errs.append(f"{label}: guard: it takes over when the fail-safe does: set failsafe_s")
        if errs or not x.get("enabled", True):
            continue
        if mode == "always":
            fsec = int(_num(g.get("force_s", FORCE_S)))
            warns.append(f"{label}: local thermostat: the node drives it from the coldest of {', '.join(ids)}: ON "
                         f"below {_f(lo)} °C, OFF above {_f(hi)} °C, whether MQTT is up or not. A sensor missing "
                         f"or unreadable means ON. Its mode (auto/on/off) is set from MBG or this page; a forced "
                         f"on/off returns to auto after {fsec} s, and at once when the fail-safe holds (MQTT lost {int(fs)} s)")
            for one in ids:
                if not sensors[one].get("address"):
                    warns.append(f"{label}: the thermostat's sensor {one} has no address yet: it is not read, so the "
                                 "relay is ON in auto — add the sensor's address when the bus finds it")
            continue
        warns.append(f"{label}: frost guard: once MQTT has been lost {int(fs)} s, the node drives it from {sid}: ON "
                     f"below {_f(lo)} °C, OFF above {_f(hi)} °C, instead of the fail-safe's OFF. A sensor missing or "
                     "unreadable means ON (toward frost protection). When MQTT returns it goes OFF until MBG "
                     "switches it again")
        if not sensors[str(sid)].get("address"):
            warns.append(f"{label}: the guard's sensor {sid} has no address yet: it is not read, so the relay is ON "
                         "while the guard holds — add the sensor's address when the bus finds it")
    return errs, warns


def _check_entities(spec: Dict, profiles: Dict[str, Dict]) -> List[str]:
    """What the configuration publishes, as a whole: two entities on one topic
    ("Pump 1" and "Pump_1" are both pump_1), or two registers of one name in
    MBG (an id that is another's generated one), would be refused by ESPHome
    at build time or mixed up by MBG."""
    errs: List[str] = []
    topics: Dict[Tuple[str, str], str] = {}
    registers: Dict[str, str] = {"node_rssi": "the node's Wi-Fi signal", "node_uptime": "the node's uptime"}
    for e in entities(spec, profiles):
        key = (e["component"], e["object_id"])
        if key in topics:
            errs.append(f"{e['name']}: makes the same topic as {topics[key]} (…/{e['component']}/{e['object_id']}): "
                        "rename one")
        topics.setdefault(key, e["name"])
        reg = e["meaning"] or (f"{e['id']}_client" if e["kind"] == "bridge_client" else e["id"])
        if reg in registers and registers[reg] != e["name"]:
            errs.append(f"{e['name']}: its register in MBG would be named {reg!r}, as {registers[reg]}'s: "
                        "change its id or meaning")
        registers.setdefault(reg, e["name"])
    return errs


def ids_twice(yaml_text: str) -> List[str]:
    """Every `id:` the configuration declares, once: an IO's id against the
    ones generated for others (pump_out, bus_uart, bus_client…) and the 1-Wire
    sensors'. ESPHome refuses a duplicate only when it builds."""
    from .components import _AnyTag
    try:
        doc = yaml.load(yaml_text or "", Loader=_AnyTag)  # noqa: S506 — a SafeLoader that ignores tags
    except yaml.YAMLError:
        return []
    seen: Dict[str, int] = {}

    def walk(x: Any, action: bool = False) -> None:
        # under an action (number.set: {id: …}, mqtt.publish…) an id names
        # what it acts on: a reference, not a declaration
        if isinstance(x, dict):
            v = x.get("id")
            if isinstance(v, str) and not action:
                seen[v] = seen.get(v, 0) + 1
            for k, y in x.items():
                walk(y, "." in str(k))
        elif isinstance(x, list):
            for y in x:
                walk(y, action)
    walk(doc)
    return [f"the id {k!r} is declared {n} times in the configuration: rename the IO or sensor that has it"
            for k, n in sorted(seen.items()) if n > 1]


def _check_meanings(io_list: List[Dict]) -> List[str]:
    """A meaning names a reading by the gateway's canonical or user field:
    once per node, and never another reading's own name (the template names
    each register by its meaning, else by its id)."""
    carriers = [x for x in io_list if isinstance(x, dict)]
    for x in list(carriers):
        carriers += [s for s in (x.get("sensors") or []) + (x.get("signals") or []) if isinstance(s, dict)]
    ids = {str(x.get("id")) for x in carriers}
    errs, seen = [], {}
    for x in carriers:
        m = x.get("meaning")
        if not m:
            continue
        label = x.get("name") or x.get("id")
        if not isinstance(m, str) or not _MEANING_RE.match(m):
            errs.append(f"{label}: meaning {m!r} is not a field name (a–z, 0–9, _)")
        elif m in seen:
            errs.append(f"{label}: the meaning {m!r} is already {seen[m]}'s (once per node)")
        elif m in ids and m != x.get("id"):
            errs.append(f"{label}: the meaning {m!r} is another reading's id")
        else:
            seen[m] = label
    return errs


def _board_says(f: Dict, label: str) -> List[str]:
    """What the board profile warns about one of its terminals."""
    out = []
    if f.get("disputed"):
        out.append(f"{label}: the board's facts are disputed: {f['disputed']}")
    if f.get("kind") == "analog_in" and not (f.get("electrical") or {}).get("scale"):
        rng = (f.get("electrical") or {}).get("range")
        out.append(f"{label}: the board gives no scale for this terminal{f' ({rng})' if rng else ''}: it reads the "
                   "pin's volts — set multiply/offset after measuring a known value")
    return out


def _check_expander(io: Dict, kind: str, label: str, board: Dict, seen: Dict) -> Tuple[List[str], List[str]]:
    """An IO on one of the board's expander pins: the chip must carry the kind,
    and a pin the board wires keeps its function and polarity."""
    exps = {e["id"]: e for e in board.get("expanders") or []}
    e = exps.get(io.get("expander"))
    if e is None:
        return [f"{label}: this board has no expander {io.get('expander')!r}"], []
    chip, n = e["chip"], io.get("pin")
    count = boards_mod.EXPANDER_PINS.get(chip, 8)
    if not isinstance(n, int) or not 0 <= n < count:
        return [f"{label}: a {chip} has pins 0–{count - 1}"], []
    where = f"{e['id']} pin {n}"
    if (e["id"], n) in seen:
        return [f"{label}: {where} is already {seen[(e['id'], n)]}"], []
    seen[(e["id"], n)] = label
    if kind not in boards_mod.EXPANDER_KINDS.get(chip, ()):
        return [f"{label}: a {chip} pin cannot be a {kind} "
                f"(it carries {', '.join(boards_mod.EXPANDER_KINDS.get(chip, ())) or 'nothing the wizard makes'})"], []
    errs, warns = [], []
    f = next((x for x in board.get("fixed") or [] if x.get("expander") == e["id"] and x.get("pin") == n), None)
    if f is not None:
        if kind not in _FIXED_KINDS.get(f["kind"], set()):
            errs.append(f"{label}: {where} is the board's {f['name']} ({f['kind']}), not a {kind}")
        elif inverted(io, board) != bool(f.get("inverted", False)):
            errs.append(f"{label}: {where} is wired {'active-low' if f.get('inverted') else 'active-high'} "
                        "on this board")
        warns.extend(_board_says(f, label))
    if kind == "input":
        pull = io.get("pull", "none")
        if pull == "down" or (pull == "up" and chip != "mcp23017"):
            errs.append(f"{label}: a {chip} pin has no internal pull-{pull} (pull: none"
                        f"{'' if chip != 'mcp23017' else ' or up'})")
        if _num(io.get("debounce_ms", 50), 0, 10000) is None:
            errs.append(f"{label}: debounce_ms 0–10000")
    elif kind in ("relay", "output") and io.get("interlock") and not _ID_RE.match(str(io["interlock"])):
        errs.append(f"{label}: interlock is a group name (a–z, 0–9, _)")
    return errs, warns


def _bridge_pins(io: Dict, board: Dict) -> Dict[str, Any]:
    """tx, rx and flow_control (DE) of a serial bridge: its board bus's, or its own."""
    if io.get("bus"):
        b = next((x for x in board.get("buses") or [] if x.get("id") == io["bus"]), {})
        return {k: b.get(k) for k in ("tx", "rx", "flow_control") if isinstance(b.get(k), int)}
    return {k: io[k] for k in ("tx", "rx", "flow_control") if k in io}


def _check_bridge(io: Dict, label: str, board: Dict, pins: Dict, seen: Dict, spec: Dict) -> Tuple[List[str], List[str]]:
    """A UART on a TCP port (firmware/components/mbg_serial_bridge): on a board
    bus or on free GPIOs, within the chip's UARTs, on a port of its own."""
    errs, warns = [], []
    family = board["family"]
    bridges = [x for x in spec.get("io") or [] if x.get("kind") == "serial_bridge" and x.get("enabled", True)]
    if not _UARTS.get(family):
        return [f"{label}: the {family}'s only UART is its log and programming port — no serial bridge"], []
    if io in bridges and bridges.index(io) >= _UARTS[family]:
        errs.append(f"{label}: the {family} has {_UARTS[family]} UART(s) beside its log port")
    if io.get("bus"):
        b = next((x for x in board.get("buses") or [] if x.get("id") == io["bus"]), None)
        if b is None or b.get("type") != "uart":
            return errs + [f"{label}: {io['bus']!r} is not a UART bus of this board"], warns
        if ("bus", b["id"]) in seen:
            return errs + [f"{label}: bus {b['id']} is already {seen[('bus', b['id'])]}"], warns
        seen[("bus", b["id"])] = label
        errs.extend(_take_group(b, label, seen))
        # RS232 has a wire each way; only a half-duplex line (RS485) turns around
        full_duplex = "232" in f"{b.get('label', '')} {b['id']}"
        if not full_duplex and not isinstance(b.get("flow_control"), int) and not b.get("transceiver"):
            warns.append(f"{label}: the board names no DE pin and no transceiver: it must turn the line around by "
                         "itself (auto-direction), or nothing answers")
        if b.get("note"):
            warns.append(f"{label}: the board says: {b['note']}")
    else:
        for role, need in (("tx", "output"), ("rx", "input"), ("flow_control", "output")):
            if role not in io:
                if role != "flow_control":
                    errs.append(f"{label}: a {role} pin (or a UART bus of the board)")
                continue
            g = io[role]
            pin = pins.get(g) if isinstance(g, int) else None
            if pin is None:
                errs.append(f"{label}: {role} GPIO{g} is not a pin of this board's chip")
            elif g in seen:
                errs.append(f"{label}: {role} GPIO{g} is already {seen[g]}")
            elif pin["state"] != "free":
                errs.append(f"{label}: {role} GPIO{g} is {pin['state']} ({pin.get('why') or 'not free'})")
            elif not pin.get(need, True):
                errs.append(f"{label}: {role} GPIO{g} cannot be an {need}")
            else:
                seen[g] = f"{label} ({role})"
                warns.extend(f"{label} {role} on GPIO{g}: {w}" for w in pin.get("warnings") or [] if "ADC" not in w)
        if "flow_control" not in io:
            warns.append(f"{label}: no DE pin: the transceiver must turn the line around by itself (auto-direction)")
    access = io.get("mqtt", "none")
    if access not in ("none", "read", "read_write"):
        errs.append(f"{label}: mqtt is none, read or read_write")
    if not io.get("tcp", True) and access == "none":
        errs.append(f"{label}: neither a TCP port nor MQTT: nothing would reach this bus")
    if access == "read_write":
        warns.append(f"{label}: MQTT may write to the bus (Modbus functions 5, 6, 16 and raw frames): anyone who may "
                     "publish to this node's command topic can change the devices on it")
    if io.get("baud", 9600) not in _BAUDS:
        errs.append(f"{label}: baud is one of {', '.join(map(str, _BAUDS))}")
    if io.get("parity", "NONE") not in _PARITY:
        errs.append(f"{label}: parity is NONE, EVEN or ODD")
    if io.get("data_bits", 8) not in (7, 8) or io.get("stop_bits", 1) not in (1, 2):
        errs.append(f"{label}: data_bits 7 or 8, stop_bits 1 or 2")
    if "answer_ms" in io and _num(io["answer_ms"], 100, 10000) is None:
        errs.append(f"{label}: answer_ms 100–10000 (at least MBG's timeout for the devices on this bus)")
    errs.extend(_check_port(io, label, BRIDGE_PORT, seen))
    return errs, warns


def _check_port(io: Dict, label: str, default: int, seen: Dict) -> List[str]:
    if not io.get("tcp", True):
        return []
    errs = []
    port = io.get("port", default)
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        errs.append(f"{label}: port 1024–65535")
    elif port in _BUSY_PORTS:
        errs.append(f"{label}: port {port} is {_BUSY_PORTS[port]}'s")
    elif ("port", port) in seen:
        errs.append(f"{label}: port {port} is already {seen[('port', port)]}")
    else:
        seen[("port", port)] = label
    return errs


def _can_bus(io: Dict, board: Dict) -> Dict:
    """A CAN bus's controller: the board's bus, or the ESP32's own on the spec's pins."""
    if io.get("bus"):
        return next((b for b in board.get("buses") or [] if b.get("id") == io["bus"]), {})
    return {"driver": "esp32_can", "tx": io.get("tx"), "rx": io.get("rx")}


_SIGNAL_ORDERS = ("little", "big")


def _check_can(io: Dict, label: str, board: Dict, pins: Dict, seen: Dict, ids: set, names: set) -> Tuple[List[str], List[str]]:
    """A CAN bus: its controller (the ESP32's TWAI, one per chip, or an
    MCP2515 of the board), the bridge's port, what may be sent, and the
    signals decoded on the node."""
    errs, warns = [], []
    if board["family"] == "esp8266":
        return [f"{label}: the ESP8266 has no CAN controller"], []
    cb = _can_bus(io, board)
    if io.get("bus"):
        if cb.get("type") != "can":
            return [f"{label}: {io['bus']!r} is not a CAN bus of this board"], []
        if ("bus", cb["id"]) in seen:
            return [f"{label}: bus {cb['id']} is already {seen[('bus', cb['id'])]}"], []
        seen[("bus", cb["id"])] = label
        errs.extend(_take_group(cb, label, seen))
        if cb.get("note"):
            warns.append(f"{label}: the board says: {cb['note']}")
    else:
        for role, need in (("tx", "output"), ("rx", "input")):
            g = io.get(role)
            pin = pins.get(g) if isinstance(g, int) else None
            if pin is None:
                errs.append(f"{label}: a {role} pin (or a CAN bus of the board)")
            elif g in seen:
                errs.append(f"{label}: {role} GPIO{g} is already {seen[g]}")
            elif pin["state"] != "free":
                errs.append(f"{label}: {role} GPIO{g} is {pin['state']} ({pin.get('why') or 'not free'})")
            elif not pin.get(need, True):
                errs.append(f"{label}: {role} GPIO{g} cannot be an {need}")
            else:
                seen[g] = f"{label} ({role})"
        warns.append(f"{label}: the ESP32's CAN needs a transceiver (SN65HVD230, TJA1051…) between these pins and "
                     "CAN-H/L")
    if cb.get("driver", "esp32_can") == "esp32_can":
        if ("twai",) in seen:
            errs.append(f"{label}: the chip has one CAN controller (TWAI), already {seen[('twai',)]}")
        seen[("twai",)] = label
    if io.get("bit_rate", "500KBPS") not in CAN_RATES:
        errs.append(f"{label}: bit_rate is one of {', '.join(CAN_RATES)}")
    errs.extend(_check_port(io, label, CAN_PORT, seen))
    allow = bool(io.get("allow_tx", False))
    try:
        tx_ids = [_can_id(i) for i in io.get("tx_ids") or []]
        if any(not 0 <= i <= 0x1FFFFFFF for i in tx_ids):
            raise ValueError
    except (TypeError, ValueError):
        errs.append(f"{label}: tx_ids are CAN ids (numbers, or strings like \"0x351\")")
        tx_ids = []
    if io.get("mqtt_send") and not allow:
        errs.append(f"{label}: sending from MQTT needs allow_tx")
    if allow:
        warns.append(f"{label}: the node may transmit on this bus{' (only ' + ', '.join(f'0x{i:X}' for i in tx_ids) + ')' if tx_ids else ''}: "
                     "a wrong frame can stop an inverter or a charger"
                     + ("" if tx_ids else " — list the ids it may send (tx_ids)"))
    else:
        warns.append(f"{label}: listen-only: the node cannot transmit, not even an acknowledgement — on a bus with "
                     "a single other device, that device sees errors")
    if not io.get("tcp", True) and not io.get("signals") and not io.get("mqtt_send"):
        errs.append(f"{label}: no TCP port, no signals, no MQTT: nothing would use this bus")
    for sg in io.get("signals") or []:
        sl = f"{label} › {sg.get('name') or sg.get('id') or 'signal'}"
        sid = str(sg.get("id") or "")
        if not _ID_RE.match(sid) or sid.startswith("mbg_"):
            errs.append(f"{sl}: id must be 1–32 of a–z, 0–9, _ starting with a letter (not mbg_…)")
        elif sid in ids:
            errs.append(f"{sl}: id {sid!r} is used twice")
        elif boards_mod.name_clash(sid):
            errs.append(f"{sl}: {boards_mod.name_clash(sid)}")
        ids.add(sid)
        nm = str(sg.get("name") or "").strip()
        if not nm or len(nm) > 60:
            errs.append(f"{sl}: a name of 1–60 characters")
        elif nm.lower() in names:
            errs.append(f"{sl}: the name {nm!r} is used twice (it makes the topic)")
        names.add(nm.lower())
        try:
            cid = _can_id(sg.get("can_id"))
            if not 0 <= cid <= (0x1FFFFFFF if sg.get("ext") else 0x7FF):
                raise ValueError
        except (TypeError, ValueError):
            errs.append(f"{sl}: can_id: 11 bits (0x000–0x7FF), or 29 with ext")
        b, n = sg.get("byte", 0), sg.get("length", 2)
        if not isinstance(b, int) or not 0 <= b <= 7:
            errs.append(f"{sl}: byte 0–7")
        elif "bit" in sg:
            if not isinstance(sg["bit"], int) or not 0 <= sg["bit"] <= 7:
                errs.append(f"{sl}: bit 0–7")
        elif not isinstance(n, int) or not 1 <= n <= 8 or b + n > 8:
            errs.append(f"{sl}: length 1–8 bytes, within the frame's 8")
        if sg.get("order", "little") not in _SIGNAL_ORDERS:
            errs.append(f"{sl}: order is little or big")
        for k in ("scale", "offset"):
            if k in sg and _num(sg[k]) is None:
                errs.append(f"{sl}: {k} must be a number")
        if _num(sg.get("throttle_s", 1), 0, 3600) is None:
            errs.append(f"{sl}: throttle_s 0–3600")
    return errs, warns


def _check_kind(kind: str, io: Dict, label: str, pin: Dict, board: Dict, guarded: frozenset = frozenset()) -> List[str]:
    e = []
    if kind == "buzzer":
        tone = io.get("tone_hz", 0)
        if tone != 0 and (isinstance(tone, bool) or _num(tone, *_TONE_RANGE) is None):
            e.append(f"{label}: tone_hz: 0 (an active buzzer) or {_TONE_RANGE[0]}–{_TONE_RANGE[1]} (a passive one)")
        elif tone and pin.get("pwm") is False:
            e.append(f"{label}: GPIO{pin['gpio']} cannot be a pwm pin (tone_hz)")
        cl = io.get("comms_loss_s", 600)
        if cl != 0 and (isinstance(cl, bool) or _num(cl, *_COMMS_LOSS_RANGE) is None):
            e.append(f"{label}: comms_loss_s: 0 (off) or {_COMMS_LOSS_RANGE[0]}–{_COMMS_LOSS_RANGE[1]} seconds "
                     "(a broker or gateway restart must not sound it)")
    elif kind == "input":
        if io.get("pull", "none") not in ("up", "down", "none"):
            e.append(f"{label}: pull is up, down or none")
        elif io.get("pull", "none") != "none" and not pin.get("pull"):
            e.append(f"{label}: GPIO{pin['gpio']} has no internal pull resistor — use an external one, pull: none")
        if _num(io.get("debounce_ms", 50), 0, 10000) is None:
            e.append(f"{label}: debounce_ms 0–10000")
    elif kind == "onewire":
        for s in io.get("sensors") or []:
            if not s.get("address") and s.get("id") in guarded:
                pass                    # a placeholder: a guard's sensor not discovered yet (_check_local)
            elif not _ADDR_RE.match(str(s.get("address") or "").lower()):
                e.append(f"{label}: sensor {s.get('name')!r}: address like 0x1100000000000128")
            if not _ID_RE.match(str(s.get("id") or "")) or not str(s.get("name") or "").strip():
                e.append(f"{label}: every sensor needs an id and a name")
            elif boards_mod.name_clash(s.get("id")):
                e.append(f"{label}: sensor {boards_mod.name_clash(s.get('id'))}")
        if _num(io.get("update_s", 30), 1, 86400) is None:
            e.append(f"{label}: update_s 1–86400")
    elif kind == "adc":
        if board["family"] != "esp8266" and io.get("attenuation", "12db") not in _ATTENUATIONS:
            e.append(f"{label}: attenuation is one of {', '.join(_ATTENUATIONS)}")
        for k in ("multiply", "offset"):
            if k in io and _num(io[k]) is None:
                e.append(f"{label}: {k} must be a number")
        if _num(io.get("update_s", 10), 1, 86400) is None:
            e.append(f"{label}: update_s 1–86400")
    elif kind == "pulse":
        if "multiply" in io and _num(io["multiply"]) is None:
            e.append(f"{label}: multiply must be a number")
        if _num(io.get("update_s", 60), 1, 86400) is None:
            e.append(f"{label}: update_s 1–86400")
    elif kind == "pwm":
        if _num(io.get("frequency_hz", 1000), 1, 40000) is None:
            e.append(f"{label}: frequency_hz 1–40000")
    elif kind in ("relay", "output"):
        if io.get("interlock") and not _ID_RE.match(str(io["interlock"])):
            e.append(f"{label}: interlock is a group name (a–z, 0–9, _)")
    return e


# ── rendering ────────────────────────────────────────────────────────────────
def inverted(io: Dict, board: Optional[Dict] = None) -> bool:
    """The IO's polarity: its own `inverted` when it says, else the board's
    for the terminal it sits on. One rule for the checks and the YAML: a spec
    that leaves it out on an active-low relay must never be rendered
    active-high, where OFF would energise the relay."""
    if "inverted" in io:
        return bool(io["inverted"])
    f = _fixed_at(board, io) if board else None
    return bool((f or {}).get("inverted", False))


def _pin(io: Dict, mode: Optional[Dict] = None, board: Optional[Dict] = None) -> Any:
    inv = inverted(io, board)
    if "expander" in io:
        e = _expander(board, io)
        d: Dict[str, Any] = {_PIN_KEY[e["chip"]]: e["id"], "number": io["pin"]}
        if e["chip"] != "74hc595":                  # a shift register's pins are outputs, and take no mode
            d["mode"] = mode or {"output": True}
        if inv:
            d["inverted"] = True
        return d
    num = f"GPIO{io['gpio']}"
    if not inv and not mode:
        return Raw(num)
    d = {"number": Raw(num)}
    if mode:
        d["mode"] = mode
    if inv:
        d["inverted"] = True
    return d


def _expander(board: Dict, io: Dict) -> Dict:
    return next(e for e in board.get("expanders") or [] if e["id"] == io["expander"])


@functools.lru_cache(maxsize=1)
def _chips() -> Dict[str, Dict]:
    return boards_mod.load_chips()


def _board_pin(board: Dict, g: int) -> Any:
    """A pin the board itself chose (a bus, a boot-time line): a strapping pin
    is the board's decision, so ESPHome's warning about it is silenced."""
    pin = next((p for p in _chips()[board["family"]]["pins"] if p["gpio"] == g), {})
    if "strapping" in (pin.get("limitations") or []):
        return {"number": Raw(f"GPIO{g}"), "ignore_strapping_warning": True}
    return Raw(f"GPIO{g}")


def _fixed_at(board: Dict, io: Dict) -> Optional[Dict]:
    for f in board.get("fixed") or []:
        if ("expander" in io and f.get("expander") == io["expander"] and f.get("pin") == io.get("pin")) or \
                ("expander" not in io and "gpio" in f and f["gpio"] == io.get("gpio")):
            return f
    return None


def _hubs(board: Dict, io: List[Dict]) -> Dict[str, Any]:
    """The I2C buses and expander chips the enabled IO sits on (and only those)."""
    used = {x["expander"] for x in io if "expander" in x}
    exps = [e for e in board.get("expanders") or [] if e["id"] in used]
    buses = {b["id"]: b for b in board.get("buses") or []}
    out: Dict[str, Any] = {}
    i2c = []
    for bid in dict.fromkeys(e["bus"] for e in exps if e.get("bus")):
        b = buses[bid]
        d = {"id": b["id"], "sda": _board_pin(board, b["sda"]), "scl": _board_pin(board, b["scl"])}
        if b.get("frequency"):
            d["frequency"] = _tok(b["frequency"])
        i2c.append(d)
    if i2c:
        out["i2c"] = i2c
    for e in exps:
        hub = _HUB[e["chip"]]
        if e["chip"] == "74hc595":
            d = {"id": e["id"], "data_pin": _board_pin(board, e["data"]), "clock_pin": _board_pin(board, e["clock"]),
                 "latch_pin": _board_pin(board, e["latch"])}
            if isinstance(e.get("oe"), int):
                d["oe_pin"] = _board_pin(board, e["oe"])
            d["sr_count"] = 1
        else:
            d = {"id": e["id"], "i2c_id": e["bus"], "address": _tok(e["address"].lower())}
            if e["chip"] in ("pcf8574", "pcf8575"):
                d["pcf8575"] = e["chip"] == "pcf8575"
            elif e["chip"] == "gp8403":
                d["voltage"] = _tok(e.get("voltage", "10V"))
            elif e["chip"] == "pca9685":
                d["frequency"] = Raw("1000Hz")
        out.setdefault(hub, []).append(d)
    return out


def _dac_output(board: Dict, x: Dict, family: str) -> Dict:
    oid = f"{x['id']}_out"
    if "expander" in x:
        e = _expander(board, x)
        if e["chip"] == "gp8403":
            return {"platform": "gp8403", "id": oid, "gp8403_id": e["id"], "channel": x["pin"]}
        return {"platform": "pca9685", "id": oid, "pca9685_id": e["id"], "channel": x["pin"]}
    return {"platform": "esp32_dac", "id": oid, "pin": Raw(f"GPIO{x['gpio']}")}


def level_range(board: Dict, x: Dict) -> Tuple[float, str, float]:
    """A level output's number (PWM, DAC): its full scale, unit and step. The
    number goes from 0 to full; MBG writes within it (docs/adr/0012)."""
    if x["kind"] == "pwm":
        return 100, "%", 1
    rng = ((_fixed_at(board, x) or {}).get("electrical") or {}).get("range")
    full, unit = _DAC_FULL.get(rng, (100, "%"))
    return full, unit, 0.1 if unit == "V" else 1


def _level(oid: str, name: str, xid: str, full: float, unit: str, step) -> Dict:
    """A 0..full number that sets an output's level (PWM in %, a DAC in volts)."""
    return {"platform": "template", "id": xid, "name": name, "min_value": 0, "max_value": _f(full),
            "step": Raw(repr(step)) if isinstance(step, float) else step, "optimistic": True, "restore_value": False, "initial_value": 0,
            "unit_of_measurement": unit,
            "set_action": [{"output.set_level": {"id": oid, "level": Raw(f"!lambda 'return x / {float(full)!r};'")}}]}


def _f(v) -> Raw:
    x = float(v)
    return Raw(repr(int(x)) if x.is_integer() else repr(x))


def config_name(spec: Dict) -> str:
    return f"{spec['name']}.yaml"


def render(spec: Dict, profiles: Dict[str, Dict], broker: str, port: int, ota_base: str) -> str:
    """The configuration's YAML. Call check() first: this assumes a valid spec."""
    board = profiles[spec["board"]]
    family = board["family"]
    mac = spec["mac"]
    prefix = f"mbg/nodes/{mac}"
    core = bootstrap.core_yaml(broker, port, ota_base)
    io = [x for x in spec.get("io") or [] if x.get("enabled", True)]
    by = {k: [x for x in io if x["kind"] == k] for k in KINDS}

    doc: Dict[str, Any] = {}
    doc.update(_hubs(board, io))
    switches = [{"platform": "gpio", "id": x["id"], "name": x["name"], "pin": _pin(x, board=board),
                 "restore_mode": "ALWAYS_OFF" if x["kind"] == "relay" else x.get("restore_mode", "ALWAYS_OFF")}
                for x in by["relay"] + by["output"]]
    groups: Dict[str, List[str]] = {}
    for x in by["relay"] + by["output"]:
        if x.get("interlock"):
            groups.setdefault(x["interlock"], []).append(x["id"])
    for sw in switches:
        grp = next((ids for ids in groups.values() if sw["id"] in ids and len(ids) > 1), None)
        if grp:
            sw["interlock"] = Raw("[" + ", ".join(grp) + "]")
            sw["interlock_wait_time"] = Raw("500ms")
    if by["status_led"]:
        doc["status_led"] = {"pin": _pin(by["status_led"][0], board=board)}
    # lines the board needs at a level whatever the IO (its own, never in the fail-safe)
    inits = [{"platform": "gpio", "id": f"mbg_init_{i['gpio']}", "pin": _board_pin(board, i["gpio"]), "internal": True,
              "restore_mode": "ALWAYS_ON" if i["level"] == "high" else "ALWAYS_OFF"}
             for i in board.get("init") or []]
    # a pulse (a chip's reset): held from setup (800), released synchronously at
    # boot priority 750, before the chips it held are set up (700, bus_sections)
    pulses = [i for i in board.get("init") or [] if i.get("pulse_ms")]
    on_boot = [{"lambda": Block("\n".join(
        f"delay({int(i['pulse_ms'])});  // {one_line(i['why'])}\nid(mbg_init_{i['gpio']}).toggle();" for i in pulses))}] \
        if pulses else []
    if switches or inits:
        doc["switch"] = inits + switches
    if by["input"]:
        doc["binary_sensor"] = []
        for x in by["input"]:
            pull = x.get("pull", "none")
            mode = {"input": True, **({"pullup": True} if pull == "up" else {}),
                    **({"pulldown": True} if pull == "down" else {})}
            b = {"platform": "gpio", "id": x["id"], "name": x["name"], "pin": _pin(x, mode, board)}
            ms = int(_num(x.get("debounce_ms", 50)) or 0)
            if ms:
                b["filters"] = [{"delayed_on_off": Raw(f"{ms}ms")}]
            if x.get("device_class"):
                b["device_class"] = x["device_class"]
            if any(z.get("mute_input") == x["id"] for z in by["buzzer"]):
                b["on_press"] = [{"button.press": f"{by['buzzer'][0]['id']}_mute"}]
            doc["binary_sensor"].append(b)
    if by["onewire"]:
        doc["one_wire"] = [{"platform": "gpio", "id": x["id"], "pin": Raw(f"GPIO{x['gpio']}")} for x in by["onewire"]]
    sensors = []
    for x in by["onewire"]:
        for s in x.get("sensors") or []:
            if not s.get("address"):
                continue                # a placeholder (a guard's sensor not discovered yet): not read
            sensors.append({"platform": "dallas_temp", "one_wire_id": x["id"], "address": _tok(s["address"].lower()),
                            "id": s["id"], "name": s["name"],
                            "update_interval": Raw(f"{int(_num(x.get('update_s', 30)))}s")})
    for x in by["adc"]:
        s = {"platform": "adc", "id": x["id"], "name": x["name"],
             "pin": Raw("A0" if family == "esp8266" else f"GPIO{x['gpio']}")}
        if family != "esp8266":
            s["attenuation"] = _tok(x.get("attenuation", "12db"))
        s["update_interval"] = Raw(f"{int(_num(x.get('update_s', 10)))}s")
        # the board's divider first (pin volts → the terminal's quantity), then the user's own
        scale = ((_fixed_at(board, x) or {}).get("electrical") or {}).get("scale") or {}
        flt = []
        if scale.get("calibrate_linear"):
            flt.append({"calibrate_linear": [Raw(p) for p in scale["calibrate_linear"] if re.match(r"^-?[0-9.]+ -> -?[0-9.]+$", str(p))]})
        for k in ("multiply", "offset"):
            if k in scale:
                flt.append({k: _f(scale[k])})
        if "multiply" in x:
            flt.append({"multiply": _f(x["multiply"])})
        if "offset" in x:
            flt.append({"offset": _f(x["offset"])})
        if flt:
            s["filters"] = flt
        if x.get("unit") or scale.get("unit"):
            s["unit_of_measurement"] = x.get("unit") or scale["unit"]
        if "decimals" in x:
            s["accuracy_decimals"] = int(x["decimals"])
        sensors.append(s)
    for x in by["pulse"]:
        s = {"platform": "pulse_counter", "id": x["id"], "name": x["name"], "pin": Raw(f"GPIO{x['gpio']}"),
             "update_interval": Raw(f"{int(_num(x.get('update_s', 60)))}s")}
        if "multiply" in x:
            s["filters"] = [{"multiply": _f(x["multiply"])}]
        if x.get("unit"):
            s["unit_of_measurement"] = x["unit"]
        sensors.append(s)
    if sensors:
        doc["sensor"] = sensors
    outputs, numbers = [], []
    for x in by["pwm"]:
        if "expander" in x:                         # a PCA9685 channel: the chip sets the frequency
            o = {"platform": "pca9685", "id": f"{x['id']}_out", "pca9685_id": x["expander"], "channel": x["pin"]}
        else:
            o = {"platform": "ledc" if family != "esp8266" else "esp8266_pwm", "id": f"{x['id']}_out", "pin": _pin(x, board=board),
                 "frequency": Raw(f"{int(_num(x.get('frequency_hz', 1000)))}Hz")}
        outputs.append(o)
        numbers.append(_level(o["id"], x["name"], x["id"], *level_range(board, x)))
    for x in by["dac"]:
        o = _dac_output(board, x, family)
        outputs.append(o)
        numbers.append(_level(o["id"], x["name"], x["id"], *level_range(board, x)))
    for x in by["buzzer"]:
        outputs.append(_buzzer_output(x, board, family))
    if outputs:
        doc["output"] = outputs
    if numbers:
        doc["number"] = numbers
    local = _buzzer_sections(by["buzzer"][0]) if by["buzzer"] else {}
    for k in ("select", "button", "binary_sensor"):
        if k in local:
            doc.setdefault(k, []).extend(local[k])

    # the buses: serial bridges, CAN, their decoded signals and MQTT commands
    bus, handlers = bus_sections(spec, board, prefix)
    for k, v in bus.items():
        doc.setdefault(k, []).extend(v)

    # 1-Wire: what each bus found (address, family) — reported when MQTT
    # connects and on the onewire_scan command, which searches again, so a
    # sensor added later shows up without a restart. Retained, ESPHome's state
    # layout: …/onewire/<bus>/state (the node ACL covers it)
    scripts: List[Dict] = []
    extra_commands = []
    on_connect: List[Dict] = []
    if by["onewire"]:
        extra_commands.append("onewire_scan")
        scripts.append({"id": "mbg_onewire_report", "then": [
            {"mqtt.publish_json": {"topic": f"{prefix}/onewire/{x['id']}/state", "retain": True,
                                   "payload": Block(_ONEWIRE_REPORT.replace("@BUS@", x["id"]))}}
            for x in by["onewire"]]})
        on_connect.append({"script.execute": "mbg_onewire_report"})
        search = "\n".join(f"id({x['id']})->search();" for x in by["onewire"])
        scan = {"topic": f"{prefix}/cmd", "then": [{"if": {
            "condition": {"lambda": Raw("'return x[\"action\"] == \"onewire_scan\";'")},
            "then": [{"lambda": Block(search)},
                     {"script.execute": "mbg_onewire_report"},
                     {"mqtt.publish_json": {"topic": f"{prefix}/event",
                                            "payload": Block(_ONEWIRE_EVENT)}}]}}]}

    # fail-safe: everything that drives something goes OFF when the broker has
    # been gone this long (a node that cannot be told must not keep a pump on)
    fs = int(spec.get("failsafe_s", 60) or 0)
    # a relay with a frost guard is not switched off: its sensor drives it (docs/adr/0011)
    guarded = [x for x in by["relay"] + by["output"] if guard_mode(x) == "failsafe"] if fs else []
    # a local thermostat (docs/adr/0013) drives its relay whatever MQTT does
    thermostats = [x for x in by["relay"] + by["output"] if guard_mode(x) == "always"]
    own = {x["id"] for x in guarded + thermostats}
    off = [{"switch.turn_off": sw["id"]} for sw in switches if sw["id"] not in own] + \
          [{"number.set": {"id": x["id"], "value": 0}} for x in by["pwm"] + by["dac"]]
    placeholders = {s["id"] for x in by["onewire"] for s in x.get("sensors") or [] if not s.get("address")}
    guards = [{"lambda": Block(_guard_lambda(guarded, placeholders))}] if guarded else []
    # the fail-safe returns a forced thermostat to auto: a forced OFF must not outlive the gateway
    guards += [{"lambda": Block(_thermostat_auto(x))} for x in thermostats]
    thermo = [_thermostat_sections(x, placeholders) for x in thermostats]
    mqtt: Dict[str, Any] = {
        "topic_prefix": prefix,
        "birth_message": {"topic": f"{prefix}/status", "payload": "online", "retain": True},
        "will_message": {"topic": f"{prefix}/status", "payload": "offline", "retain": True},
        # the node's log: warnings and errors; the log_level command raises it
        # for a while (the core). The basic image has none: it does not know
        # its MAC when it is built
        "log_topic": {"topic": f"{prefix}/log", "level": Raw("WARN")},
    }
    boot_late: List[Dict] = []
    if fs and (off or guards):
        # armed at start too (a node that never reaches the broker), and once
        # the time is up it keeps everything off while the broker is gone: an
        # output switched on locally (the node's own page) is off again within
        # 5 s. Reaching the broker stops it.
        on_connect.append({"script.stop": "mbg_failsafe"})
        if guarded:
            # the guard held: its relays go OFF like every other, and MBG decides again
            on_connect.append({"if": {"condition": {"lambda": "return id(mbg_guarding);"},
                                      "then": [{"switch.turn_off": x["id"]} for x in guarded]
                                      + [{"lambda": "id(mbg_guarding) = false;"}]}})
        # ESPHome's client reports every reconnection that fails as a disconnection, one every 5 s or
        # more: only the first may start the count, or it never ends while the broker is down and the
        # network is up (tests/firmware/safety.py)
        mqtt["on_disconnect"] = [{"if": {"condition": {"not": {"script.is_running": "mbg_failsafe"}},
                                         "then": [{"script.execute": "mbg_failsafe"}]}}]
        scripts.append({"id": "mbg_failsafe", "mode": "restart",
                        "then": [{"delay": Raw(f"{fs}s")},
                                 {"while": {"condition": {"not": {"mqtt.connected": {}}},
                                            "then": off + guards + [{"delay": Raw("5s")}]}}]})
        boot_late = [{"if": {"condition": {"not": {"mqtt.connected": {}}},
                             "then": [{"script.execute": "mbg_failsafe"}]}}]
    if on_connect:
        mqtt["on_connect"] = on_connect
    if by["onewire"] or handlers:
        mqtt["on_json_message"] = ([scan] if by["onewire"] else []) + handlers
    if scripts:
        doc["script"] = scripts
    glob = ([{"id": "mbg_guarding", "type": "bool", "initial_value": "false"}] if guarded else []) + \
        local.get("globals", []) + [g for t in thermo for g in t["globals"]]
    if glob:
        doc["globals"] = glob
    if thermo:
        doc.setdefault("select", []).extend(t["select"] for t in thermo)
    intervals = local.get("interval", []) + [t["interval"] for t in thermo]
    if intervals:
        doc["interval"] = intervals

    flash = board.get("flash") or ""
    head = dump({
        "substitutions": {"mbg_family": family, "mbg_image": spec["name"], "mbg_firmware": "configured",
                          "mbg_extra_commands": ",".join(extra_commands)},
        "esphome": {"name": spec["name"], "friendly_name": spec.get("friendly_name") or spec["name"],
                    "project": {"name": "mbg.node", "version": "1"},
                    # the board's flash mode, as its maker's YAML sets it
                    **({"platformio_options": {"board_build.flash_mode": _tok(board["flash_mode"])}}
                       if board.get("flash_mode") else {}),
                    **({"on_boot": ([{"priority": 750, "then": on_boot}] if on_boot else [])
                        + ([{"priority": -100, "then": boot_late}] if boot_late else [])}
                       if on_boot or boot_late else {})},
    })
    body = (head + "\n" + bootstrap.platform_block(family, board["board"]) + "\n" + logger_block(board) + "\n"
            + f"packages:\n  mbg: !include {bootstrap.CORE_FILE}\n"
            + bootstrap.network_yaml(board.get("network", "wifi"), board.get("ethernet"), family)
            + bootstrap.platform_extras(family) + bootstrap.web_page(flash) + components.yaml_block(components_of(spec))
            + "\n# the node's topics: " + prefix + "/… (docs/mqtt-contract.md)\n" + dump({"mqtt": mqtt})
            + "".join("\n" + dump({k: v}) for k, v in doc.items()))
    return bootstrap.stamp("node", board["name"], body, core, f" spec {spec_hash(spec)}")


def _guard_lambda(guarded: List[Dict], placeholders: set) -> str:
    """C++ run with the fail-safe, every 5 s while MQTT is lost: each guarded
    relay ON below its threshold, OFF above the other, as it is between; a
    sensor missing (a placeholder) or NaN means ON (docs/adr/0011)."""
    lines = ["id(mbg_guarding) = true;"]
    for x in guarded:
        g = x["guard"]
        lo, hi = float(g["on_below"]), float(g["off_above"])
        src = "NAN" if g["sensor"] in placeholders else f"id({g['sensor']}).state"
        lines += [f"{{  // {x['id']}: frost guard from {g['sensor']}",
                  f"  float t = {src};",
                  f"  if (std::isnan(t) || t < {lo!r}f) id({x['id']}).turn_on();",
                  f"  else if (t > {hi!r}f) id({x['id']}).turn_off();",
                  "}"]
    return "\n".join(lines)


def _thermostat_auto(x: Dict) -> str:
    """Run with the fail-safe: a forced thermostat back to auto."""
    return (f"// {x['id']}: a forced mode returns to auto while the gateway is away\n"
            f"if (id(mbg_th_{x['id']}_mode) != 0) id({x['id']}_mode).make_call().set_option(\"auto\").perform();")


def _thermostat_sections(x: Dict, placeholders: set) -> Dict[str, Any]:
    """A local thermostat on a relay (docs/adr/0013): a mode select
    auto/on/off (boots auto, never restored), and every 5 s, in auto, the
    relay ON below on_below and OFF above off_above from the coldest of its
    sensors — any sensor missing or NaN means ON; on/off forced, back to auto
    after force_s."""
    g, rid = x["guard"], x["id"]
    lo, hi = float(g["on_below"]), float(g["off_above"])
    force_ms = int(_num(g.get("force_s", FORCE_S))) * 1000
    reads = ", ".join("NAN" if sid in placeholders else f"id({sid}).state" for sid in guard_sensor_ids(g))
    body = f"""// {rid}: local thermostat from the coldest of {", ".join(guard_sensor_ids(g))}
uint32_t now = millis();
int m = id(mbg_th_{rid}_mode);
if (m != 0 && now - id(mbg_th_{rid}_at) >= {force_ms}UL) {{
  id({rid}_mode).make_call().set_option("auto").perform();  // a forced mode does not stay forgotten
  m = 0;
}}
bool want = id({rid}).state;
if (m == 1) want = true;
else if (m == 2) want = false;
else {{
  float t = NAN;
  bool missing = false;
  for (float v : {{{reads}}}) {{
    if (std::isnan(v)) missing = true;
    else if (std::isnan(t) || v < t) t = v;
  }}
  if (missing || t < {lo!r}f) want = true;
  else if (t > {hi!r}f) want = false;
}}
if (want != id({rid}).state) {{
  if (want) id({rid}).turn_on(); else id({rid}).turn_off();
}}"""
    return {
        "globals": [{"id": f"mbg_th_{rid}_mode", "type": "int", "initial_value": "0"},
                    {"id": f"mbg_th_{rid}_at", "type": "uint32_t", "initial_value": "0"}],
        "select": {"platform": "template", "id": f"{rid}_mode", "name": f"{x['name']} mode",
                   "options": list(THERMOSTAT_MODES), "initial_option": "auto", "optimistic": True,
                   "restore_value": False,
                   "on_value": [{"lambda": Block(f"id(mbg_th_{rid}_mode) = (int) i;\nid(mbg_th_{rid}_at) = millis();")}]},
        "interval": {"interval": Raw("5s"), "then": [{"lambda": Block(body)}]},
    }


def _buzzer_output(x: Dict, board: Dict, family: str) -> Dict:
    """The buzzer's pin: on/off for an active buzzer, a tone for a passive one."""
    tone = int(_num(x.get("tone_hz", 0)) or 0)
    if not tone:
        return {"platform": "gpio", "id": f"{x['id']}_out", "pin": _pin(x, board=board)}
    return {"platform": "ledc" if family != "esp8266" else "esp8266_pwm", "id": f"{x['id']}_out",
            "pin": _pin(x, board=board), "frequency": Raw(f"{tone}Hz")}


def _buzzer_sections(x: Dict) -> Dict[str, List]:
    """The buzzer's entities and its pattern player (docs/adr/0011): a select
    off/warning/critical (boots off, never restored), a mute button, a muted
    state, and a 50 ms interval that sounds MBG's pattern unless muted, and the
    node's own warning once MQTT has been lost comms_loss_s."""
    bid, name = x["id"], x["name"]
    on = f"id({bid}_out).set_level(0.5);" if x.get("tone_hz") else f"id({bid}_out).turn_on();"
    cl = int(_num(x.get("comms_loss_s", 600)) or 0)
    comms = ("" if not cl else f"""
// the node's own warning once MQTT has been lost {cl} s (from boot, if it never connected)
static bool lost = true;
static uint32_t lost_at = 0;
static bool comms = false;
if (mqtt::global_mqtt_client->is_connected()) {{
  lost = false;
  comms = false;
}} else if (!lost) {{
  lost = true;
  lost_at = now;
}}
if (lost && !comms && now - lost_at >= {cl * 1000}UL) {{
  comms = true;
  id(mbg_bz_comms_muted) = false;  // a new loss sounds, even after a mute
}}
if (p < 1 && comms && !id(mbg_bz_comms_muted)) p = 1;""")
    player = f"""// {one_line(name)}: MBG's pattern unless muted
uint32_t now = millis();
int p = id(mbg_bz_muted) ? 0 : id(mbg_bz_pattern);{comms}
static int last = -1;
static uint32_t since = 0;
static bool sounding = false;
if (p != last) {{
  last = p;
  since = now;
}}
uint32_t t = now - since;
// warning: one 150 ms beep a minute; critical: beep-beep-beep every 2 s
bool want = p == 2 ? (t % 2000) < 900 && ((t % 2000) / 150) % 2 == 0 : p == 1 ? (t % 60000) < 150 : false;
if (want != sounding) {{
  sounding = want;
  if (want) {on} else id({bid}_out).turn_off();
}}"""
    return {
        "globals": [{"id": "mbg_bz_pattern", "type": "int", "initial_value": "0"},
                    {"id": "mbg_bz_muted", "type": "bool", "initial_value": "false"},
                    {"id": "mbg_bz_comms_muted", "type": "bool", "initial_value": "false"}],
        "select": [{"platform": "template", "id": bid, "name": name, "options": list(BUZZER_PATTERNS),
                    "initial_option": "off", "optimistic": True, "restore_value": False,
                    "on_value": [{"lambda": Block(
                        "// a pattern other than the one muted sounds again\n"
                        "int p = (int) i;\n"
                        "if (p != 0 && p != id(mbg_bz_pattern)) id(mbg_bz_muted) = false;\n"
                        "id(mbg_bz_pattern) = p;")}]}],
        "button": [{"platform": "template", "id": f"{bid}_mute", "name": f"{name} mute",
                    "on_press": [{"lambda": "id(mbg_bz_muted) = true; id(mbg_bz_comms_muted) = true;"}]}],
        "binary_sensor": [{"platform": "template", "id": f"{bid}_muted", "name": f"{name} muted",
                           "lambda": "return id(mbg_bz_muted) && id(mbg_bz_pattern) != 0;"}],
        "interval": [{"interval": Raw("50ms"), "then": [{"lambda": Block(player)}]}],
    }


_NATIVE_USB = ("esp32s2", "esp32s3", "esp32c3", "esp32c6")


def logger_block(board: Dict) -> str:
    """`logger:`. On a chip with USB of its own, ESPHome logs (and Improv, the
    Wi-Fi over the cable, talks) on that USB: a board flashed through a
    USB-serial chip on UART0 instead says so, or Improv never reaches the
    cable the user plugged."""
    if board.get("family") in _NATIVE_USB and board.get("usb") not in (None, "native"):
        return "logger:\n  hardware_uart: UART0\n"
    return "logger:\n"


# the bus's report: every device it found, with its family (the address's low
# byte) — the wizard names the DS18B20s from it
_ONEWIRE_REPORT = """auto found = root["found"].to<JsonArray>();
for (auto addr : id(@BUS@)->get_devices()) {
  char hex[19];
  snprintf(hex, sizeof(hex), "0x%016llx", (unsigned long long) addr);
  JsonObject d = found.add<JsonObject>();
  d["address"] = hex;
  switch (addr & 0xff) {
    case 0x28: d["family"] = "DS18B20"; break;
    case 0x10: d["family"] = "DS18S20"; break;
    case 0x22: d["family"] = "DS1822"; break;
    case 0x3b: d["family"] = "MAX31850"; break;
    default: d["family"] = "other";
  }
}
root["uptime"] = millis() / 1000;"""
_ONEWIRE_EVENT = """root["id"] = x["id"] | "";
root["action"] = "onewire_scan";
root["status"] = "done";
root["detail"] = "the 1-Wire buses were searched again";"""


def components_of(spec: Dict) -> List[str]:
    """Our components (firmware/components/) a spec's configuration loads."""
    kinds = {x.get("kind") for x in spec.get("io") or [] if x.get("enabled", True)}
    return [c for k, c in (("can", "mbg_can_bridge"), ("serial_bridge", "mbg_serial_bridge")) if k in kinds]


def bus_sections(spec: Dict, board: Dict, prefix: str) -> Tuple[Dict[str, List], List[Dict]]:
    """The YAML of a spec's buses: serial bridges and CAN buses, their decoded
    signals and their MQTT commands. ({section: [items]}, [on_json_message
    handlers]). Separate from render() so the host-platform tests build their
    firmware from exactly these sections (tests/firmware/)."""
    io = [x for x in spec.get("io") or [] if x.get("enabled", True)]
    out: Dict[str, List] = {}
    handlers: List[Dict] = []

    def add(section, item):
        out.setdefault(section, []).append(item)

    def mqtt_in(topic, target):
        handlers.append({"topic": topic, "then": [{"lambda": Raw(f"'id({target}).command(x);'")}]})

    def mqtt_out(topic):
        return [{"mqtt.publish": {"topic": topic, "payload": Raw("!lambda 'return x;'")}}]

    for x in (x for x in io if x["kind"] == "serial_bridge"):
        pp = _bridge_pins(x, board)
        pin = (lambda g: _board_pin(board, g)) if x.get("bus") else (lambda g: Raw(f"GPIO{g}"))
        u = {"id": f"{x['id']}_uart", "tx_pin": pin(pp["tx"]), "rx_pin": pin(pp["rx"])}
        if "flow_control" in pp:
            u["flow_control_pin"] = pin(pp["flow_control"])
        u.update({"baud_rate": int(x.get("baud", 9600)), "parity": _tok(x.get("parity", "NONE")),
                  "data_bits": int(x.get("data_bits", 8)), "stop_bits": int(x.get("stop_bits", 1)),
                  "rx_buffer_size": 512})
        add("uart", u)
        tcp = x.get("tcp", True)
        access = x.get("mqtt", "none")
        b = {"id": x["id"], "uart_id": f"{x['id']}_uart", "port": int(x.get("port", BRIDGE_PORT)) if tcp else 0}
        if tcp and "answer_ms" in x:
            b["client_timeout"] = Raw(f"{int(x['answer_ms'])}ms")
        if access != "none":
            b["transactions"] = _tok(access.upper())
            b["on_reply"] = mqtt_out(f"{prefix}/serial/{x['id']}/state")
            mqtt_in(f"{prefix}/serial/{x['id']}/command", x["id"])
        add("mbg_serial_bridge", b)
        if tcp:
            add("binary_sensor", _client_sensor(x["id"], x["name"]))

    for x in (x for x in io if x["kind"] == "can"):
        cb = _can_bus(x, board)
        listen_only = not x.get("allow_tx", False)
        driver = cb.get("driver", "esp32_can")
        c: Dict[str, Any] = {"platform": driver, "id": x["id"]}
        if driver == "mcp2515":
            spi = next(s for s in board.get("buses") or [] if s.get("id") == cb["spi_bus"])
            if not any(s["id"] == spi["id"] for s in out.get("spi", [])):
                add("spi", {"id": spi["id"], "clk_pin": _board_pin(board, spi["clk"]),
                            "mosi_pin": _board_pin(board, spi["mosi"]), "miso_pin": _board_pin(board, spi["miso"])})
            c.update({"spi_id": spi["id"], "cs_pin": _board_pin(board, cb["cs"]),
                      "clock": _tok(cb.get("clock", "8MHZ"))})
            if any(i.get("pulse_ms") for i in board.get("init") or []):
                c["setup_priority"] = 700          # after the board's reset pulse (render(): on_boot 750)
        else:
            pin = (lambda g: _board_pin(board, g)) if x.get("bus") else (lambda g: Raw(f"GPIO{g}"))
            c.update({"tx_pin": pin(cb["tx"]), "rx_pin": pin(cb["rx"])})
        c.update({"can_id": 0, "bit_rate": _tok(x.get("bit_rate", "500KBPS"))})
        # sending off: the controller cannot transmit at all, not even an ACK
        c["mode"] = Raw("LISTENONLY" if listen_only else "NORMAL")
        frames: Dict[Tuple[int, bool], List[Dict]] = {}
        for sg in x.get("signals") or []:
            frames.setdefault((_can_id(sg["can_id"]), bool(sg.get("ext", False))), []).append(sg)
            thr = _num(sg.get("throttle_s", 1)) or 0
            if "bit" in sg:
                bs: Dict[str, Any] = {"platform": "template", "id": sg["id"], "name": sg["name"]}
                if thr:
                    # a change goes out at once, then no other until the bit has held for thr: the last state always
                    bs["filters"] = [{"settle": Raw(f"{_f(thr)}s")}]
                add("binary_sensor", bs)
            else:
                sn: Dict[str, Any] = {"platform": "template", "id": sg["id"], "name": sg["name"]}
                if sg.get("unit"):
                    sn["unit_of_measurement"] = sg["unit"]
                if "decimals" in sg:
                    sn["accuracy_decimals"] = int(sg["decimals"])
                sn["update_interval"] = Raw("never")
                if thr:
                    sn["filters"] = [{"throttle": Raw(f"{_f(thr)}s")}]
                add("sensor", sn)
        if frames:
            c["on_frame"] = [{"can_id": Raw(f"0x{cid:X}"), **({"use_extended_id": True} if ext else {}),
                              "then": [{"lambda": Block("\n".join(_decode(sg) for sg in sgs))}]}
                             for (cid, ext), sgs in sorted(frames.items())]
        add("canbus", c)
        tcp = x.get("tcp", True)
        br: Dict[str, Any] = {"id": f"{x['id']}_bridge", "canbus_id": x["id"],
                              "port": int(x.get("port", CAN_PORT)) if tcp else 0,
                              "allow_tx": bool(x.get("allow_tx", False))}
        if x.get("tx_ids"):
            br["tx_ids"] = Raw("[" + ", ".join(f"0x{_can_id(i):X}" for i in x["tx_ids"]) + "]")
        if x.get("mqtt_send"):
            br["on_result"] = mqtt_out(f"{prefix}/can/{x['id']}/state")
            mqtt_in(f"{prefix}/can/{x['id']}/command", f"{x['id']}_bridge")
        add("mbg_can_bridge", br)
        if tcp:
            add("binary_sensor", _client_sensor(f"{x['id']}_bridge", x["name"], f"{x['id']}_client"))
    return out, handlers


def _client_sensor(target: str, name: str, sid: Optional[str] = None) -> Dict:
    """Whether a client (normally MBG) holds a bridge's port."""
    return {"platform": "template", "id": sid or f"{target}_client", "name": f"{name} client",
            "device_class": "connectivity", "lambda": Raw(f"'return id({target}).has_client();'")}


def _can_id(v) -> int:
    return int(v, 0) if isinstance(v, str) else int(v)


def _decode(sg: Dict) -> str:
    """C++ for one signal of a frame (x: the frame's bytes): byte-aligned,
    1–8 bytes, little or big endian, signed or not, × scale + offset; or one
    bit of one byte."""
    b = int(sg.get("byte", 0))
    if "bit" in sg:
        return f"if (x.size() > {b}) id({sg['id']}).publish_state((x[{b}] >> {int(sg['bit'])}) & 1);"
    n = int(sg.get("length", 2))
    order = range(n - 1, -1, -1) if sg.get("order", "little") == "little" else range(n)
    raw = " | ".join(f"((uint64_t) x[{b + i}] << {8 * (n - 1 - k)})" for k, i in enumerate(order)) \
        if n > 1 else f"(uint64_t) x[{b}]"
    k = 64 - 8 * n                      # signed: shift the sign bit to the top and back (arithmetic)
    val = (f"(double) ((int64_t) (r << {k}) >> {k})" if k else "(double) (int64_t) r") \
        if sg.get("signed") else "(double) r"
    scale, offset = _num(sg.get("scale", 1)), _num(sg.get("offset", 0))
    expr = val + (f" * {scale!r}" if scale != 1 else "") + (f" + {offset!r}" if offset else "")
    return f"if (x.size() >= {b + n}) {{ uint64_t r = {raw}; id({sg['id']}).publish_state({expr}); }}"


# what a spec says for the gateway only: it never reaches the firmware, so it
# never changes the configuration's hash (a meaning set later needs no build)
_GATEWAY_ONLY = ("meaning",)


def _firmware_part(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _firmware_part(x) for k, x in v.items() if k not in _GATEWAY_ONLY}
    if isinstance(v, list):
        return [_firmware_part(x) for x in v]
    return v


def spec_hash(spec: Dict) -> str:
    return hashlib.sha256(json.dumps(_firmware_part(spec), sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()[:12]


def object_id(name: str) -> str:
    """ESPHome's object id for an entity name: its MQTT topic segment
    (esphome/helpers.py: sanitize(snake_case(name)))."""
    return re.sub(r"[^a-zA-Z0-9\-_]", "_", name.replace(" ", "_").lower())


def entities(spec: Dict, profiles: Dict[str, Dict]) -> List[Dict]:
    """Every entity a spec's configuration publishes, as the gateway reads it:
    {component, object_id, id, name, kind, unit, decimals, meaning, binary};
    a select's `options`, a number's `min`/`max`/`step`, a buzzer's muted
    state the object id of the `button` that mutes it.
    Follows render() and bus_sections(); tests/test_mbg.py renders each spec
    and checks every entity listed here is in the YAML."""
    board = profiles[spec["board"]]
    io = [x for x in spec.get("io") or [] if x.get("enabled", True)]
    out: List[Dict] = []

    def add(component, x, kind, unit="", decimals=None, binary=False, name=None):
        name = name or x["name"]
        out.append({"component": component, "object_id": object_id(name), "id": x["id"], "name": name,
                    "kind": kind, "unit": unit, "decimals": decimals, "meaning": x.get("meaning") or "",
                    "binary": binary})

    for x in io:
        k = x["kind"]
        if k in ("relay", "output"):
            add("switch", x, k, binary=True)
            if guard_mode(x) == "always":
                out[-1]["thermostat"] = True          # its mode drives it, not a write (docs/adr/0013)
                add("select", {"id": f"{x['id']}_mode"}, "thermostat_mode", name=f"{x['name']} mode")
                out[-1]["options"] = list(THERMOSTAT_MODES)
        elif k == "input":
            add("binary_sensor", x, k, binary=True)
        elif k == "onewire":
            for s in x.get("sensors") or []:
                if s.get("address"):        # a placeholder is not read (docs/adr/0011)
                    add("sensor", s, "temperature", "°C", 1)
        elif k == "buzzer":
            add("select", x, k)
            out[-1]["options"] = list(BUZZER_PATTERNS)
            add("binary_sensor", {"id": f"{x['id']}_muted"}, "buzzer_muted", binary=True, name=f"{x['name']} muted")
            out[-1]["button"] = _mute_button(x)            # what mutes it (buttons())
        elif k == "adc":
            scale = ((_fixed_at(board, x) or {}).get("electrical") or {}).get("scale") or {}
            add("sensor", x, k, x.get("unit") or scale.get("unit") or "V", x.get("decimals", 2))
        elif k == "pulse":
            add("sensor", x, k, x.get("unit") or "pulses/min", x.get("decimals"))
        elif k in ("pwm", "dac"):
            full, unit, step = level_range(board, x)
            add("number", x, k, unit, 1 if unit == "V" else 0)
            out[-1].update(min=0, max=full, step=step)
        elif k == "serial_bridge":
            if x.get("tcp", True):
                add("binary_sensor", x, "bridge_client", binary=True, name=f"{x['name']} client")
        elif k == "can":
            for sg in x.get("signals") or []:
                if "bit" in sg:
                    add("binary_sensor", sg, "can_signal", binary=True)
                else:
                    add("sensor", sg, "can_signal", sg.get("unit") or "", sg.get("decimals"))
            if x.get("tcp", True):
                add("binary_sensor", x, "bridge_client", binary=True, name=f"{x['name']} client")
    return out


def buttons(spec: Dict) -> List[Dict]:
    """The entities a spec's configuration takes a press on and publishes no
    state for (a buzzer's mute): …/button/<object_id>/command, payload PRESS."""
    return [{"component": "button", **_mute_button(x), "id": f"{x['id']}_mute"}
            for x in spec.get("io") or [] if x.get("kind") == "buzzer" and x.get("enabled", True)]


def _mute_button(x: Dict) -> Dict:
    """A buzzer's mute button: its object id and name."""
    return {"object_id": object_id(f"{x['name']} mute"), "name": f"{x['name']} mute"}


# a board's fixed IO the wizard can generate today, as the spec's kind
_FROM_FIXED = {"relay": "relay", "output": "output", "status_led": "status_led", "led": "output",
               "button": "input", "input": "input", "analog_in": "adc", "dac": "dac", "onewire_port": "onewire",
               "buzzer": "buzzer"}


def not_yet(board: Dict) -> List[Dict]:
    """The board's fixed IO the wizard cannot generate yet: a kind still to come
    (IR, RF), or on an expander that cannot carry it."""
    exps = {e["id"]: e["chip"] for e in board.get("expanders") or []}
    out = []
    for f in board.get("fixed") or []:
        kind = _FROM_FIXED.get(f.get("kind"))
        if kind is None or ("expander" in f and kind not in boards_mod.EXPANDER_KINDS.get(exps.get(f["expander"]), ())):
            out.append(f)
    return out


def full_spec(board: Dict, name: str, mac: str) -> Dict:
    """A board with everything on: its fixed IO, and a bridge on each UART and
    CAN bus the chip can carry (one per exclusive group, within the chip's
    UARTs and its one TWAI). What a profile is checked and validated with."""
    spec = from_board(board, name, mac)
    groups, uarts, twai = set(), 0, False
    port = {"serial_bridge": BRIDGE_PORT, "can": CAN_PORT}
    for b in board.get("buses") or []:
        if b.get("type") not in ("uart", "can") or b.get("exclusive_group") in groups:
            continue
        if b["type"] == "uart":
            if uarts >= _UARTS.get(board["family"], 0):
                continue
            uarts += 1
            io = {"kind": "serial_bridge", "id": f"br_{b['id']}", "name": f"Bridge {b['id']}", "bus": b["id"],
                  "mqtt": "read", "port": port["serial_bridge"]}
        else:
            if b.get("driver", "esp32_can") == "esp32_can":
                if twai:
                    continue
                twai = True
            io = {"kind": "can", "id": f"can_{b['id']}", "name": f"CAN {b['id']}", "bus": b["id"],
                  "port": port["can"]}
        port[io["kind"]] += 1
        if b.get("exclusive_group"):
            groups.add(b["exclusive_group"])
        spec["io"].append(io)
    return spec


def from_board(board: Dict, name: str, mac: str) -> Dict:
    """A new spec for a board: the fixed IO the wizard can generate, pre-filled
    (the rest is listed by not_yet())."""
    io = []
    skipped = {id(f) for f in not_yet(board)}
    for f in board.get("fixed") or []:
        if id(f) in skipped:
            continue
        kind = _FROM_FIXED[f["kind"]]
        x = {"kind": kind, "id": f["id"], "name": f["name"]}
        x.update({"expander": f["expander"], "pin": f["pin"]} if "expander" in f else {"gpio": f["gpio"]})
        if f.get("inverted"):
            x["inverted"] = True
        if kind == "input":
            x["pull"] = "none"
        elif kind == "adc":
            x.update({"attenuation": "12db", "update_s": 10} if board["family"] != "esp8266" else {"update_s": 10})
        elif kind == "onewire":
            x.update({"update_s": 30, "sensors": []})
        io.append(x)
    return {"version": SPEC_VERSION, "name": name, "friendly_name": name, "board": board["id"], "mac": mac,
            "failsafe_s": 60, "io": io}
