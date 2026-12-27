# A node in the gateway (MBG)

A configured node is read by the gateway (MBG) over MQTT. The gateway runs no code of its own for nodes: this service
writes a **template** from the node's configuration and makes a **device** that reads it. The template also lets MBG
switch the node's outputs, behind MBG's own gates (§2, [ADR 0012](adr/0012-mbg-writes-to-a-node.md)).

## 1. Sending a node

1. **Configure the node** in the wizard, and build and update it as usual.
2. **Optional: give its readings a meaning.** Each relay, input, analog terminal, 1-Wire sensor and CAN signal has a
   **Meaning in MBG** field. Pick one of MBG's canonical or user fields (`supply_temp`, `pump_c1`…). The list is read
   from MBG, never kept here. MBG then names that reading by its meaning, so dashboards, Node-RED and rules find "the
   supply temperature" whichever board or pin measures it.
   - **Once per node:** a meaning is used by one reading only.
   - **No build needed:** a meaning never reaches the firmware, so setting one changes nothing on the node.
3. **Node page → In MBG → Send to MBG** (admin). The first time it makes:
   - the template `esphome_node_<mac>`;
   - a device named after the configuration, **off**. Turn it on in MBG → Devices.
4. **After a change to the node** (an IO added, a name, a meaning, its display name), the tab says *the node changed
   since it was sent*. A node sent by an older version, whose template had no commands, says so too. **Update in MBG** sends
   the new template:
   - the device keeps what you set on its readings (dashboard, InfluxDB, thresholds);
   - new readings are added, removed ones dropped;
   - **a reading keeps its address**, and so its history and your settings, when others come and go **and when it is
     renamed**: the address belongs to the entity's id (`switch:pump`), which a saved configuration keeps when an IO
     is renamed. A record from before 2026-10-12 (addresses by topic) is taken over on the next send;
   - what the template makes (a register's name, label, topic, category) follows the template.

**From MBG's side:** a configured node not yet sent also shows in MBG, under Devices → **Found on MQTT**, with a
link back here (its template is made here). Once sent, MBG counts it as *in the gateway*. A node sent from here is
never offered twice.

## 2. What MBG gets

| From the node | In the template | Register | MBG writes (command) |
|---|---|---|---|
| a relay or output | `~/switch/<object_id>/state`, `ON`/`OFF` | `OFF`/`ON` (0/1), category *Outputs* | `~/switch/<object_id>/command`, `OFF`/`ON` |
| an input | `~/binary_sensor/<object_id>/state` | `OFF`/`ON`, *Inputs* | never |
| an analog terminal, a 1-Wire sensor, a pulse counter | `~/sensor/<object_id>/state` | a number with its unit and decimals, *Measurements* | never |
| a PWM or DAC output | `~/number/<object_id>/state` | its level (% or V), *Outputs* | `~/number/<object_id>/command`, the level, 0 to the number's full scale |
| a buzzer | `~/select/<object_id>/state`; `~/binary_sensor/<object_id>_muted/state` | its pattern, `off`/`warning`/`critical` (0/1/2); muted `OFF`/`ON` (`<id>_muted`); both *Outputs*. The mute button has no state and no register | the pattern on `~/select/<object_id>/command` (`off`/`warning`/`critical`); mute: `PRESS` on `~/button/<object_id>_mute/command` |
| a CAN signal; a bridge's client | `~/sensor/…` or `~/binary_sensor/…` | *Buses* | never |
| the announcement | `~/announce` (`rssi`, `uptime`) | `node_rssi` (dBm), `node_uptime` (s), *Diagnostics* | never |

- **Each register is named** by its reading's meaning, else by its id (`relay_1`). A bridge's client is `<id>_client`.
- **The status LED** is the node's own and never a register.
- **Writes.** Each output's register carries its `write_topic` and `write_payload`, and the template has a
  **command named like the register** (`pump_c1`, `buzzer`…):
  - **a relay, an output:** `value` 0/1, published as `OFF`/`ON`, verified by the switch's state within 3 s;
  - **the buzzer's pattern:** `value` 0/1/2, published as the option's text, verified by the select's state;
  - **a PWM or DAC level:** `value` within the number's range and unit, verified within half its step;
  - **the buzzer's mute** (command `<id>_muted`): no value, publishes `PRESS`, **not verified**: muted reads `ON` only
    while a pattern sounds, so a press at `off` changes nothing MBG can read back.

  Bounds are the node's own (the number's range, the select's options); the node's interlocks and fail-safe stay the
  guard. **To use one:** enable each command in MBG → Devices → *the node* → **Commands** (they come disabled); MBG's
  `allow_writes` and a credential apply as for any device. A relay or level asks for confirmation when a person runs
  it from MBG's UI; the mute does not. Rules use a command by its name; its channel has the same name, and a pace
  (`min_on_s`…) is set on the device in MBG. The node page and anything allowed to publish on the node's topics can
  still set them too.
- **A relay with a frost guard** is MBG's while MQTT is up. After a loss long enough for the fail-safe it comes back
  OFF: **MBG must switch it again.** An MBG rule on its command with **reassert** does it (the wanted state is the
  site's: the template makes no rule).
- `<object_id>` is ESPHome's: the name, lower-cased, spaces and other characters as `_`, `-` kept ("Relay 1" →
  `relay_1`). Two names that give one object id ("Pump 1", "Pump_1") are refused when the configuration is checked,
  and so is an id or a meaning that would name two registers alike (`node_rssi`, `x_client`).
  `nodespec.entities()` lists every entity, and a test renders every built-in board and checks the list against the
  YAML.

**The device** reads `mbg/nodes/<mac>` on the gateway's own broker (`broker: "@gateway"`): no broker password is
copied into MBG's configuration.

**Alive or not.** The template declares the node's `~/status` as its **availability** (the node's birth `online` and
last will `offline`):
- **online:** MBG trusts the node's values however old. A relay that has not changed for a day is still current, and
  after a restart MBG takes the broker's retained values at once.
