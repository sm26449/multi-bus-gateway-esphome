# 0009: A node's RS485 is a transparent bridge for the gateway

- **Status:** accepted
- **Date:** 2026-10-11

## Context

Many boards (KinCony A-series, T-CAN485, T-Connect) have RS485 ports. The gateway already reads Modbus
devices with templates, canonical fields, commands, scanning and listen-only taps, locally or through **bridges**:
- its own serial bridge;
- transparent converters;
- Modbus TCP gateways.

Three ways were weighed:
1. **The node is a transparent serial bridge** (UART ⇄ TCP); MBG does the Modbus.
2. **The node polls Modbus itself** (`modbus_controller`), registers declared in the wizard, values as MQTT entities.
3. **Both,** per port.

## Decision

**Option 1.** A node's RS485 port is a **transparent bridge**, read by MBG as kind `rtu_transparent`, which needs
**no change in MBG**.
- Every Modbus feature of MBG works through a node.
- There is one template format, not two.

**The component is ours:** `firmware/components/mbg_serial_bridge`. The alternatives:
- **ESPHome's `serial_proxy`** (2026.9) speaks only ESPHome's native API, to Home Assistant, and is experimental. MBG
  needs a raw TCP port.
- **Third-party stream servers** would be fetched from GitHub at every compile, or vendored, and do not do what a
  gateway needs:
  - a newcomer taking the line over;
  - frames sent whole after the 3.5-character gap;
  - stale bytes dropped.

**Shipped by the service, like the node core:** the service writes the component into the compiler's
`/config/.mbg-components/` through two token-protected compiler routes (`GET /components`,
`PUT /components/<name>`). That gives one source (the service image), and Device Builder sees it too. A build's
identity includes the hash of each component the YAML loads.

## Consequences

- **A node has an unauthenticated TCP port** carrying the bus, like any converter. [security.md](../security.md) says
  how to contain it.
- **MBG reaches the node by IP:** a DHCP reservation per bridge node. Announce-based discovery can later
  keep the address current.
- **Option 2 stays possible** as a separate kind for a standalone node, if ever needed. **Extended by
  [0010](0010-can-and-mqtt-on-buses.md):** the same port also takes MQTT transactions.
- **Tests:** `scripts/test_firmware.sh` (named `test_serial_bridge.sh` when this was written) runs the real firmware on the host platform with MBG's own pymodbus.
