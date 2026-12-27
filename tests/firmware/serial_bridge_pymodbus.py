"""MBG's own client (pymodbus, RTU framer over TCP) through the serial bridge,
with a Modbus slave (unit 7, FC03) on the simulated bus."""
import os
import pty
import subprocess
import sys
import threading
import time
import tty

sys.path.insert(0, sys.argv[2])
from pymodbus import FramerType
from pymodbus.exceptions import ModbusIOException
from pymodbus.client import ModbusTcpClient


def crc(b):
    c = 0xFFFF
    for x in b:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return bytes([c & 0xFF, c >> 8])

master, slave = pty.openpty()
tty.setraw(slave)
os.symlink(os.ttyname(slave), "/tmp/ttyprobe")
fw_log = open("/out/fw-pymodbus.log", "w")  # noqa: SIM115 (held while the firmware runs)
fw = subprocess.Popen([sys.argv[1]], stdout=fw_log, stderr=subprocess.STDOUT)
regs = list(range(1000, 1100))
served = 0

def slave_loop():
    global served
    buf = b""
    while True:
        try:
            buf += os.read(master, 256)
        except OSError:
            return
        while len(buf) >= 8:
            fr, buf = buf[:8], buf[8:]
            if fr[1] != 3 or crc(fr[:6]) != fr[6:] or fr[0] != 7:
                continue            # not for unit 7: silence, like a real bus
            start, n = int.from_bytes(fr[2:4], "big"), int.from_bytes(fr[4:6], "big")
            body = bytes([7, 3, 2 * n]) + b"".join(r.to_bytes(2, "big") for r in regs[start:start + n])
            time.sleep(0.01)        # the slave thinks for 10 ms
            os.write(master, body + crc(body))
            served += 1

threading.Thread(target=slave_loop, daemon=True).start()
time.sleep(0.5)
c = ModbusTcpClient("127.0.0.1", port=4196, framer=FramerType.RTU, timeout=1, retries=0)
assert c.connect()
good, t0 = 0, time.time()
for i in range(50):
    r = c.read_holding_registers(i, count=10, device_id=7)
    good += (not r.isError()) and r.registers == regs[i:i + 10]
dt = time.time() - t0
try:                        # no such slave: a timeout, not a hang
    absent = c.read_holding_registers(0, count=2, device_id=9).isError()
except ModbusIOException:
    absent = True
r2 = c.read_holding_registers(0, count=2, device_id=7)   # and the line still works after it
c.close()
fw.terminate()
fw.wait(5)
print(f"{good}/50 reads correct through the bridge, {dt / 50 * 1000:.0f} ms each (a PTY has no baud timing: not a real-world figure)")
print("unit 9 (absent):", "times out as expected" if absent else "UNEXPECTED answer")
print("unit 7 after it:", "ok" if not r2.isError() and r2.registers == regs[:2] else "FAIL")
sys.exit(0 if good == 50 and absent and not r2.isError() else 1)
