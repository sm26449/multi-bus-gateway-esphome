# MQTT contract

Implemented on the node side by the core package `firmware/mbg-core.yaml` (rendered as `.mbg-core.yaml`).

All topics live under `mbg/nodes/<mac>/`. `<mac>` is the node's Wi-Fi MAC: 12 lowercase hex digits, no separators,
as ESPHome's `get_mac_address()` returns it. The topic is the node's identity: the service ignores any `mac` inside a
payload.

## Topics

| Topic | Writer | Reader | Retain | QoS | Status |
|---|---|---|---|---|---|
| `mbg/nodes/<mac>/announce` | node | service | **yes** | 0 (node), the service subscribes at 1 | live |
| `mbg/nodes/<mac>/event` | node | service | no | 0 (node), subscribed at 1 | live |
| `mbg/nodes/<mac>/cmd` | service | node | no | 1 | live |
| `mbg/nodes/<mac>/status` | configured node (birth / will) | service, MBG | **yes** | 0 | live: `online` on connect, `offline` as the broker's last will. The service believes `offline` at once; `online` still needs a fresh announcement, so a stale retained `online` cannot keep a node alive |
| `mbg/nodes/<mac>/<component>/<object_id>/state` | configured node | service, MBG | ESPHome's default per entity | 0 | live. ESPHome's own layout under `topic_prefix: mbg/nodes/<mac>`: e.g. `…/switch/relay_1/state` (`ON`/`OFF`), `…/sensor/flow/state` (a number), `…/binary_sensor/door/state`. A serial bridge adds `…/binary_sensor/<name>_client/state` (`ON` while a client, normally MBG, holds the line) |
| `mbg/nodes/<mac>/<component>/<object_id>/command` | MBG / service | configured node | no | 0–1 | live. `…/switch/relay_1/command` (`ON`/`OFF`/`TOGGLE`), `…/number/fan/command` (0–100); a buzzer's `…/select/buzzer/command` (`off`/`warning`/`critical`) and `…/button/buzzer_mute/command` (`PRESS`), since 2026-11-24 ([node-spec.md](node-spec.md#the-buzzer-and-the-frost-guard)) |
| `mbg/nodes/<mac>/log` | configured node | service | no | 0 | the node's log lines, ESPHome's own format (`[W][wifi:123]: …`). Warnings and errors by default; the `log_level` command raises it for a while ([health-and-alerts.md](health-and-alerts.md#4-the-nodes-log)) |

The node publishes nothing outside `mbg/nodes/`:
- `discovery: false` and `log_topic: null`;
- the basic image disables the default birth and will messages (`<name>/status`), because the node account cannot write
  there. A configured node sets them to `mbg/nodes/<mac>/status`.

The `<object_id>` is ESPHome's: the entity **name**, lower-cased, with spaces and other characters as `_` and `-` kept
("Flow meter" → `flow_meter`, "Pump-1" → `pump-1`). The service refuses two names that make one object id ("Pump 1"
and "Pump_1"), so the topics are unique per node ([node-spec.md](node-spec.md)). It keeps at most 512 entity states
per node in memory (the longest unheard goes first).

**A broker that is away does not restart a node** (`mqtt: reboot_timeout: 0s` in the core, like the Wi-Fi's): the
fail-safe turns its outputs off, and a restart every 15 minutes (ESPHome's default) would only drop its bridges' TCP
clients and count restarts. It reconnects by itself.

## announce

Sent on every MQTT connect and every 60 s. Retained, so a service that starts later still sees every node.

| Field | Type | Example | Meaning |
|---|---|---|---|
| `mac` | string | `"aabbccddee01"` | ignored by the service (the topic wins) |
| `name` | string | `"mbg-esp32-ddee01"` | ESPHome node name: image name + `-` + last 6 MAC digits |
| `chip` | string | `"esp32"` | the family id (`esp32`, `esp32s2`, `esp32s3`, `esp32c3`, `esp32c6`, `esp8266`) |
| `image` | string | `"mbg-bootstrap-esp32"` | the configuration it was built from, without `.yaml`. Images from before 2026-10-10 evening lack it |
| `firmware` | string | `"bootstrap"` | what the node runs: `bootstrap` (the basic image) or `configured` (a configuration with IO) |
| `esphome` | string | `"2026.5.3"` | ESPHome version it was built with |
| `build_ts` | integer | `1791661713` | the build time in Unix seconds (cores from 2026-10-11); "update available" prefers it to `build` |
| `build` | string | `"2026-10-10 20:45:27 +0000"` | compilation time. A change means a new image |
| `build_id` | string | 64 hex digits, or `""` | the identity of the build it runs (cores from 2026-10-12): given by the service when it compiles, empty for a build made elsewhere (Device Builder, by hand). "Up to date" means exactly this identity; older cores are compared by `build_ts` |
| `ip` | string | `"192.0.2.57"` | first IP address |
| `rssi` | int | `-46` | Wi-Fi signal, dBm |
| `uptime` | int | `120` | seconds since boot; 64-bit from cores of 2026-10-12 (older ones wrap after 49.7 days) |
| `commands` | string | `"restart,update,factory_reset,log_level"` | comma-separated commands the image takes. Missing means none, as in older images |
| `heap` | int | `154320` | free memory, bytes (cores from 2026-10-11) |
| `heap_min` | int | `121880` | the lowest free memory since it started (ESP32) |
| `reset` | string | `"software"` | why it last started: `power_on`, `external`, `software`, `panic`, `watchdog`, `brownout`, `deep_sleep`, `unknown` (an ESP8266 says it in its own words) |
| `boots` | int | `12` | how many times it has started, kept across restarts (an ESP8266 loses it on a power cut) |

An **empty retained payload** clears the topic, and the service forgets the node. The service sends this for "Forget".
A node that is still running announces itself again within a minute.

A **retained** announcement (what the broker kept, delivered when the service subscribes again) says who a node is,
never that it is alive: it does not count as being seen, does not complete an update and is not a restart. Only an
announcement the node sends now does.

Example:
```json
{"mac":"aabbccddee01","name":"mbg-esp32-ddee01","chip":"esp32","image":"mbg-bootstrap-esp32","firmware":"bootstrap",
 "esphome":"2026.5.3","build":"2026-10-10 21:40:02 +0000","ip":"192.0.2.57","rssi":-46,"uptime":63,
 "commands":"restart,update,factory_reset"}
```

## cmd

| Field | Type | Required | Meaning |
|---|---|---|---|
| `action` | string | yes | `restart`, `update`, `factory_reset` or `log_level` (the core), or one of the configuration's own (`onewire_scan`). A node takes only the commands its announcement lists |
| `id` | string | yes | 8 hex characters. The node echoes it in its event |
| `url` | string | for `update` | `<NODE_OTA_URL>/ota/<token>.bin`. The node refuses any URL not starting with the server baked into its image |
| `md5` | string | for `update` | 32 hex characters, the MD5 of the image. The node refuses the update without it |
| `level` | string | for `log_level` | `warn` (the default), `info` or `debug`: how much goes to `…/log` |
| `minutes` | int | for `log_level` | how long, 1–60 (10): then back to `warn`. A restart goes back too |

Examples:
```json
{"action":"restart","id":"3f9a1c22"}
{"action":"update","id":"b81e07d4","url":"http://192.0.2.10:8091/ota/Xy…24+chars….bin","md5":"9e107d9d372bb6826bd81d3542a419d6"}
```

**Commands a configuration adds.** A configuration names them in its `mbg_extra_commands` substitution. The core then
announces them with its own (`commands` in the announcement) and does not answer them as unknown. The configuration
handles each one itself, with its own `on_json_message` on the same `cmd` topic, and answers on `event`. So far there is
one:

| Action | Added by | What the node does |
|---|---|---|
| `onewire_scan` | a configuration with a 1-Wire bus | searches every bus again, publishes the `onewire/<bus>/state` reports, answers `done` |

The node subscribes to its own `cmd` topic once, on the first connect. The MQTT client resubscribes by itself after a
reconnect. Commands are not retained, so a node that is offline when one is sent never gets it.

## onewire/<bus>/state

A configured node with a 1-Wire bus reports what the bus found. The report is retained, and follows ESPHome's state
layout (`mbg/nodes/<mac>/onewire/<bus_id>/state`), so the `mbg-node` ACL's `+/+/+/state` covers it. It is sent when
MQTT connects and after an `onewire_scan`.

| Field | Type | Meaning |
|---|---|---|
| `found` | array | one `{address, family}` per device found on the bus |
| `found[].address` | string | `0x` and 16 hex digits: the ROM code exactly as ESPHome's `dallas_temp` `address:` takes it |
| `found[].family` | string | from the address's low byte: `DS18B20` (0x28), `DS18S20` (0x10), `DS1822` (0x22), `MAX31850` (0x3B), else `other` |
| `uptime` | integer | seconds since the node started, when it searched |

```json
{"found":[{"address":"0x1100000000000128","family":"DS18B20"}],"uptime":12}
```

The service keeps it with the node's other states. It is not shown as an entity: the wizard offers each address not yet
configured (*Add*), and both views mark a configured sensor the bus did not find (**not found**).

## Buses: serial/<bus> and can/<bus>

A node's buses take commands in JSON on `mbg/nodes/<mac>/serial/<bus>/command` and `mbg/nodes/<mac>/can/<bus>/command`,
and answer on `…/state` (not retained, QoS 0). `<bus>` is the bus's id in the wizard. Every command may carry a `ref`,
echoed back to match the answer. Both are off unless the node's configuration turns them on.

| Topic | Who writes | Body |
|---|---|---|
| `…/serial/<bus>/command` | MBG, an automation, a person | `{"ref", "modbus": {"unit", "fc", "address", "count" \| "value" \| "values"}, "timeout_ms"}` or `{"ref", "hex", "timeout_ms"}` |
| `…/serial/<bus>/state` | the node | `{"ref", "status", "hex", "registers" \| "bits" \| "exception", "ms", "detail"}`; `status`: `ok`, `exception`, `timeout`, `crc_error`, `wrong_unit`, `wrong_function`, `bad_answer`, `overflow`, `refused`, `busy`, `bad_request` |
| `…/can/<bus>/command` | MBG, an automation, a person | `{"ref", "id", "ext", "rtr", "data"}` |
| `…/can/<bus>/state` | the node | `{"ref", "status": "sent" \| "refused" \| "bad_request" \| "error", "detail"}` |

The details and every status: [rs485-bridge.md](rs485-bridge.md#4-reading-and-writing-over-mqtt),
[can-bus.md](can-bus.md#5-sending-from-mqtt).

**Decoded CAN signals** are ordinary entities: `…/sensor/<name>/state` (a number), or `…/binary_sensor/<name>/state`
for a bit. **A bridge's client** is `…/binary_sensor/<name>_client/state`.

The existing ACL covers all of it (`write mbg/nodes/+/+/+/state`, `read mbg/nodes/+/+/+/command`); no broker change.

## event

| Field | Type | Meaning |
|---|---|---|
| `id` | string | the command's `id` |
| `action` | string | the command's `action` |
| `status` | string | `started` (update: downloading), `done`, `failed`, `refused` |
| `detail` | string | human text, e.g. `"restarting"`, `"the update failed"`, `"not from this node's server"`, `"unknown command"` |

| Command | Events the node sends |
|---|---|
| restart | `done` "restarting", then it restarts |
| factory_reset | `done` "erasing the settings, Wi-Fi included", then it erases them and restarts into setup (hotspot / Improv) |
| update | `started` "downloading", then either it restarts on the new image (no event; the service sees a new `build`) or `failed` "the update failed" |
| update with a URL from another server | `refused` "not from this node's server" |
| a core command while another is still running (an update downloading) | `refused` "busy with another command", with the new command's own `id`; the running one is untouched (cores from 2026-10-12) |
| anything else | `refused` "unknown command" |

**How the service reads the answers**:
- An answer is matched to the command by its `id` and `action`. One whose id this instance did not send (a second
  instance on the same broker, a late answer) is recorded in the history as `unsolicited` and changes nothing.
- The command is recorded as pending **before** it is published, so an answer cannot arrive first.
- While an update is pending (7 minutes at most), the service refuses another command to that node (409) unless the
  request says `force: true`.
- An update is **done** only when the node announces the image it was sent, built no earlier than the build it was sent.
  Another image or an older build is `failed` ("it came back running …"); a restart on the build it ran before is
  `failed` ("the update did not take").

## Broker accounts and ACL

| Account | Used by | ACL (Mosquitto `aclfile`) |
|---|---|---|
| `mbg-node` | **every node**; baked into the firmware | `write mbg/nodes/+/announce`, `write mbg/nodes/+/event`, `read mbg/nodes/+/cmd`, `write mbg/nodes/+/status`, `write mbg/nodes/+/+/+/state`, `read mbg/nodes/+/+/+/command`, `write mbg/nodes/+/log`. Nothing else: **a node can never write a command**, so a stolen board cannot switch another node's outputs |
| the service's (`MQTT_USERNAME`) | this service | `readwrite mbg/nodes/#`. The service subscribes to the announcements, events, states and logs, and publishes `…/cmd`, entity commands and the empty `…/announce` that forgets a node |

Mosquitto drops a publish the ACL denies, without telling the publisher.

A ready file: [examples/mosquitto/acl.example](../examples/mosquitto/acl.example). **A broker whose accounts have no ACL gives
every node the whole broker:** add it before the first image is built.

The state and command lines follow ESPHome's own topic layout, so a
configuration edited by hand in ESPHome Builder keeps working with the same ACL.
