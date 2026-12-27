# 0011 — A buzzer, comms-loss annunciation and a local frost guard

Date: 2026-11-24. Status: accepted.

## Context

A node in a plant room (`plant-a4`, a KC868-A4) runs two pump circuits, a heating cable that keeps a pipe from freezing
(`pipe_heater`), and a thermostat contact. The gateway (MBG) decides; the node's global
fail-safe turns every relay OFF once MQTT has been lost `failsafe_s`. Three things were missing:

1. the board's buzzer (a fixed `buzzer` pin) could not be generated;
2. nobody on site hears that the node has lost the gateway;
3. OFF is the wrong fail-safe for the pipe heater: a frozen pipe can do damage. That one relay must keep frost
   protection when the gateway is away, from a local sensor.

General local rules on the node would be the wider answer, and are not built. These three are small, safety
facing, and generic: no vendor or board branch in the code; the board profile says what a pin is.

## Decision

### 1. `kind: "buzzer"`

- On a board's fixed `buzzer` pin (its polarity from the profile), or a free output pin. One per node. Not on an
  expander (no chip carries the kind).
- ESPHome: an `output` (`gpio`, or `ledc`/`esp8266_pwm` at `tone_hz` for a passive buzzer; default 0 = on/off, an
  active buzzer), a `select: template` **`<name>`** with options `off`, `warning`, `critical` (boots `off`,
  `restore_value: false`), a `button: template` **`<name> mute`**, a `binary_sensor: template` **`<name> muted`**, and
  one `interval: 50ms` that plays the pattern.
- **Patterns:** `warning` = one 150 ms beep a minute (the first at once); `critical` = beep-beep-beep (3 × 150 ms)
  every 2 s.
- **Mute** silences the current pattern until the pattern **changes** to another non-`off` value (`warning` →
  `critical`, or `off` → `warning`). Setting the same pattern again does not unmute: MBG may re-assert its wanted state,
  and that must not undo the person who pressed mute.
- **`mute_input`:** the id of an `input` of the same spec; its press mutes locally (`on_press: button.press`). The
  input still publishes its own state.
- **Why `select` + `button`, not the core's `cmd`:** every other IO is an ESPHome entity under the node's own
  `…/<component>/<object_id>/state|command` (the `mbg-node` ACL already covers it), read by MBG through the template
  this service makes. A `select` is the ESPHome entity for "one of N values", with a state MBG can read; `cmd` is for
  the node's management (restart, update) and answers on `event`, which MBG does not read.
- **In MBG:** the select is a register with `enum {0: off, 1: warning, 2: critical}`, *Outputs*; `<id>_muted` is an
  `OFF`/`ON` register, *Outputs*. The mute button has no state, so no register. MBG does not write to nodes yet (that came with
  [0012](0012-mbg-writes-to-a-node.md)), exactly as for relays and PWM: the command topics are `~/select/<object_id>/command` (payload `off`, `warning`,
  `critical`) and `~/button/<object_id>_mute/command` (payload `PRESS`). The service's operator
  endpoint takes both.

### 2. Comms-loss annunciation (`comms_loss_s`, on the buzzer)

- Default 600 s, 0 = off, else 60–86400 s. While MQTT has been lost that long the node plays `warning` itself until MQTT
  returns. A mute silences it until the next loss.
- It is measured by the pattern player from `mqtt` `is_connected()`, not from `on_disconnect`: a broker that keeps
  refusing reconnects cannot restart the timer, and a node that never reaches the broker after boot counts from boot.
- A gateway or broker restart takes seconds to a couple of minutes: 600 s does not sound for those. The floor of 60 s
  keeps a mistaken small value from beeping on every broker restart.
- MBG's own pattern wins when it is louder (`critical` over the local `warning`).

### 3. A local frost guard on a relay (`guard`)

```json
{"kind": "relay", "id": "pipe_heater", "name": "Pipe heater cable", "gpio": 5,
 "guard": {"sensor": "t_pipe", "on_below": 3.0, "off_above": 6.0}}
```

- On a `relay` or `output` only. `sensor` is the id of a sensor in `sensors[]` of a 1-Wire bus of the same spec;
  `-40 ≤ on_below < off_above ≤ 60` °C. It needs the fail-safe (`failsafe_s` > 0): the guard takes over at exactly the
  moment the fail-safe does.
- **Only while the fail-safe holds** (MQTT lost `failsafe_s`): the guarded relay is **exempt from the fail-safe OFF**;
  every 5 s, with the rest of the fail-safe, it is turned ON below `on_below`, OFF above `off_above`, and left as it is
  between them.
- **A sensor missing or NaN while the guard holds: ON.** Toward frost protection: a heating cable left on costs
  energy; a frozen pipe costs a repair. Said in the check's warning and the docs.
- **A placeholder sensor:** the sensor may not be discovered yet. A sensor entry with an empty `address` is a
  placeholder: it is checked to exist, keeps its id and name, is not rendered (no entity, no register), and a warning
  says the guard reads NaN, so the relay is ON while the guard holds, until the address is filled in.
- **When MQTT returns:** if the guard held, the guarded relay goes OFF (as every other relay already is), and control
  is MBG's again. MBG re-asserts its own wanted state through its rules or command engine; until it does, the relay is
  OFF. A short loss (under `failsafe_s`) never reaches the guard and changes nothing.
- At boot the relay is OFF (`ALWAYS_OFF`, as every relay). A node that never reaches the broker arms the fail-safe at
  boot, so the guard takes over after `failsafe_s`; the DS18B20's first reading comes within `update_s`, and until then
  the sensor reads NaN (ON).

### Determinism

Everything is rendered only when a spec has a buzzer or a guard: an existing spec renders byte-identical (the
generator's "same spec, same bytes"; a test pins the T-Relay's). New YAML globals carry the core's `mbg_` prefix,
which user ids may not take.

## Consequences

- `not_yet()` no longer lists buzzers; a new spec for a board with one pre-fills it (comms-loss default 600 s).
- A KC868-A4 spec saved before this keeps its bytes; adding the buzzer and the guard needs a build and an update.
- `tone_hz` is a guess-free switch: the KC868-A4 profile says "HIGH sounds it" (an active buzzer), so 0. A passive
  buzzer only clicks on 0; set `tone_hz` (e.g. 2700) for it.
- General local rules, if they come, will replace the guard; the spec field stays readable as one.
