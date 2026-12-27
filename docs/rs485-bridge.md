# RS485 on a node: a bridge for the gateway, and MQTT

A node with an RS485 (or RS232) port can be a **transparent serial bridge**:
- its UART is on a TCP port, byte for byte;
- the gateway (MBG) reads it like any RS485-to-Ethernet converter in transparent mode, a bridge of kind
  `rtu_transparent`.

MBG keeps doing the Modbus: its templates, canonical fields, commands, scanning, *Check mode* and listen-only taps all
work unchanged through a node. The decision is [ADR 0009](adr/0009-rs485-as-a-bridge.md).

```
 Modbus slaves ── RS485 ── [ESP node: UART ⇄ TCP :4196] ── Wi-Fi/LAN ── MBG (bridge "rtu_transparent")
```

## 1. In the wizard

1. **+ Add → Serial bridge (for MBG).**
   - **A board with a UART bus** (a KinCony's RS485, a T-CAN485): the bus is chosen from the profile, with its pins,
     its DE line and its transceiver. A board with several offers the next free one.
   - **A generic board:** choose TX, RX and, if the transceiver has one, the **DE** pin. Without DE, the transceiver
     must turn the line around by itself (auto-direction), and the wizard says so.
2. **The line settings:** baud, parity, data and stop bits, the bus's own. All slaves on one bus share them. They are
   set here, in the node's configuration, not from MBG.
3. **The TCP port:** 4196 by default (a transparent converter's usual port, so MBG's *Find on the LAN* finds the
   node), then 4197 for a second bus.
4. **Save & build**, then update the node.

The node then shows an entity **`<name> client`** (connectivity): on while MBG holds the line.

## 2. In MBG

1. **Devices → Add bridge →** *RS-485 to Ethernet converter — transparent*.
2. **Address:** the node's IP (its page in /nodes shows it). Give the node a **fixed address** in the router (DHCP
   reservation by its MAC): a bridge is reached by address.
3. **One bus** per bridge, with the port from the wizard (4196…).
4. **Check mode** with the unit ID of a slave you know: *it speaks the way this bridge is set up* means you are good.
5. **+ Device** on the bus, as with any converter.

*Find on the LAN* (MBG ≥ 3.90) probes 4196 and tells a transparent bridge from a gateway by asking a slave: a node
answers as transparent when a slave answers at that unit.

## 3. How it behaves

| Topic | Behaviour | Why |
|---|---|---|
| Clients | **one at a time; a new one takes the line over** (logged, `takeovers` counted) | a connection left half-open by a Wi-Fi drop must never lock MBG out. Like a converter, nothing else should connect: a second client takes the line away from MBG |
| A request's time | the client's request **owns the line until its answer is delivered, or for *Answer within ms*** (3000 by default; `answer_ms` in the spec, `client_timeout` in the YAML). Set it to at least MBG's timeout for the devices on this bus | an MQTT transaction never starts while the slave may still answer MBG |
| Late answers | an answer later than that, or one to a client that left or was taken over, is **dropped whole**; nobody talks over it | it never reaches the next owner as its own |
| Bounds | a client's bytes that wait for the line: at most the buffer (512), or the client is dropped. A transaction's answer: at most the buffer (`overflow`), and an end within its timeout plus a full buffer's time | a client or a slave that never stops cannot exhaust the node |
| Frames | bytes from the bus are sent when the line has been quiet for **3.5 characters** (5 ms at 9600) | an RTU frame travels whole, in one TCP segment |
| Stale bytes | what arrives with no client, or before a client's first request, is dropped | it belongs to no request |
| Direction (DE) | ESP-IDF's RS485 half-duplex mode drives DE in hardware | no turnaround delay in software |
| Fail-safe | not affected: a bridge drives nothing | |
| Latency | the network plus the bus; the main loop runs at full speed while a client holds the line | |

**Limits:**
- the **ESP8266** has no UART to spare (its one UART is the log and programming port): no bridge;
- **UARTs beside the log port:** ESP32 and S3: 2; S2, C3, C6: 1;
- buses of a board in one `exclusive_group` (one connector, two wirings): one at a time.

## 4. Reading and writing over MQTT

A port can also take **transactions** from MQTT: one request on the bus and its answer. Set **MQTT** on the bridge:
- `off` (the default);
- `reads (Modbus 1–4)`;
- `reads and writes`.

**TCP port** can be switched off for a bus used from MQTT only.

`mbg/nodes/<mac>/serial/<bus>/command`, Modbus (the node makes and checks the CRC):

```json
{"ref": "q1", "modbus": {"unit": 7, "fc": 3, "address": 4, "count": 3}}
{"ref": "q2", "modbus": {"unit": 7, "fc": 6, "address": 10, "value": 4242}}
{"ref": "q5", "modbus": {"unit": 7, "fc": 5, "address": 3, "value": true}}
{"ref": "q3", "modbus": {"unit": 7, "fc": 16, "address": 10, "values": [1, 2, 3]}, "timeout_ms": 500}
```

