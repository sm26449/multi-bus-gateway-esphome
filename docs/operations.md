# Operations

Running the service next to a Multi-Bus Gateway with this repository's `docker-compose.yml`. The first start is in the
[README](../README.md#quick-start), the login in [reverse-proxy.md](reverse-proxy.md). Never print a secret while following
these steps: check variables as "set / not set".

## Tests

```sh
docker run --rm -v "$PWD":/srv -w /srv -e PYTHONDONTWRITEBYTECODE=1 python:3.11-slim sh -c \
  "pip install -q -r requirements-dev.txt && ruff check --no-cache . && python -m pytest -q -p no:cacheprovider --timeout=60"
```

The page in a real browser (`tests/e2e/*.mjs`, Playwright; each file's header says what it needs):
- **Run a copy** of the image with `AUTH_MODE=none`, published on `127.0.0.1` **only**: in that mode everyone is admin,
  and the page and the log say so. Give it a broker and a compiler of its own: a test saves configurations, and
  preparing an image rewrites the `mbg_*` keys of the compiler's `secrets.yaml`.
- **Playwright** resolves from the script's folder, so copy the scripts next to an installed `playwright`.
- **Cleanup:** `app_e2e.mjs` saves `e2e-app.yaml` for a made-up MAC and retires it at the end; the archived copy stays in
  the compiler's `/config/archive/`.

## Updating the service

```sh
git pull                              # or check out the version you want
docker compose pull                   # or, for a change of your own: docker compose build
docker compose up -d
```

Read `CHANGELOG.md` first. If the new code changed the basic image or the node core, the configurations read **build
needed**: rebuild the images (below). Nodes keep running their old image until they are updated.

## Rollback

Check out the earlier version, set `MBG_ESP_VERSION` to it in `.env`, then `docker compose pull && docker compose up -d`. The service's data (`nodes.json`,
`builds.json`) is compatible in both directions: unknown keys are ignored. A build's identity protects against a stale
"built": a different YAML or core is a different identity, and so a rebuild.

## Rebuilding all images

Through the API, with an admin session. Prepare, then build if needed, for each image:

| Family | `flash` |
|---|---|
| esp32, esp32s2, esp32s3, esp32c3, esp32c6 | — |
| esp8266 | `4MB` |
| esp8266 | `1MB` |

1. Log in to MBG and keep the cookie:
   `curl -c jar -H 'Content-Type: application/json' -d '{"username":…,"password":…}' https://gateway.example.com/api/auth/login`.
   Take the credentials from the environment, never from a file.
2. For each image:
   1. `POST /nodes/api/bootstrap/<family>?flash=<flash>`. If `built` is true, go to the next image.
   2. Otherwise `POST /nodes/api/builds {"configuration": "<configuration>"}`.
   3. Poll `GET /nodes/api/builds/<id>?since=<next>` until `status` is not `running`.
3. Check each image with `GET /nodes/api/manifest/<configuration>`.

The first build of a chip family downloads its toolchain, so it takes minutes longer than the next ones.
The compiler builds one configuration at a time. Run the images one after another.

Rebuilding is needed after:
- a change to the basic image or to `firmware/mbg-core.yaml`;
- a change of `NODE_MQTT_HOST`, `NODE_OTA_URL` or the node account;
- an ESPHome upgrade.

A build's identity (the file, the core, the ESPHome version, our components, the secrets) decides whether a build
is needed, so "Prepare" is safe to press for every
image.

## Checking health

| Check | Command | Good |
|---|---|---|
| Container | `docker compose ps` | `Up … (healthy)`. Unhealthy also when the 10-second maintenance loop has not run for a minute (`GET /nodes/api/health` answers 503 and says when it last ran) |
| Log | `docker compose logs --since 5m mbg-esphome` | `Uvicorn running on http://0.0.0.0:8090` and `…:8091`, no tracebacks |
| Status (logged in) | `GET /nodes/api/status` | `esphome.reachable: true`, `mqtt.connected: true`, `problems: []` |
| Login gate | `curl -sk -H 'Accept: text/html' https://gateway.example.com/nodes/ -o /dev/null -w '%{http_code} %{redirect_url}'` without a cookie | `302 https://gateway.example.com/` |
| Download server | `curl -s -o /dev/null -w '%{http_code}' http://192.0.2.10:8091/ota/x.bin` | `404` (no such token), and `404` for any other path |
| Nodes | `GET /nodes/api/nodes` | the expected nodes `online: true` |
| Broker side | the broker's log | nodes connecting as `mbg-node` |

## Adding a chip family

1. **Check ESPHome:** ESPHome must support the chip with Wi-Fi, and esp-web-tools must know it (its manifest
   `chipFamily` names; the stubs are in `static/vendor/esp-web-tools/`).
2. **The family:** add it to `FAMILIES` in `app/bootstrap.py`: `label`, `chip` (the name esptool-js reports, e.g.
   `ESP32-C5`), `platform`, a generic `board`. Remove it from `UNSUPPORTED`.
3. **The manifest's chip name:** add its ESPHome `target_platform` to `_CHIP_FAMILIES` in `app/main.py`.
4. **Test it compiles:** build the basic image through the API (above) and check the size. A board whose flash cannot
   hold two images needs a small-flash variant (see the ESP8266 entry).
5. **Tests:** the per-family test in `tests/test_bootstrap.py` covers the new entry by itself.
6. **Record it** in `CHANGELOG.md` and in the family table in `README.md`.

## Updating esp-web-tools and esptool-js

1. Fetch the release:
   - **esp-web-tools:** the `dist/web` folder of the npm package `esp-web-tools@<version>`.
   - **esptool-js:** `bundle.js` from `npm pack esptool-js@<version>`.
2. Read the changelog for API changes. The page uses:
   - **esp-web-tools:** `<esp-web-install-button>` with `manifest` and the `activate` / `unsupported` /
     `not-allowed` slots;
   - **esptool-js:** `Transport`, `ESPLoader`, `main()`, `chip.getChipDescription / getChipFeatures /
     getCrystalFreq / readMac`, `detectFlashSize()`, `writeFlash({...})`, `after()` and `transport.disconnect()`.
3. Replace the folder, update its `VERSION` file, and regenerate the checksums:
   `cd static/vendor && find . -type f ! -name SHA256SUMS | sort | sed 's|^\./||' | xargs sha256sum > SHA256SUMS`.
4. Update `NOTICE` and `docs/dependencies.md`.
5. Run the browser check (`tests/e2e/app_e2e.mjs`), then flash a real board: identify, then install the basic
   image, then Wi-Fi.

## Troubleshooting

| Symptom | Look at | Usual cause and fix |
|---|---|---|
| **The node does not appear** after Wi-Fi was set | broker log for its client `mbg-<family>-<6 hex>` | not on Wi-Fi: 2.4 GHz only, wrong password; set it again over USB or through the hotspot *MBG node setup*. "not authorised": the image has an old account; rebuild and reinstall. Cannot reach `NODE_MQTT_HOST:1883` from its network: routing/firewall. A connection with no announce: an ACL denies `mbg/nodes/<mac>/announce` |
| **Status says MQTT down** | `GET /nodes/api/status` `mqtt.error` | the service's account (`MQTT_USERNAME`) refused or the broker is down. Nodes still flash; only the list is empty |
| **The build fails** | the build log on the page; `docker compose logs esphome-compiler` | read the first `ERROR`. Out of disk space on the compiler's volumes. A changed ESPHome default (pin the option in the generator). For a size overflow on the ESP8266 1 MB, drop a component from the small-flash variant |
| **"Prepare" answers 409** | the `detail` | `settings.problems()`: `NODE_MQTT_HOST` missing or a container name; the node account missing or equal to the service's |
| **"Web Serial" missing** | the banner on the page | not Chrome or Edge, or not HTTPS. Firefox and Safari have no Web Serial |
| **Identify hangs or the port does not open** | the browser | a charge-only cable; a missing CH340/CP210x driver (Windows); hold BOOT (IO0) while connecting; another tab or program holds the port |
| **The update fails** | the node's last event in the list; the node's page `http://<ip>/` (log) | `refused: not from this node's server`: the node was built with another `NODE_OTA_URL`; reinstall over USB. `failed`: the node cannot reach `NODE_OTA_URL` (port 8091), or the token expired (15 min); press Update again. "no answer" after 5 min: the node was offline when the command was sent, since commands are not retained |
| **Update or Restart is greyed out** | the node row | its image takes no commands: reinstall the basic image over USB once. Or it is offline |
| **The node is behind NAT** | — | expected: pull updates work. Push OTA from ESPHome does not, because nothing can reach the node. The node page link opens only from the node's own network |
| **The login redirect loops or lands on `http://multi-bus-gateway:8080/`** | `curl -sk -D - -H 'Accept: text/html' https://gateway.example.com/nodes/` | a proxy that does not send `X-Forwarded-Host`/`-Proto` to the gateway ([reverse-proxy.md](reverse-proxy.md)). If it loops after login, the session cookie is not sent to `/nodes` (cookie path or domain); check that `/api/auth/forward` answers 200 with the cookie |
| **401 on every API call while the page loads** | the browser's cookies | the MBG session expired: log in again at `/` |

### ESPHome Device Builder shows a node "offline" or "No status"

Only if you run Device Builder on the same configurations. Both are expected:
- **"offline":** Device Builder finds devices by ping and mDNS on its own network. A node on another network or behind
  NAT never answers there. Its log says `… → offline (via ping)`.
- **"No status":** the basic images keep `name_add_mac_suffix`, which Device Builder does not track by design.

**`/nodes` is the source of truth for status.** It hears every node over MQTT, wherever it is. Making Device Builder
hear them too would mean opening ESPHome's `esphome/discover/…` topics to the node account, which stays confined to
`mbg/nodes/…` on purpose.

## Upgrading ESPHome

The compiler's version is its image tag ([ADR 0008](adr/0008-own-compiler.md)):
1. **Change the tag.** Set `FROM ghcr.io/esphome/esphome:<version>@sha256:<digest>` in `compiler/Dockerfile`. Read ESPHome's breaking
   changes for every release in between, above all the C++ APIs the node core uses (see `docs/dependencies.md`).
2. **Rebuild and restart the compiler:** `docker compose build esphome-compiler && docker compose up -d esphome-compiler`.
3. **Run its smoke test:** `docker compose exec esphome-compiler python3 /srv/smoke_test.py`.
4. **Regenerate ESPHome's integration names** (an id may not be one): `scripts/gen_esphome_names.sh`, then commit
   `app/esphome_integrations.txt`.
5. **Validate every board profile** with the new ESPHome: `COMPILER_CONTAINER=$(docker compose ps -q esphome-compiler) python3 scripts/validate_profiles.py`.
6. **Our components** (`firmware/components/`): `scripts/test_firmware.sh` builds them, and the generator's bus
   sections, for the host platform, and tests them without hardware or network ([rs485-bridge.md](rs485-bridge.md#7-how-it-is-built-and-tested),
   [can-bus.md](can-bus.md#6-tested)). Its `safety` part (6 minutes) runs the generator's own relays, interlock, frost
   guard, thermostat and buzzer with a broker that comes and goes: **an upgrade that fails it is not installed.**
   `KEEP=1` keeps the logs.
7. **Rebuild every image:** the basic images (*Add a node*) and every configuration. A failure here is an API the core
   uses that changed: fix `firmware/mbg-core.yaml` and its tests first.
8. **Update the nodes** from the fleet: select them, then *Update* (a staged update: one at a time, each back on its
   new build before the next; [health-and-alerts.md](health-and-alerts.md#6-staged-updates)).

Until a configuration is rebuilt, its nodes show **build needed**, because a build's identity includes the ESPHome
version. Nothing is installed by itself.

### From 2026.9.1 to 2026.12.2

- **A node running a 2026.9.1 image takes the new one over the air.** The partition table is the same, the images fit
  their slot ([sizes](dependencies.md#esphome-components-the-images-use)), and the Wi-Fi saved on the node is read from
  the same place. An update does not replace the bootloader: an ESP32 keeps the one it has, which starts the new image.
  This follows from the sources and the built images: **update one node you can reach by cable first.**
- **The first build is long:** ESP-IDF 6.1.1 and ESPHome's own ESP8266 toolchain are downloaded into the compiler's cache.
  The old ones stay there, unused.
- **Every configuration made before 2026-12-26 needs the new build for its fail-safe too** (`FAILSAFE-RETRY-1` in
  the changelog).

**A newer ESPHome is announced** in the public repository: a weekly workflow (`.github/workflows/esphome-release.yml`)
compares the newest stable release with `compiler/Dockerfile` and opens one issue per version. It changes nothing.
