"""What a node does with its outputs, on the host platform (safety_config.py),
without hardware or network: the fail-safe, the interlock, the frost guard, the
local thermostat, the buzzer. The outputs are read from the firmware's log.

python3 -I safety.py <firmware>
"""
import json
import os
import pty
import re
import subprocess
import sys
import threading
import time
import tty

R1, R2, R3, R4, BZ = 16, 17, 18, 19, 21     # guard, thermostat, the interlocked pair, buzzer
FAILSAFE, TICK = 10, 5                       # failsafe_s of safety_config.py; how often guard and thermostat run
ok = bad = 0
pins, trace, lock = {}, [], threading.Lock()  # now; every change as (time, pin or "pwm", value)
both = []                                     # the interlock broken: both of the pair on at once


def check(c, what):
    global ok, bad
    print(("ok   " if c else "FAIL ") + what, flush=True)
    ok, bad = ok + bool(c), bad + (not c)


def read_log(stream):
    with open("/out/fw-safety.log", "w") as copy:
        for line in stream:
            copy.write(line)
            m = re.search(r"Setting pin (\d+) to (HIGH|LOW)", line)
            p = re.search(r"PWM (\d\.\d+)", line)
            if not m and not p:
                continue
            who, v = (int(m[1]), m[2] == "HIGH") if m else ("pwm", float(p[1]))
            with lock:
                if pins.get(who) != v:
                    pins[who] = v
                    trace.append((time.monotonic(), who, v))
                if pins.get(R3) and pins.get(R4):
                    both.append(time.monotonic())


def send(topic, **obj):
    os.write(mq, f"{topic}\t{json.dumps(obj)}\n".encode())


