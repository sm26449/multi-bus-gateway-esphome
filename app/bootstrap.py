# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""The basic image: one firmware per chip family that any board of that family
can take, and that makes the board findable and updatable from the network.

What it carries:
- no Wi-Fi network: the browser gives it one right after flashing (Improv over
  the USB cable), or a phone does through the fallback hotspot (captive portal);
- OTA with a password, and the gateway's MQTT broker (credentials as secrets);
- the announcement: retained JSON on mbg/nodes/<mac>/announce — MAC, name,
  chip, IP, firmware, ESPHome version, Wi-Fi signal, uptime — on connect and
  every minute. It crosses subnets, which mDNS does not;
- a unique name per board from the same image (the MAC suffix).

Nothing here is board-specific: the board is chosen when the node is adopted.
"""
from __future__ import annotations

import hashlib
import re
import secrets as _secrets
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# chip families the basic image is built for. `chip` is the esp-web-tools /
# esptool chip name (what the browser detects), `platform` the ESPHome block,
# `board` a generic board of that family (the image only needs the chip).
FAMILIES: Dict[str, Dict] = {
    "esp32":   {"label": "ESP32",    "chip": "ESP32",    "platform": "esp32", "board": "esp32dev"},
    "esp32s2": {"label": "ESP32-S2", "chip": "ESP32-S2", "platform": "esp32", "board": "esp32-s2-saola-1"},
    "esp32s3": {"label": "ESP32-S3", "chip": "ESP32-S3", "platform": "esp32", "board": "esp32-s3-devkitc-1"},
    "esp32c3": {"label": "ESP32-C3", "chip": "ESP32-C3", "platform": "esp32", "board": "esp32-c3-devkitm-1"},
    "esp32c6": {"label": "ESP32-C6", "chip": "ESP32-C6", "platform": "esp32", "board": "esp32-c6-devkitc-1"},
    "esp8266": {"label": "ESP8266",  "chip": "ESP8266",  "platform": "esp8266", "board": "d1_mini",
                # the flash decides the board: a 1 MB module cannot hold the
                # 4 MB layout (and OTA needs room for two images)
                "flash": {"1MB": "esp01_1m", "4MB": "d1_mini"}},
}
# chips the browser may find that the basic image cannot serve, and why
UNSUPPORTED = {
    "ESP32-H2": "no Wi-Fi (Thread/Zigbee only) — the basic image needs Wi-Fi",
    "ESP32-P4": "no built-in Wi-Fi",
    "ESP32-C2": "not supported by ESPHome for this image yet",
    "ESP32-C5": "not supported by ESPHome for this image yet",
    "ESP32-C61": "not supported by ESPHome for this image yet",
}

# flash sizes with no room for the node's own page next to two OTA images
SMALL_FLASH = {"1MB"}
# the node's own page: read-only (the image has no controls), its live log
WEB_PAGE = """
# the node's own page at http://<ip>/ — for a quick look on site, behind a
# login (an admin reads it on the nodes page): its live log and, on a
# configured node, its entities — relays can be switched from it. No firmware
# upload from it. Plain http: the password crosses the LAN in clear.
web_server:
  port: 80
  version: 3
  auth:
    username: !secret mbg_web_username
    password: !secret mbg_web_password
"""
WEB_USERNAME = "mbg"
SECRET_KEYS = ("mbg_ota_password", "mbg_mqtt_username", "mbg_mqtt_password",
               "mbg_web_username", "mbg_web_password", "mbg_ap_password")
_SIZE_RE = re.compile(r"^(\d+)\s*MB$", re.I)


def family_for_chip(chip_name: str) -> Optional[str]:
    """The family id for a chip name as the browser reports it ("ESP32-S3")."""
    name = str(chip_name or "").upper().strip()
    return next((fid for fid, f in FAMILIES.items() if f["chip"] == name), None)


def flash_size(family: str, flash: str = "") -> str:
    """The flash layout the image is built for ("1MB" / "4MB"), or "" for a
    family where the flash does not choose the board."""
    if not FAMILIES[family].get("flash"):
        return ""
    m = _SIZE_RE.match(str(flash or ""))
    return "1MB" if m and int(m.group(1)) < 4 else "4MB"


def board_for(family: str, flash: str = "") -> str:
    f = FAMILIES[family]
    return f["flash"][flash_size(family, flash)] if f.get("flash") else f["board"]


def config_name(family: str, flash: str = "") -> str:
    """The configuration's file name in the ESPHome dashboard."""
    suffix = ""
    if FAMILIES[family].get("flash"):
        suffix = "-1mb" if board_for(family, flash) == FAMILIES[family]["flash"]["1MB"] else "-4mb"
    return f"mbg-bootstrap-{family}{suffix}.yaml"


