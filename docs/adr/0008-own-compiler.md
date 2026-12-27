# 0008: Our own compiler on ESPHome's command line

- **Status:** accepted
- **Date:** 2026-10-11
- **Supersedes:** 0006 (the ESPHome 2026.5.3 dashboard as the compiler) and 0007, both internal

## Context

Building moves to the current ESPHome. That brings Ethernet
together with Wi-Fi (2026.8+), and LAN8720 `clk:` before `clk_mode` is removed in 2026.11.

**From ESPHome 2026.9, the stock image has no dashboard API to drive.** Its entrypoint sends `dashboard` to Device
Builder, and the `esphome/dashboard` module is gone. Device Builder offers two APIs, neither suitable:
- **a legacy layer**, marked DEPRECATED. It covers only what Home Assistant uses (`/devices`, `/compile`, `/upload`):
  no file read or write, no downloads, no validation;
- **its own multiplexed WebSocket API**, internal to its UI and changing with every release.

ESPHome's **command line** (`esphome config`, `esphome compile`) is the stable, public interface.

## Decision

**A compiler container of our own:** `compiler/` in this repo, built on `ghcr.io/esphome/esphome:<version>`.
- **A small aiohttp server** (aiohttp ships in the image) over the CLI. It offers **exactly** the operations the service
  uses, in the shape its client already speaks:
  - `GET /version`, `/devices`;
  - `GET`/`POST /edit`;
  - `POST /archive`;
  - `GET /downloads`, `/download.bin`;
  - WebSocket `/validate` and `/compile` (the spawn protocol);
  - `GET /health`.
- **The ESPHome version IS the image tag** (`compiler/Dockerfile`). Upgrading ESPHome means changing the tag,
  rebuilding, and rebuilding every image (a build's identity includes the ESPHome version, so the nodes show "build
  needed" until then).
- **Its own build state** (`ESPHOME_DATA_DIR=/data`) and **its own toolchains** (`/cache`). The YAML (`/config`) is shared
  with Device Builder.
- **No published port.** A token between the service and the compiler (`COMPILER_TOKEN` / `X-Compiler-Token`).
- **One compile at a time**, for memory; validations run alongside.
- **Device Builder stays** an optional advanced editor of the same files, with its own data folder.

## Found on the way (all fixed before it shipped)

- **The client's pings went unanswered during a long, silent compile,** so the client closed the socket. aiohttp
  answers pings only while someone reads the socket, so the server now drains the socket alongside the build.
- **A progress bar redraws itself with `\r` and never ends a line.** A toolchain download made one of megabytes, past
  asyncio's 64 KB line limit, so output is read in chunks and `\r` ends a line.
- **ESPHome 2026.8 removed APIs the node core used:**
  - `App.get_compilation_time()` → `App.get_build_time_string(buf)` and `App.get_build_time()`. The announcement now
    also carries `build_ts`, a timestamp, which "update available" prefers to parsing a string;
  - `IPAddress::str()` → `str_to(buf)`.
- **The native ESP-IDF toolchain** (2026.9) puts images in `build/` instead of `.pioenvs/<name>/`. The server reads the
  path from ESPHome's own storage file, so it does not care.

## Consequences

- **The old dashboard (2026.5.3) is retired** once everything is rebuilt on the new compiler.
- **Every node needs one update** to run firmware built by 2026.9.
- **Checks:** `compiler/smoke_test.py` runs inside the image against the real CLI: token, a file round-trip, refused
  names, validate, the build list.
