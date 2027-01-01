# 0016 — Grid to generator: an example whose decisions run on the board

Date: 2026-12-31. Status: accepted (preview: not yet run on a panel).

## Context

An installation that already watches the grid can, with two contactors and one board, move its load to a generator when the
grid goes. People ask for it, and the wrong version of it kills: a generator that feeds the grid, or two sources closed
on each other. It must also work exactly when the network, the broker and the gateway may be down.

## Decision

- **An example, not a wizard feature:** `examples/generator-transfer/` is a complete ESPHome configuration for the KC868-A6 and
  one header. Whoever installs it reads the guide with it. The wizard has no box to tick for this.
- **The board decides; the gateway watches.** Losing Wi-Fi or the broker changes nothing (`reboot_timeout: 0s`). From MQTT
  come only a test run, a block, a reset and silence; none of them moves a contactor against the logic, and what
  starts something is not accepted in the first 10 seconds after connecting, when a broker hands over what it kept. Only the
  stop of a test is accepted at any time.
- **The wiring keeps the sources apart, the code is the third barrier:** mechanical interlock, electrical interlock, then the
  code. The guide refuses to be used without the first two.
- **Released means grid.** The grid contactor passes through an NC contact: a board without supply, on OFF or in fault leaves the
  grid side to the protection relay. The one exception: while the generator contactor is not proven open. A generator without voltage is no
  proof (its contactor may be welded, and the grid would then feed it); neither a reset nor OFF ends it, only the contact or the
  board's supply. The price is a dark load when only the wire of that contact is broken, until a person comes.
- **Proven, not assumed.** Contactors are read through NC mirror contacts, closed when the contactor is open. The generator side is
  closed only while that contact *is* closed, looked at in every step and not only at the transition. A broken wire blocks, it
  does not permit.
- **An expander that was not read is not an input.** ESPHome gives `false` for a failed read, which on an inverted pin is "contact
  closed": all contactors "proven open"; its cache can mix two reads, and one failure at start switches the component off
  until the next restart. So both expanders are spoken to directly (`i2c_device`): one byte is all inputs at one moment, and the
  answer says whether it was read (`in.valid`) or taken (`in.outputs`).
- **Time counts only while somebody looks.** The clock of the decisions stands still while inputs are not read, so nothing is
  "open for three seconds" on the strength of a silence. Up to 250 ms the last look holds; then the generator side is let go
  and comes back through the whole way; after 3 s it is a fault.
- **One unread exception to "proven":** when the inputs die on the generator, the grid side is let go two minutes after the generator
  was last asked to run. A dead chip would otherwise leave the load dark beside a good grid; the interlocks remain.
- **The grid side is watched too.** Grid good, nobody holding it, contactor open: a fault. It is a load left dark, or a contact
  shorted to "open", which would make the proof worthless.
- **A contactor that fell off is not closed again at once:** dead time, and a steady voltage as long as a new warm-up; three times in an outage is a fault.
- **A failed test is a warning,** not a fault: it must not take the generator away from the next outage.
- **The relays outlive a restart of the ESP32** (the expander keeps its supply). Until the first good look the grid side stays held for at
  least the dead time, and after *generator contactor did not open* for as long as it takes; an update leaves that one relay as it is.
- **Outputs are written in every step,** all of them in one byte. No safe mode: it would wait for an update with the relays as they were.
- **A fault is kept** over a restart and waits for a person. The grid still comes back by itself.
- **The logic knows nothing of ESPHome,** so the same file runs against a simulated panel, with contacts that weld, wires that break and
  restarts, in random order.

## Alternatives

- **Rules in the gateway:** needs the network and the gateway at the worst moment, and a rule engine is not made for interlocks.
- **ESPHome switches with `interlock:` and delays in scripts:** no feedback, and a script cannot be tested without the board.
- **A certified transfer switch:** better where it can be had. The guide says so, and the board can then only start the generator.

## Review

Three independent reviews before the first release (logic against a simulated panel, an electrician's reading of the guide, a
safety review) found the points above from "a generator without voltage is no proof" on; the first version had released the grid
side onto a welded contactor three seconds after the generator stopped, and the simulator hid it behind its own interlock.
A second round over the rewritten logic found the restart that keeps its relays and inputs read only now and then.
Every point has a scenario in `sim.cpp`, and each line of the logic was taken out in turn to see one of them fail.

Left to the wiring, and said in the guide: a welded R2 (its contactor would close as soon as the generator gives voltage; the
interlock and the grid contactor's own state decide), a shorted generator contact, the dead time when the board loses its supply.

## Tests

`tests/test_generator_transfer.py` (the simulator, the promises between the files), `scripts/test_firmware.sh` (*generator*: the
configuration as written, on the host platform).
