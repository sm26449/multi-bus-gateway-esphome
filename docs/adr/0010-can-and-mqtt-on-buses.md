# 0010: CAN as an SLCAN bridge, values decoded on the node, and MQTT both ways on every bus

- **Status:** accepted
- **Date:** 2026-10-11

## Context

[0009](0009-rs485-as-a-bridge.md) made a node's RS485 a transparent bridge for MBG. For CAN, MBG had no driver when
this was decided. Three things were wanted:
- the same bridge for CAN;
- values usable now, decoded on the node and published to MQTT;
- reading and writing over MQTT, on CAN and on RS485.

## Decision

**CAN:**
- **A bridge in SLCAN over TCP** (port 4296). SLCAN is the plain, widespread protocol that python-can, SavvyCAN and
  `slcand` read, so MBG's future CAN driver gets a standard transport. Component:
  `firmware/components/mbg_can_bridge`, on ESPHome's canbus callback (every frame, standard and extended).
- **Signals decoded on the node,** declared in the wizard: byte-aligned fields (little/big endian, signed, scale,
  offset) or single bits, as template entities, throttled. The generator writes the decoding as `on_frame` lambdas;
  no extra C++.
- **Sending is off by default, in three layers:**
  1. `allow_tx` off puts the controller in **listen-only** mode, so the hardware cannot transmit;
  2. `tx_ids` allows only listed ids, from TCP and from MQTT alike;
  3. sending from MQTT is its own switch.

  The node never repeats or schedules frames itself: periodic sending belongs to the sender. If the sender goes away,
  the bus goes silent, which is what protects an inverter.

**RS485:** the serial bridge also takes **MQTT transactions**: a request and its answer, raw or Modbus (the node makes
and checks the CRC and decodes registers).
- Access is `none` (default), `read` (Modbus 1–4) or `read_write`.
- The TCP port may be off.
- **Arbitration:** a transaction starts only on an idle line; the TCP client's bytes wait while one runs. One bus,
  one master at a time.

**Topics** fit the node ACL as it is: `mbg/nodes/<mac>/{serial|can}/<bus>/command` in, `…/state` out (JSON, matched by
`ref`).

## Consequences

- **No change to MBG or to the broker.**
- **Writing from MQTT is as strong as the broker's ACL** on `…/command`. The defaults are off; the wizard warns when
  writes are on, and asks for an allow-list on CAN. *(Note, 2026-10-12: asked, not required: with `allow_tx` and no
  `tx_ids`, any id may be sent, and the check warns so.)*
- **Signals are byte-aligned:** a field starting mid-byte, other than a single bit, needs a hand edit (ESPHome
  Builder) or a later extension.
- **Testing without hardware** (`scripts/test_firmware.sh`): the generator's own bus sections are built for ESPHome's
  host platform with two test-only components:
  - `mbg_test_can`: a CAN bus on a pseudo-terminal;
  - `mbg_test_mqtt`: an MQTT stand-in, because ESPHome's mqtt does not run on the host.

  They run with no network against simulated buses. The real MQTT path (`on_json_message`, `mqtt.publish`) is
  ESPHome's own, covered by the real ESP32 compile.
