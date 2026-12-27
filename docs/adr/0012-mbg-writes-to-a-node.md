# 0012 — MBG writes to a node

Date: 2026-11-24. Status: accepted.

## Context

The gateway (MBG) reads a node through a template this service makes from the node's spec
([mbg-integration.md](../mbg-integration.md)). It could not switch anything: a relay, the buzzer's pattern or a PWM/DAC
level was set only from the node page or by anything allowed to publish on the node's topics.

MBG already runs commands for MQTT devices (a Victron GX, Tasmota): a register declares `write_topic` and
`write_payload` (`${value}` = the number or an enum's code, `${label}` = the enum's text), a template command
(`params`, `writes`, `settle_s`, `verify`, `guard`, `confirm`) publishes and then waits for the register's read-back
newer than the publish. A device's commands are off until an operator enables each one, and every write goes through
the gateway's `allow_writes` and a credential. The node's ESPHome entities already take
`~/<component>/<object_id>/command`, and the `mbg-node` broker ACL allows it.

The settled rule: **nothing invented on the node.** MBG publishes `…/command`, verifies by `…/state`; the node's
bounds, interlocks, modes and fail-safe are the guard. Behind MBG's existing gates.

## Decision

`mbg.make_template()` adds, generically for every board (no board or vendor branch), per entity the node takes a
command on:

| Entity | Register gets | Command (named like the register) |
|---|---|---|
| a relay or output (`switch`) | `write_topic ~/switch/<object_id>/command`, `write_payload ${label}` (enum `0 OFF`/`1 ON` → `OFF`/`ON`), `writable`, `write_allowed [0, 1]` | `value` 0–1 required; writes `${value}`; `verify` the register = `${value}`; `settle_s` 3; `confirm: true`; `on: "${value} == 1"` |
| a buzzer's pattern (`select`) | `~/select/<object_id>/command`, `${label}` (`off`/`warning`/`critical`), `writable`, `write_allowed [0, 1, 2]` | `value` 0–2; verify the select's state; `confirm: true` |
| a buzzer's mute | on the existing `<id>_muted` register: `~/button/<object_id of "<name> mute">/command`, constant `PRESS`, `write_allowed [1]`, **not** `writable` | no params; writes the constant `1`; **no verify**; `settle_s` 0; `confirm: false`; `coalesce: false` |
| a PWM or DAC level (`number`) | `~/number/<object_id>/command`, `${value}`, `writable`, `write_min` 0, `write_max` the number's full scale | `value` within the same range, with its unit; verify with a tolerance of half the number's step (0.5 %, 0.05 V) |

Inputs, sensors, CAN signals, a bridge's client and the announce diagnostics are never written. A spec with no
outputs renders the template it had (no `commands`, no write fields). Addresses keep their rules.

**Why each choice:**
- **`${label}` for a switch and a select:** ESPHome's switch takes `ON`/`OFF`, its select an option's text. MBG maps
  the code through the register's enum both ways, so a rule or the API writes `1` and checks `ON`.
- **Bounds are the entity's own** (`write_allowed`, `write_min`/`write_max`, the param's `min`/`max`): the YAML's
  number range and the select's options, nothing chosen here. MBG rejects a value outside them before publishing.
- **A command named like its register,** so a meaning names the command too (`pump_c1`), and MBG's channel (it derives
  one per written register, `assign_channels`) has that name. No `channel` or `channels` is declared: a declared one
  would only repeat the name, and its pace (`min_on_s`, `max_starts_per_h`…) is the site's to set per device in MBG,
  not something this service can know. `on: "${value} == 1"` tells MBG's referee when a relay's channel is on, so a
  pace set in MBG counts from real starts.
- **`confirm: true` on a relay, a pattern, a level:** in MBG, `confirm` only makes the UI ask before a person runs the
  command (rules and the API do not ask). A relay may drive a pump or a heater, so a click asks. Muting the buzzer
  is harmless and urgent, so it does not ask.
- **The mute is not verified.** The muted state reads `ON` only while a pattern sounds
  (`id(mbg_bz_muted) && id(mbg_bz_pattern) != 0`, ADR 0011): a press at pattern `off` changes nothing MBG can read.
  A verify would report a mismatch for a press that worked. It is a pulse, so it is never folded into another
  (`coalesce: false`, as MBG's `reset_fault`). The muted register is not `writable`: writing `0` there would still
  press (mute); `write_allowed [1]` refuses it.
- **No param on the mute:** MBG accepts a command without parameters (its API sends `{}`, an MQTT face an empty
  payload), the way a Delta VFD's `reset_fault` writes a constant.
- **`settle_s` 3:** a node answers on the next loop; MBG waits at least this long for the read-back, then reports
  `unverified` (no read-back) or `mismatch`. A relay already in the wanted state is not published (MBG's
  "already set").

**What stays the guard on the node:** relay interlocks (turning one ON turns its partner OFF; the partner's read-back
shows it), the number's range, the global fail-safe (all OFF after `failsafe_s` without MQTT) and the frost guard.

**The frost guard (ADR 0011).** A guarded relay is MBG's while MQTT is up. After a loss long enough for the fail-safe,
the node drives it from its sensor, and when MQTT returns it goes OFF: **MBG must switch it again.** An MBG rule with
reassert on that command does it; the template does not invent that rule (the wanted state is the site's).

**Gates, unchanged:** the template only declares; a device's commands stay off until an operator enables each one in
MBG → Devices → Commands, and MBG's `allow_writes` and credential apply. This service adds no gate of its own.

## Consequences

- Every node sent before is shown **outdated** (its template now has commands): **Update in MBG** sends it. Its
  device keeps its readings, addresses and settings; the commands appear disabled.
- Validated with MBG's own `validate_template` + `extra_errors` and its template loader on the plant-a4 template:
  no errors, no load warnings. A dry run of MBG's `run_mqtt_command` publishes
  `mbg/nodes/aabbccddee02/switch/pump_circuit_1/command` → `ON`.
- Nothing here depends on the template being a copy in MBG.

## Rejected

- **A `command` block per register**: MBG built `write_topic`/`write_payload` instead,
  for every MQTT device; the template uses what MBG has.
- **The core's `cmd` topic:** that is the node's management (restart, update); outputs are ESPHome entities.
- **Templated rules** (a reassert for the guarded relay, a channel pace): the site's decision, made in MBG.
