# Glossary

The words this service uses, in plain terms.

| Word | Means |
|---|---|
| **node** | one ESP board running our firmware, seen by its MAC address. It talks to the broker under `mbg/nodes/<mac>/` |
| **ESP32, S2, S3, C3, C6, ESP8266** | the chip families a node can be. A board's profile says which one it has |
| **basic image** | the firmware a new node gets first, over USB: Wi-Fi, reporting itself, taking updates. No IO yet |
| **configuration** | what a node is told it has: its board, relays, inputs, sensors, buses. Saved as a YAML file and built into firmware |
| **wizard** | the editor of a configuration on this page (Configurations, or Edit in the wizard) |
| **YAML** | the text format of ESPHome configurations. The wizard writes it; you can read it in the preview |
| **build** | turning a configuration into firmware. Takes a few minutes; the result is kept |
| **update (OTA)** | the node downloading a new build over the network and restarting on it ("over the air"). Its Wi-Fi is kept |
| **rollback** | installing an older build again (Firmware → Install this build) |
| **board profile** | what a board wires around its ESP: which pin each relay, input and LED is on, what is reserved, what to know. Under Boards; anyone can write one ([board-profiles.md](board-profiles.md)) |
| **GPIO** | a pin of the ESP chip. Some cannot be outputs, some decide how the chip boots (**strapping pins**) |
| **expander** | a chip on the board's I2C bus that adds pins (PCF8574, MCP23017…) |
| **entity** | one thing a node reports or is told: a relay (switch), an input (binary sensor), a sensor, a level (number) |
| **relay / output** | something the node switches on and off. Relays start **off** after a restart |
| **input** | a contact the node reads: on or off |
| **1-Wire, DS18B20** | a bus for temperature sensors, several on one wire; each sensor has its own address. The node lists what it finds |
| **analog input** | a voltage or current the node measures (0–10 V, 4–20 mA), scaled by the board's divider |
| **DAC / PWM** | an output that is a level, not on/off (0–10 V, a dimmer) |
| **RS485 bridge** | the node passes an RS485 bus to the gateway over the network, so the gateway reads Modbus devices on it ([rs485-bridge.md](rs485-bridge.md)) |
| **CAN** | a bus used by batteries, inverters and vehicles; the node reads it, and sends on it only if allowed ([can-bus.md](can-bus.md)) |
| **fail-safe** | every output turns off when the node has not reached the broker for a while (60 s by default), also after a start without it, and stays off until the broker is back |
| **broker (MQTT)** | the message hub every node and the gateway talk through |
| **announcement** | the message each node sends every minute: who it is, its firmware, IP, signal |
| **online / offline** | whether the node is connected to the broker now. The broker says offline for it when it drops off (its **last will**) |
| **Improv** | handing the Wi-Fi name and password to a node over the USB cable during the first install |
| **MBG, the gateway** | the Multi-Bus Gateway: it reads devices (Modbus, HTTP, MQTT), and nodes once they are sent to it |
| **template** | in MBG, the map of one kind of device: which values it has and where they are. A node's is made from its configuration |
| **canonical field / meaning** | a name the gateway knows for a quantity (`supply_temp`, `power_active_total`). Giving a reading a meaning makes dashboards and rules find it on any board |
| **service token** | how this service signs in to MBG, named `mbg-esphome`, made in MBG's Settings → Security |
| **ESPHome** | the open-source firmware framework the nodes run. This service builds with it |
| **ESPHome Builder** | ESPHome's own editor, for what the wizard does not cover (admins) |
| **roles: viewer, operator, admin** | viewer reads; operator also switches entities; admin also configures, builds and updates |