Every field is a whole number in its range: unit 0–247, address and register values 0–65535, a coil's `value`
`true`/`false` or `1`/`0`. Anything else (text, `1.5`, `2` for a coil, a write without its value) is a `bad_request`,
never coerced into a frame.

or any protocol, raw (the frame as it goes on the wire, its checksum included):

```json
{"ref": "q4", "hex": "070300000001840c"}
```

The answer on `mbg/nodes/<mac>/serial/<bus>/state`:

```json
{"ref": "q1", "status": "ok", "registers": [1004, 1005, 1006], "hex": "07030603ec03ed03ee8bfc", "ms": 16}
```

| `status` | Meaning |
|---|---|
| `ok` | a valid answer: `registers` (FC 3/4), `bits` (FC 1/2), or the echo (FC 5/6/16); `hex` always. A Modbus answer is checked for its length, its count and a write's echo |
| `exception` | the slave answered with an exception (`exception`: its code, e.g. 2 = illegal address) |
| `timeout` | no answer within `timeout_ms` (default 1000, 20–5000) |
| `crc_error`, `wrong_unit`, `wrong_function` | an answer, but not a valid one to this request |
| `bad_answer` | a valid frame of the right unit and function, but not the answer asked for: another count, or a write not echoed (`detail` says which) |
| `overflow` | the answer filled the port's buffer and was cut (a slave or noise that does not stop) |
| `refused` | MQTT is off on this port, or it allows reads only (functions 1–4; a raw frame's second byte decides) |
| `busy` | 8 transactions are already waiting |
| `bad_request` | with `detail` in words |

**MBG and MQTT take turns on the bus.**
- A transaction starts only when the line is idle: no request of the TCP client still waiting for its answer, nothing
  in flight.
- While it runs, the client's bytes wait and go out right after.
- A client's request gives up the line when its answer is delivered, or after *Answer within ms*. A slave answering
  later than that is not mixed into the next transaction: its bytes are dropped whole (and the client's answer is
  missing, as from a slave that did not answer). So set *Answer within ms* to at least MBG's timeout.
- A client that leaves, or is taken over by a new one, gets no answer meant for it; a late one is dropped.
- Tested on ESPHome's host platform (`scripts/test_firmware.sh`): TCP and MQTT reads interleaved, a slow slave, a
  takeover mid-request, all correct.

**Use it for:** an occasional read or write (an automation setting a register, a check by hand). Polling a device
continuously is MBG's job, with its templates and canonical fields.

## 5. Security

**MQTT transactions** are as strong as the broker's ACL: anyone who may publish to `mbg/nodes/+/+/+/command` can send
them. Keep `reads and writes` for ports where that is acceptable.

The port carries **raw Modbus RTU, without authentication**: RTU has none, exactly like a hardware converter. Anyone
who can reach the port controls the bus. Keep nodes on a LAN or VLAN only MBG reaches, or firewall the port to MBG's
address in the router ([security.md](security.md)).

## 6. Troubleshooting

| Symptom | Look at |
|---|---|
| MBG: *bridge unreachable* | the node online in /nodes? its IP changed (DHCP reservation)? the port matches? |
| Connected, but every read times out | baud/parity on the node vs the slaves; A/B swapped; no termination on a long bus; no DE pin and a transceiver that is not auto-direction |
| Reads work, then stop while the client entity flips | another program connects to the port and takes the line over (the node's log says who) |
| MQTT transactions wait seconds while MBG polls an absent slave | each unanswered MBG request owns the line for *Answer within ms*; lower it toward MBG's real timeout |
| Garbled answers | two masters on one bus, or wrong parity |

The node's log (its page, or `esphome logs`) shows each client connecting, a takeover, and a client leaving.

## 7. How it is built and tested

- **The component:** `firmware/components/mbg_serial_bridge/` (Python schema + C++, ~200 lines, on ESPHome's socket API).
  The service ships it to the compiler's `/config/.mbg-components/` like the node core; Device Builder sees it there.
  A build's identity includes its hash, so a changed component asks for new builds of exactly the configurations using
  it.
- **Without hardware:** `scripts/test_firmware.sh` builds it for ESPHome's host platform and runs it without
  network against simulated buses on pseudo-terminals. It checks:
  - frames intact and whole, two frames kept apart;
  - a takeover, and stale bytes dropped;
  - **MBG's own client** (pymodbus 3.15, RTU over TCP): 50 reads, and an absent slave;
  - **the generator's own sections**, with MQTT transactions:
    - Modbus reads and writes, raw frames, exceptions, timeouts;
    - read-only refusals; fields out of range or of the wrong kind refused, a coil written with `1`;
    - answers short of their count, writes not echoed, a slave that does not stop (`overflow`);
    - a late answer to a client that was taken over reaching neither the new client nor a transaction;
    - a client that floods the port while the line is busy dropped;
    - MBG and MQTT interleaved.
- **Validated** by ESPHome 2026.12.2, a bridge on each bus: every built-in board with a UART bus (KinCony A2, A4, A4S,
  A6, A16 and their v3; LilyGO T-CAN485, T-Connect, T-Connect Pro).
- **Compiled for real** on 2026.12.2: the T-CAN485, a bridge on its RS485 bus. All of the above on 2026.9.1.
