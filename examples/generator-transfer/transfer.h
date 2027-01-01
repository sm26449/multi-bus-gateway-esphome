// multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// Grid to generator and back: the decisions, and nothing else. No ESPHome in here, so the same code runs in
// tests/generator_transfer/ against a simulated panel. README.md has the drawing and the wiring.
//
// THE CONTACTORS ARE INTERLOCKED MECHANICALLY AND ELECTRICALLY. This code is a third barrier, never the first.
#pragma once
#include <cstdint>

namespace transfer {

// the numbers go out over MQTT and the gateway's template has their words: new ones only at the end
enum State : uint8_t { BOOT, OFF, GRID, GRID_LOST, STARTING, PAUSE, WARMING, OPEN_GRID, CLOSE_GEN, ON_GEN, OPEN_GEN, COOLING, TESTING, FAULT };
enum Cause : uint8_t { NONE, NO_START, GEN_FAULT, GEN_LOST, GRID_NOT_OPEN, GEN_NOT_CLOSED, GEN_NOT_OPEN, BOTH_CLOSED, GEN_SIDE_UNEXPECTED, INPUTS_LOST,
                       GRID_NOT_CLOSED, OUTPUTS_LOST };
enum Warning : uint8_t { NOTHING, TEST_FAILED, GEN_RUNS, NO_SUPPLY, BLOCKED };      // said, but nothing is stopped for it

inline const char *text(State s) {
  static const char *const T[] = {"starting up", "off", "on grid", "grid lost", "starting generator", "waiting to start again", "warming up",
                                  "opening grid side", "closing generator side", "on generator", "opening generator side", "cooling down",
                                  "test run", "fault"};
  return T[s];
}
inline const char *text(Cause c) {
  static const char *const T[] = {"none", "generator did not start", "generator reports a fault", "generator stopped under load",
                                  "grid contactor did not open", "generator contactor did not close", "generator contactor did not open",
                                  "both contactors read closed", "generator contactor not proven open", "inputs not readable",
                                  "grid contactor did not close", "relays not reachable"};
  return T[c];
}

struct In {
  bool valid;        // the inputs were read
  bool automatic;    // selector on AUTO
  bool grid_ok;      // the grid protection relay says so (it counts its own reconnection time)
  bool grid_open;    // mirror contact (NC) of the grid contactor: PROVEN open. A broken wire reads as not proven
  bool gen_open;     // the same, of the generator contactor
  bool gen_ok;       // voltage relay at the generator's terminals
  bool gen_fault;    // the generator's own alarm
  bool outputs = true;   // the relays took what was last written
};
struct Out {
  bool hold_grid;    // R1, NC contact in the grid contactor's coil: released = the grid side is as if this board were not there
  bool close_gen;    // R2, NO contact in the generator contactor's coil
  bool run_gen;      // R3, two-wire start
  bool horn;         // R4
  bool pv;           // R5: on the grid and nowhere near the generator, for inverters that must not feed one
};
struct Config {      // milliseconds
  uint32_t lost = 10000, start = 60000, pause = 15000, warm = 30000, open = 3000, close = 3000, dead = 3000, back = 300000, cool = 180000,
           test = 600000, gen_gone = 2000, settled = 3600000, grid_close = 15000;
  uint8_t starts = 3;
};

// a signal shorter than this is a glitch; inputs older than this are not known; unread for this long is a fault; and after
// PATCHY: unread for so much more than a fifth of the time is one too. After RUN_DOWN without inputs the generator, no longer asked to run, no longer holds its contactor
constexpr uint32_t GLITCH = 150, STALE = 250, BLIND = 3000, RUN_DOWN = 120000, STRAY = 300000, PATCHY = 10000;
constexpr uint8_t DROPS = 3;                      // the generator side let go by itself so often in one outage: a fault

class Transfer {
 public:
  explicit Transfer(Config c = {}) : c_(c) {
    auto least = [](uint32_t &v, uint32_t min) { if (v < min) v = min; };
    least(c_.dead, 500);                          // below this a motor on the load side still feeds back
    least(c_.open, 500), least(c_.close, 500), least(c_.gen_gone, 500), least(c_.start, 5000), least(c_.lost, 1000), least(c_.grid_close, 2000);
    if (c_.starts < 1) c_.starts = 1;
  }

