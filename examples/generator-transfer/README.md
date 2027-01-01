# Grid to generator and back

When the grid goes, this board opens the grid contactor, starts a generator, and moves the load to it. When the grid has
been good for five minutes it moves the load back, lets the generator cool, and stops it. It needs no network and no
gateway to do that; with [Multi-Bus Gateway](https://github.com/sm26449/multi-bus-gateway) you see it and can ask for a test run.

> **Preview.** The logic is tested in simulation (thousands of random faults, broken and shorted wires, welded contacts), and
> this configuration compiles and runs on a computer. **It has not yet run on a real panel.** If you build one, tell us how it went.

> **This is work on 230/400 V. It can kill.** Not you alone: a generator that reaches the grid energises the line on which
> somebody is repairing the fault. The panel is designed, wired and measured by a licensed electrician, to the rules of
> your country; your grid operator may have to be told, or to approve it. In doubt, buy a certified transfer switch
> (IEC 60947-6-1) and use this board only to start the generator and to watch.

**Is it for you?** Not if your hybrid inverter has its own generator input: use that. Nor, without changes, for a generator
that lacks electric start or a two-wire remote contact ("dry contact closed = run").

[Română](README.ro.md)

## What keeps the two sources apart

Three barriers. **The first two are wiring and must be there; the board is only the third.**

1. **Mechanical interlock** between the two contactors: a kit of the same maker, for that pair.
2. **Electrical interlock**: an NC *mirror* contact of each contactor in the coil circuit of the other. An ordinary auxiliary
   can close again although one power contact is welded; a mirror contact cannot.
3. **The board** closes the generator side only while the grid contactor is *proven* open, by a contact that is closed when
   it is open. A broken wire reads as "not proven", and nothing is closed.

## Parts

| | |
|---|---|
| Board | KinCony KC868-A6 (ESP32, 6 relays, 6 inputs) |
| Its supply | 12 V DC, regulated, from a small DC UPS with its own battery. Its charger is fed from the **load side**, after K1 and K2, so that the generator charges it too. Not from the generator's starter battery: its voltage dips at every start. Fit a fuse or a switch, so that the board can be switched off by hand |
| K1, K2 | two contactors, AC-1 rating for the whole load, and AC-3 for the motors in it; with the maker's mechanical interlock kit. Neutral switched too: **2 poles** for single phase, **4** for three phases. Each needs at least two NC auxiliaries that are *mirror contacts* (IEC 60947-4-1, annex F); K2 needs a third if inverters are on the load side |
| Grid protection relay | watches voltage, frequency and phases; two contacts, open when it has no supply. Set its reconnection time **shorter than `grid_lost`**: otherwise every short dip starts the generator (if your operator asks for a longer one, raise `grid_lost` above it). `grid_back` is counted after it |
| Generator voltage relay | at the generator's terminals, before K2; voltage **and frequency**, on three phases all of them and their order; one contact |
| Interposing relays | when a contactor's coil takes more than the board's relays can switch (look at the AC-15 value, not at the 10 A). The one for R1 is driven by R1's **NO** contact and has its own **NC** contact in K1's coil circuit, so that without supply the grid side still works. On every AC coil an RC suppressor or a varistor, across the coil and never across a contact |
| Selector | AUTO / OFF, three contacts |
| Protection | a circuit breaker before each contactor; RCDs that still work with the generator's earthing |

## Wiring

Coils (A1–A2). Each coil is fed **by its own source**, so a contactor drops by itself when that source is gone:

```text
GRID L ──[main breaker]──┬── K1, main contacts ── load
                         ├── protection relay: measures here
                         └──[control fuse]──[protection relay]──[R1: COM–NC]──[K2 mirror NC]──( K1 coil )── GRID N

GEN  L ──[main breaker]──┬── K2, main contacts ── load
                         ├── generator voltage relay: measures here
                         └──[control fuse]──[selector AUTO]──[R2: COM–NO]──[K1 mirror NC]──( K2 coil )── GEN N

                     K1  ══ mechanical interlock ══  K2

generator's remote start ──[selector AUTO]──[R3: COM–NO]── generator's remote start
```

GRID N and GEN N are taken before the contactors, each from its own source. Both relays measure after the main breaker and
before the contactor. So a grid breaker that trips also starts the generator: if a short circuit in the load tripped it,
the generator gets the same short circuit, and its own breaker must be able to clear it.

R1 is used on its **NC** contact: with the board without supply, the grid side works as if the board were not there. If the
board hangs with R1 energised, OFF may not release it: switch off the board's supply.

| Relay | Energised when | Goes to |
|---|---|---|
| R1 | the grid side is held open | its **NC** contact, which then opens K1's coil circuit |
| R2 | the generator side is to be closed | its NO contact, in K2's coil circuit |
| R3 | the generator must run | its NO contact, to the remote start |
| R4 | there is a fault | horn or lamp |
| R5 | on the grid | inverters may run (below) |

| Input (contact to GND) | Closed means | From |
|---|---|---|
| DI1 | the grid is good | the protection relay's second contact |
| DI2 | K1 is **open** | an NC mirror contact of K1, not the one in K2's coil |
| DI3 | K2 is **open** | an NC mirror contact of K2, not the one in K1's coil |
| DI4 | the generator gives voltage | the generator's voltage relay |
| DI5 | the generator has an alarm | its alarm contact; nothing if it has none |
| DI6 | selector on AUTO | the selector's third contact |

The inputs work at 12 V and a few mA. Choose auxiliary contacts rated for that (many power contactors ask for at least 17 V
and 5 mA), or put a small relay with gold-plated contacts between, energised **while the contactor is open**, so that a
broken wire still reads "not proven". Keep these wires apart from the 230 V ones, and do not mix the two voltages in one
auxiliary block unless its maker allows it.

**Solar inverters.** A grid-tied inverter on the load side takes a generator for the grid and pushes power into it, which can
destroy it. The safe place for it is the **grid side** of K1. If it must stay on the load side, put a contactor in its AC
line, with the coil fed through R5 **in series with one more NC auxiliary of K2**, so that one welded relay is not enough.
R5 opens as soon as the grid is lost, and when the board is off. An enable input on the inverter is an addition to this,
not a replacement.

**Hybrid inverters and batteries.** The backup output of a hybrid inverter is a third source. This panel keeps only two
apart: never connect that output to the load side of K1 and K2.

**Three phases.** The generator's phase order must be the same as the grid's; check it before K2 closes for the first time.
Do not bridge the phases to feed a three-phase panel from a single-phase generator: the shared neutrals can be
overloaded, and three-phase motors must not run on it.

**Earthing: the electrician decides this before buying the contactors.** PE is never switched, and neither is a PEN: split it
into PE and N before K1. While the generator feeds the load, the protection may not depend on the grid's earth: the
installation needs its own earth electrode. The generator's neutral is tied to earth at **one** point, on the generator's
side of K2. With a generator whose winding is not tied to earth, an RCD does not trip. A small generator may not give
enough current to trip a breaker on a short circuit: disconnection has to be checked on the generator too, not only on the grid.

**The generator itself:** outdoors, away from windows and doors. Its exhaust kills without smell; fit a carbon monoxide alarm inside.

## Installing

1. Copy this folder next to your ESPHome configurations, and fill `secrets.yaml` (`wifi_ssid`, `wifi_password`,
   `ota_password`, `mqtt_host`, `mqtt_username`, `mqtt_password`).
2. Set the times at the top of `generator-transfer.yaml`. With motors in the load, raise `dead_time`.
3. `esphome run generator-transfer.yaml`, over USB, **with nothing wired to the relays**.
4. In MBG: **Devices → Add device**, template *Generator transfer (ESP32)*, your broker, topic `generator/transfer/#`.
   To send commands, enable commands on the device.

The broker account needs to write `generator/transfer/state` and `generator/transfer/status`, and to read
`generator/transfer/cmd`. **Whoever can write to that last one can start your generator.** Give the board its own account,
and let only the gateway write to this topic.

## Before the load depends on it

With the load off, in this order. Stop at the first one that does not do what it says.

**Everything dead:** both main breakers open and locked, the generator locked out at the generator, inverters disconnected,
the board without supply. Check that there is no voltage.

1. **Mechanical interlock:** press K1 in; K2 cannot be pressed. Then the other way.
2. **Mirror contacts, with a meter at the board's terminals:** DI2 to GND closed when K1 is open, open when K1 is pressed. The
   same for DI3 and K2.
3. **Electrical interlock, with a meter:** from R1's NC terminal to K1's coil: closed; press K2: open. From R2's NO terminal to
   K2's coil: closed; press K1: open.
4. **Selector on OFF, with a meter:** K2's coil circuit and the remote-start circuit are both open at the selector.

**Grid on, generator still locked out:**

5. **Board without supply:** K1 closes, after the protection relay's own time.
6. **Trip the protection relay** (its test button or its thresholds), breaker closed: K1 opens at once. Put it back.
7. **Board on, AUTO:** after 5 seconds the state is *on grid*; only R5 is energised.
8. **Bridge DI2 to GND:** after `grid_close` (15 s) the fault is *grid contactor did not close*. Take the bridge off and clear the fault.

**Generator unlocked:**

9. **A test run** (from MBG, or `test 1` on the `cmd` topic): the generator starts and gives voltage; K1 does not move. Before
   K2, measure voltage and frequency, that L and N are not swapped and, with three phases, that the phase order is the same as
   the grid's. Close the generator's alarm contact: the fault is *generator reports a fault* and the generator stops. Open it
   and clear the fault.
10. **Open the grid breaker:** K1 opens **at once**. After `grid_lost`, the start, `warm_up` and `dead_time`, K2 closes.
    **Between the open breaker and K1**, measure every conductor, the neutral too: no voltage. R5 is not energised.
11. **On the generator:** voltages at the load side, the RCDs' test with an instrument, and the disconnection on a fault.
12. **Close the grid breaker:** after the protection relay's time and `grid_back`, K2 opens, and K1 closes **`dead_time` later**.
    If K1 follows at once, R1 is not in its coil circuit. The generator stops after `cool_down`.
13. **Take the wire off DI2 at the board, then open the grid breaker:** the generator starts, but K2 **stays open**; the fault is
    *grid contactor did not open*. Put the wire back; turn the selector to OFF and back to AUTO.
14. **On the generator, turn the selector to OFF:** K2 opens at once and the generator stops. Back to AUTO.
15. **On the generator, take the board's supply away:** K2 opens and the generator stops; K1 closes if the grid is there.

Then with the load. Do a test run every month, or it will not start on the day you need it. A test run does not move the
contactors: twice a year, open the grid breaker and let it do a whole transfer. Once a year, repeat steps 1 to 4.

## What it does, exactly

| State | Goes on when |
|---|---|
| starting up | 5 s |
| off | the selector is on AUTO |
| on grid | the grid is gone |
| grid lost | it stayed gone 10 s |
| starting generator | it gives voltage; if not in 60 s, it is stopped |
| waiting to start again | 15 s; three attempts in all |
| warming up | its voltage held 30 s without a break; if the grid is back by now, the load never moves |
| opening grid side | K1 proven open for the whole dead time |
| closing generator side | K2 no longer reads open |
| on generator | the grid has been good for 5 minutes **without a break**; or its voltage was gone for 2 s (a new start); or K2 fell off (back after the dead time, once its voltage has been steady as long as a warm-up; the third time it is a fault) |
| opening generator side | K2 proven open for the whole dead time |
| cooling down | 3 minutes, with K1 released to close |
| test run | 10 minutes, or stopped from MBG, without cooling down; a lost grid uses the generator |

**A fault** stops the generator, sounds the horn, and waits for a person. **The grid can still return to the load** by itself, with one
exception: while K2 is not proven open. A fault is kept over a restart. Clear it from MBG, or by turning the selector to OFF
for two seconds and back; if the grid is still away, the generator then starts again.

| Fault | Look at |
|---|---|
| generator did not start | fuel, battery, its own switch on AUTO, the remote-start wires, DI4 |
| generator reports a fault | its panel |
| generator stopped under load | overload, fuel; comes after the last attempt, or when a dip made K2 fall off three times |
| grid contactor did not open | a welded K1, or the wire of DI2 |
| generator contactor did not close | K2's coil and its fuse, the generator's breaker, the interlocks, the selector's contact, the wire of R2 |
| **generator contactor did not open** | a welded K2, or the wire of DI3 (also one that broke earlier, once the board restarts during an outage). **The grid is held off until DI3 says that K2 is open**; neither a reset nor OFF changes that. Lock the generator before you open the panel. If K2 is open and only the wire is broken, switching the board off gives the grid back |
| both contactors read closed | K1 closed, or its contact was lost, while on the generator |
| generator contactor not proven open | the wire of DI3, or K2 stuck, with the load on the grid |
| inputs not readable | the board: its input chip does not answer. On the generator, the grid can return two minutes later |
| grid contactor did not close | K1's coil, its fuse, R1's contact, or **the wire of DI2 touching GND**. With a timer on K1's coil, raise `grid_close` above it |
| relays not reachable | the board: its relay chip does not answer, and the relays may have stayed as they were. It restarts itself once a minute to free the chip. **Switch off its supply** |

Some things are said as a **warning**, without a horn and without stopping anything: the last test run failed; the generator gives
voltage although nobody asked for it (started by hand, or R3 stuck); the selector is on OFF, the grid is good and K1 is
still open; the grid is gone and the automatic start is blocked.

- **Blocking the automatic start** (from MBG) is not a safety lock. To work on the generator, lock it out at the generator.
- **OFF acts at once:** the generator stops without cooling down.
- **A wire of DI3 that touches GND** is noticed only when K2 closes. That is what the two interlocks and the yearly check are for.
- **A stuck R2** lets K2 close as soon as the generator gives voltage and K1 is open: the interlocks still keep the sources apart, but
  not the warm-up. The board says *generator contactor not proven open* and stops the generator.
- **If the board loses its supply while on the generator**, K2 opens and K1 follows as soon as the interlock lets it, without
  the dead time. With motors in the load, add an on-delay timer in K1's coil circuit.
- **Do not update the firmware while on the generator:** it stops the generator first, and the load has no supply until it has started again.
- **Never send a command as retained:** one kept by the broker would be handed over at every reconnection. In the first 10 seconds after
  connecting the board takes none but the stop of a test.
- **A grid that comes and goes every few seconds** never starts the generator: the protection relay's reconnection time is what steadies it.
- **A board that no longer starts** is written again over USB: it does not wait for an update, because nobody would control the relays.

## Changing it

`transfer.h` holds every decision and nothing of ESPHome. After any change, from the repository's root:

```bash
g++ -std=c++17 -O2 -I examples/generator-transfer tests/generator_transfer/sim.cpp -o /tmp/sim && /tmp/sim 2000
```

Another board: change the pins, and where `generator-transfer.yaml` reads the inputs and writes the relays. Keep `in.valid` and
`in.outputs` honest: an input that could not be read is not an open contact, and a relay that was not written may still be closed.
