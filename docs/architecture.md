# Architecture

Names, ports and volumes are those of this repository's [docker-compose.yml](../docker-compose.yml).

## Components

| Component | What it does here | Runs as |
|---|---|---|
| **multi-bus-gateway-esphome** (this service) | the `/nodes/` page and its API; prepares images through ESPHome; serves esp-web-tools manifests and firmware; keeps the node list from MQTT; sends node commands; serves update downloads | container `mbg-esphome`, app on 8090 (not published), download server on 8091 (published) |
| **The compiler** ([ADR 0008](adr/0008-own-compiler.md)) | ESPHome's command line behind a small server of ours (`compiler/`): `/version`, `/devices`, `/edit`, `/archive`, `/downloads`, `/download.bin`, WS `/validate` and `/compile`, `GET /components` and `PUT /components/<name>` (our ESPHome components). The ESPHome version is its image tag. Own build state and toolchains; the YAML shared | container `esphome-compiler` (built FROM `ghcr.io/esphome/esphome:2026.9.1`), port 6052 on a network shared only with the service, `X-Compiler-Token` required on every route but `/health` (it does not start without a token of 16+ characters) |
| **ESPHome Device Builder** (optional, not in the compose file) | advanced editing of the same YAML files: run it on the compiler's `/config` volume, with its own data folder, and set `BUILDER_URL`. It has no login: put it behind the gateway's, for admins only (forwardAuth with `?need=admin`) | yours to run |
| **Multi-Bus Gateway (MBG)** | the login: `GET /api/auth/forward` answers the proxy's forwardAuth with the user and role; its Devices page links here (`ui.nodes_url`). It **reads the nodes** this service sends it (a template and a device per node, through its API with a service token; [mbg-integration.md](mbg-integration.md)) and lists nodes not yet sent under Found on MQTT | container `multi-bus-gateway`, port 8080; a separate project |
| **A notification service** (optional) | receives the node alerts (offline, flapping, crashed, restarting) over HTTP; [health-and-alerts.md](health-and-alerts.md#3-alerts) | yours to run |
| **A reverse proxy** (required) | TLS; routes `/nodes` here after asking the gateway; [reverse-proxy.md](reverse-proxy.md) | Traefik, Caddy or another that can do it |
| **Mosquitto** | the broker: announcements, events, commands | the gateway's broker, or your own |
| **The browser** | does every USB operation (Web Serial): identify with esptool-js, write with esp-web-tools or esptool-js, Wi-Fi over Improv | the operator's laptop, Chrome or Edge, HTTPS |
| **A node** | an ESP running the basic image (ESPHome firmware) | on any network that reaches the server (also behind NAT) |

## Diagram

```
 operator's laptop (Chrome/Edge)                         the server
 ┌──────────────────────────────┐   HTTPS 443    ┌──────────────────────────────────────────────────────────┐
 │ /nodes/ page                 │───────────────▶│ reverse proxy  gateway.example.com, path /nodes          │
 │  esptool-js / esp-web-tools  │                │   │ forwardAuth, before anything is passed on            │
 │  Web Serial ──USB──┐         │                │   ├──▶ MBG :8080  GET /api/auth/forward                  │
 └────────────────────┼─────────┘                │   │       200 + X-Mbg-User / X-Mbg-Role | 302 | 401     │
                      │                          │   ▼                                                      │
                ┌─────▼─────┐                    │ mbg-esphome :8090  (app: page + /nodes/api)              │
                │  ESP node │                    │   │  HTTP + WS             │ MQTT (service account)      │
                │  (basic   │                    │   ▼                        ▼                             │
                │   image)  │── MQTT 1883 ──────▶│ ESPHome :6052 (compiler)  Mosquitto :1883                │
                │           │                    │                                                          │
                │           │── HTTP 8091 ──────▶│ mbg-esphome :8091 (download server: /ota/<token>.bin)    │
                └───────────┘   (pull update)    └──────────────────────────────────────────────────────────┘
```

## Request flows

### Page load (SSO)
1. The browser requests `https://gateway.example.com/nodes/`.
2. The reverse proxy asks the gateway first. It sends a GET to `http://multi-bus-gateway:8080/api/auth/forward`, carrying the browser's cookies and `X-Forwarded-*` headers.
3. MBG checks its session cookie:
   - **live session:** 200 with `X-Mbg-User` and `X-Mbg-Role`;
   - **no session, browser** (`Accept: text/html`, not an `/api/` path): 302 to `https://<forwarded host>/`, the gateway's login. It must be absolute (ADR 0002);
   - **otherwise:** 401.
   - **login turned off in MBG:** 200 as `admin`, for everyone. Keep it on.
4. On 200, the proxy copies the two headers onto the request, **replacing** any the client sent, adds `X-Mbg-Proxy-Secret`, and forwards it to `http://mbg-esphome:8090`.
5. `app/auth.py` compares the secret with `PROXY_SECRET`, then reads the headers. viewer < operator < admin. `AUTH_MODE=none` makes everyone admin (tests only).

### Prepare and build (the basic image)
1. Choosing a chip on the page calls `POST /nodes/api/bootstrap/{family}?flash=` (admin).
2. The service refuses (409) if `settings.problems()` is not empty: NODE_MQTT_HOST missing or not a LAN address, or the node account missing or the same as the service's.
3. It writes the `mbg_*` keys into the compiler's `secrets.yaml`, through `/edit`:
   - `mbg_ota_password`: random, kept;
   - `mbg_mqtt_username` and `mbg_mqtt_password`: the node account.

   Other lines are left exactly as they are.
4. It renders the node core from `firmware/mbg-core.yaml` and writes it as `.mbg-core.yaml` if it changed. The template's `@@BROKER@@`, `@@PORT@@` and `@@OTA_BASE@@` placeholders are filled only outside comments.
5. It writes `mbg-bootstrap-<family>[-1mb|-4mb].yaml` if its text changed. The image is the board plus `packages: mbg: !include .mbg-core.yaml`; the ESP8266 adds a WPA2 floor and drops TLS from `http_request`, which merge on top of the core.
6. It answers `built: true` when `builds.json` records a successful build of the same identity: a build's **identity**: the file's SHA-256, the node core, the ESPHome version, our components it loads and a fingerprint of the service's secrets. A changed core, ESPHome or secret rebuilds every image. The image header still reads `content <hash> core <corehash>`, for people.
7. Otherwise "Prepare" calls `POST /nodes/api/builds`. The service opens the compiler's WS `/compile` (with the build's identity, stamped into the image as `mbg_build`, and the SHA-256 of the files it was made of) and streams the log into an in-memory job; the page polls `GET /nodes/api/builds/{id}?since=n`. A second request for the same configuration joins the running job.

