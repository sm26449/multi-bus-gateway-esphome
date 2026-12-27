# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Configuration, from the environment only (a container, no config file).

ESPHOME_URL        the compiler this service drives (compiler/server.py; the
                   stock ESPHome dashboard's API until 2026.5)
COMPILER_TOKEN     sent as X-Compiler-Token to the compiler
NODE_MQTT_HOST     the broker as the NODES reach it (an address on the LAN,
                   never a container name) — baked into the basic image
NODE_MQTT_PORT     its port (1883)
MQTT_HOST/PORT     the broker as THIS service reaches it (the announcements)
MQTT_USERNAME/PASSWORD   this service's account (it reads the announcements)
NODE_MQTT_USERNAME/PASSWORD   the account baked into node firmware: a board's
                   flash can be read by whoever holds it, so it must be one the
                   broker confines to mbg/nodes/# — never the service's own
NODE_OTA_URL       where a node fetches an update (http://host:port, reachable
                   from the nodes; default http://NODE_MQTT_HOST:8091). Baked
                   into the image: a node takes updates from this server only
OTA_PORT           the port this service serves those downloads on (8091) —
                   a second, minimal server: one route, token-guarded
DATA_DIR           where the node registry and the build state are kept
AUTH_MODE          forward: trust the role headers the reverse proxy sets from
                   the gateway's answer (the service is reachable only through
                   it); none: no login at all (tests, a bench)
PROXY_SECRET       a secret the reverse proxy adds to every request it passes on
                   (X-Mbg-Proxy-Secret); set, a request without it is refused.
                   Empty: the login headers are believed from any container on
                   the gateway's network, and the page says so to an admin
BUILDER_URL        where ESPHome Device Builder edits the same configurations
                   (a link for admins; empty = no link), e.g. /esphome/
MBG_URL            the gateway's API, where a node is sent (docs/mbg-integration.md)
ALERTD_URL         a notification service that speaks alertd's POST /v1/fire, e.g. http://alertd:5090;
                   empty = node alerts are only shown on the page
ALERTD_API_KEY     its API key, scope `fire` (docs/health-and-alerts.md)
ALERT_OFFLINE_S    a configured node offline this long raises an alert (300)
MBG_TOKEN          this service's token there (MBG → Settings → Security →
                   Service tokens, role admin); empty = nodes are not sent
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


MIN_SECRET = 16         # as the compiler asks of COMPILER_TOKEN


def _env(name: str, default: str = "") -> str:
    return str(os.environ.get(name, default) or default).strip()


@dataclass
class Settings:
    esphome_url: str = field(default_factory=lambda: _env("ESPHOME_URL", "http://esphome-compiler:6052"))
    esphome_username: str = field(default_factory=lambda: _env("ESPHOME_USERNAME"))
    esphome_password: str = field(default_factory=lambda: _env("ESPHOME_PASSWORD"))
    compiler_token: str = field(default_factory=lambda: _env("COMPILER_TOKEN"))
    node_mqtt_host: str = field(default_factory=lambda: _env("NODE_MQTT_HOST"))
    node_mqtt_port: int = field(default_factory=lambda: int(_env("NODE_MQTT_PORT", "1883")))
    mqtt_host: str = field(default_factory=lambda: _env("MQTT_HOST", "mosquitto"))
    mqtt_port: int = field(default_factory=lambda: int(_env("MQTT_PORT", "1883")))
    mqtt_username: str = field(default_factory=lambda: _env("MQTT_USERNAME"))
    mqtt_password: str = field(default_factory=lambda: _env("MQTT_PASSWORD"))
    node_mqtt_username: str = field(default_factory=lambda: _env("NODE_MQTT_USERNAME"))
    node_mqtt_password: str = field(default_factory=lambda: _env("NODE_MQTT_PASSWORD"))
    node_ota_url: str = field(default_factory=lambda: _env("NODE_OTA_URL"))
    ota_port: int = field(default_factory=lambda: int(_env("OTA_PORT", "8091")))
    builder_url: str = field(default_factory=lambda: _env("BUILDER_URL"))
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "/data")))
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "forward"))
    proxy_secret: str = field(default_factory=lambda: _env("PROXY_SECRET"), repr=False)
    mbg_url: str = field(default_factory=lambda: _env("MBG_URL", "http://multi-bus-gateway:8080"))
    mbg_token: str = field(default_factory=lambda: _env("MBG_TOKEN"))
    alertd_url: str = field(default_factory=lambda: _env("ALERTD_URL"))
    alertd_api_key: str = field(default_factory=lambda: _env("ALERTD_API_KEY"))
    alert_offline_s: int = field(default_factory=lambda: int(_env("ALERT_OFFLINE_S", "300")))
    # a build step (validate, compile) longer than this is stopped: it holds the compiler's only slot
    build_timeout_s: int = field(default_factory=lambda: int(_env("BUILD_TIMEOUT_S", "2700")))
    announce_topic: str = "mbg/nodes/+/announce"
    event_topic: str = "mbg/nodes/+/event"
    status_topic: str = "mbg/nodes/+/status"
    state_topic: str = "mbg/nodes/+/+/+/state"
    log_topic: str = "mbg/nodes/+/log"
    offline_after_s: int = 200          # three announcements (every 60 s) missed

    @property
    def ota_base(self) -> str:
        return (self.node_ota_url or f"http://{self.node_mqtt_host}:{self.ota_port}").rstrip("/")

    def problems(self) -> list:
        """What keeps the service from doing its job, in words."""
        out = []
        if not self.node_mqtt_host:
            out.append("NODE_MQTT_HOST is not set: the basic image would not know the broker")
        elif self.node_mqtt_host in ("mosquitto", "localhost", "127.0.0.1"):
            out.append(f"NODE_MQTT_HOST={self.node_mqtt_host} is not reachable from a node on the LAN")
        if not self.node_mqtt_username or not self.node_mqtt_password:
            out.append("NODE_MQTT_USERNAME/PASSWORD are not set: the nodes need their own broker account")
        elif self.mqtt_username and self.node_mqtt_username == self.mqtt_username:
            out.append(f"the nodes would use the service's broker account ({self.mqtt_username}): "
                       "give them their own, confined to mbg/nodes/#")
        if self.auth_mode not in ("forward", "none"):
            out.append("AUTH_MODE must be forward or none")
        return out

    def warnings(self) -> list:
        """What is allowed but must be seen (a banner on the page, a line in the log)."""
        out = []
        if self.auth_mode == "none":
            out.append("AUTH_MODE=none: no login at all, everyone is admin — only for a test copy reachable on "
                       "127.0.0.1, never behind a published port")
        return out

    def admin_warnings(self) -> list:
        """The same, for an administrator only: how a viewer could become one."""
        if self.auth_mode != "forward":
            return []
        if not self.proxy_secret:
            return ["PROXY_SECRET is not set: any container on the gateway's docker network can forge the login "
                    "headers and be admin here. Give the proxy and this service the same secret "
                    "(docs/reverse-proxy.md)"]
        if len(self.proxy_secret) < MIN_SECRET:
            return [f"PROXY_SECRET is shorter than {MIN_SECRET} characters: make one with openssl rand -hex 32"]
        return []
