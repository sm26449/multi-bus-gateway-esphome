"""The generator transfer example as it is written, run on the host platform (generator_config.py) with a panel
played by this script: contactors that follow the relays, a generator that starts when asked.

python3 -I generator.py <firmware>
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

R1, R2, R3, R4, R5 = 1, 2, 3, 4, 5           # hold the grid side, generator contactor, run, horn, inverters
ok = bad = 0
pins, state, said = {}, {}, []
grid, starts, welded, auto, alarm = True, True, False, False, False


def check(c, what):
    global ok, bad
    print(("ok   " if c else "FAIL ") + what + ("" if c else f"  {state} {pins}"), flush=True)
    ok, bad = ok + bool(c), bad + (not c)


def send(topic, **obj):
    os.write(mq, f"{topic}\t{json.dumps(obj)}\n".encode())


def read_log(stream):
    with open("/out/fw-generator.log", "w") as copy:
        for line in stream:
            copy.write(line)
            m = re.search(r"relays.*now ([0-9A-F]{2})", line)
            if m:
                pins.update({n: not int(m[1], 16) >> (n - 1) & 1 for n in range(1, 9)})
            m = re.search(r"(\{\"state\".*\})", line)
            if m:
                state.clear()
                state.update(json.loads(m[1]))
                said.append(dict(state))


def panel():
    """What the wiring does with the relays, 20 times a second."""
    k1, k2, told = True, False, None
    while True:
        volts = on(R3) and starts
        k1, k2 = (grid and not on(R1) and not k2) or (welded and k1), on(R2) and volts and not k1
        closed = (grid, not k1, not k2, volts, alarm, auto)
        byte = 0xFF & ~sum(1 << i for i, c in enumerate(closed) if c)
        if byte != told:
            told = byte
            send("contacts", v=byte)
        time.sleep(0.05)


def until(cond, timeout):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.02)
    return False


def on(n):
    return bool(pins.get(n))


mq, slave = pty.openpty()
tty.setraw(slave)
os.symlink(os.ttyname(slave), "/tmp/tty_mqtt")
fw = subprocess.Popen([sys.argv[1]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
threading.Thread(target=read_log, args=(fw.stdout,), daemon=True).start()
time.sleep(1.5)
check(not any(on(n) for n in range(1, 9)) and len(pins) == 8, "every relay is off at boot")
auto = True
threading.Thread(target=panel, daemon=True).start()
send("!connect")
send("cmd", x="test 1")
check(until(lambda: state.get("state") == 2, 12), "the grid is there: on grid")
check(on(R5) and not any(on(n) for n in (R1, R2, R3, R4)), "at rest only the inverters' permit is on")
time.sleep(1)
check(state["test"] == 0 and not on(R3), "a command from before the connection is not one")

grid = False
check(until(lambda: state.get("state") == 9, 20), "the grid lost: on generator")
check(on(R1) and on(R2) and on(R3) and not on(R5), "grid side held, generator side closed, inverters off")
send("unread", v=True)
check(until(lambda: not on(R2), 0.7), "the expander not read: the generator side is let go")
check(until(lambda: state.get("fault") == 9, 6), "and it is a fault")
check(until(lambda: on(R4), 1), "with the horn")
send("cmd", x="silence")
check(until(lambda: not on(R4) and state.get("horn") == 0, 2), "silenced")
send("unread", v=False)
time.sleep(1.5)
send("cmd", x="reset")
check(until(lambda: state.get("state") == 9, 25), "read again and reset: on generator")
grid = True
check(until(lambda: state.get("state") == 11, 10) and not on(R1) and not on(R2) and on(R3), "the grid back: the load returns, the generator cools")
check(until(lambda: state.get("state") == 2 and not on(R3), 8), "and stops")

send("cmd", x="test 1")
check(until(lambda: state.get("test") == 1 and on(R3), 2) and not on(R1) and not on(R2), "a test run carries no load")
send("cmd", x="test 0")
check(until(lambda: state.get("test") == 0 and not on(R3), 2), "and is stopped")
send("cmd", x="block 1")
check(until(lambda: state.get("blocked") == 1, 2), "blocked")
grid = False
time.sleep(4)
check(state["state"] == 3 and not on(R3), "blocked: no start")
welded = False
send("cmd", x="block 0")
check(until(lambda: state.get("state") == 9, 15), "let go: on generator")
auto = False
check(until(lambda: state.get("state") == 1 and not on(R2) and not on(R3), 1), "the selector off: generator off at once")
grid = True
check(until(lambda: not on(R1) and on(R5), 5), "and the grid side free")
welded = True
send("deaf", v=True)
auto = True
check(until(lambda: state.get("fault") == 11, 6), "relays that take no write: a fault")
send("deaf", v=False)
time.sleep(0.3)
send("cmd", x="reset")
check(until(lambda: state.get("state") == 2, 8), "back on automatic")
grid = False
check(until(lambda: state.get("fault") == 4, 20) and not on(R2) and not on(R3), "a grid contactor that stays closed: a fault, the generator never connected")
print(f"{ok} ok, {bad} failed")
fw.kill()
sys.exit(bad > 0)
