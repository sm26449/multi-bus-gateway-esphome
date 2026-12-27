# The node spec

The wizard's model of a configured node: a board and a list of IO. `app/nodespec.py` checks it and renders it into
plain ESPHome YAML. **The same spec always gives the same bytes**; whether a build is current is decided by
a build's **identity**: the file's SHA-256, the node core, the ESPHome version, our components it loads and a fingerprint of the service's secrets ([history.md](history.md#rollback)).

```json
{
  "version": 1,
  "name": "boiler-room",
  "friendly_name": "Boiler room",
  "board": "lilygo_t_relay_esp32",
  "mac": "aabbccddee01",
  "failsafe_s": 60,
  "io": [
    {"kind": "relay", "id": "pump_c1", "name": "Pump circuit 1", "gpio": 21, "interlock": null},
    {"kind": "status_led", "id": "status_led", "gpio": 25, "inverted": true},
    {"kind": "input", "id": "door", "name": "Door", "gpio": 4, "pull": "up", "inverted": true, "debounce_ms": 50},
    {"kind": "onewire", "id": "bus_1", "name": "Bus 1", "gpio": 13, "update_s": 30,
     "sensors": [{"id": "t_c1_flow", "name": "C1 flow", "address": "0x1100000000000128"}]},
    {"kind": "adc", "id": "pressure", "name": "Pressure", "gpio": 34, "attenuation": "12db",
     "multiply": 2.0, "offset": -0.5, "unit": "bar", "decimals": 2, "update_s": 10},
    {"kind": "pulse", "id": "flow_meter", "name": "Flow meter", "gpio": 27, "multiply": 0.002222,
     "unit": "l/min", "update_s": 60},
    {"kind": "pwm", "id": "fan_speed", "name": "Fan", "gpio": 26, "frequency_hz": 1000},
    {"kind": "relay", "id": "relay_1", "name": "Relay 1", "expander": "pcf_out", "pin": 0, "inverted": true},
    {"kind": "dac", "id": "da1", "name": "DAC 1", "gpio": 26}
  ]
}
```

## Fields

| Field | Rule | Why |
|---|---|---|
| `name` | 1–24 of `a–z 0–9 -` | the node's network name and the configuration file (`<name>.yaml`). Kept literally (no MAC suffix), as ESPHome Device Builder expects to track a device |
| `mac` | 12 hex digits, **one configuration per MAC** (a second is refused, naming the first) | the node's topics are `mbg/nodes/<mac>/…`. Taken from the node list or from *Connect & identify* |
| `board` | a profile id (`GET /nodes/api/boards`) | the chip, the ESPHome board, the fixed IO, the free pins |
| `failsafe_s` | 0 (off) or 10–3600 | every relay/output goes OFF (on expanders too), and every PWM and DAC goes to 0, once MQTT has been lost this long. A node that cannot be told must not keep a pump on. A relay with a `guard` is driven by its sensor instead (below) |
| `io[].id` | `a–z 0–9 _`, starting with a letter, unique, not `mbg_…`, and not an id the configuration generates for another (`pump_out`, `bus_uart`, `bus_client`) | the ESPHome id (the `mbg_` prefix belongs to the node core). Once the configuration is saved, renaming the IO keeps its id: MBG keeps the reading's address and settings by it |
| `io[].name` | 1–60 characters, unique per node, and no two giving one object id ("Pump 1", "Pump_1") | ESPHome derives the entity's topic from it |
| numbers | JSON numbers, finite: not `"50"`, not `NaN` | a value that cannot be written is refused when checked, not failed on later |
| `io[].gpio` | a pin of the board, by its state in `GET /nodes/api/boards/{id}` | `free`: anything the pin can do. `fixed`: only the board's own function, with the board's polarity. `reserved` / `unusable`: refused |
| `io[].expander` + `io[].pin` | instead of `gpio`: a pin of one of the board's expanders (`expander_pins` in `GET /nodes/api/boards/{id}`) | the chip must carry the kind (below); a pin the board wires keeps its function and polarity, like a fixed GPIO |

## Kinds

