# CAN on a node: a bridge, decoded values, and sending

A node with a CAN bus can do three things, separately or together:

| What | How | For |
|---|---|---|
| **A bridge** | every frame on a TCP port as **SLCAN** (port 4296…) | python-can, SavvyCAN, `slcand`: anything that speaks SLCAN |
| **Decoded values** | declared **signals** decoded on the node, published as MQTT entities | values on MQTT today, with no CAN code anywhere else |
| **Sending** | over the bridge, or one frame per MQTT command | a tool, MBG, or an automation sending frames, **only when allowed** |

The decision is [ADR 0010](adr/0010-can-and-mqtt-on-buses.md); the RS485 counterpart is [rs485-bridge.md](rs485-bridge.md).

## 1. The bus

- **A board's CAN** (a T-CAN485, a T-2CAN, a KinCony's): **+ Add → CAN bus** picks it from the profile, its
  controller (the ESP32's own TWAI, or an MCP2515 on SPI) and its pins.
- **A generic board:** choose TX and RX; a transceiver (SN65HVD230, TJA1051…) goes between them and CAN-H/L.
- **The bit rate:** the bus's own (10 kbit/s – 1 Mbit/s). A battery's BMS-CAN is usually 500 kbit/s.
- **One TWAI per chip.** More buses need MCP2515s, which a board profile declares.

## 2. Sending: off unless allowed, in layers

| Setting | Effect |
|---|---|
| **Allow sending** off (the default) | the controller is put in **listen-only** mode: it cannot transmit anything, not even an acknowledgement. The bridge and MQTT refuse every frame |
| **Allow sending** on | the controller is normal; frames go out |
| **Only these ids** (`tx_ids`) | only these CAN ids may be sent, from the bridge and from MQTT alike. Strongly advised: the wizard warns without it |
| **Send from MQTT** | the node takes frames from `…/can/<bus>/command` (needs Allow sending) |

**Listen-only and ACK:** a listen-only node does not acknowledge frames. On a bus with only one other device (a BMS
alone on its cable), that device sees ACK errors. Normally the inverter on the same bus acknowledges.

**What the node never does by itself:** it never repeats or schedules frames. Anything periodic (a battery emulation
sending every second) is the sender's job: MBG, over the bridge. If MBG goes away, nothing more is sent, so the
inverter sees the BMS go silent and stops by its own rules.

## 3. The bridge (SLCAN on TCP)

- **Port 4296** by default; a second bus gets 4297.
- **SLCAN (Lawicel ASCII),** as python-can's `slcan` interface or SavvyCAN speak it:
  - `O` opens, `L` opens listen-only, `C` closes;
  - `t/T/r/R` send a frame (answered `z`/`Z`, or BELL when refused);
  - `V`, `N`, `F` report the version, serial number and status. `F` sets bit 3 (data overrun) when frames were
    dropped since the last `F`;
  - a command is taken only exactly: hex ids within 11 (or 29) bits, a data frame of its length, a remote request
    without data. Anything else is refused (BELL);
  - `S`/`s` are accepted, but the bit rate is the node configuration's.
- **One client at a time;** a new one takes the bus over (logged).
- **Frames the client cannot take fast enough are dropped** and counted, never queued without bound. Room is kept
  for the answers to the client's commands, so a busy bus never stalls them; what waits for the client is sent
  before more is read from it.

```python
import can
bus = can.Bus(interface="slcan", channel="socket://192.0.2.60:4296")
for msg in bus:
    print(msg)
```

## 4. Decoded signals

Each signal is a field of one frame:

| Field | Meaning |
|---|---|
| `name` | the entity's name (its topic); the id follows it |
| `can_id` | the frame, `0x356` or a number; `ext` for a 29-bit id |
| `byte`, `length` | where: from byte 0–7, 1–8 bytes, within the frame |
| `order` | `little` (most CAN protocols) or `big` |
| `signed` | two's complement |
| `scale`, `offset` | value = raw × scale + offset |
| `unit`, `decimals` | for the entity |
| `bit` | instead of a length: one bit (0–7) of `byte`, an on/off entity |
| `throttle_s` | at most one publication per this many seconds (default 1; 0: every frame). A bit: a change goes out at once, then no other until the bit has held for this long; its last state always goes out |

Signals are byte-aligned. A field that starts mid-byte, other than a single bit, is not covered.

**Example: a Pylontech-protocol BMS** (500 kbit/s), as an inverter reads it:

| Signal | can_id | byte | length | signed | scale | unit |
|---|---|---|---|---|---|---|
| Charge voltage limit | 0x351 | 0 | 2 | | 0.1 | V |
| SOC | 0x355 | 0 | 2 | | 1 | % |
| Battery voltage | 0x356 | 0 | 2 | | 0.01 | V |
| Battery current | 0x356 | 2 | 2 | yes | 0.1 | A |
| Temperature | 0x356 | 4 | 2 | yes | 0.1 | °C |

Check every field against your BMS's own protocol document: vendors differ.

## 5. Sending from MQTT

`mbg/nodes/<mac>/can/<bus>/command`:

```json
{"ref": "a1", "id": "0x351", "data": "40021E05E8030000"}
```

| Field | Meaning |
|---|---|
| `ref` | anything; echoed back, to match the answer |
| `id` | `"0x351"`, `"849"` or a number (no spaces, signs or other characters); `ext` for a 29-bit id (an id above 0x7FF is extended by itself) |
| `data` | hex (`"0102AB"`) or a list of whole numbers 0–255; at most 8 bytes. Anything else is a `bad_request`, never coerced |
| `rtr` | a remote request |

The answer on `mbg/nodes/<mac>/can/<bus>/state`: `{"ref": "a1", "status": "sent"}`. Otherwise:
- `refused`: sending is off, or the id is not listed;
- `bad_request`, with `detail` in words;
- `error`: the controller did not take it (bus off, queue full).

## 6. Tested

- `scripts/test_firmware.sh` builds **the generator's own CAN sections** for ESPHome's host platform, with a simulated
  CAN bus and no network. It checks:
  - frames out as SLCAN;
  - signals decoded: little and big endian, signed, scaled, a bit;
  - sending over SLCAN and MQTT, within the allow-list;
  - refusals and a takeover;
  - malformed SLCAN commands and MQTT fields refused, nothing of them on the bus;
  - a burst the client cannot take: frames dropped, and `F` saying so once;
  - a flapping bit throttled, its last state kept.
- **Validated** by ESPHome 2026.12.2, a bridge on each bus: every built-in board with a CAN bus (T-CAN485, T-Connect,
  T-Connect Pro on TWAI; T-2CAN with an MCP2515; T-2CAN-FD).
- **Compiled for real** on 2026.12.2: the T-CAN485, a bridge on its CAN bus. All of the above on 2026.9.1.
