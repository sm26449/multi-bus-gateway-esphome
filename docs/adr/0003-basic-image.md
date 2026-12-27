# 0003: A basic image without Wi-Fi, one per chip family, each with its own name

- **Status:** accepted
- **Date:** 2026-10-09; the image name was changed on 2026-10-10

## Context

A new board must become reachable before anyone knows what it will do. Baking a Wi-Fi network into an image means one
image per site, and the password ends up on the server. Boards differ, but for a first image only the chip family
matters.

## Decision

- **No Wi-Fi in the image.**
  - Right after flashing, the browser sends the network over the same cable (Improv serial, built into esp-web-tools).
  - As a fallback, the node opens the hotspot `MBG node setup` with a captive portal.
  - The Wi-Fi password never reaches the service.
- **One image per chip family:** esp32, esp32s2, esp32s3, esp32c3, esp32c6, and esp8266 in two flash variants (1 MB:
  `esp01_1m`; 4 MB or more: `d1_mini`). Every board of a family takes it. `name_add_mac_suffix: true` gives each board
  a unique name.
- **Each image has its own ESPHome name** (`mbg-<family>[-1mb|-4mb]`). The name is also the dashboard's build folder.
  A shared name (`mbg-node`, the first version) let one family's build overwrite another's firmware.
- **The image announces itself over MQTT** (`mbg/nodes/<mac>/announce`, retained, every 60 s). Unlike mDNS, this
  crosses subnets and NAT.
- **No rebuild without a change:** an image is rebuilt only when its YAML or the ESPHome version changes. The content
  hash is in the header.

## Consequences

- **Setup:** one image serves any site. Setting up a board takes one cable, one dialog and the Wi-Fi password.
- **Shared secrets:** all boards of a family share the image, so they share its secrets (see 0004 and
  security.md G4).
- **Device Builder:** it does not track devices with a MAC suffix. A node gets a literal name when it is given a full
  configuration.
- **Later,** the network setup, MQTT, announce, commands and pull OTA moved to the shared
  core package `.mbg-core.yaml`. The basic image is the board plus that package.
