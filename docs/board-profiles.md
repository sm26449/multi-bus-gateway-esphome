# Writing a board profile

A board profile says what a board wires around its ESP. The wizard uses it in three ways:
- it pre-fills the IO the board has (relays, inputs, LEDs);
- it offers only the pins the board brings out;
- it warns about what can go wrong (a relay on a boot-strap pin, an input range nobody has confirmed).

**Anyone can write one, in the page.** Boards → **New profile**, or **Duplicate** a board that is close to yours. It is
saved as yours on the service's volume, survives updates, and can be exported and shared. A profile worth sharing with
everyone goes upstream as a pull request to `boards/` (see "Proposing it upstream" below).

- **Schema:** [`boards/schema.json`](../boards/schema.json), version 2.
- **Checks:** `app/boards.py` (`validate`), the same ones the editor runs live and the tests run.
- **Examples:** the built-in profiles, one per pattern ([boards/README.md](../boards/README.md#the-built-in-boards)).

## Before you start: the schematic

**Work from the vendor's schematic**, not a pinout picture or a forum post. Pinout pictures leave out what matters:
- polarity;
- what sits between the pin and the terminal;
- which pins the board already uses.

Have at hand:
1. **The schematic,** usually a PDF in the vendor's GitHub repo.
2. **The vendor's example code** (`pin_config.h`, an ESPHome YAML). Where it disagrees with the schematic, write the
   disagreement down (see `disputed` and `conflict`).
3. **The board itself,** for what nothing documents (which module is fitted, a revision mark).

## Step by step (the LilyGO T-Relay as the worked example)

1. **Chip and module** (*The board*):
   - read the module's marking on the board (`ESP32-WROVER-B`) and set `family` (`esp32`), `module` and `flash`;
   - a **WROVER or …R2/R8 module has PSRAM**: tick it, and its PSRAM pins (GPIO16/17 on the ESP32) become reserved —
     before anything the profile says: a terminal, a bus or Ethernet on one of them is refused;
   - `flash_mode` (`dio` for most KinCony S3 boards) is written to the configuration
     (`esphome: platformio_options: board_build.flash_mode`);
   - `board` is the ESPHome board id (`esp32dev` for a plain ESP32 module).
2. **How it is flashed the first time:**
   - `usb`: `ch340`, `cp210x`, `ch9102`, `native` (S2/S3/C3/C6 with the chip's own USB), or `external` when the board
     has no USB chip (the T-Relay needs its T-U2T adapter). An S2/S3/C3/C6 with anything but `native` gets
     `logger: hardware_uart: UART0`, so its log and Improv (Wi-Fi over the cable) are on the cable it is flashed by;
   - say so in `programming`, including the BOOT button.
3. **The network:**
   - `wifi` for most boards;
   - `ethernet` or `wifi+ethernet` for a board with a W5500 or LAN8720. Fill **Ethernet** in ESPHome's own keys, copied
     from the vendor's ESPHome YAML or the schematic. Those pins are reserved.
4. **Buses** (if the board has any):
   - an **I2C** bus to its expanders and chips (`sda`, `scl`);
   - a **UART** per RS485 / RS232 / GSM port (`tx`, `rx`, plus `flow_control` only if the transceiver has a DE/RE pin
     the ESP drives; auto-direction chips such as the MAX13487 have none);
   - **SPI**;
   - **CAN**: `esp32_can` with `tx` and `rx`, or an `mcp2515` on an SPI bus with its `cs` and crystal.
5. **Expanders:** each PCF8574 / PCF8575 / MCP23017 / PCA9685 / GP8403 with its bus and address, or a 74HC595 with its
   four lines.
6. **What the board wires** (*fixed*), one entry per relay, input, LED, analog or DAC terminal and 1-Wire port:
   - **Where:** on a **GPIO**, or on an **expander pin**.
   - **`inverted`** when it is active-low. Read the drive circuit:
     - a relay driven through an NPN transistor from the pin is **active-high**;
     - an LED wired from 3.3 V through a resistor *to* the pin lights when the pin is **LOW** (the T-Relay's GPIO25).
   - **`restore_mode: ALWAYS_OFF`** for relays: a reboot must never energise a load.
   - **`electrical`:**
     - `range`: what the terminal takes (`0-10V`, `4-20mA`, `dry_contact`, `relay_250VAC_10A`);
     - `optocoupled`;
     - `scale`: the board's divider, so the wizard shows volts or mA, not pin volts;
     - `onboard_pullup`: a 1-Wire port that has its 4.7 kΩ on the board.
   - **`disputed`** when sources disagree, saying what to check on the hardware. The wizard repeats it as a warning.
   - **`note`** for how it is wired, in a sentence.
7. **At boot** (*init*): lines the board needs at a level whatever the IO. For example the T-CAN485's GPIO16, which
   powers both transceivers, must be HIGH. Those pins are reserved.
8. **Headers:** the GPIOs each connector brings out. Leave it empty and every usable pin is offered; fill it and only
   those are.
9. **Reserved:** pins the board uses that nothing above names (an SD card, a programming port), each with why.
10. **On-board chips:** an RTC, a display, an EEPROM on the I2C bus. They reserve their addresses.
11. **Notes:** what someone wiring this board must know: boot traps, power, contact ratings.
12. **Sources:** every one you used, with the date you checked it. **Required.**

**The editor's right-hand side** shows, as you type:
- what is wrong, in words;
- the **pin map**: every GPIO free, fixed, reserved or unusable. Hover a pin for its role and the chip's own warnings;
- the expander pins;
- the IO the wizard cannot generate yet.

**Try it** runs ESPHome's own validation on a throwaway configuration of this board, so no node is needed.

## The checklist (what goes wrong on real boards)

- [ ] **Strapping pins.**
  - **ESP32:** GPIO0, 2, 5, 12, 15.
  - **ESP32-S3:** 0, 3, 45, 46.
  - **ESP32-C3:** 2, 8, 9.
  - **ESP32-C6:** 8, 9, 15.

  A relay or pull-up on one can stop the board from booting, or click it at reset. GPIO12 on the classic ESP32 selects
  the flash voltage: pulled high at power-on, a 3.3 V-flash module does not boot.
- [ ] **Flash and PSRAM pins:** ESP32 6–11 (and 16/17 with PSRAM); S3 26–32 (33–37 with octal PSRAM). The pin map marks
  them, and a profile with `psram` that puts a terminal, a bus or Ethernet on one is refused; never wire them.
- [ ] **Input-only pins:** ESP32 34–39 have no output and no internal pull resistor.
- [ ] **ADC2** shares hardware with Wi-Fi (ESP32, S2): prefer ADC1 for analog terminals.
- [ ] **Native USB pins:** C3 18/19, C6 12/13, S2/S3 19/20. Using them disables the board's own USB.
- [ ] **Polarity of every output and input.** Read the transistor or optocoupler stage, not the label.
- [ ] **Electrical range of every analog terminal,** and the divider's factor. If you could not confirm it, write
  `disputed`.
- [ ] **Hardware revisions.** If the vendor sells a v2/v3 with other pins, write each as its own profile and say in
  `identify` how to tell them apart.
- [ ] **Sources disagree?** Say where (`conflict`), and what to measure (`disputed`).

## Every field

| Field | Meaning |
|---|---|
| `schema_version` | 2 (a version-1 profile is a valid version-2 profile) |
| `id` | the file name: `a–z 0–9 _`, 3–48 characters. A `generic_…` id belongs to the service |
| `version` | the profile's own semver. Raise it when a fact changes |
| `name`, `vendor`, `author`, `licence` | for people, and for sharing (e.g. `CC-BY-4.0`) |
| `family`, `board`, `flash`, `flash_mode`, `module`, `psram` | the chip, ESPHome's board id, and the module |
| `revision`, `identify` | which hardware revision this is, and how to tell it from the others |
| `usb`, `programming`, `power` | the first flash and the power input |
| `network`, `ethernet` | `wifi` / `ethernet` / `wifi+ethernet`; Ethernet in ESPHome's own keys |
| `buses[]` | `{id, type: i2c\|uart\|spi\|can, label, sda/scl/frequency \| tx/rx/flow_control \| clk/mosi/miso/cs \| driver/spi_bus/clock, transceiver, termination, exclusive_group, note}` |
| `expanders[]` | `{id, chip, bus, address}` (a GP8403 adds `voltage`), or a 74HC595's `{data, clock, latch, oe}` |
| `fixed[]` | `{kind, id, name, gpio \| expander + pin, inverted, restore_mode, electrical {range, optocoupled, onboard_pullup, scale {multiply, offset, calibrate_linear, unit}}, disputed, note}` |
| `init[]` | `{gpio, level: high\|low, pulse_ms, why}` |
| `onboard[]` | `{chip, bus, address, note}` |
| `headers[]`, `reserved[]`, `notes[]` | brought out, kept, and what to know |
| `sources[]` | `{what, url, checked, conflict}`, at least one |

The fixed kinds are `relay`, `output`, `status_led`, `led`, `button`, `input`, `analog_in`, `dac`, `onewire_port`,
`buzzer`, `ir_rx`, `ir_tx`, `rf_rx` and `rf_tx`.

**Ids:** an id (a bus's, an expander's, a terminal's) may not be the name of an ESPHome integration: `spi`, `uart`,
`i2c`, `fan`, `sensor`… ESPHome refuses those, and so do the checks, in words. The list is ESPHome's own, regenerated
with every upgrade (`app/esphome_integrations.txt`). A status LED's id is never written, so `status_led` is fine.

**A reset pulse** (`init` with `pulse_ms`, at most 1000 ms) is held from power-on and released at boot priority 750,
before the board's bus chips are set up (an MCP2515 at 700): a chip held in reset is never configured.

**Checking a profile with ESPHome itself:** `python3 scripts/validate_profiles.py [--compile] boards/<id>.json`
renders the board with everything on (its IO and a bridge on each bus) and runs ESPHome's validation (or compile)
in the compiler container.

**What the wizard generates:** every relay, output, LED, input, analog terminal (with the board's `scale`), DAC,
1-Wire port and buzzer (on a GPIO: [ADR 0011](adr/0011-local-annunciation-and-frost-guard.md)), on a GPIO or on an
expander pin (PCF8574/8575, MCP23017, 74HC595, GP8403, PCA9685), plus the `init` lines. Still "not yet": IR and RF ([node-spec.md](node-spec.md#on-expanders)). A GP8403 takes its range from
the expander's `voltage` (`5V`/`10V`, default `10V`).

## Sharing a profile

- **Export:** downloads it as a file.
- **Import a profile…:** someone else adds it from that file. It is validated the same way and never executed: it
  is data. What it puts into a configuration (ESPHome keys, pins, a board's Ethernet, init lines, names) is written
  by the service's own YAML writer, each raw value one plain token and each text one line, so a profile cannot add a
  section, an `!include` or a lambda of its own (checked since 2026-10-11).

## Proposing it upstream

A profile for everyone goes to `boards/<id>.json` by pull request. Include:
1. **The schematic link and the date checked,** in `sources`.
2. **Whether it was tested on hardware,** and how: relays clicked, inputs read, an analog terminal measured against a
   known voltage.
3. **Every `disputed` fact you could not settle.**
4. **The tests:** `pytest tests/test_boards.py` runs the schema and the checks on every profile in `boards/`.
