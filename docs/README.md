# Documentation

Start here. Every document says what is true **now** and marks what is planned.

## Index

| Document | What it answers |
|---|---|
| [getting-started.md](getting-started.md) | **for a new user:** from an ESP in its box to its readings in the gateway; the node page; updates; when something is wrong (the page's **?** opens it) |
| [health-and-alerts.md](health-and-alerts.md) | what each node reports about itself, the alerts it can send to a notification service (offline, flapping, crashes, restart loops) and the node's log |
| [presets.md](presets.md) | IO presets, cloning a configuration, a node's site and tags |
| [wiring.md](wiring.md) | how to wire each kind of IO: ratings, pull-ups, dividers, terminations (the wizard's **How to wire**) |
| [languages.md](languages.md) | the page in Romanian or English: how the language is chosen, how texts are translated, adding a language |
| [glossary.md](glossary.md) | every word the page uses, in plain terms |
| [architecture.md](architecture.md) | the components, how a request travels, trust boundaries, ports and volumes |
| [mqtt-contract.md](mqtt-contract.md) | every topic: who writes it, retain/QoS, the JSON fields, the broker ACL |
| [api.md](api.md) | every route of the service, with the role it needs |
| [node-spec.md](node-spec.md) | the wizard's node spec: fields, IO kinds, errors and warnings, who owns the file, the API |
| [rs485-bridge.md](rs485-bridge.md) | RS485 on a node as a transparent bridge for MBG, and transactions over MQTT: the wizard, adding it in MBG, behaviour, security, troubleshooting, tests |
| [can-bus.md](can-bus.md) | CAN on a node: an SLCAN bridge, signals decoded to MQTT, sending (off unless allowed, with an allow-list), tests |
| [mbg-integration.md](mbg-integration.md) | a node in the gateway (MBG): sending it, what MBG gets, meanings, who owns the template, setting up the token, the API |
| [history.md](history.md) | the history: every event kind, where it shows, rollback, retention, backup and restore |
| [board-profiles.md](board-profiles.md) | writing a board profile: from a schematic, step by step, the checklist, every field (schema v2), sharing and proposing upstream |
| [security.md](security.md) | the threat model, what protects each threat, known gaps, the secret inventory and rotation |
| [dependencies.md](dependencies.md) | every dependency: exact version, licence, source, why, how to update; every environment variable |
| [reverse-proxy.md](reverse-proxy.md) | **how the login works** and what a reverse proxy must do: Traefik, Caddy, any other |
| [operations.md](operations.md) | updating, rollback, rebuilding the images, health checks, adding a chip family, troubleshooting |
| [adr/](adr/) | the decisions, one per file, with their context and consequences |
| [../CHANGELOG.md](../CHANGELOG.md) | what changed, by version |
| [../NOTICE](../NOTICE) | third-party software shipped in this repository |

## Repository map

| Path | Holds | Owner |
|---|---|---|
| `app/` | the service (FastAPI): `main.py` routes; `settings.py` environment; `auth.py` roles from the gateway's headers; `bootstrap.py` the basic image, the node core and the network rendering; `nodespec.py` the wizard's spec → YAML (checks, entities); `boards.py` board profiles and chip data; `specs.py` saved specs and who owns a file; `builds.py` build jobs; `registry.py` the node list (MQTT); `ota.py` the update download server; `esphome.py` the compiler's client; `components.py` our ESPHome components; `history.py` the history; `firmware.py` firmware state; `mbg.py` a node in MBG; `health.py` health and alerts; `rollout.py` staged updates; `presets.py` IO presets | this repo |
| `compiler/` | the compiler container: a small server over ESPHome's command line ([ADR 0008](adr/0008-own-compiler.md)), its smoke test | this repo |
| `scripts/` | `validate_profiles.py` (ESPHome's own validation of every board), `boards_table.py`, `gen_chips.py`, `gen_esphome_names.sh`, `test_firmware.sh` (our components on ESPHome's host platform) | this repo |
| `presets/` | the built-in IO presets ([presets.md](presets.md)) | this repo |
| `static/lang/` | the page's translations ([languages.md](languages.md)) | this repo |
| `static/` | the page under `/nodes/`: `index.html`, `app.js` (shell), `router.js`, `store.js` (live state), `ui.js` (dialogs, notices, the help panel and its Markdown renderer), `views/`, `wizard.js`, `style.css` | this repo |
| `static/vendor/` | third-party browser code, unmodified: `esp-web-tools/`, `esptool-js/`; `SHA256SUMS` pins every file | upstream (see NOTICE); updated per [operations.md](operations.md#updating-esp-web-tools-and-esptool-js) |
| `tests/` | pytest (unit + API with a fake compiler); `tests/e2e/` Playwright checks of the page; `tests/firmware/` our components and the generator's bus sections on ESPHome's host platform (`scripts/test_firmware.sh`), with two test-only components that never reach a node | this repo |
| `firmware/components/` | our ESPHome components (`mbg_serial_bridge`: a UART on a TCP port and MQTT transactions; `mbg_can_bridge`: CAN as SLCAN on a TCP port and frames from MQTT), shipped by the service to the compiler's `/config/.mbg-components/` ([rs485-bridge.md](rs485-bridge.md)) | this repo |
| `firmware/` | `mbg-core.yaml`: the **node core** template (MQTT, announce, commands, pull OTA, Wi-Fi setup), shipped in the image and rendered by the service into the compiler's `.mbg-core.yaml`. Its header documents its substitutions, secrets and placeholders | this repo |
| `boards/` | the built-in board profiles (JSON, schema v2), `_chips/` (each chip family's pins), `schema.json` and a README with the boards' table ([board-profiles.md](board-profiles.md)) | this repo; chip data from Espressif's esp-hal (credited in NOTICE) |
| `docs/` | this documentation | this repo |
| `Dockerfile`, `requirements.txt`, `requirements.lock`, `requirements-dev.txt`, `ruff.toml` | the image and the Python dependencies | this repo |
| `docker-compose.yml`, `.env.example`, `examples/` | running it next to a gateway: the service, the compiler, an optional Traefik; the broker accounts' ACL; a Caddyfile; [generator-transfer](../examples/generator-transfer/README.md), a node that moves the load from the grid to a generator and back (preview) | this repo |
| `LICENSE`, `NOTICE`, `THIRD-PARTY-LICENSES.txt` | AGPL-3.0-or-later; third-party credits and licence texts | this repo |
