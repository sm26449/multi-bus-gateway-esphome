# Dependencies

Every piece this service needs, with its exact version, its licence, where it comes from,
why it is here, and how to update it.

**Policy.**
- `requirements.txt` holds the allowed **ranges**.
- `requirements.lock` holds the **exact** versions, and it is what the image installs (`pip install --no-deps -r
  requirements.lock`): a rebuild on another day installs the same packages. It is the `pip freeze` of the built image,
  the whole closure (jsonschema's included); `tests/test_dependencies.py` checks every requirement is in it, pinned.
- The compiler's `FROM` is pinned by digest as well as by tag.
- Vendored browser code is pinned file by file in `static/vendor/SHA256SUMS`.
- Every update goes through the test gate and is recorded in `CHANGELOG.md`.

## Base image

| Item | Value |
|---|---|
| Image | `python:3.11-slim`, **pinned by digest** in the Dockerfile |
| Digest | `python@sha256:bab1b7ef4b450c81002278d035eff85ebe394ae94df904f7a3ba14f7e16e487b` |
| Python | 3.11.17 |
| User | `mbg`, uid 10001 (non-root) |

A rebuild always uses exactly this image. To move to a newer 3.11-slim: `docker pull python:3.11-slim`, read the
new digest with `docker image inspect python:3.11-slim --format '{{index .RepoDigests 0}}'`, put it in the
Dockerfile's `FROM` line and in this table, rebuild, run the tests, and regenerate `requirements.lock`.

## Python (runtime)

Direct dependencies:

| Package | Range | Deployed | Licence | Why |
|---|---|---|---|---|
| fastapi | `>=0.110,<1` | 0.143.0 | MIT | the HTTP API, dependencies for roles, static files |
| uvicorn[standard] | `>=0.29` | 0.54.0 | BSD-3-Clause | the server (8090 and the 8091 download server); `[standard]` brings `websockets`, `uvloop`, `httptools` |
| paho-mqtt | `>=2.0,<3` | 2.1.0 | EPL-2.0 OR BSD-3-Clause (used under BSD-3-Clause) | the broker connection (registry, commands) |
| jsonschema | `>=4.20,<5` | 4.26.0 | MIT | the user's board profiles, checked against `boards/schema.json` |

Pulled in by the above (exact list in `requirements.lock`):

| Package | Deployed | Licence | Pulled in by / used for |
|---|---|---|---|
| starlette | 1.7.0 | BSD-3-Clause | fastapi |
| pydantic / pydantic_core | 2.14.0 / 2.50.0 | MIT | fastapi |
| websockets | 17.2 | BSD-3-Clause | uvicorn[standard]; **used directly** by `app/esphome.py` for the compiler's WS `/compile` |
| anyio | 4.15.1 | MIT | starlette |
| uvloop, httptools, watchfiles, python-dotenv, PyYAML | 0.23.0, 0.9.0, 1.3.0, 1.2.4, 6.0.3 | MIT / MIT / MIT / BSD-3 / MIT | uvicorn[standard] |
| click, h11 | 8.5.0, 0.16.0 | BSD-3 / MIT | uvicorn |
| idna | 3.20 | BSD-3-Clause | anyio |
| opentelemetry-api | 1.45.1 | Apache-2.0 | fastapi (a hard dependency of recent fastapi; unused here) |
| referencing, jsonschema-specifications, rpds-py, attrs | 0.37.0, 2025.9.1, 2026.9.1, 26.1.0 | MIT | jsonschema |
| typing_extensions, typing-inspection, annotated-types, annotated-doc, packaging | 4.16.0, 0.4.4, 0.8.0, 0.0.5, 26.3 | PSF-2.0 / MIT / MIT / MIT / Apache-2.0 OR BSD-2 | fastapi / pydantic |

**Updating.** The image installs the lock, so new versions come from a new lock:
1. Change the range in `requirements.txt` if needed.
2. Resolve the ranges in the same base image: `docker run --rm -v "$PWD":/srv -w /srv python:3.11-slim sh -c "pip install
   -q -r requirements.txt && pip freeze"`, and put the output under the four header lines of `requirements.lock`.
3. Rebuild the image and run the tests (see [operations.md](operations.md#tests)).
4. Update the table above, and commit both files.

## Python (development only)

From `requirements-dev.txt`, not in the image:
- pytest `>=7.4.0`
- pytest-timeout `>=2.2.0`
- httpx `>=0.24.0`, for FastAPI's TestClient
- ruff `==0.7.4`, an exact pin: newer ruff ships other default rules

## Data (`boards/_chips/`)

| Data | Version | Licence | Source | Why | How to update |
|---|---|---|---|---|---|
| ESP32 / S2 / S3 / C3 / C6 GPIO tables | esp-hal commit `f8ad3c38ad9e` (2026-10-09) | MIT OR Apache-2.0 | `esp-rs/esp-hal` `esp-metadata/devices/<chip>/gpio.toml` | what each GPIO can do (usable, input-only, ADC channel, touch, DAC, strapping, flash/PSRAM) | `python3 scripts/gen_chips.py --commit <sha>`, review the diff, commit (see `boards/README.md`) |
| ESP8266 GPIO table | hand-written in `scripts/gen_chips.py` | facts | ESP8266EX datasheet; ESPHome `esp8266/gpio.py` | the same, for the ESP8266 | edit the generator's `ESP8266` table |

## Browser code (vendored, `static/vendor/`)

| Library | Version | Licence | Source | Used for |
|---|---|---|---|---|
| esp-web-tools | 10.4.0 | Apache-2.0 | https://github.com/esphome/esp-web-tools: the `dist/web` bundle of the npm package | `<esp-web-install-button>`: writes a prepared image from a manifest, then Improv Wi-Fi. Carries Espressif's legacy flasher stubs, **GPL-2.0-or-later** (NOTICE) |
| esptool-js | 0.7.0 | Apache-2.0 | https://github.com/espressif/esptool-js: `bundle.js` from `npm pack esptool-js@0.7.0`; its flasher stubs are Apache-2.0 OR MIT | Connect & identify (chip, features, crystal, MAC, flash size); writing a `.bin` of one's own |

Every file's SHA-256 is in `static/vendor/SHA256SUMS`. Check with `cd static/vendor && sha256sum -c SHA256SUMS`.
Credits are in `NOTICE`. To update them, see [operations.md](operations.md#updating-esp-web-tools-and-esptool-js).

## Runtime services

| Service | Version | Licence | What this service needs from it |
|---|---|---|---|
| **ESPHome (the compiler)** | **2026.12.2**, the base of `compiler/Dockerfile` (container `esphome-compiler`) | MIT (Python) / GPL-3.0 (C++) | its command line (`esphome config`, `esphome compile`) behind our server ([ADR 0008](adr/0008-own-compiler.md)). **To upgrade:** change the tag in `compiler/Dockerfile`, rebuild the compiler, run `compiler/smoke_test.py` in it, then rebuild every image (their build identity includes the ESPHome version, so nodes show "build needed" until then) and update the nodes. The node core uses ESPHome C++ APIs (`App.get_build_time_string`, `IPAddress::str_to`, `network::get_ip_addresses`, `wifi::global_wifi_component`, `one_wire` `get_devices`/`search`): a release that renames one fails the compile, never a node |
| Mosquitto | 2.x | EPL-2.0 / EDL-1.0 | password file + ACL file |
| A reverse proxy | Traefik v3 (`docker-compose.yml` pins the one tested), Caddy 2, or another | MIT (Traefik), Apache-2.0 (Caddy) | a login check before each request, whose answer replaces `X-Mbg-User` and `X-Mbg-Role` ([reverse-proxy.md](reverse-proxy.md)) |
| Multi-Bus Gateway | 3.102.1 or later (the version tested) | AGPL-3.0-or-later | `GET /api/auth/forward` → 200 + `X-Mbg-User`/`X-Mbg-Role`, 302 or 401; service tokens |
| Chrome / Edge | any with Web Serial (Chromium 89+) | — | Web Serial, over HTTPS |

## ESPHome components the images use

The basic image (`mbg-bootstrap-*.yaml`, generated by `app/bootstrap.py`) holds the board and includes the node core
(`.mbg-core.yaml`, rendered from `firmware/mbg-core.yaml`). Where each component lives:

| Component | In | Why |
|---|---|---|
| `esphome` (`name_add_mac_suffix: true`, `project`) | image | one image per family for every board; a unique name per board |
| `esp32` (`framework: esp-idf`, pinned) / `esp8266` | image | the platform; the board per family and flash size |
| `logger` | image | the serial log and the web page log |
| `wifi` (AP `MBG node setup`, `reboot_timeout: 0s`; ESP8266 image adds `min_auth_mode: WPA2`) | core | no network in the image; the fallback hotspot |
| `captive_portal` | core | Wi-Fi from a phone through the hotspot |
| `improv_serial` | core | Wi-Fi from the browser over the cable |
| `web_server` (v3, port 80) | image / configuration | the node's own page behind a login: its live log, and on a configured node its entities (relays can be switched; security G8); **left out on 1 MB ESP8266** |
| `ota` platform `esphome` (password) | core | push updates from ESPHome's command line, where the node is reachable |
| `ota` platform `http_request` + `http_request` (ESP8266 image adds `esp8266_disable_ssl_support`) | core | pull updates |
| `button` platform `factory_reset` (internal) | core | the `factory_reset` command |
| `globals`, `script`, `interval` | core | the command handler, the announcement every 60 s, events |
| `mqtt` (birth/will disabled, `discovery: false`, `log_topic: null`, `reboot_timeout: 0s`) | core | announce, events, commands |

**A configuration made by the wizard** adds, only for the IO it has (generated by `app/nodespec.py`,
[node-spec.md](node-spec.md)):

| Component | For |
|---|---|
| `switch`/`binary_sensor` `gpio`, `status_led`, `one_wire` + `dallas_temp`, `sensor` `adc`/`pulse_counter`, `output` `ledc`/`esp8266_pwm`, `number` `template` | GPIO IO, 1-Wire, analog, pulses, PWM |
| `i2c`, `pcf8574` (also PCF8575), `mcp23017`, `sn74hc595`, `gp8403`, `pca9685`, `output` `esp32_dac` | IO on a board's expanders, DACs |
| `uart` (+ `flow_control_pin`: ESP-IDF's RS485 half-duplex) | a serial bridge's port |
| `canbus` `esp32_can` / `mcp2515` (+ `spi`) | a CAN bus ([can-bus.md](can-bus.md)) |
| **`mbg_serial_bridge`**, **`mbg_can_bridge`** (ours, `firmware/components/`, AGPL-3.0-or-later) | a UART on a TCP port with MQTT transactions ([rs485-bridge.md](rs485-bridge.md)); CAN as SLCAN on a TCP port with frames from MQTT ([can-bus.md](can-bus.md)). Loaded with `external_components` (`type: local`, `.mbg-components`), which the service writes into the compiler's `/config` |

Image sizes as compiled on 2026-12-26 with ESPHome 2026.12.2:
- **ESP32 family:** the slot of an update is 1.75 MB (1835008 bytes) on 4 MB of flash. A node with four relays, an
  interlock, two DS18B20, a frost guard, a local thermostat, PWM and a buzzer takes 1035 KB on the ESP32 (56%; 1007 KB
  with 2026.9.1), 984 KB on the S2 (54%), 994 KB on the S3 (54%), 1072 KB on the C3 (58%), 1148 KB on the C6 (63%).
  The ESP32's basic image: 989 KB (54%). A node with an RS485 or a CAN bridge: 1021 and 1025 KB (56%).
- **ESP8266 1 MB,** the basic image: 439 KB, 42% of the flash. It must stay under 50% to hold two images for an update.
- **ESP8266 4 MB,** the relays, guard and thermostat above: 500 KB.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `ESPHOME_URL` | `http://esphome-compiler:6052` | the compiler |
| `COMPILER_TOKEN` | *(empty)* | sent as `X-Compiler-Token`; the same value as the compiler's own. **Required:** the compiler refuses to start without one of 16+ characters |
| `ESPHOME_USERNAME` / `ESPHOME_PASSWORD` | empty | a login in front of the compiler, if there is one |
| `NODE_MQTT_HOST` | empty (**required**) | the broker as the nodes reach it: a LAN address. Baked into the image |
| `NODE_MQTT_PORT` | `1883` | its port |
| `NODE_MQTT_USERNAME` / `NODE_MQTT_PASSWORD` | empty (**required**) | the account baked into node firmware. Must not equal `MQTT_USERNAME` (the service refuses to prepare images) |
| `NODE_OTA_URL` | `http://<NODE_MQTT_HOST>:<OTA_PORT>` | where nodes fetch updates. Baked into the image; nodes take updates from nowhere else. Format `http(s)://host[:port]` |
| `OTA_PORT` | `8091` | the port of the download server inside the container |
| `MQTT_HOST` / `MQTT_PORT` | `mosquitto` / `1883` | the broker as this service reaches it |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | empty | this service's broker account |
| `DATA_DIR` | `/data` | `nodes.json`, `builds.json` |
| `AUTH_MODE` | `forward` | `forward`: trust the reverse proxy's role headers; `none`: everyone is admin (tests, a bench) |
| `PROXY_SECRET` | *(empty)*; **required** by `docker-compose.yml` | what the reverse proxy sends as `X-Mbg-Proxy-Secret`: set, a request without it is refused (401); empty, the login headers are believed from any container on the gateway's network, and the log, the health and an admin's page say so ([reverse-proxy.md](reverse-proxy.md)) |
| `MBG_URL` | `http://multi-bus-gateway:8080` | the gateway's API, where a node is sent ([mbg-integration.md](mbg-integration.md)) |
| `ALERTD_URL` | *(empty)* | a notification service that takes `POST /v1/fire`; empty = node alerts are only shown on the page ([health-and-alerts.md](health-and-alerts.md#3-alerts)) |
| `ALERTD_API_KEY` | *(empty)* | its API key, sent as `X-API-Key` |
| `ALERT_OFFLINE_S` | `300` | a configured node offline this long raises `mbg_node_offline` |
| `BUILD_TIMEOUT_S` | `2700` | a build step (validate, compile) longer than this is stopped and the build fails: it holds the compiler's only slot |
| `MBG_TOKEN` | *(empty)* | this service's service token in MBG (role admin), sent as `Authorization: Bearer`; empty = nodes are not sent |
| `BUILDER_URL` | *(empty)* | where ESPHome Device Builder edits the same configurations; shown to admins as a link on the page |

In `docker-compose.yml` they come from `.env` ([.env.example](../.env.example)).
