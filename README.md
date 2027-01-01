# multi-bus-gateway-esphome

**ESP nodes for the [Multi-Bus Gateway](https://github.com/sm26449/multi-bus-gateway), without writing YAML.** Plug an ESP
into your computer, install it from the browser, say what is wired to it, and its relays, sensors, RS485 and CAN buses
are readings and commands in the gateway.

*[Română](README.ro.md)* · [Documentation](docs/README.md) · [Security](docs/security.md) · AGPL-3.0-or-later

It is a **separate project** from the gateway: its own repository, containers and versions. The gateway works without it.
It does not work without the gateway, whose login it uses. It builds firmware with [ESPHome](https://esphome.io) and is
not affiliated with ESPHome.

> **Status: 0.1.0, the first release.** It runs in one real installation. Read [what was tested](#what-was-tested-and-what-was-not)
> before you wire anything that matters.

## What it does

- **Installs from the browser.** *Connect & identify* reads the chip over USB; the basic image goes on, then the Wi-Fi over
  the same cable. No Wi-Fi password reaches the server.
- **A wizard for the hardware.** Pick the board, name the IO. It knows which pins are free, warns about the risky ones,
  and checks everything before ESPHome builds it.
- **Finds the nodes over MQTT,** across subnets and behind NAT, and updates them the same way: each node downloads its own
  image, one node at a time, and the first failure stops the rest.
- **Keeps the hardware safe when the network is gone:** outputs off when the broker is lost, relay interlocks, a frost
  guard or a local thermostat on a relay.
- **Buses:** RS485 as a transparent Modbus RTU port for the gateway; CAN as SLCAN, or decoded into readings. Sending is off
  unless you allow it.
- **An example for the grid and a generator** (preview, not yet run on a real panel): a board that starts the generator, moves the load to it and back.
  [Wiring and guide](examples/generator-transfer/README.md).
- **Sends a node to the gateway** as a template and a device; its outputs become commands behind the gateway's own gates.

The page is in English and Romanian. Every step is in [Getting started](docs/getting-started.md).

## Boards

**Chips:** ESP32, S2, S3, C3, C6 and ESP8266. ESP32-H2 and P4 have no Wi-Fi; C2, C5 and C61 are not supported yet.

**15 board profiles:** KinCony KC868-A2, A2v3, A4, A4S, A6, A6v3, A16, A16v3; LilyGO T-Relay (4 and 8 relays), T-CAN485,
T-2CAN, T-2CAN FD, T-Connect, T-Connect Pro. Any other board works as a generic one of its chip, or with
[a profile of your own](docs/board-profiles.md). The full table is in [boards/README.md](boards/README.md).

### What was tested and what was not

| | |
|---|---|
| **On real hardware** | LilyGO T-Relay ESP32 (4 relays): installed, updated over the network, read by the gateway. KinCony KC868-A4: runs as a node, with relays and 1-Wire sensors |
| **By ESPHome only** | the other 13 profiles: written from the maker's documents, and accepted by ESPHome 2026.12.2's validation. **Nobody checked them on the board.** Where the maker's documents disagree, the wizard warns and says what to measure |
| **In simulation only** | the RS485 and CAN bridges: our components run on ESPHome's host platform against simulated buses (`scripts/test_firmware.sh`), not against a real bus |

Measure before you connect a load, and keep hardware protection (fuses, contactors, thermostats) that does not depend on a
node.

## Quick start

You need:
- a **Multi-Bus Gateway** (tested with 3.102.1) running in Docker, **with its login on**, and Docker Compose v2;
- its **MQTT broker**, reachable from where the nodes will be, with accounts limited by an ACL (step 2);
- a **reverse proxy** in front of the gateway; without one, this repository brings Traefik (step 4);
- **Chrome or Edge** on a computer, for the USB steps;
- several GB of disk, and patience for the first build: it downloads a toolchain per chip family.

**1. Get it and make the secrets.**

```sh
git clone https://github.com/sm26449/multi-bus-gateway-esphome.git
cd multi-bus-gateway-esphome
cp .env.example .env && chmod 600 .env
for v in COMPILER_TOKEN PROXY_SECRET MQTT_PASSWORD NODE_MQTT_PASSWORD; do sed -i "s/^$v=$/$v=$(openssl rand -hex 32)/" .env; done
```

**2. Give the broker two accounts,** one for this service and one for the nodes. With the gateway's bundled broker, from the
gateway's folder; each command asks for a password, the one in `.env`:

```sh
docker exec -it mbg-mosquitto mosquitto_passwd /mosquitto/data/passwd mbg-esphome    # MQTT_PASSWORD
docker exec -it mbg-mosquitto mosquitto_passwd /mosquitto/data/passwd mbg-node       # NODE_MQTT_PASSWORD
```

Then copy [examples/mosquitto/acl.example](examples/mosquitto/acl.example) to the gateway's `mosquitto/config/acl`, put the
gateway's own broker user in it, add a block for every other account you use, add the line
`acl_file /mosquitto/config/acl` to `mosquitto.conf`, and restart the broker. **Do not skip the ACL:** the nodes' password
is readable from any board, and without an ACL it opens the whole broker.

**3. Fill in `.env`:** `MBG_NETWORK` (the file has the command that finds it) and `NODE_MQTT_HOST`, the LAN address the nodes
reach the broker at.

**4. The login.** The page has none of its own: a reverse proxy asks the gateway on every request.
- **You have no proxy:** uncomment `COMPOSE_PROFILES=proxy` and set `GATEWAY_HOST` in `.env`.
- **You have Traefik or Caddy:** add the route from [docs/reverse-proxy.md](docs/reverse-proxy.md) and give it
  `PROXY_SECRET`.

**Never publish port 8090,** and keep `PROXY_SECRET` between the proxy and this service: with it, whoever reaches the port
is admin.

**5. Start it,** and open `https://<your gateway's name>/nodes/`:

```sh
docker compose pull        # or: docker compose build
docker compose up -d
docker compose ps
```

**6. Run the three checks** in [docs/reverse-proxy.md](docs/reverse-proxy.md#check-it), then [install your first
node](docs/getting-started.md).

**To send nodes to the gateway,** make a service token there (Settings → Security → Service tokens, role admin), put it in
`.env` as `MBG_TOKEN` and run `docker compose up -d` ([docs/mbg-integration.md](docs/mbg-integration.md)).

## Security

- **One published port of its own, 8091,** for update downloads: random links that live 15 minutes, no page.
- **The page and its API** are reached only through the proxy, with the gateway's roles: a viewer sees everything but
  secrets, an operator switches outputs, an admin does the rest.
- **The compiler** holds the passwords baked into firmware. It has no published port, and needs a token.
- **A stolen board** gives up the nodes' broker account, the update password and the Wi-Fi password.
- **Known gaps,** among them shared node secrets, and plain HTTP and MQTT on the LAN, are in
  [docs/security.md](docs/security.md#known-gaps). Do not put it on the internet.

To report a problem: [SECURITY.md](SECURITY.md).

## Limits

- It needs the Multi-Bus Gateway's login; there is no other.
- One build at a time. Web Serial works only in Chrome and Edge, over HTTPS.
- Updates are checked with an MD5, not signed.
- Changing the broker's address, the update address or the nodes' account means building and updating every node.
- Images are published for each version (amd64 and arm64). The compiler's holds ESPHome's own image, so it is large.

## Development

[CONTRIBUTING.md](CONTRIBUTING.md) has the tests, [docs/architecture.md](docs/architecture.md) the design,
[docs/api.md](docs/api.md) the routes, [docs/dependencies.md](docs/dependencies.md) every variable and version.

## Licence

[AGPL-3.0-or-later](LICENSE). If you change it and let others use it over a network, offer them your source.

Third-party software keeps its own licence ([NOTICE](NOTICE)): esp-web-tools and esptool-js (Apache-2.0), with Espressif's
flasher stubs inside, some of them GPL-2.0-or-later. ESPHome, in the compiler's image, is MIT and GPL-3.0: firmware you
build contains it, so passing that firmware on comes with GPL-3.0's terms.
