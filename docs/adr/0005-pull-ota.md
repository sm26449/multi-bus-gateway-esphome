# 0005: Updates are pulled by the node from a token download server

- **Status:** accepted
- **Date:** 2026-10-10

## Context

The first real node sat on another network, behind NAT. It connected out to the broker, but the server could not reach
it, so ESPHome's push OTA was impossible. Remote sites will be the same.

## Decision

- **An update is a command:** `{"action":"update","url":…,"md5":…}` on `mbg/nodes/<mac>/cmd`. The node downloads the
  image itself with `ota.http_request.flash`.
- **What is served:** the **app** image (`firmware.ota.bin`, or the ESP8266's `firmware.bin`), never the factory image.
- **Where it is served from:** a second, minimal server inside the service process, on its own port (8091, published):
  - one route, `GET /ota/<token>.bin`;
  - a random token (192 bits), valid 15 minutes;
  - at most 8 images in memory;
  - no login, because an ESP cannot do the gateway's. The main app stays unpublished.
- **The node trusts one server.** It takes a URL only if it starts with the server baked into its image
  (`NODE_OTA_URL`), and only with an MD5.
- **Completion:** an update counts as done when the node announces a different `build`.
- **Answers:** the node reports `started` / `failed` / `refused` on `mbg/nodes/<mac>/event`.
- **ESP8266:** the image drops TLS support from `http_request` (`esp8266_disable_ssl_support`). This saves about
  140 KB, so a 1 MB module still holds two images (43% used). Updates are plain HTTP on the LAN.

## Consequences

- **Reach:** updates work wherever the node can reach the server on 1883 and 8091.
- **Changing the update server** means reinstalling over USB, because the server is baked in.
- **Commands are not retained**, so an offline node misses an update. The list shows "no answer" after 5 minutes.
- **Integrity, not authenticity:** the MD5 travels over the same plain MQTT as the URL (security.md G3, G6).
- **Push OTA still exists** (the `esphome` OTA platform, password) for nodes that can be reached.
