// multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// The transfer logic against a simulated panel: what each source and contactor does, wires that break, contacts
// that weld. Built and run by tests/test_generator_transfer.py.
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <random>
#include <string>
#include "transfer.h"
using namespace transfer;

struct Contactor {
  bool closed = false, welded = false, stuck = false;
  int t = 0;
  void coil(bool on) {                             // 60 ms to pull in, 30 ms to let go
    if (on == closed || (closed && welded) || (on && stuck)) { t = 0; return; }
    if ((t += 10) >= (on ? 60 : 30)) closed = on, t = 0;
  }
};

struct Panel {
  Config cfg;
  Transfer *logic;
  uint32_t now = 0xFFFFF000u;                      // the 32-bit clock turns over during the first run
  bool interlock = true;                           // the mechanical and electrical one, of the wiring
  bool grid = true, auto_ = true, gen_fault = false, valid = true, outputs = true;
  bool wire1 = true, wire2 = true;                 // of the two mirror contacts
  bool short1 = false, short2 = false;             // and what a wire touching GND does: always "open"
  bool gen_starts = true, by_hand = false, dip = false;
  int start_after = 4000, turning = 0, coast = 0, lag = 0, late = 0;     // lag: ms an interposing relay adds before K2 lets go
  bool volts = false;
  Contactor k1, k2;
  Out o{}, seen{};
  int both = 0, closings = 0;
  int64_t clock = 0, opened1 = -99999, opened2 = -99999, gap = 1 << 30;      // shortest time between one side open and the other closed
  std::string broke;

  explicit Panel(Config c = {}) : cfg(c), logic(new Transfer(c)) { k1.closed = true; }
  ~Panel() { delete logic; }
  void reboot(int dead = 0, bool power = true) {   // for `dead` ms nobody looks; the relays fall only when the supply was lost
    const uint8_t c = logic->cause();
    if (power) o = Out{};
    for (int i = 0; i < dead; i += 10) tick(false);
    delete logic; logic = new Transfer(cfg); logic->restore(c);
  }

  void tick(bool alive = true) {
    now += 10;
    if ((outputs ? o.run_gen : seen.run_gen) && gen_starts) { if ((turning += 10) >= start_after) volts = true, coast = 1000; }
    else { turning = 0; if (coast > 0) coast -= 10; else volts = false; }
    if (outputs) seen = o;                         // relays that take no write stay as they were
    const bool u = (volts || by_hand) && !dip;
    const bool c1 = grid && !seen.hold_grid && (!interlock || !k2.closed);
    bool r2 = seen.close_gen;
    if (r2) late = lag; else if (late > 0) late -= 10, r2 = true;
    const bool c2 = u && r2 && (!interlock || !k1.closed);
    const bool was1 = k1.closed, was2 = k2.closed;
    k1.coil(c1), k2.coil(c2), clock += 10;
    if (was1 && !k1.closed) opened1 = clock;
    if (was2 && !k2.closed) opened2 = clock;
    if (!was1 && k1.closed) gap = std::min(gap, clock - opened2);
    if (!was2 && k2.closed) gap = std::min(gap, clock - opened1), closings++;
    if (k1.closed && k2.closed) both++;
    if (!alive || clock % 50) return;              // the board looks every 50 ms
    In in{valid, auto_, grid, short1 || (wire1 && !k1.closed), short2 || (wire2 && !k2.closed), u, gen_fault, outputs};
    const bool held = o.hold_grid;
    o = logic->step(in, now);
    if (o.close_gen && !(o.hold_grid && (!in.valid || in.grid_open))) broke = "generator side asked for without the grid side proven open";
    if (held && !o.hold_grid && k2.closed && !short2 && valid) broke = "grid side let go onto a closed generator contactor";
    if (o.pv && ((k2.closed && !short2) || o.close_gen || o.hold_grid)) broke = "inverters allowed on the generator";
    if ((logic->state() == FAULT || logic->state() == OFF) && (o.run_gen || o.close_gen)) broke = "runs in fault or off";
  }
  void run(int ms) { for (int i = 0; i < ms; i += 10) tick(); }
  bool until(State s, int ms) { for (int i = 0; i < ms; i += 10) { if (logic->state() == s) return true; tick(); } return false; }
  bool fault(Cause c, int ms) { return until(FAULT, ms) && logic->cause() == c; }
};