| Kind | ESPHome | Pin needs | Options |
|---|---|---|---|
| `relay` | `switch: gpio`, `restore_mode: ALWAYS_OFF` (always) | output | `interlock`: a group name. Relays in the same group never turn on together (500 ms wait) |
| `output` | `switch: gpio` | output | `restore_mode` (default `ALWAYS_OFF`), `interlock` |
| `status_led` | `status_led` | output | `inverted` (from the board). Blinks on errors and warnings |
| `input` | `binary_sensor: gpio` | input | `pull` up/down/none (refused where the pin has none), `inverted`, `debounce_ms` (`delayed_on_off`), `device_class` |
| `onewire` | `one_wire: gpio` + `sensor: dallas_temp` | output (open drain) | `sensors[]` {id, name, address `0x…` 16 hex}, `update_s`. An external 4.7 kΩ pull-up to 3.3 V. **Discovery:** the node reports what each bus finds, and the wizard offers *Add*; `onewire_scan` searches again (see below) |
| `adc` | `sensor: adc` | an ADC channel (ESP8266: `A0` only) | `attenuation` (ESP32: 0/2.5/6/12db), `multiply`, `offset`, `unit`, `decimals`, `update_s` |
| `pulse` | `sensor: pulse_counter` | input with interrupts (not the ESP8266's GPIO16) | `multiply` (pulses/min → unit), `unit`, `update_s` |
| `pwm` | `output: ledc` / `esp8266_pwm` + `number: template` 0–100 % | output with PWM | `frequency_hz` 1–40000 (on a PCA9685 the chip sets it: 1000 Hz) |
| `serial_bridge` | `uart` + `mbg_serial_bridge` (ours) + `binary_sensor: template` "<name> client" | a board UART bus (`bus`), or `tx` + `rx` (+ `flow_control`, the DE pin) | `baud` (1200–115200), `parity` NONE/EVEN/ODD, `data_bits` 7/8, `stop_bits` 1/2, `tcp` (default on) and `port` (default 4196), `mqtt` none/read/read_write (transactions). Not on an ESP8266; as many as the chip has UARTs beside its log port. [rs485-bridge.md](rs485-bridge.md) |
| `can` | `canbus` (`esp32_can` or `mcp2515` + `spi`) + `mbg_can_bridge` (ours) + template entities per signal | a board CAN bus (`bus`), or `tx` + `rx` for the ESP32's TWAI (one per chip) | `bit_rate`, `tcp`/`port` (SLCAN, default 4296), `allow_tx` (off: listen-only), `tx_ids`, `mqtt_send`, `signals[]` {id, name, can_id, ext, byte, length, order, signed, scale, offset, unit, decimals, bit, throttle_s}. Not on an ESP8266. [can-bus.md](can-bus.md) |
| `dac` | `output: esp32_dac` / `gp8403` / `pca9685` + `number: template` | a DAC pin (ESP32 25/26, S2 17/18) or a GP8403/PCA9685 channel | in **volts** when the board's terminal is `0-10V`/`0-5V`/`0-3.3V`, else 0–100 %. 0 on the fail-safe |
| `buzzer` | `output: gpio` (or `ledc` at `tone_hz`) + `select: template` "<name>" `off`/`warning`/`critical` + `button: template` "<name> mute" + `binary_sensor: template` "<name> muted" + a 50 ms `interval` that plays it | the board's `buzzer` pin, or a free output pin (not an expander). **One per node** | `mute_input` (an `input`'s id: its press mutes), `comms_loss_s` (default 600; 0 off, else 60–86400), `tone_hz` (0: an active buzzer; 100–20000 for a passive one). [Below](#the-buzzer-and-the-frost-guard) |

A relay or output may also carry a **`guard`**: `{"sensor": "<a 1-Wire sensor's id>", "on_below": 3.0, "off_above":
6.0}` (°C, −40 to 60, `on_below` < `off_above`; needs `failsafe_s` > 0). [Below](#the-buzzer-and-the-frost-guard).
With `"mode": "always"` it is a **local thermostat** instead (`more_sensors`, `force_s`):
[below](#a-local-thermostat-mode-always).

### On expanders

The board profile declares its expanders and buses; the spec only names the pin. The generator writes **only what the
enabled IO uses**: that I2C bus, those chips, and each chip's pin syntax.

| Chip | ESPHome | The spec's kinds on it |
|---|---|---|
| PCF8574 / PCF8575 | `pcf8574:` (`pcf8575: true`), pins `pcf8574: <id>` | relay, output, input (no internal pull) |
| MCP23017 | `mcp23017:`, pins `mcp23xxx: <id>` | relay, output, input (`pull: up`) |
| 74HC595 | `sn74hc595:`, pins `sn74hc595: <id>` | relay, output |
| GP8403 | `gp8403:` (`voltage` from the profile), `output: gp8403` | dac |
| PCA9685 | `pca9685:` (1000 Hz), `output: pca9685` | dac, pwm |

Inputs on an expander are **polled** (ESPHome says so at validation): fine for switches and contacts, not for pulses.

### What the board adds by itself

- **Its analog scale.** An `adc` on a board terminal with `electrical.scale` gets the board's `calibrate_linear` /
  `multiply` / `offset` first, then the user's own, and the board's unit. A terminal without a scale warns: it reads
  the pin's volts.
- **Its boot-time lines** (`init`): an internal switch per line, held `ALWAYS_ON`/`ALWAYS_OFF`; a `pulse_ms` toggles it
  once on boot. Never part of the fail-safe.
- **Its strapping pins:** a bus or boot line the board put on one gets `ignore_strapping_warning` (the board's choice,
  not the user's).
- **Its doubts:** every `disputed` fact of a terminal in use is a warning.

## The buzzer and the frost guard

What a node does by itself when MBG is not there to tell it ([ADR 0011](adr/0011-local-annunciation-and-frost-guard.md)).

**The buzzer.** MBG (or an operator, or anything allowed to publish to the node) sets its pattern on
`mbg/nodes/<mac>/select/<object_id>/command`: `off`, `warning` (one 150 ms beep a minute, the first at once) or
`critical` (beep-beep-beep every 2 s). `…/button/<object_id>_mute/command` `PRESS`, or the `mute_input` closing,
silences it until the pattern **changes** to another non-`off` one: setting the same pattern again does not unmute.
`…/binary_sensor/<object_id>_muted/state` says whether the pattern is muted. It boots `off` and never restores one.

**Comms-loss annunciation.** Once MQTT has been lost `comms_loss_s` (default 600 s; from boot if the node never
connected), the node plays `warning` by itself until MQTT is back; a mute silences it until the next loss. A broker or
gateway restart (seconds to a couple of minutes) does not sound it. MBG's `critical` wins over it.

**The fail-safe's count** starts when the connection to the broker is lost (or at boot) and only the broker's return
stops it: the attempts to reconnect in between do not start it again.

**The frost guard.** Only while the fail-safe holds (MQTT lost `failsafe_s`), a relay with a `guard` is not switched
off: every 5 s, with the fail-safe, it goes ON below `on_below`, OFF above `off_above`, and stays as it is between.
- **A sensor missing or unreadable (NaN) means ON:** toward frost protection. The check says so in a warning.
- **A sensor not discovered yet:** add it to the bus's `sensors[]` with an empty `address` (a placeholder, allowed
  only for a guard's sensor). It is not read and makes no entity, so the relay is ON while the guard holds; fill the
  address in when the bus finds it ([discovery](#ds18b20-discovery)).
- **When MQTT returns:** if the guard held, the relay goes OFF, like every other after a fail-safe, and MBG decides
  again: it re-asserts the state it wants (its rules or a command). A loss shorter than `failsafe_s` never reaches
  the guard.

### A local thermostat (`mode: "always"`)

[ADR 0013](adr/0013-local-thermostat-guard.md). The same `guard`, run all the time, not only while MQTT is lost:

```json
"guard": {"sensor": "t_pipe", "more_sensors": ["t_pipe_2"], "on_below": 4.0, "off_above": 8.0,
          "mode": "always", "force_s": 43200}
```

- **Every 5 s, in `auto`:** ON below `on_below`, OFF above `off_above`, as it is between, from the **coldest** of
  `sensor` and `more_sensors`. **Any** of them missing or NaN means ON.
- **A mode select** `<name> mode` (`auto`, `on`, `off`; boots `auto`, never restored). `on`/`off` force the relay and
  return to `auto` after `force_s` (60–86400, default 43200 = 12 h), and at once while the fail-safe holds: a forced
  OFF never outlives the gateway.
- **The fail-safe leaves the relay to its sensors**; `failsafe_s` is required (it ends a forced mode when MQTT is
  lost). `more_sensors` and `force_s` are for `"always"` only.
- **In MBG** the relay is read only; its mode is the register and the command MBG writes. Switching the relay itself
  (the node's page) lasts until the next 5 s in `auto`.
- At boot the relay is OFF; the first 5 s tick turns it ON until the sensors' first reading (`update_s`).

## Errors and warnings

- **Errors stop the save,** in words. Examples: an output on an input-only pin, a pin used twice, a board's relay
  used as an input, a pull-up where the pin has none, a reserved pin.
- **Warnings are saved anyway.** They are the pin's own (strapping, ADC2 with Wi-Fi, UART0, native USB), shown next to
  the IO. ESPHome's `validate` runs before every compile and is the final word.

## Who owns the file

The service keeps each saved spec in `data/specs/<name>.json`, with the SHA-256 of the YAML it wrote:

| State | Meaning | Saving from the wizard |
|---|---|---|
| `managed` | the file is exactly what the wizard wrote | rewrites it |
| `edited` | someone changed it since (ESPHome Builder) | refused (409) unless `force: true` |
| `foreign` | a file the wizard never wrote | refused (409) unless `force: true` |
| `advanced` | someone kept their edits (below): the file is theirs | refused (409) unless `force: true`, which takes it back |
| `missing` | the file is gone from the compiler | writes it |

**The whole file is compared,** not the hash in its header, because an edit in ESPHome Builder keeps the header.

**Before every build:**
- **the node core and our components** are written to the compiler as this service renders them now;
- **a `managed` configuration is written again from its spec** when the generator now writes something else (a
  service update that adds to the YAML). The history records it as
  `config.saved` by `service`, `regenerated`.

So a build compiles exactly what the service records it as: the compiler is told the SHA-256 of each file the
build's identity was made of, and refuses to build if one changed while the build waited. An `edited`, `advanced` or
`foreign` file is built as it is (the wizard's **Save & build** does not save it first).

**A spec the checks now refuse** (a check added since it was saved) is not written again: the file is built as it
was, and the build's log starts with a `WARNING` saying so and why (the service log too). Open it in the wizard: it
shows what to fix, and the next save writes it.

## ESPHome Builder round trip

The wizard covers the common IO; ESPHome Builder covers everything ESPHome can do. A configuration can move from one
to the other and back, and nothing is lost on the way.

When a wizard's file was **edited** outside it (ESPHome Builder, or by hand), the wizard says so, with how many lines
changed, and offers:
- **See the changes:** a diff between what the wizard last wrote (from the history) and the file now.
- **Keep the edits:** the configuration becomes **advanced**:
  - it is built as it is and never regenerated;
  - it is edited in ESPHome Builder from then on, and further edits there stay yours;
  - the wizard shows its spec read-only (Save is off);
  - the history records it as `config.advanced`, with the file and the diff.
- **Take the wizard's back:** the wizard writes its file again from the spec. The history keeps the file as it was
  (`config.saved`, `replaced`).

An advanced configuration stays advanced until it is taken back.

**In MBG:** a node's MBG template is made from its spec ([mbg-integration.md](mbg-integration.md)). Entities added
only in ESPHome Builder are not in it; add them in MBG, or describe them in the wizard and take it back.

API:
- `GET specs/{name}/edits` (viewer): `{state, diff, added, removed, wizard_at, wizard_by, advanced_at, advanced_by}`;
- `POST specs/{name}/keep` (admin): makes it advanced; 409 when there is nothing to keep.

## API

| Route | Role | |
|---|---|---|
| `POST /nodes/api/specs/new` `{board, name, mac}` | admin | a new spec with the board's fixed IO (nothing saved) |
| `POST /nodes/api/specs/preview` `{spec}` | admin | `{errors, warnings, yaml}` |
| `PUT /nodes/api/specs/{name}` `{spec, force?}` | admin | check, render, write `<name>.yaml` (and the core and secrets), save the spec |
| `GET /nodes/api/specs` | viewer | every saved spec with its ownership state |
| `GET /nodes/api/specs/{name}` | viewer | the spec, its state, the current YAML |
| `POST /nodes/api/builds` `{configuration}` | admin | `validate`, then `compile`. A failed validation stops before the compile |

Installing over USB uses the same manifest as the basic image. Over the network, it is the node's **Update** with
`configuration: <name>.yaml`.

## DS18B20 discovery

1. **Add a 1-Wire bus** in the wizard. Sensors are optional. Then *Save & build* and update the node.
2. **The node reports what the bus found** ([mqtt-contract.md](mqtt-contract.md#onewirebusstate)). The bus row in the
   wizard lists each address not yet configured, with its type, and an **Add** button.
3. **Add each one, name it,** then *Save & build* and update again. The temperatures appear under the node's
   *Entities*.
4. **A sensor plugged in later:** **Rescan** (in the wizard, or on the node's *Entities* tab) makes the node search its
   buses again. No restart is needed.
5. **A configured sensor the bus does not see** is marked **not found** in both places: unplugged, a broken wire, or a
   wrong address.

To tell sensors of the same type apart, name them all, update, then warm one in your hand and watch which temperature
moves.