- **offline:** the device is down at once.

Without this, a node with only relays would have read **down** 30 s after its last change.

## 3. Who owns the template

As with a configuration, the service never overwrites an edit silently:

| State | Means | Send |
|---|---|---|
| none | not in MBG | makes it |
| managed | what this service last sent | updates it |
| edited | changed in MBG since | refused; **Replace MBG's template…** (admin, confirmed) overwrites it |
| foreign | a template with that id that this service did not make | refused the same way |
| missing | sent once, deleted in MBG since | makes it again |

Also refused unless sent deliberately (**Send anyway…**): a node whose configuration file is **edited or advanced**
(the template comes from the wizard's spec, not the file), and a device sent from **another or a retired
configuration** (below).

What was sent is kept in `data/mbg/<mac>.json`: the template's hash as MBG returned it, the device's id, each
reading's address, and the version. **The history** records every send (`mbg.sent`).

A device id MBG already has, and that this service did not make, is refused (409).

## 4. Setting it up

1. **In MBG:** Settings → Security → **Service tokens** → name `mbg-esphome`, role **admin**, then **Make a token**.
   Copy it; it is shown once.
2. **Give it to this service** as `MBG_TOKEN`. in `.env`, then recreate the service:
   `docker compose up -d mbg-esphome`.
3. **`MBG_URL`** is the gateway's API as this service reaches it (`http://multi-bus-gateway:8080`).

**Why admin:** the service writes a template and a device, which are MBG configuration. MBG's audit log shows its
changes as `token:mbg-esphome`. Revoke the token in MBG to cut the link; nothing else changes.

**Without `MBG_TOKEN`:** the In MBG tab says so, and the wizard's Meaning field offers nothing to pick (a typed meaning
is still checked).

## 5. API

| Route | Role | What it does |
|---|---|---|
| `GET mbg` | viewer | `{configured, url}`: whether nodes can be sent |
| `GET mbg/fields` | viewer | MBG's canonical and user fields (name → unit, description, user), kept a minute |
| `GET nodes/{mac}/mbg` | viewer | the template's state, the device (id, on/off, MBG's health), `outdated`, the last send (`spec`, `retired`), `config_state` (the configuration file's: `managed`, `edited`, `advanced`, `unknown`) |
| `POST nodes/{mac}/mbg` `{force?}` | admin | send the node; `force` replaces an edited or foreign template, sends from the spec though the file was edited, or takes over the device of a retired configuration |

Errors: **503** when not set up, **502** when MBG refuses or cannot be reached (in words), **409** when an edit would
be lost.

**What is refused without `force`, and why**:
- **the configuration's file is edited or advanced:** the template is made from the wizard's spec, so entities renamed
  or removed in the file would stay in MBG and read nothing. The node page says so beside the template;
- **MBG has this node from another configuration** (one retired, or the node configured anew): sending would take
  that device over unseen. Retiring a configuration leaves its template and device in MBG (removing a device is MBG's
  to do), and the node page says "sent from …, retired";
- **MBG has a device by that id this service did not make.**

**A send changes nothing in MBG until every check passed.** One that breaks off after the template (MBG unreachable,
the answer lost) is recorded with the device it was making, so sending again finishes it.

## 6. Troubleshooting

| Seen | Why | Do |
|---|---|---|
| "MBG refused this service's token" | the token was revoked or mistyped | make a new one (§4) |
| the device reads **down** while the node is online | the node runs firmware from before its `~/status` birth message | update the node |
| a reading shows `--` | the node has not published it since it started (a sensor not read yet, a 1-Wire sensor not found) | check the node's Entities tab: what the node shows, MBG gets |
| "the node changed since it was sent" | a name, an IO or a meaning changed | Update in MBG |
