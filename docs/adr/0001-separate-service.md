# 0001: ESP firmware lives in a separate service

- **Status:** accepted
- **Date:** 2026-10-09

## Context

The gateway (MBG) had a "Device Builder": ESPHome YAML generation, builds, OTA, and esp-web-tools. Flashing ESPs from
the browser, keeping a node inventory and building per-board images were all growing. MBG's job is data and control:
devices, values, commands, rules. Every firmware feature made it larger and widened its attack surface (secrets,
build streams, firmware downloads).

## Decision

- **A new service, multi-bus-gateway-esphome.** It is a separate repository and container, owns the ESP firmware life,
  and is served at `/nodes` on the gateway's own host name behind the gateway's login (see 0002).
- **MBG's Device Builder is removed now**, not kept for one more version (a breaking change).
- **MBG keeps:**
  - its devices, commands and rules;
  - the ESPHome LAN discovery;
  - a link to `/nodes/` (`ui.nodes_url`).
- **The compiler stays** a separate ESPHome container, driven over its API (since [0008](0008-own-compiler.md), our own).

## Consequences

- **Two deployables instead of one.** The ESP side can change and restart without touching the gateway.
- **The gateway's attack surface shrinks:** no firmware, no ESPHome secrets.
- **Integration happens through interfaces:** forwardAuth now, and MQTT and the MBG API later (adopting a node as an
  MBG device).
- **Anyone who used the gateway's builder** must move to `/nodes`. This is recorded in MBG's upgrade guide.