### Install over USB
1. **Identify:** esptool-js opens the port, reads the chip, features, crystal, MAC and flash size, resets the board and releases the port.
2. **Install:** the page sets `manifest=/nodes/api/manifest/<config>` on `<esp-web-install-button>`. The manifest has one build per chip family, with the factory image at offset 0, served by `GET /nodes/api/firmware/<config>?file=` (admin, `no-store`).
3. **Wi-Fi:** after writing, esp-web-tools sends the Wi-Fi over Improv on the same cable. The Wi-Fi password never reaches the service.
4. **A file of one's own:** with "Firmware file", esptool-js writes the chosen `.bin` at the given address.

### Announce
- **What the node sends:** on every MQTT connect, and every 60 s, the node publishes a retained JSON on `mbg/nodes/<mac>/announce` ([mqtt-contract.md](mqtt-contract.md)).
- **What the service keeps:** it subscribes with its own account and keeps the latest per MAC in memory, saved to `/data/nodes.json` every 30 s and at shutdown.
- **Offline:** a node is offline after 200 s without an announcement.
- **Forgetting:** an empty retained payload forgets the node.

### Command → event
1. `POST /nodes/api/nodes/{mac}/commands {"action": …}` (admin). It checks that the action is in the node's announced `commands`.
2. The service publishes `{"action","id"[,"url","md5"]}` on `mbg/nodes/<mac>/cmd` (QoS 1, not retained) and marks the node `pending`.
3. The node runs it and publishes `{"id","action","status","detail"}` on `mbg/nodes/<mac>/event`. `failed`, `refused` and `done` (other than update) end the pending command.
4. A pending command with no end after 300 s is shown as "no answer".

