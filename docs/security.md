# Security

What this service is built to withstand, what stops each threat, and the gaps that are known and not closed. To
report one that is not here: [SECURITY.md](../SECURITY.md), not a public issue.

## Threat model

| # | Threat | What protects against it |
|---|---|---|
| T1 | **A board is stolen or lost.** Its flash can be read: the node broker password, the OTA password and the Wi-Fi password are in it | The node account `mbg-node` writes only a node's own kinds of topic (`announce`, `event`, `status`, `log`, its entities' `…/state`) and reads only commands (`cmd`, its entities' `…/command`); the exact ACL is in [mqtt-contract.md](mqtt-contract.md#broker-accounts-and-acl). It cannot touch any other topic of the broker, provided **the broker has that ACL** ([examples/mosquitto/acl.example](../examples/mosquitto/acl.example)). A stolen board **cannot command other nodes**: it can read commands but never write one. Rotation steps are below. The Wi-Fi password is the site's to change |
| T2 | **An attacker on the LAN reaches the app directly** and sends forged `X-Mbg-Role: admin` | The app's port 8090 is **not published**. Only containers on the gateway's docker network reach it, and a request without the proxy's secret (`PROXY_SECRET`) is refused, whatever its headers say (G10). Requests arriving through the reverse proxy get the two headers **overwritten** with MBG's answer. [reverse-proxy.md](reverse-proxy.md) has the test for it |
| T3 | **No session at all** | MBG's `/api/auth/forward` answers 302 to the login page for a browser and 401 for an API call. The proxy forwards nothing on a non-2xx answer. **With the login turned off in the gateway everyone is admin:** the `proxy` profile checks for that and does not start |
| T4 | **A lower role** | Every route declares its minimum role (`app/auth.py`). Three roles: **viewer** sees everything but secrets (page, status, nodes, configurations, history, health, logs); **operator** also switches an entity and raises a node's log level for a while; **admin** does the rest (configurations, builds, updates, commands, MBG, profiles, presets, the node page login, backup). The compiler's `secrets.yaml` is never served through `/specs/…` (names are configuration names only, `secrets` reserved) |
| T5 | **CSRF**: a hostile page makes the operator's browser POST to `/nodes/api/...` | MBG's session cookie is `SameSite=Lax` and `HttpOnly`. A cross-site POST carries no cookie, so forwardAuth answers 401 |
| T6 | **The download server :8091** is reachable from the LAN without a login | It has a single route, `GET /ota/<token>.bin`. Tokens are `secrets.token_urlsafe(24)` (192 bits), valid 15 minutes, at most 8 in memory. Any other path is 404. It is a separate app object, so the role headers mean nothing there. It serves only **app** images, never the factory image with bootloader and partitions |
| T7 | **Someone who can publish on the broker sends an update** pointing at their own firmware | The node accepts an update URL **only** if it starts with the server baked into its image (`NODE_OTA_URL`), and only with a 32-character MD5. The `mbg-node` account cannot publish `cmd` at all |
| T8 | **The build log or errors leak a secret** | Secrets reach the YAML only as `!secret` references; the values live in the compiler's `secrets.yaml`. Compiler URLs are logged without credentials (`redact_url`) |
| T9 | **Malicious payloads from a node** | Announcements are parsed as JSON objects, cut to known fields, and each value checked for its shape (an IP literal, short texts, numbers as numbers; anything else dropped). Event fields are cut to 200 characters. A node keeps at most 512 entity states in memory. Topics are matched against a 12-hex MAC pattern. The page escapes every value it shows |

## Known gaps

| Gap | Risk | Plan |
|---|---|---|
| **G2: a node can spoof another node's announce or events.** The ACL `+` matches any MAC; Mosquitto cannot tie a topic level to a client here | a holder of the node password can make another node look online, change its shown IP, or fake an update `done`/`failed` | per-node accounts (one password per MAC) if this matters; for now it only affects what the list shows, not what nodes do |
| **G3: the MD5 is an integrity check, not a signature** | protects against a broken download, not a hostile server. The defence is T7: the baked server only | ESPHome signed OTA, when available for http_request OTA |
| **G4: all nodes share one OTA password and one broker password** | one stolen board reveals both for every node | rotation (below); per-node secrets |
| **G5: `mbg-node` can read every node's commands** (`read mbg/nodes/+/cmd`, `read mbg/nodes/+/+/+/command`) | a stolen board sees other nodes' update URLs, and so can download their images (which hold the same shared secrets, see G4) while a token lives; and it sees what other nodes' entities are told | per-node accounts (G2) |
| **G6: updates go over plain HTTP on the LAN** | a LAN attacker could alter the image in transit; the MD5 travels over MQTT (also plain), so they could alter both | TLS on 8091 and the broker (ESP32 only; the ESP8266 build drops TLS to fit 1 MB) |
| **G8: the node page's login crosses the LAN in clear** (HTTP basic auth on plain http), and is the same for every node | someone sniffing the node's network learns it. With it they get every node's page: the live log, and **on a configured node the controls of its entities (relays can be switched)**. No firmware upload is possible from the page | it is meant for quick debugging on site. Keep nodes on a network of their own. To rotate it, delete the `mbg_web_password` line: every configuration then reads "build needed" (the secrets are part of a build's identity), and an update carries the new one |
| **G7: the service's own broker account can command every node** | a compromise of this container commands every node | give it an account limited to `mbg/nodes/#`, never the broker's administrator |
| **G10 (closed when `PROXY_SECRET` is set): any container on the gateway's docker network can forge the login headers.** The service refuses a request without the secret it shares with the proxy; this repository's `docker-compose.yml` requires it | **an installation without the setting** is as before: a compromised container on that network is admin here, can read the images' secrets and build firmware. With it, what remains is a container that can read the secret (the Docker socket) or that takes the gateway's name on that network | set it ([reverse-proxy.md](reverse-proxy.md#an-installation-from-before-the-secret)); the log, the health and the page (for an admin) say when it is not set |
| **G11: the compiler runs as root in its container** (as ESPHome's image does) and runs what a configuration says, `external_components` from the internet included | an admin, or whoever can write its `/config`, runs code in that container | it has no published port, a token, and a network only this service shares. Admin is a trusted role |

## A node's serial bridge port

A node with an RS485 bridge ([rs485-bridge.md](rs485-bridge.md)) listens on a TCP port (4196…) that carries the bus as
raw Modbus RTU, **without authentication**. RTU has none, the same as any RS485-to-Ethernet converter. Whoever reaches
the port controls the bus. Contain it on the network:
- nodes on a LAN or VLAN only MBG reaches, or the port firewalled to MBG's address;
- nothing else connecting, which is also an operational rule: a new client takes the line over from MBG, and the node
  logs who.

## Writing to a bus over MQTT

A node can take bus commands from MQTT ([mqtt-contract.md](mqtt-contract.md#buses-serialbus-and-canbus)): Modbus or
raw transactions on RS485, frames on CAN. Whoever may publish to `mbg/nodes/+/+/+/command` can send them; nodes
themselves cannot (their ACL only reads commands). The safeguards are on the node:
- **all of it is off by default;**
- **RS485:** `read` allows only Modbus functions 1–4;
- **CAN:** without `allow_tx` the controller is listen-only (it cannot transmit), and `tx_ids` limits what may be sent
  over TCP and MQTT alike.

The wizard warns whenever writing is on.

## Secret inventory

The names are those of `.env` ([.env.example](../.env.example)).

| Secret | Lives in | Read by | Notes |
|---|---|---|---|
| `NODE_MQTT_USERNAME`, `NODE_MQTT_PASSWORD` | `.env` | the service | random |
| the same account | the broker's password file (hashed) | Mosquitto | made with `mosquitto_passwd` |
| `mbg_mqtt_username`, `mbg_mqtt_password` | the compiler's `/config/secrets.yaml` | the compiler, at build time | written by the service on every prepare (the `mbg_*` keys only) |
| `mbg_ota_password` | the same `secrets.yaml` | the compiler; the node (ESPHome push OTA) | random, created once by the service and kept |
| `mbg_web_username` / `mbg_web_password` | the same `secrets.yaml` | the node's own page (`http://<ip>/`, basic auth); an admin reads them on the nodes page (`GET /nodes/api/node-login`, logged) | user `mbg`; password random, created once by the service and kept |
| all of the above | **every node's flash** | — | readable from a board in hand (T1) |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | `.env` | the service's own broker connection | an account of its own (G7) |
| Wi-Fi passwords | the node's flash only | — | sent by the browser over the USB cable (Improv); never pass through the service |
| update tokens | the service's memory | the node | 15 minutes |
| the gateway's session | the browser's cookie | MBG | it passes through the proxy to this service too, which never reads it |
| `ALERTD_API_KEY` | `.env` | sent to your notification service as `X-API-Key` | a key that can only raise alerts |
| `mbg_ap_password` | the compiler's `secrets.yaml` | the setup hotspot "MBG node setup" of every node (it comes up whenever a node cannot join its network); an admin reads it with the node page login | random, made once by the service and kept. Rotate it like `mbg_web_password` |
| `COMPILER_TOKEN` | `.env` | the service → the compiler (`X-Compiler-Token`) | the compiler refuses to start without one of 16+ characters |
| `PROXY_SECRET` | `.env` | the proxy → the service (`X-Mbg-Proxy-Secret`), on requests to this service only | compared in constant time, never logged, never in an answer. To change it: [reverse-proxy.md](reverse-proxy.md#an-installation-from-before-the-secret) |
| `MBG_TOKEN` | `.env` | the service; sent to MBG as `Authorization: Bearer` | an MBG **service token**, role admin (it writes a node's template and device). MBG keeps only its SHA-256; revoke it in MBG → Settings → Security → Service tokens, then make a new one ([mbg-integration.md](mbg-integration.md#4-setting-it-up)) |

Never print any of these in logs, docs or issues. Check them as "set / not set".

## Rotating the node password (`mbg-node`)

The old password must keep working until every node runs an image with the new one. Mosquitto has one password per
user, so the rotation goes through a **second account**.

1. **New account:** create `mbg-node2` with a new random password.
   ```sh
   docker exec -it mbg-mosquitto mosquitto_passwd /mosquitto/data/passwd mbg-node2
   ```
2. **Its ACL:** in the ACL file, copy the `user mbg-node` block as `user mbg-node2`. Back up both files first
   (`*.bak-<timestamp>`).
3. **Reload Mosquitto:** `docker kill --signal=HUP mbg-mosquitto`. Existing connections stay. (`mbg-mosquitto` is the
   gateway's bundled broker; use your own's name.)
4. **Point the service at it:** in `.env`, set `NODE_MQTT_USERNAME=mbg-node2` and
   `NODE_MQTT_PASSWORD=<new>`, then recreate the service: `docker compose up -d mbg-esphome`.
5. **Rebuild the images:** prepare every image again ([operations.md](operations.md#rebuilding-all-images)). A build's
   identity includes a fingerprint of the secrets, so every configuration reads "build needed" and the builds run.
6. **Update every node** from the list (Update), and wait until each announces a new `build`. A node that is offline
   keeps the old account until it is updated.
7. **Check the old account is unused:** look in the broker's log for connections as `mbg-node`.
8. **Remove the old account:** `mosquitto_passwd -D /mosquitto/data/passwd mbg-node`, remove its ACL block, then
   reload (step 3).

Rotating `mbg_ota_password` works the same way from step 5. Delete its line in `secrets.yaml` and the service makes a
new one on the next prepare. ESPHome push OTA then needs the new password, while pull updates do
not use it.