  // a fault outlives a restart of the board: give back what cause() was
  void restore(uint8_t cause) { cause_ = cause <= OUTPUTS_LOST ? Cause(cause) : INPUTS_LOST; }

  void ask_test() { want_test_ = true, stop_test_ = false; }
  void stop_test() { stop_test_ = true, want_test_ = false; }
  void ask_reset() { want_reset_ = true; }
  void silence() { silent_ = true; }
  void block(bool on) { blocked_ = on; }         // no start any more; what runs, runs on

  State state() const { return s_; }
  Cause cause() const { return cause_; }
  Warning warning() const {
    if (stray_.on_for(STRAY, t_)) return GEN_RUNS;
    if (s_ == OFF && dark_.on_for(c_.grid_close, t_)) return NO_SUPPLY;
    return s_ == GRID_LOST && blocked_ && since_() >= c_.lost ? BLOCKED : warning_;
  }
  bool holds_grid() const { return held_; }
  bool blocked() const { return blocked_; }
  uint32_t starts() const { return total_; }
  uint32_t deaf_for() const { return deaf_; }     // ms since the relays last took a write

  Out step(const In &in, uint32_t now) {
    const uint32_t dt = begun_ ? now - last_ : 0;
    begun_ = true, last_ = now;
    const uint32_t seen = dt < STALE ? dt : STALE;                       // a board busy elsewhere has not watched for longer than one step
    count_(deaf_, in.outputs, seen), count_(blind_, in.valid, seen);
    // read now and then is not read: what was missed fades five times slower than it adds up
    if (!in.valid) missed_ += missed_ < 5 * PATCHY ? 5 * seen : 0; else missed_ -= missed_ < seen ? missed_ : seen;
    if (deaf_ >= BLIND && s_ != FAULT) fault_(OUTPUTS_LOST);
    if (missed_ >= 5 * PATCHY && s_ != FAULT) fault_(cause_ != NONE ? cause_ : INPUTS_LOST);
    if (!in.valid) return unread_();
    // The clock of every decision runs only while somebody looks: neither an input that was not read nor a board that
    // was busy elsewhere is a contact that stayed open.
    t_ += seen;
    in_ = in;
    if (!read_) {                                 // the first look, perhaps after a restart with the load away from the grid
      grid_.at = gen_.at = g_open_.at = k_open_.at = alarm_.at = auto_.at = stray_.at = dark_.at = at_ = asked_ = t_;
      auto_.on = in.automatic, read_ = true, held_ = in.grid_open || cause_ == GEN_NOT_OPEN;
    }
    grid_.see(in.grid_ok, t_), gen_.see(in.gen_ok, t_), g_open_.see(in.grid_open, t_), k_open_.see(in.gen_open, t_);
    alarm_.see(in.gen_fault, t_), auto_.see(in.automatic, t_);
    stray_.see(in.gen_ok && !runs_(), t_), dark_.see(in.grid_ok && in.grid_open && !held_, t_);
    decide_();
    want_test_ = stop_test_ = want_reset_ = false;
    return out_(true);
  }

 private:
  struct Seen {                                   // a signal and since when it has been so
    bool on = false;
    uint32_t at = 0;
    void see(bool v, uint32_t t) { if (v != on) on = v, at = t; }
    bool on_for(uint32_t ms, uint32_t t) const { return on && t - at >= ms; }
    bool off_for(uint32_t ms, uint32_t t) const { return !on && t - at >= ms; }
  };
  enum After : uint8_t { HOME, AGAIN, RETAKE };   // the generator side open: to the grid, a new start, or the same generator once steady

  static void count_(uint32_t &ms, bool fine, uint32_t dt) { ms = fine ? 0 : ms > RUN_DOWN || dt > RUN_DOWN ? RUN_DOWN + 1 : ms + dt; }     // stops counting: never turns over

  // nothing is decided on what was not read. Up to STALE the last look holds; then the generator side is let go
  Out unread_() {
    if (blind_ <= STALE && read_) return out_(true);
    if (wants_gen_()) drop_(INPUTS_LOST);
    if (blind_ >= BLIND && s_ != FAULT) fault_(cause_ != NONE ? cause_ : INPUTS_LOST);
    want_test_ = stop_test_ = want_reset_ = false;
    return out_(false);
  }

