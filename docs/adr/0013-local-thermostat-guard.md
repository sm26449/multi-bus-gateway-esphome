# 0013 — A guard in mode "always": a local thermostat on a relay

Date: 2026-11-25. Status: accepted.

## Context

ADR 0011 gave a pipe heater's relay a frost guard that acts **only while MQTT is lost**: with the gateway up, the
heater waits for an MBG rule. Until somebody writes that rule, the pipe is not protected. Frost protection belongs on
the node, whatever the gateway does; MBG supervises and can force it. A pipe may also need two sensors, one at each
end.

General local rules on the node are still not built; this is one rule, generic (no vendor or
board branch), and an extension of the existing `guard`.

## Decision

- `guard.mode`: `"failsafe"` (default: ADR 0011, unchanged, byte-identical output) or `"always"`.
- `guard.more_sensors`: further 1-Wire sensor ids; the thermostat reads the **coldest** of `sensor` + `more_sensors`.
  **Any** sensor missing (a placeholder) or NaN means ON — the cold end is the one that freezes, and an unknown end
  is treated as cold.
- In `"always"`: every 5 s (an `interval`), in `auto`, ON below `on_below`, OFF above `off_above`, as it is between.
- A `select` `<name> mode`, options `auto`/`on`/`off`, boots `auto`, `restore_value: false`. `on`/`off` force the
  relay. A forced mode returns to `auto` after `force_s` (60–86400 s, default 43200) — a forced OFF left by mistake
  does not last the winter — and **at once while the fail-safe holds**: a forced OFF never outlives the gateway.
- The fail-safe does not switch the relay off. `"always"` **needs** `failsafe_s`: the fail-safe is what returns a forced
  mode to auto when MQTT is lost. If MBG stops but the broker stays up, MQTT is not lost: a forced OFF then lasts
  until `force_s` (at most 24 h) — the reason `force_s` exists and defaults to 12 h.
- `more_sensors` and `force_s` are refused for a `"failsafe"` guard (it reads one sensor and has no mode).
- **MBG:** the relay's switch is read only (no write topic, no command); the mode select is a register with
  `enum {0: auto, 1: on, 2: off}` and a command, behind the gates of ADR 0012 (disabled until enabled in MBG).
  A direct switch of the relay (the node's page) lasts until the next tick in `auto`.
- Thresholds stay in the spec (a change is a build and an update). Thresholds as numbers MBG writes are later work.

## Consequences

- Example: `pipe_heater` with `mode: "always"`, sensors `t_pipe` + `t_pipe_2`, 4 / 8 °C. The cable runs whenever a pipe
  end is below 4 °C, with or without MBG; a rule in MBG becomes an extra condition it can force, not the protection
  itself.
- At boot the relay is OFF until the first tick (5 s), then ON until the sensors' first reading (`update_s`).
- The wizard has no field for `mode` yet; it keeps the key when a spec is saved from it.
