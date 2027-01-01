# Architecture decision records

One decision per file: its context, the decision, and what follows from it. A decision that is replaced is not
deleted: the new record says which one it supersedes. Numbers missing here (0006, 0007) are steps of one installation's
migration, both superseded by 0008.

The records are kept as they were decided. Where one differs from what the code does now, the documents in
[docs/](../README.md) are right.

| # | Decision | Date |
|---|---|---|
| [0001](0001-separate-service.md) | ESP firmware lives in a separate service, not in the gateway | 2026-10-09 |
| [0002](0002-sso-via-mbg-forwardauth.md) | Single sign-on through the gateway (Traefik forwardAuth), with an absolute login redirect | 2026-10-10 |
| [0003](0003-basic-image.md) | A basic image without Wi-Fi, one per chip family, each with its own name | 2026-10-09 / 2026-10-10 |
| [0004](0004-node-broker-account.md) | A dedicated `mbg-node` broker account, confined by ACL | 2026-10-10 |
| [0005](0005-pull-ota.md) | Updates are pulled by the node from a token download server | 2026-10-10 |
| [0008](0008-own-compiler.md) | Our own compiler on ESPHome's command line (ESPHome 2026.9 has no dashboard API to drive) | 2026-10-11 |
| [0009](0009-rs485-as-a-bridge.md) | A node's RS485 is a transparent bridge for the gateway (our `mbg_serial_bridge` component) | 2026-10-11 |
| [0010](0010-can-and-mqtt-on-buses.md) | CAN as an SLCAN bridge, values decoded on the node, MQTT both ways on every bus | 2026-10-11 |
| [0011](0011-local-annunciation-and-frost-guard.md) | A buzzer, comms-loss annunciation and a local frost guard on a relay | 2026-11-24 |
| [0012](0012-mbg-writes-to-a-node.md) | MBG writes to a node: a command per output, verified by its state | 2026-11-24 |
| [0013](0013-local-thermostat-guard.md) | A guard in mode "always": a local thermostat from the coldest of several sensors, with a mode MBG sets | 2026-11-25 |
| [0014](0014-proxy-secret.md) | A secret shared by the reverse proxy and the service, so that no other container can forge the login | 2026-12-26 |
| [0016](0016-generator-transfer.md) | Grid to generator: an example whose decisions run on the board, interlocked by wiring first, proven by contacts, tested against a simulated panel | 2026-12-31 |