  void decide_() {
    const bool off = auto_.off_for(GLITCH, t_), stuck = cause_ == GEN_NOT_OPEN && !k_open_.on;
    if (off && s_ != OFF && !stuck) go_(OFF);
    if (s_ != OFF && s_ != BOOT && s_ != FAULT) {
      if (alarm_.on_for(GLITCH, t_) && runs_()) return fault_(GEN_FAULT);
      if (!wants_gen_() && s_ != OPEN_GEN && k_open_.off_for(1000, t_)) return fault_(GEN_SIDE_UNEXPECTED);
      if ((s_ == GRID || s_ == COOLING || s_ == TESTING) && dark_.on_for(c_.grid_close, t_)) return fault_(GRID_NOT_CLOSED);
    }
    const bool good = grid_.on_for(1000, t_), gone = gen_.off_for(c_.gen_gone, t_);
    // proven open, and for the whole dead time since it was last asked closed
    const bool rested = k_open_.on_for(c_.dead, t_) && t_ - asked_ >= c_.dead;

    switch (s_) {
      case BOOT:
        if (since_() >= 5000) go_(cause_ != NONE ? FAULT : GRID);
        break;
      case OFF:
        if (since_() >= 1000 && cause_ != NONE) missed_ = 0;
        if (since_() >= 1000) cause_ = NONE, warning_ = NOTHING, tries_ = drops_ = 0;        // a contact that bounces clears nothing
        if (held_ && !k_open_.on && since_() >= c_.open + c_.dead) fault_(GEN_NOT_OPEN);
        else if (auto_.on_for(GLITCH, t_)) go_(BOOT);
        break;
      case GRID:
        if (good) tries_ = drops_ = 0;
        if (!grid_.on) go_(GRID_LOST);
        else if (want_test_ && !blocked_ && !alarm_.on) total_++, gave_ = false, go_(TESTING);
        break;
      case GRID_LOST:
        if (good) go_(GRID);
        else if (!blocked_ && since_() >= c_.lost) start_();
        break;
      case STARTING:
        if (good) go_(gen_.on ? COOLING : GRID);
        else if (gen_.on_for(c_.gen_gone, t_)) go_(WARMING);
        else if (since_() >= c_.start) again_(NO_START);
        break;
      case PAUSE:
        if (good) go_(GRID);
        else if (blocked_) go_(GRID_LOST);
        else if (since_() >= c_.pause) start_();
        break;
      case WARMING:                               // its voltage without a break for the whole time, whatever came before
        if (good) go_(COOLING);
        else if (gone || since_() >= c_.warm + c_.start) again_(GEN_LOST);
        else if (gen_.on_for(c_.warm, t_)) go_(OPEN_GRID);
        break;
      case OPEN_GRID:
        if (good) go_(COOLING);
        else if (gone) again_(GEN_LOST);
        else if (g_open_.on_for(c_.dead, t_) && since_() >= c_.dead) { if (gen_.on && k_open_.on) go_(CLOSE_GEN); }
        else if (since_() >= c_.open + c_.dead) fault_(GRID_NOT_OPEN);
        break;
      case CLOSE_GEN:
        if (!g_open_.on) drop_(BOTH_CLOSED);
        else if (!k_open_.on) go_(ON_GEN);
        else if (gone) after_ = AGAIN, go_(OPEN_GEN);
        else if (since_() >= c_.close && gen_.on) fault_(GEN_NOT_CLOSED);
        break;
      case ON_GEN:
        if (since_() >= c_.settled) tries_ = drops_ = 0;
        if (since_() >= 1000) warning_ = NOTHING;
        if (!g_open_.on) drop_(BOTH_CLOSED);
        else if (gone) after_ = AGAIN, go_(OPEN_GEN);
        else if (k_open_.on) drop_(gen_.on_for(c_.gen_gone, t_) ? GEN_NOT_CLOSED : GEN_LOST);   // it fell off: not back on without the dead time
        else if (grid_.on_for(c_.back, t_)) after_ = HOME, go_(OPEN_GEN);
        break;
      case OPEN_GEN:
        if (after_ == RETAKE && g_open_.off_for(GLITCH, t_)) fault_(BOTH_CLOSED);
        else if (rested && since_() >= c_.dead) after_ == AGAIN ? again_(GEN_LOST) : go_(after_ == HOME || good ? COOLING : WARMING);
        else if (since_() >= c_.open + c_.dead && (!k_open_.on || since_() >= 3 * (c_.open + c_.dead))) fault_(GEN_NOT_OPEN);
        break;
      case COOLING:
        if (gone || (grid_.on && since_() >= c_.cool)) go_(GRID);
        else if (grid_.off_for(c_.lost, t_)) go_(blocked_ ? GRID : WARMING);
        break;
      case TESTING:
        gave_ = gave_ || gen_.on_for(c_.gen_gone, t_);
        if (grid_.off_for(c_.lost, t_)) tries_ = 1, go_(gen_.on ? WARMING : STARTING);
        else if (stop_test_ || since_() >= c_.test) warning_ = gave_ ? NOTHING : warning_, go_(GRID);
        else if (gave_ ? gone : since_() >= c_.start) warning_ = TEST_FAILED, go_(GRID);
        break;
      case FAULT:
        if (held_ && cause_ != GEN_NOT_OPEN && !k_open_.on && since_() >= c_.open + c_.dead) fault_(GEN_NOT_OPEN);
        else if (want_reset_ && k_open_.on && !alarm_.on && deaf_ == 0) cause_ = NONE, missed_ = 0, warning_ = NOTHING, tries_ = drops_ = 0, go_(BOOT);
        break;
    }
  }