def node_name(family: str, flash: str = "") -> str:
    """The image's device name — also the name of its build folder on the
    dashboard, so one per image (a shared name would let one family's build
    overwrite another's firmware). The node appends its MAC to it."""
    variant = config_name(family, flash)[len("mbg-bootstrap-"):-len(".yaml")]
    return "mbg-" + variant


CORE_FILE = ".mbg-core.yaml"
CORE_TEMPLATE = Path(__file__).resolve().parent.parent / "firmware" / "mbg-core.yaml"
_PLACEHOLDER_RE = re.compile(r"@@[A-Z_]+@@")


def _check_target(broker: str, ota_base: str) -> str:
    if not broker:
        raise ValueError("the broker the nodes reach (NODE_MQTT_HOST) is not set")
    ota_base = (ota_base or f"http://{broker}:8091").rstrip("/")
    if not re.match(r"^https?://[A-Za-z0-9.-]+(:\d+)?$", ota_base):
        raise ValueError(f"the update server must be http(s)://host[:port], not {ota_base!r}")
    return ota_base


_core_cache: Dict[Tuple, str] = {}


def core_yaml(broker: str, port: int = 1883, ota_base: str = "") -> str:
    """The node core package, rendered from firmware/mbg-core.yaml. Placeholders
    are filled outside comments only (the template's own notes stay notes).
    Rendered again only when the template file changed."""
    key = (broker, port, ota_base, CORE_TEMPLATE.stat().st_mtime_ns)
    if key not in _core_cache:
        _core_cache.clear()
        _core_cache[key] = _render_core(broker, port, ota_base)
    return _core_cache[key]


def _render_core(broker: str, port: int, ota_base: str) -> str:
    ota_base = _check_target(broker, ota_base)
    values = {"@@BROKER@@": broker, "@@PORT@@": str(int(port)), "@@OTA_BASE@@": ota_base}
    lines = []
    for line in CORE_TEMPLATE.read_text().splitlines():
        if not line.lstrip().startswith("#"):
            line = _PLACEHOLDER_RE.sub(lambda m: values[m.group(0)], line)
        lines.append(line)
    body = "\n".join(lines).rstrip() + "\n"
    digest = hashlib.sha256(body.encode()).hexdigest()[:12]
    return (f"# GENERATED by multi-bus-gateway-esphome from firmware/mbg-core.yaml — do not edit,\n"
            f"# the service rewrites it. content {digest}\n" + body)


def platform_block(family: str, board: str) -> str:
    """`esp32:` / `esp8266:` with the board. The ESP32 framework is explicit,
    so a change of ESPHome's default never changes an image."""
    f = FAMILIES[family]
    framework = "\n  framework:\n    type: esp-idf" if f["platform"] == "esp32" else ""
    return f"{f['platform']}:\n  board: {board}{framework}\n"


WIFI_SETUP = """
# no network in the image: the browser sets it over the cable (Improv), or a
# phone through this hotspot and its captive portal; an update keeps it
wifi:
  ap:
    ssid: "MBG node setup"
    # it comes up whenever the node cannot join its network, not only at
    # setup: never open (an admin reads it on the nodes page, Node page login)
    password: !secret mbg_ap_password
  reboot_timeout: 0s

captive_portal:

improv_serial:
"""
NETWORKS = ("wifi", "ethernet", "wifi+ethernet")


