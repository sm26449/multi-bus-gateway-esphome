# Changelog

## 0.1.0 (2027-01-01)

The first public version.

- **Install from the browser** over USB: identify the chip, write the basic image, a configuration's image or a file of
  your own; Wi-Fi over the same cable.
- **The node wizard:** 15 board profiles and a generic one per chip family; relays, inputs, 1-Wire, analog, pulses, PWM, DAC, a buzzer,
  RS485 and CAN; checks before the build; versions, diff and restore.
- **Its own compiler** on ESPHome 2026.12.2.
- **Nodes** listed from MQTT, across subnets; health, restarts, logs; updates the node downloads itself, one node at a time.
- **On the node:** outputs off when the broker is lost, relay interlocks, a frost guard and a local thermostat.
- **RS485 and CAN bridges** over TCP, and bus transactions over MQTT, off unless allowed.
- **In the Multi-Bus Gateway:** a node sent as a template and a device, its outputs as commands behind the gateway's own
  gates.
- **A secret shared by the reverse proxy and the service** (`PROXY_SECRET`, required by `docker-compose.yml`): no other
  container can forge the login.
- **An example for the grid and a generator** (preview): a board that starts a generator when the grid goes, moves the load to it and back, with
  its wiring guide.
- **Images** of both containers for amd64 and arm64.
- **A weekly check** opens an issue when ESPHome has a newer stable release than the compiler's.
- The page in English and Romanian.