  uint32_t since_() const { return t_ - at_; }
  bool wants_gen_() const { return s_ == CLOSE_GEN || s_ == ON_GEN; }
  bool runs_() const {
    return s_ == STARTING || s_ == WARMING || s_ == OPEN_GRID || wants_gen_() || (s_ == OPEN_GEN && after_ != AGAIN) || s_ == COOLING || s_ == TESTING;
  }
  void go_(State s) { s_ = s, at_ = t_; }
  void fault_(Cause c) { cause_ = c, silent_ = false, go_(FAULT); }
  void start_() {
    if (alarm_.on) return fault_(GEN_FAULT);
    tries_++, total_++;
    go_(STARTING);
  }
  void again_(Cause c) { tries_ >= c_.starts ? fault_(c) : go_(blocked_ ? GRID_LOST : PAUSE); }
  void drop_(Cause c) { ++drops_ >= DROPS ? fault_(c) : (after_ = RETAKE, go_(OPEN_GEN)); }

  Out out_(bool known) {
    Out o{};
    o.run_gen = runs_();
    // The grid side is let go only once the generator side is proven open and has been for the dead time. A generator without
    // voltage is no proof: its contactor may be welded. Without inputs, and nothing known against the contactor: once the
    // generator, no longer asked to run, has had the time to stop.
    if (s_ == OPEN_GRID || wants_gen_() || s_ == OPEN_GEN) held_ = true;
    else if (held_ && known) held_ = !(k_open_.on_for(c_.dead, t_) && t_ - asked_ >= c_.dead);
    else if (!read_) held_ = cause_ == GEN_NOT_OPEN || blind_ < (c_.dead > BLIND ? c_.dead : BLIND);      // the relays outlive a restart of the board: they may hold it now
    else if (held_) held_ = !(cause_ != GEN_NOT_OPEN && blind_ >= RUN_DOWN);
    else if (known && in_.grid_open && k_open_.off_for(500, t_) && gen_.on) held_ = true;      // the generator reaches the load, whoever closed it
    o.hold_grid = held_;
    o.close_gen = wants_gen_() && known && in_.grid_open && held_;
    if (o.close_gen) asked_ = t_;
    o.horn = s_ == FAULT && !silent_;
    o.pv = known && !held_ && !wants_gen_() && in_.grid_ok && in_.gen_open;
    return o;
  }

  Config c_;
  In in_{};
  State s_ = BOOT;
  Cause cause_ = NONE;
  Warning warning_ = NOTHING;
  After after_ = HOME;
  Seen grid_, gen_, g_open_, k_open_, alarm_, auto_, stray_, dark_;      // dark_: the grid is there, nobody holds it off, and its contactor is open
  uint32_t t_ = 0, at_ = 0, asked_ = 0, last_ = 0, blind_ = 0, deaf_ = 0, missed_ = 0, total_ = 0;
  uint8_t tries_ = 0, drops_ = 0;
  bool begun_ = false, read_ = false, held_ = false, blocked_ = false, silent_ = false, gave_ = false, want_test_ = false, stop_test_ = false,
       want_reset_ = false;
};

// the one of this board: ESPHome declares its own globals before it includes this file
inline Transfer &board() {
  static Transfer t;
  return t;
}

}  // namespace transfer