def network_yaml(network: str = "wifi", ethernet: Optional[Dict] = None, family: str = "") -> str:
    """A configuration's network, from its board's profile:
    - wifi: set up over the cable (Improv) or a hotspot (as the basic image);
    - ethernet: the cable only (the board's `ethernet:`, ESPHome's own keys);
    - wifi+ethernet: the cable first, Wi-Fi the backup and the setup path
      (ESPHome 2026.8+: both need `network: priority:`)."""
    if network not in NETWORKS:
        raise ValueError(f"network must be one of {', '.join(NETWORKS)}")
    wifi = WIFI_SETUP
    if family and FAMILIES.get(family, {}).get("platform") == "esp8266":
        # the ESP8266 still defaults to WPA: a WPA2 floor (in this one wifi block)
        wifi = wifi.replace("  reboot_timeout: 0s\n", "  reboot_timeout: 0s\n  min_auth_mode: WPA2\n")
    if network == "wifi":
        return wifi
    if not ethernet or not ethernet.get("type"):
        raise ValueError("an Ethernet board needs its `ethernet:` (type and pins) in its profile")
    from .nodespec import dump            # the same deterministic writer as the IO
    eth = "\n# the board's Ethernet (its profile's `ethernet`)\n" + dump({"ethernet": ethernet})
    if network == "ethernet":
        return eth
    return eth + wifi + "\nnetwork:\n  priority: [ethernet, wifi]\n"


def platform_extras(family: str) -> str:
    """What the ESP8266 adds on top of the core: no TLS — updates are plain
    http on the LAN, and TLS would cost ~140 KB, too much for a 1 MB module to
    hold two images (the core's http_request merges this). Its WPA2 floor is in
    network_yaml's wifi block."""
    if FAMILIES[family]["platform"] != "esp8266":
        return ""
    return "\nhttp_request:\n  esp8266_disable_ssl_support: true\n"


def web_page(flash: str) -> str:
    return "" if flash in SMALL_FLASH else WEB_PAGE


def stamp(kind: str, label: str, body: str, core: str, extra: str = "") -> str:
    """The header every generated configuration carries: what made it, and the
    content hash (covering the core's) that says whether a build is current."""
    digest = hashlib.sha256((body + content_hash(core)).encode()).hexdigest()[:12]
    label = " ".join("".join(c for c in str(label) if c.isprintable()).split())    # a board's name: one line
    return (f"# multi-bus-gateway-esphome — {kind} ({label})\n"
            f"# generated, do not edit: the service rewrites it. content {digest} core {content_hash(core)}{extra}\n"
            + body)


def bootstrap_yaml(family: str, broker: str, port: int = 1883, flash: str = "", ota_base: str = "") -> str:
    """The basic image: a board, the node core, nothing else. Its content hash
    covers the core's, so a changed core means a rebuild."""
    if family not in FAMILIES:
        raise ValueError(f"unknown chip family {family!r}")
    core = core_yaml(broker, port, ota_base)
    image = config_name(family, flash)[:-len(".yaml")]
    body = f"""substitutions:
  mbg_family: {family}
  mbg_image: {image}
  mbg_firmware: bootstrap
  mbg_extra_commands: ""

esphome:
  name: {node_name(family, flash)}
  friendly_name: MBG node
  name_add_mac_suffix: true
  project:
    name: mbg.bootstrap
    version: "1"

{platform_block(family, board_for(family, flash))}
logger:

packages:
  mbg: !include {CORE_FILE}
{network_yaml("wifi", family=family)}{platform_extras(family)}{web_page(flash_size(family, flash))}"""
    return stamp("basic image", FAMILIES[family]["label"], body, core)


def content_hash(yaml_text: str) -> str:
    m = re.search(r"content ([0-9a-f]{12})", yaml_text or "")
    return m.group(1) if m else ""


def merge_secrets(existing: str, wanted: Dict[str, str]) -> Tuple[str, List[str]]:
    """secrets.yaml with this service's keys set. Lines of other keys are left
    exactly as they are; ours (the `mbg_` keys) are rewritten when their value
    changed. Returns (text, keys written)."""
    lines = (existing or "").splitlines()
    out, done, changed = [], set(), []
    for line in lines:
        m = re.match(r"^([A-Za-z0-9_]+)\s*:", line)
        if m and m.group(1) in wanted:
            k = m.group(1)
            new = f"{k}: {_quote(wanted[k])}"
            if line.strip() != new:
                changed.append(k)
            out.append(new)
            done.add(k)
        else:
            out.append(line)
    for k, v in wanted.items():
        if k not in done:
            out.append(f"{k}: {_quote(v)}")
            changed.append(k)
    return "\n".join(out).rstrip("\n") + "\n", changed


def _quote(v: str) -> str:
    v = str(v)
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def new_ota_password() -> str:
    return _secrets.token_urlsafe(18)


def secret_value(text: str, key: str) -> Optional[str]:
    m = re.search(rf"^{re.escape(key)}\s*:\s*(.*)$", text or "", re.M)
    if not m:
        return None
    v = m.group(1).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return v