static int bad = 0;
static void check(const char *what, bool ok, Panel &p) {
  if (!p.broke.empty()) ok = false;
  printf("%s %s", ok ? "PASS" : "FAIL", what);
  if (!ok) { bad++; printf("  [%s, %s; k1 %d k2 %d hold %d close %d run %d; starts %u closings %d gap %d; %s]", text(p.logic->state()), text(p.logic->cause()), p.k1.closed,
                           p.k2.closed, p.o.hold_grid, p.o.close_gen, p.o.run_gen, (unsigned) p.logic->starts(), p.closings, int(p.gap), p.broke.c_str()); }
  printf("\n");
}
static bool on_gen(Panel &p, int ms = 150000) { return p.until(ON_GEN, ms); }

int main(int argc, char **argv) {
  { Panel p; p.run(10000); check("at rest the board does nothing", p.logic->state() == GRID && !p.o.hold_grid && !p.o.run_gen && !p.o.close_gen && p.o.pv && p.k1.closed, p);
    p.grid = false; p.run(5000); p.grid = true; p.run(3000);
    check("a short dip starts nothing", p.logic->state() == GRID && p.logic->starts() == 0, p);
    p.grid = false; check("a lost grid ends on the generator", on_gen(p) && p.k2.closed && !p.k1.closed && p.o.hold_grid && !p.o.pv, p);
    p.grid = true; p.run(200000); check("a grid just back is not trusted yet", p.logic->state() == ON_GEN, p);
    p.grid = false; p.run(1000); p.grid = true; p.run(250000); check("and a flicker starts the count again", p.logic->state() == ON_GEN, p);
    p.run(60000); check("then the load goes back, and the generator cools down", p.logic->state() == COOLING && p.k1.closed && !p.k2.closed && p.o.run_gen, p);
    p.run(180000); check("and stops", p.logic->state() == GRID && !p.o.run_gen && !p.volts, p);
    check("the two sides were never closed together", !p.both, p); }
  { Panel p; p.interlock = false; p.run(6000); p.grid = false; on_gen(p); p.grid = true; p.run(400000); p.grid = false; p.run(100000); p.auto_ = false; p.grid = true; p.run(20000);
    check("nor when the wiring has no interlock (the logic alone)", !p.both && p.k1.closed && p.logic->state() == OFF && !p.o.hold_grid, p);
    check("and the load rests for the dead time each way", p.gap >= 2900, p); }

  // the generator
  { Panel p; p.gen_starts = false; p.run(6000); p.grid = false; check("a generator that does not start: three times, then a fault", p.fault(NO_START, 400000) && p.logic->starts() == 3 && p.o.horn, p);
    p.logic->silence(); p.run(100); check("the horn can be silenced, the fault stays", !p.o.horn && p.logic->state() == FAULT, p);
    p.grid = true; p.run(2000); check("the grid still comes back by itself", p.k1.closed, p);
    p.reboot(3000); p.run(8000); check("a restart does not forget a fault", p.logic->state() == FAULT && p.logic->cause() == NO_START, p);
    p.logic->ask_reset(); p.run(8000); check("a reset does", p.logic->state() == GRID, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.gen_starts = false; p.run(4000); check("a generator that dies under load is taken off", !p.k2.closed && !p.o.close_gen, p);
    p.gen_starts = true; check("and started again", on_gen(p), p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); const int64_t t0 = p.clock; p.dip = true; p.run(600); p.dip = false; p.run(1000);
    check("a dip that drops its contactor: not back on at once", !p.k2.closed && !p.o.close_gen && p.logic->state() == OPEN_GEN && p.o.run_gen, p);
    check("but once it has been steady as long as a new start", on_gen(p) && p.clock - t0 > 30000 && p.logic->starts() == 1, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); for (int i = 0; i < 3600 && p.logic->state() != FAULT; i++) { p.dip = true; p.run(300); p.dip = false; p.run(700); }
    check("dips one after the other do not hammer the contactor", p.closings <= 4 && p.logic->state() != ON_GEN, p); }
  { Panel p; p.run(6000); p.grid = false; for (int i = 0; i < 4 && p.logic->state() != FAULT; i++) { if (!on_gen(p)) break; p.run(5000); p.dip = true; p.run(600); p.dip = false; p.run(500); }
    check("a contactor that falls off three times in one outage is a fault", p.logic->state() == FAULT && p.logic->cause() == GEN_LOST && p.closings == 3, p); }
  { Panel p; p.run(6000); p.grid = false; p.until(WARMING, 60000); p.run(25000); p.dip = true; p.run(600); p.dip = false; p.run(20000);
    check("a dip while it warms up starts the count again", p.logic->state() == WARMING, p); }
  { Panel p; p.run(6000); for (int i = 0; i < 2; i++) { p.gen_starts = false; p.grid = false; p.run(140000); p.grid = true; p.run(5000); }
    p.gen_starts = true; p.grid = false; check("each outage has its own attempts", on_gen(p), p); }
  { Panel p; p.run(6000); p.grid = false; p.until(OPEN_GRID, 90000); p.gen_starts = false; p.run(10000); p.gen_starts = true;
    check("it stalls while the grid side opens: a new start, not a fault", on_gen(p) && p.logic->starts() == 2, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.gen_fault = true; p.run(50); p.gen_fault = false; p.run(1000); check("a glitch on its alarm contact is not an alarm", p.logic->state() == ON_GEN && p.k2.closed, p);
    p.gen_fault = true; p.run(400); check("its own alarm stops it at once", p.logic->state() == FAULT && p.logic->cause() == GEN_FAULT && !p.k2.closed && !p.o.run_gen, p);
    p.logic->ask_reset(); p.run(100); check("and cannot be reset while it lasts", p.logic->state() == FAULT, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.grid = true; p.until(GRID, 700000); p.by_hand = true; p.run(400000);
    check("a generator that does not stop is said, and the load stays on the grid", p.logic->state() == GRID && p.logic->warning() == GEN_RUNS && p.k1.closed, p); }
  { Config c; c.warm = 180000; Panel p(c); p.run(6000); p.grid = false; p.until(WARMING, 60000); p.grid = true; p.run(3000); p.grid = false; const int64_t t0 = p.clock;
    check("the grid back for a moment does not cut the warming short", on_gen(p, 400000) && p.clock - t0 > 170000, p); }
  { Panel p; p.run(6000); p.grid = false; p.gen_starts = false; p.run(75000); p.logic->block(true); p.run(120000);
    check("blocked while it waits to try again: no start", p.logic->starts() == 1 && !p.o.run_gen && p.logic->state() == GRID_LOST, p); }
  { Panel p; p.run(6000); p.logic->block(true); p.grid = false; p.run(200000); check("blocked: no start", p.logic->state() == GRID_LOST && !p.o.run_gen, p);
    p.logic->block(false); check("let go: it starts", on_gen(p), p); }

  // contactors and their contacts
  { Panel p; p.run(6000); p.k1.welded = true; p.grid = false; check("a grid contactor that does not open: the generator is not connected", p.fault(GRID_NOT_OPEN, 120000) && !p.k2.closed && !p.o.run_gen, p); }
  { Panel p; p.run(6000); p.wire1 = false; p.grid = false; check("a broken wire on its contact reads the same", p.fault(GRID_NOT_OPEN, 120000) && !p.k2.closed, p); }
  { Panel p; p.run(6000); p.short1 = true; check("a shorted wire on its contact is found while on the grid", p.fault(GRID_NOT_CLOSED, 20000) && p.k1.closed, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.k1.stuck = true; p.grid = true; check("a grid contactor that does not close is not called on grid", p.fault(GRID_NOT_CLOSED, 400000) && p.o.horn && !p.o.hold_grid, p); }
  { Panel p; p.run(6000); p.k2.stuck = true; p.grid = false; check("a generator contactor that does not close", p.fault(GEN_NOT_CLOSED, 120000), p);
    p.grid = true; p.run(5000); check("leaves the grid free to return", p.k1.closed, p); }
  for (bool interlock : {true, false}) {
    Panel p; p.interlock = interlock; p.run(6000); p.grid = false; on_gen(p); p.k2.welded = true; p.grid = true;
    check("a generator contactor that does not open", p.fault(GEN_NOT_OPEN, 400000) && !p.o.run_gen, p);
    p.run(600000); check("holds the grid side open, also with the generator stopped", !p.k1.closed && !p.both && p.o.hold_grid, p);
    p.logic->ask_reset(); p.run(1000); p.auto_ = false; p.run(20000); check("neither a reset nor the selector frees it", p.o.hold_grid && p.logic->cause() == GEN_NOT_OPEN, p);
    p.auto_ = true; p.run(1000); p.reboot(); p.run(20000); check("nor a restart", p.o.hold_grid && p.logic->cause() == GEN_NOT_OPEN, p);
    p.k2.welded = false; p.run(10000); check("only its contact, once it is open", p.k1.closed && !p.both, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.k2.welded = true; p.auto_ = false; check("welded, and the selector turned to OFF: said too", p.fault(GEN_NOT_OPEN, 20000) && p.o.hold_grid, p); }
  { Panel p; p.run(6000); p.wire2 = false; check("its contact lost while on grid: said, and the grid stays", p.fault(GEN_SIDE_UNEXPECTED, 3000) && p.k1.closed && !p.o.hold_grid, p);
    p.grid = false; p.run(5000); p.grid = true; p.run(5000); check("and still returns after an outage", p.k1.closed, p); }
  { Panel p; p.interlock = false; p.lag = 80; p.run(6000); p.grid = false; p.until(CLOSE_GEN, 90000); p.run(150); p.auto_ = false; p.grid = true; p.run(20000);
    check("let go while it is closing: the dead time counts from there", !p.both && p.k1.closed && p.gap >= 2900, p); }
  { Panel p; p.short2 = true; p.interlock = false; p.run(6000); p.grid = false; p.until(CLOSE_GEN, 90000); p.grid = true; p.run(30000);
    check("its contact shorted: not taken for closed, and the dead time kept", p.logic->cause() == GEN_NOT_CLOSED && p.k1.closed && !p.both && p.gap >= 2800, p); }

  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.k2.welded = true; p.gen_fault = true; p.fault(GEN_FAULT, 1000); p.run(10000);
    check("an alarm, and then a contactor that stays closed: the worse one is said", p.logic->cause() == GEN_NOT_OPEN && p.o.hold_grid, p); }
  { Panel p; p.interlock = false; p.run(6000); p.grid = false; on_gen(p); p.k2.welded = true; p.grid = true; p.fault(GEN_NOT_OPEN, 400000); p.reboot(3000); p.run(1000);
    check("welded, a restart, and no interlock in the wiring: the grid side is opened again", p.o.hold_grid && !p.k1.closed, p); }
  { Panel p; p.interlock = false; p.run(6000); p.logic->block(true); p.grid = false; p.run(500); p.by_hand = p.k2.closed = p.k2.welded = true; p.run(3000); p.by_hand = false; p.run(5000); p.grid = true; p.run(20000);
    check("a generator contactor pushed in by hand keeps the grid away", p.o.hold_grid && !p.both && p.logic->cause() == GEN_NOT_OPEN, p);
    p.logic->ask_reset(); p.run(200); check("and is not reset away", p.logic->state() == FAULT, p); }

  // the board itself
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.valid = false; p.run(200); p.valid = true; p.run(100); check("a few reads lost change nothing", p.k2.closed && p.closings == 1 && p.logic->state() == ON_GEN, p);
    p.valid = false; p.run(400); check("inputs that cannot be read take the generator side off", !p.o.close_gen && !p.k2.closed, p);
    p.valid = true; check("and it comes back through the whole way, not at once", on_gen(p) && p.closings == 2 && p.gap >= 2900, p);
    p.valid = false; p.run(4000); check("for 3 seconds they are a fault", p.logic->state() == FAULT && p.logic->cause() == INPUTS_LOST && p.o.hold_grid, p);
    p.grid = true; p.run(60000); check("the grid side is not let go on what was not read", p.o.hold_grid, p);
    p.run(70000); check("but once the generator must have stopped", !p.o.hold_grid && p.k1.closed && !p.both, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.k2.welded = true; p.by_hand = true; p.grid = true; p.fault(GEN_NOT_OPEN, 400000); p.valid = false; p.run(600000);
    check("known not to have opened, then unread: never let go", p.o.hold_grid && !p.both, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.grid = true; for (int i = 0; i < 1000; i++) { p.valid = false; p.run(50); p.valid = true; p.run(950); }
    check("a lost read now and then does not keep the load on the generator", p.logic->state() == GRID && p.k1.closed && p.closings == 1, p); }
  { Panel p; p.run(6000); p.k1.welded = true; p.grid = false; p.fault(GRID_NOT_OPEN, 120000); p.valid = false; p.reboot(3000); p.run(4000); p.valid = true; p.run(8000);
    check("a restart with the first reads lost keeps the fault", p.logic->state() == FAULT && p.logic->cause() == GRID_NOT_OPEN && p.logic->starts() == 0, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.grid = true; p.until(OPEN_GEN, 400000); p.valid = false; p.run(2800); p.valid = true; p.run(5000);
    check("unread while it opens: not taken for one that did not", p.logic->state() == COOLING, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.grid = true; p.until(OPEN_GEN, 400000); p.run(200); p.valid = false; p.run(2800); p.valid = true; p.run(300);
    check("and the time nobody looked is no proof that it stayed open", p.o.hold_grid && p.logic->state() == OPEN_GEN, p); }
  { Panel p; p.run(6000); p.gen_starts = false; p.grid = false; p.fault(NO_START, 400000); p.auto_ = false; p.run(500); p.auto_ = true; p.run(7000);
    check("half a second of OFF clears no fault", p.logic->cause() == NO_START, p); }
  { Panel p; p.valid = false; p.run(4000); check("inputs never read since the start: a fault, not off", p.logic->state() == FAULT && p.logic->cause() == INPUTS_LOST && !p.o.hold_grid && p.k1.closed, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.outputs = false; check("relays that take no command are a fault", p.fault(OUTPUTS_LOST, 4000), p);
    p.logic->ask_reset(); p.run(1000); check("not reset while they do not", p.logic->state() == FAULT, p);
    p.outputs = true; p.run(10000); check("and when they do again, all of it is let go", !p.k2.closed && !p.volts && p.logic->state() == FAULT, p); }
  { Panel p; p.run(6000); p.gen_starts = false; p.grid = false; for (int i = 0; i < 20; i++) { p.run(20000); p.auto_ = false; p.run(50); p.auto_ = true; }
    p.run(100000); check("a selector that bounces neither clears a fault nor gives new attempts", p.logic->state() == FAULT && p.logic->starts() == 3, p);
    p.auto_ = false; p.run(200); check("turned to OFF: off at once", p.logic->state() == OFF, p); p.run(1500); check("and the fault is gone", p.logic->cause() == NONE, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.auto_ = false; p.run(300); check("OFF on the generator: off at once", !p.k2.closed && !p.o.run_gen && p.o.hold_grid, p);
    p.grid = true; p.run(5000); check("and the grid returns after the dead time", p.k1.closed && p.gap >= 2900, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.reboot(3000); p.grid = true; p.run(8000);
    check("a restart on the generator: never both, the grid comes back", !p.both && p.k1.closed && p.logic->state() == GRID, p); }

  for (bool interlock : {true, false}) { Panel p; p.interlock = interlock; p.run(6000); p.grid = false; on_gen(p); p.k2.welded = true; p.grid = true; p.fault(GEN_NOT_OPEN, 400000);
    p.valid = false; p.reboot(3000, false); p.run(60000); check("a restart that reads nothing does not let go what the relays still hold", p.o.hold_grid && !p.both && p.logic->cause() == GEN_NOT_OPEN, p); }
  { Panel p; p.interlock = false; p.run(6000); p.grid = false; on_gen(p); p.grid = true; p.valid = false; p.reboot(2000, false); p.run(400); p.valid = true; p.run(10000);
    check("a restart on the generator keeps the dead time", p.k1.closed && !p.both && p.gap >= 2900, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.gen_fault = true; p.run(400); p.valid = false; p.grid = true; p.run(130000);
    check("an alarm, then the inputs die: the grid still returns", p.k1.closed && !p.o.hold_grid, p); }
  { Panel p; p.run(6000); p.grid = false; for (int i = 0; i < 40 && p.logic->state() != FAULT; i++) { p.valid = false; p.run(500); p.valid = true; p.run(50); }
    check("inputs read only now and then are a fault in seconds", p.logic->state() == FAULT && p.logic->cause() == INPUTS_LOST, p);
    p.logic->ask_reset(); p.run(8000); check("which can be reset once they are read", p.logic->state() != FAULT, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); for (int i = 0; i < 200; i++) { p.valid = false; p.run(50); p.valid = true; p.run(950); } check("one read in twenty lost is not", p.logic->state() == ON_GEN && p.closings == 1, p); }
  { Panel p; p.run(6000); p.grid = false; on_gen(p); p.now += 3500; p.valid = false; p.run(50); p.valid = true; p.run(1000); check("a board that was busy, then one lost read: no fault", p.logic->state() == ON_GEN, p); }
  { Panel p; p.run(6000); p.auto_ = false; p.k1.closed = false; p.k1.stuck = true; p.run(20000); check("OFF, the grid good and its contactor open: said", p.logic->state() == OFF && p.logic->warning() == NO_SUPPLY, p); }
  { Panel p; p.run(6000); p.logic->block(true); p.grid = false; p.run(20000); check("an outage while blocked: said", p.logic->warning() == BLOCKED, p); }

  // test runs
  { Panel p; p.run(6000); p.logic->ask_test(); p.run(30000); check("a test run carries no load", p.logic->state() == TESTING && p.volts && p.k1.closed && !p.k2.closed, p);
    p.grid = false; check("an outage during a test uses it", on_gen(p), p); }
  { Panel p; p.run(6000); p.logic->ask_test(); p.run(620000); check("a test run ends by itself", p.logic->state() == GRID && !p.o.run_gen && p.logic->warning() == NOTHING, p); }
  { Panel p; p.run(6000); p.logic->ask_test(); p.logic->stop_test(); p.run(1000); check("asked for and stopped in one breath: no test", p.logic->state() == GRID && p.logic->starts() == 0, p); }
  { Panel p; p.run(6000); p.gen_starts = false; p.logic->ask_test(); p.run(70000); check("a test that failed is said", p.logic->state() == GRID && p.logic->warning() == TEST_FAILED && !p.o.run_gen, p);
    p.gen_starts = true; p.grid = false; check("and an outage still gets its attempts", on_gen(p) && p.logic->warning() == TEST_FAILED, p);
    p.run(2000); check("which answer it", p.logic->warning() == NOTHING, p); }

  // anything, in any order
  const int runs = argc > 1 ? atoi(argv[1]) : 300;
  int over = 0, broken = 0, stuck_dark = 0;
  std::string why;
  for (int seed = 0; seed < runs; seed++) {
    std::mt19937 r(seed);
    auto one = [&](int n) { return int(r() % n) == 0; };
    Config c; c.lost = 1000 + r() % 5000, c.start = 5000 + r() % 20000, c.pause = 1000 + r() % 5000, c.warm = r() % 10000, c.back = 5000 + r() % 30000,
    c.cool = r() % 30000, c.test = 10000 + r() % 30000, c.dead = r() % 4000;
    Panel p(c);
    p.interlock = seed % 2;
    const bool rough = seed % 4 >= 2;              // welds and wires that break or touch too
    const bool alone = !p.interlock && !rough;     // the logic alone, with feedback it can trust
    p.now = r();
    for (int i = 0; i < 4000; i++) {
      if (one(20)) p.grid = !p.grid;
      if (one(60)) p.gen_starts = !p.gen_starts;
      if (one(200)) p.gen_fault = !p.gen_fault;
      if (one(150)) p.auto_ = !p.auto_;
      if (one(80)) p.logic->ask_test();
      if (one(80)) p.logic->ask_reset();
      if (one(150)) p.logic->block(r() % 2);
      if (one(p.valid ? 200 : 4)) p.valid = !p.valid;
      if (one(100)) p.dip = true, p.run(10 * (r() % 60)), p.dip = false;
      if (one(300) && (!alone || p.valid)) p.reboot(alone ? 0 : 10 * (r() % 400), alone || one(2));
      if (!alone && one(p.outputs ? 300 : 5)) p.outputs = !p.outputs;
      if (rough) { for (bool *x : {&p.k1.welded, &p.k2.welded, &p.wire1, &p.wire2, &p.k1.stuck, &p.k2.stuck, &p.short1, &p.short2}) if (one(250)) *x = !*x; }
      p.run(10 * (1 + r() % 100));
    }
    if (p.both && (alone || p.interlock)) over++, why += " " + std::to_string(seed);
    if (alone && p.gap < std::max<int64_t>(500, c.dead) - 100) p.broke = "dead time " + std::to_string(p.gap);
    if (!p.broke.empty()) broken++, why += " " + std::to_string(seed) + ":" + p.broke;
    // everything mended and the grid there: the load is on the grid, whatever happened before
    p.grid = p.valid = p.outputs = p.wire1 = p.wire2 = true, p.gen_fault = p.k1.welded = p.k2.welded = p.k1.stuck = p.k2.stuck = p.short1 = p.short2 = false;
    p.run(120000);
    if (!p.k1.closed || p.k2.closed) stuck_dark++, why += " dark:" + std::to_string(seed) + "(" + text(p.logic->state()) + ")";
  }
  printf("%s %d random lives: both closed %d, rule broken %d, left without the grid %d%s\n", over + broken + stuck_dark ? "FAIL" : "PASS", runs, over, broken, stuck_dark, why.substr(0, 900).c_str());
  return bad || over || broken || stuck_dark;
}