### Pull update (OTA)
1. For `update`, the service picks the configuration: the one asked for, else the node's announced `image`, else its family's basic image (not for ESP8266, where the flash size is unknown).
2. **Check:** the configuration's chip must match the node's.
3. **Fetch:** it downloads the **app** image from the compiler: `firmware.ota.bin`, or the ESP8266's `firmware.bin`, never the factory image.
4. **Token:** it keeps the image in memory under a random token (15 min, at most 8 images).
5. **Command:** it sends `url = <NODE_OTA_URL>/ota/<token>.bin` and the MD5.
6. **The node:** it accepts the URL only if it starts with the server baked into its image and the MD5 has 32 characters. It downloads over plain HTTP (`ota.http_request.flash`), checks the MD5 and restarts.
7. **Done:** the update counts as done when an announcement arrives with a different `build`.

This works behind NAT: the node only makes outgoing connections, to 1883 and 8091.

The node's side of all these flows (Wi-Fi setup, MQTT, announce, commands, pull OTA) lives in **one package**,
`.mbg-core.yaml`, rendered from `firmware/mbg-core.yaml`. Every configuration
that includes it behaves the same, the basic image, the wizard's and hand-written ones.

## Trust boundaries

| Boundary | Trusted | Not trusted |
|---|---|---|
| Browser → proxy | — | everything; TLS ends at the proxy |
| Proxy → app :8090 | `X-Mbg-User` / `X-Mbg-Role` (the proxy overwrites them from MBG's answer), when `X-Mbg-Proxy-Secret` matches | anything else in the request |
| LAN → app :8090 | — | unreachable: the port is not published; only containers on the gateway's docker network reach it, and without the proxy's secret their headers are refused ([security.md](security.md), G10) |
| Node → download server :8091 | — | anyone on the LAN may ask; only a live token returns a file |
| Node → broker | the broker's ACL | the node's payloads (parsed defensively: fields cut to known keys, each value checked for its shape) |
| Service → compiler | the compiler (a network of their own) | `X-Compiler-Token` |
| Service → MBG | MBG's answers (its API) | a service token (`Authorization: Bearer`, role admin), revocable in MBG |
| Service → notification service | — | an API key |

## Ports and volumes

| Port | Where | Published | Purpose |
|---|---|---|---|
| 8090 | mbg-esphome | **no** | the app (page + API), reached only through the reverse proxy |
| 8091 | mbg-esphome | yes | update downloads (one route, tokens) |
| 6052 | esphome-compiler | **no** | the compiler: only the service reaches it, with its token |
| 1883 | the broker | yes, for the nodes | MQTT |
| 443 | the reverse proxy | yes | the gateway and `/nodes` |

| Volume | Mounted at | Holds |
|---|---|---|
| `data` (owned by uid 10001) | `/data` | `nodes.json` (the node list, our labels, sites and tags, last events), `builds.json`, `specs/` (the wizard's specs and who owns each file), `history/` and `blobs/` (the history), `firmware/` (kept builds, for rollback), `boards/` and `presets/` (the user's own), `mbg/` (what was sent to MBG), `health.json` (a day of samples, restarts). All of it in `GET /nodes/api/backup`, with the compiler's `secrets.yaml` and configuration files ([history.md](history.md#backup-and-restore)) |
| `esphome-config` | `/config` in the compiler | the YAML files, `.mbg-core.yaml` (hidden from the device lists by its leading dot), `.mbg-components/` (our ESPHome components, written by the service), `secrets.yaml`, `archive/` |
| `esphome-data` and `esphome-cache` | `/data` and `/cache` in the compiler | its build state (`storage/`, `build/<name>/`) and its toolchains (PlatformIO, ESP-IDF) |

The service itself keeps no other state. A running build's log and the update images waiting for a node (15 min)
live in memory only; a finished build's log is kept in the history, and its image under `firmware/`.
