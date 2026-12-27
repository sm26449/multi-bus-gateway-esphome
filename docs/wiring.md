# How to wire it

One section per kind of IO the wizard offers. The wizard's **How to wire** link on each row opens the matching one.
Read your **board's profile** too (Boards): it says what the board puts between the pin and the terminal (a relay, an
optocoupler, a divider) and the terminal's range.

> **Mains voltage kills.** Wiring 230 V is for a qualified electrician, in an enclosure, with the supply off. Nothing
> below replaces that.

**The ESP's pins** work at **3.3 V**:
- never put 5 V, 12 V or 24 V on a pin;
- draw at most about **10 mA** from an output pin;
- some pins decide how the chip boots (**strapping pins**): the wizard warns when you use one.

## Relay

The board's relay closes a contact (COM–NO, and COM–NC if it has one). The ESP drives only the relay's coil.

- **Respect the contact rating** printed on the relay and in the board's profile (often 10 A at 250 V AC, much less at
  30 V DC). A motor, a pump or a heater near that rating needs a **contactor**: the relay switches the contactor's coil.
- **An inductive load** (a pump, a valve, a contactor coil) sparks across the contact when switched off:
  - on AC, put an **RC snubber or a varistor** across the load;
  - on DC, a **flyback diode** across the coil (cathode to +).
- **Every relay starts OFF** after a restart, and goes OFF by itself when the node loses the broker (the **fail-safe**,
  60 s by default). Wire it so that OFF is the safe state: a pump that must keep running without the node is not on
  this relay.
- **Interlock:** two relays that must never be on together (up/down of a shutter) go in the same **Interlock group**.