def until(who, v, timeout):
    """Seconds until the output has this value, or None."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if pins.get(who) == v:
            return time.monotonic() - t0
        time.sleep(0.01)
    return None


def since(t0, who):
    with lock:
        return [(round(t - t0, 2), v) for t, w, v in trace if w == who and t >= t0]


def within(s, lo, hi):
    return s is not None and lo <= s <= hi


mq, slave = pty.openpty()
tty.setraw(slave)
os.symlink(os.ttyname(slave), "/tmp/tty_mqtt")
fw = subprocess.Popen([sys.argv[1]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
threading.Thread(target=read_log, args=(fw.stdout,), daemon=True).start()
born = time.monotonic()
time.sleep(1.5)

print("── boot")
# the first write, not the state: the thermostat's first tick comes 0 to TICK/2 s after boot, at random
first = {p: next((v for _, w, v in list(trace) if w == p), None) for p in (R1, R2, R3, R4)}
check(first == dict.fromkeys(first, False), f"every relay is first set off at boot: {first}")
check(within(until(R2, True, TICK + 2), 0, TICK + 2), "the thermostat, its sensors not read yet: on")
s = until(R1, True, FAILSAFE + 3)
check(s is not None and time.monotonic() - born >= FAILSAFE - 0.5,
      f"never connected: the guard takes over {time.monotonic() - born:.1f} s after boot, no reading: on")
send("!connect")
check(within(until(R1, False, 2), 0, 1), "the broker reached: the guarded relay goes off")
send("sensor/t1", v=10)
send("sensor/t2", v=10)
check(until(R2, False, TICK + 1) is not None, "both sensors warm: the thermostat is off")

print("── the interlock")
send("switch/r3", on=True)
check(until(R3, True, 1) is not None, "r3 on")
t0 = time.monotonic()
send("switch/r4", on=True)
off, on = until(R3, False, 1), until(R4, True, 2)
check(off is not None and on is not None, "r4 asked for: r3 off, r4 on")
gap = since(t0, R4)[0][0] - since(t0, R3)[0][0]
check(gap >= 0.45, f"r4 waits after r3: {gap:.2f} s")
for i in range(12):
    send(f"switch/r{3 + i % 2}", on=True)
    time.sleep(0.13)
time.sleep(1.5)
check(not both, "asked back and forth: never both on")

print("── the fail-safe")
send("switch/r3", on=False)
send("switch/r4", on=True)
send("number/pw", v=70)
check(until(R4, True, 2) is not None and until("pwm", 0.7, 2) is not None, "r4 on, PWM 70 %")
send("!disconnect")
time.sleep(5)
t0 = time.monotonic()
send("!connect")
time.sleep(FAILSAFE + 2)
check(pins[R4] and pins["pwm"] == 0.7 and not since(t0, R4), "a loss shorter than failsafe_s changes nothing")
send("!disconnect")
s = until(R4, False, FAILSAFE + 3)
check(within(s, FAILSAFE - 0.5, FAILSAFE + 1.5), f"the broker lost: r4 off after {s} s")
check(until("pwm", 0.0, 1) is not None, "... and the PWM at 0")
check(pins[R1] is False, "the guard, 10 °C: off")
send("switch/r3", on=True)
check(until(R3, True, 1) is not None and within(until(R3, False, TICK + 1), 0, TICK + 1),
      "switched on by hand meanwhile: off again within 5 s")

print("── the frost guard")
for v, want, what in ((2, True, "2 °C: on"), (6.5, True, "between the two: as it was"), (9, False, "9 °C: off"),
                      (6.5, False, "between the two: as it was"), (None, True, "no reading: on")):
    send("sensor/t1", v=v)
    time.sleep(TICK + 1)
    check(pins[R1] is want, what)
send("!connect")
check(until(R1, False, 1) is not None, "the broker is back: off, the gateway decides")
send("sensor/t1", v=2)
send("switch/r3", on=True)
time.sleep(FAILSAFE + TICK + 1)
check(pins[R1] is False and pins[R3] is True, "connected: 2 °C does not switch the guarded relay, r3 stays on")

print("── the local thermostat")
check(pins[R2] is True, "the coldest at 2 °C: on")
send("sensor/t1", v=4.5)
time.sleep(TICK + 1)
check(pins[R2] is True, "between the two: as it was")
send("sensor/t1", v=10)
check(until(R2, False, TICK + 1) is not None, "both at 10 °C: off")
send("sensor/t2", v=1)
check(until(R2, True, TICK + 1) is not None, "the other sensor at 1 °C: on")
t0 = time.monotonic()
send("select/r2_mode", option="off")
check(until(R2, False, TICK + 1) is not None, "forced off")
s = until(R2, True, 60 + TICK + 2)
check(s is not None and time.monotonic() - t0 >= 59, f"... until force_s: on again after {time.monotonic() - t0:.0f} s")
send("select/r2_mode", option="off")
check(until(R2, False, TICK + 1) is not None, "forced off again")
send("!disconnect")
s = until(R2, True, FAILSAFE + 2 * TICK + 1)
check(within(s, FAILSAFE - 0.5, FAILSAFE + TICK + 1.5), f"... the broker lost: auto, so on, after {s} s")
send("!connect")

print("── a broker that refuses every reconnection")
send("sensor/t2", v=10)
send("switch/r4", on=True)
check(until(R4, True, 2) is not None, "r4 on")
t0 = time.monotonic()
send("!disconnect")
s = None
while time.monotonic() - t0 < 4 * FAILSAFE and s is None:
    s = until(R4, False, 6)
    send("!disconnect")                      # as ESPHome's client: a failed attempt every 5 s or more
check(s is not None and time.monotonic() - t0 <= FAILSAFE + 2,
      f"r4 off {FAILSAFE} s after the loss, whatever the attempts: {time.monotonic() - t0:.1f} s"
      + ("" if s is not None else ", still on"))

print("── the buzzer")
t0 = time.monotonic()
s = until(BZ, True, 62)
check(s is not None, "the broker lost 60 s: the node beeps by itself")
send("!connect")
time.sleep(1)
t0 = time.monotonic()
send("select/bz", option="critical")
time.sleep(4)
check(5 <= sum(v for _, v in since(t0, BZ)) <= 7, f"critical: three beeps every 2 s: {since(t0, BZ)}")
send("button/bz_mute")
time.sleep(0.3)
t0 = time.monotonic()
time.sleep(3)
check(pins[BZ] is False and not since(t0, BZ), "muted: silent")
check(not both, "the interlocked pair was never on together, in the whole run")
check(fw.poll() is None, "the firmware still runs")

fw.kill()
print(f"{ok} ok, {bad} failed")
sys.exit(bad != 0)