ESPHome: [GPIO switch](https://esphome.io/components/switch/gpio/).

## Output

A pin you drive yourself, not one of the board's relays.

- **A pin cannot power a load:** 3.3 V, about 10 mA. It drives an LED (with a resistor, about 330 Ω) or the input of
  something that switches the load.
- **A relay module:** take one with its own transistor and diode ("relay module", 3.3 V or 5 V logic), not a bare
  relay.
- **A DC load** (a 12 V LED strip, a fan): a **logic-level MOSFET** on the low side, gate through 100 Ω with 10 kΩ to
  GND; a flyback diode if the load is inductive.
- **Active-low:** tick **Inverted** if your module switches on when the pin is LOW.

ESPHome: [GPIO switch](https://esphome.io/components/switch/gpio/).

## Input

The node reads a contact or a signal as on or off.

- **A dry contact** (a switch, a float, a relay contact): between the pin and **GND**, with **Pull: up**. Closed reads
  ON.
- **The internal pull-up is weak** (about 45 kΩ). On a long cable, add an external **4.7–10 kΩ** to 3.3 V, and use
  twisted or shielded wire.
- **GPIO34–39 on the ESP32 have no internal pull-up:** fit an external resistor.
- **A 12 V or 24 V signal** never goes straight to a pin: use the board's **optocoupled input**, or an optocoupler or
  divider of your own.
- **Debounce** (50 ms by default) hides contact bounce. Raise it for a slow mechanical contact; lower it only for fast
  signals.

ESPHome: [GPIO binary sensor](https://esphome.io/components/binary_sensor/gpio/).

## 1-Wire (DS18B20)

Temperature sensors, several on one wire, each found by its own address.

- **Three wires:** GND, DATA, and VDD to **3.3 V**. Do not use "parasite power" (two wires): it is unreliable.
- **One 4.7 kΩ pull-up** from DATA to 3.3 V per bus, not per sensor. Many boards have it on their 1-Wire terminal (the
  profile says *on-board pull-up*).
- **Long runs:** twisted pair (DATA with GND), sensors one after the other along the cable, not in a star. Up to about
  20–30 m works; beyond that, lower the pull-up to 2.2 kΩ or split into two buses.
- **Finding them:** save, build and update the node with the bus. It reports what it finds, and the wizard offers each
  sensor to **Add**. **Rescan** after plugging in another.

ESPHome: [1-Wire bus](https://esphome.io/components/one_wire/), [DS18B20](https://esphome.io/components/sensor/dallas_temp/).

## Analog input

The node measures a voltage, or a current through a resistor.

- **The pin itself takes 0 to about 3.1 V** (ESP32, 12 dB attenuation), and is most accurate between about 0.15 V and
  2.5 V.
- **A board's 0–10 V or 0–5 V terminal** has a divider in front of the pin; its profile carries the factor, so the
  wizard shows volts at the terminal.
- **A 4–20 mA terminal** has a resistor (a shunt, often 150 Ω) to GND: 4 mA reads 0.6 V, 20 mA reads 3.0 V. A 2-wire
  transmitter is powered in series by the loop (24 V → transmitter → terminal); a 3- or 4-wire one has its own supply
  and a common GND with the board.
- **Never more than the terminal's range.** Over 3.3 V on the pin damages the chip.
- **ADC2 pins do not work with Wi-Fi on** (ESP32, S2): use ADC1 pins (the wizard warns).
- **Check against a meter** once, and set **multiply / offset** if it is off.

ESPHome: [ADC sensor](https://esphome.io/components/sensor/adc/).

## Pulse counter

Counts pulses: an energy meter's S0 output, a water meter's reed contact, a flow sensor.

- **S0 output** (an open collector): **S0+ to the pin** with **Pull: up**, **S0− to GND**. Each pulse pulls the pin
  low.
- **A reed contact:** like a dry contact (Input above).
- **A flow sensor with a Hall output:** usually 5 V; power it at 5 V but feed its output through a divider or a
  level shifter, never straight.
- **Scale:** the meter's pulses per unit (1000 imp/kWh) become **multiply**, to read the unit you want.

ESPHome: [pulse counter](https://esphome.io/components/sensor/pulse_counter/).

## PWM output

A pin that switches on and off fast, as a level from 0 to 100 %.

- **An LED strip or a fan:** through a **logic-level MOSFET**, as for an Output.
- **A 0–10 V dimmer or a drive input** does not take PWM directly: use a **PWM to 0–10 V converter** module, or a
  board with a real 0–10 V output (DAC below).
- **Frequency:** 1 kHz suits most; a fan may want 25 kHz; an LED strip that flickers on camera wants several kHz.
- **It goes to 0 %** by the fail-safe when the node loses the broker.

ESPHome: [LEDC output](https://esphome.io/components/output/ledc/).

## DAC output (0–10 V)

A level as a voltage: the speed reference of a drive, a valve actuator, a dimmer.

- **A control signal, not power:** a 0–10 V output gives a few mA. Wire it to the device's **control input** (0–10 V
  IN and its common), never to a load.
- **Common ground:** the board's GND and the device's 0–10 V common must be connected.
- **The ESP32's own DAC** (GPIO25/26) gives 0 to about 3.3 V only; a board's 0–10 V terminal has an amplifier or a
  GP8403 chip, and its profile sets the range.
- **It goes to 0** by the fail-safe when the node loses the broker. Check that 0 V is the safe state of the device.

ESPHome: [ESP32 DAC](https://esphome.io/components/output/esp32_dac/), [GP8403](https://esphome.io/components/output/gp8403/).

## Buzzer

A sounder on the node itself: MBG sets a pattern, and the node warns on its own when it has lost the gateway
([ADR 0011](adr/0011-local-annunciation-and-frost-guard.md)).

- **On a board's buzzer pin** (the KC868-A4's GPIO18, through a transistor) nothing is wired.
- **Your own:** never straight from the pin. An **active** buzzer (it sounds on DC) through an NPN transistor or a
  small MOSFET, with a diode across it; leave **Tone** at 0. A **passive** one (a bare piezo or speaker) needs a tone:
  set **Tone** (2–4 kHz suits most piezos).
- **A mute button:** any input of the node (a push button to GND on an optocoupled input) chosen as **Mute input**.
- **It boots silent** and never restores a pattern after a restart.

ESPHome: [template select](https://esphome.io/components/select/template/), [GPIO output](https://esphome.io/components/output/gpio/).

## RS485 bridge

The node passes an RS485 bus to the gateway, which reads the Modbus devices on it ([rs485-bridge.md](rs485-bridge.md)).

- **Two wires, A and B,** twisted pair, with the **GND** (or the cable's shield) as the common reference. Vendors name
  them differently (A/B, D+/D−, 485+/485−). If nothing answers, swap A and B: it does no harm.
- **A line, not a star:** from one device to the next. Short stubs only.
- **Terminate both ends** of the line with **120 Ω** between A and B, and nowhere else. Many boards and devices have a
  switch or jumper for it.
- **The same baud rate, parity and stop bits** on every device and on the bridge.

ESPHome: [UART](https://esphome.io/components/uart/).

## CAN bus

Batteries, inverters and vehicles talk CAN ([can-bus.md](can-bus.md)).

- **CAN-H and CAN-L,** twisted pair, and a **common GND** with the other devices.
- **120 Ω at each end** of the bus. With everything off, H to L measures **60 Ω** when both ends are terminated, 120 Ω
  when one is missing.
- **The bit rate must match** the bus (250 or 500 kbit/s for most batteries). A wrong rate disturbs everyone on the
  bus.
- **Listen first:** a new CAN bus is listen-only (it does not even acknowledge). Allow sending only when you know what
  you will send.

ESPHome: [CAN bus](https://esphome.io/components/canbus/).
