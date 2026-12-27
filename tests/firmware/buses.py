"""The generator's bus sections as host firmware (host_config.py), end to end,
without network: two Modbus slaves and a CAN bus simulated on pseudo-terminals,
the gateway as a TCP client (pymodbus, SLCAN), MQTT through the stand-in.

python3 -I buses.py <firmware> <pylib>
"""
import json
import os
import pty
import socket
import subprocess
import sys
import threading
import time
import tty

sys.path.insert(0, sys.argv[2])
from pymodbus import FramerType  # noqa: E402
from pymodbus.client import ModbusTcpClient  # noqa: E402

P = "mbg/nodes/aabbccddee09"
ok = bad = 0


def check(c, what):
    global ok, bad
    print(("ok   " if c else "FAIL ") + what, flush=True)
    ok, bad = ok + bool(c), bad + (not c)


def crc(b):
    c = 0xFFFF
    for x in b:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return bytes([c & 0xFF, c >> 8])


def pty_at(path):
    master, slave = pty.openpty()
    tty.setraw(slave)
    os.symlink(os.ttyname(slave), path)
    return master


class Slave(threading.Thread):
    """A Modbus RTU slave (unit 7): FC03, FC05 and FC06 on 100 registers and coils, exception 2 beyond.
    Unit 11 lies: a read one register short, a write echoed with another value. Unit 0x55 babbles 600 bytes."""

    def __init__(self, fd, writable=True):
        super().__init__(daemon=True)
        self.fd, self.writable, self.regs, self.served = fd, writable, list(range(1000, 1100)), 0
        self.coils, self.delay = [False] * 100, 0.01

    def run(self):
        buf = b""
        while True:
            try:
                buf += os.read(self.fd, 256)
            except OSError:
                return
            while len(buf) >= 8:
                fr = buf[:8]
                if crc(fr[:6]) != fr[6:]:
                    buf = buf[1:]                           # not a request here: find the next one, as a slave does
                    continue
                buf = buf[8:]
                unit = fr[0]
                if unit not in (7, 11, 0x55):
                    continue
                if unit == 0x55:
                    os.write(self.fd, bytes(600))
                    continue
                fc, a, v = fr[1], int.from_bytes(fr[2:4], "big"), int.from_bytes(fr[4:6], "big")
                if fc == 3 and a + v <= 100:
                    n = v - (unit == 11)
                    body = bytes([unit, 3, 2 * n]) + b"".join(r.to_bytes(2, "big") for r in self.regs[a:a + n])
                elif fc == 6 and self.writable and a < 100:
                    self.regs[a] = v
                    body = fr[:4] + (v ^ (unit == 11)).to_bytes(2, "big")
                elif fc == 5 and self.writable and a < 100 and v in (0, 0xFF00):
                    self.coils[a] = v == 0xFF00
                    body = fr[:6]
                else:
                    body = bytes([unit, fc | 0x80, 2])
                time.sleep(self.delay)
                os.write(self.fd, body + crc(body))
                self.served += 1


class Mqtt(threading.Thread):
    """The stand-in's other end: send commands, collect what the node publishes."""

    def __init__(self, fd):
        super().__init__(daemon=True)
        self.fd, self.got, self.lock = fd, [], threading.Lock()

    def run(self):
        buf = b""
        while True:
            try:
                buf += os.read(self.fd, 4096)
            except OSError:
                return
            *lines, buf = buf.split(b"\n")
            with self.lock:
                self.got += [tuple(x.decode().split("\t", 1)) for x in lines if b"\t" in x]

    def send(self, topic, obj):
        os.write(self.fd, f"{topic}\t{json.dumps(obj)}\n".encode())

    def wait(self, topic, pred=lambda p: True, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for i, (t, p) in enumerate(self.got):
                    if t == topic and pred(p):
                        return self.got.pop(i)[1]
            time.sleep(0.01)
        return None

    def ask(self, topic, obj, timeout=3.0):
        self.send(topic + "/command", obj)
        r = self.wait(topic + "/state", lambda p: json.loads(p).get("ref") == obj.get("ref"), timeout)
        return json.loads(r) if r else {}


rs485, ro, can, mq = (pty_at(f"/tmp/tty_{n}") for n in ("rs485_uart", "ro_uart", "bms", "mqtt"))
slave, ro_slave, mqtt = Slave(rs485), Slave(ro, writable=False), Mqtt(mq)
for t in (slave, ro_slave, mqtt):
    t.start()
fw_log = open("/out/fw-buses.log", "w")  # noqa: SIM115 (held while the firmware runs)
fw = subprocess.Popen([sys.argv[1]], stdout=fw_log, stderr=subprocess.STDOUT)
time.sleep(1.0)

print("── RS485 over MQTT")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "r1", "modbus": {"unit": 7, "fc": 3, "address": 4, "count": 3}})
check(r.get("status") == "ok" and r.get("registers") == [1004, 1005, 1006], f"a Modbus read: {r}")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "w1", "modbus": {"unit": 7, "fc": 6, "address": 10, "value": 4242}})
check(r.get("status") == "ok" and slave.regs[10] == 4242, "a Modbus write reaches the slave")
req = bytes([7, 3, 0, 0, 0, 1])
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "h1", "hex": (req + crc(req)).hex()})
check(r.get("status") == "ok" and r.get("hex", "").upper().startswith("070302"), f"a raw frame and its answer: {r.get('hex')}")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "e1", "modbus": {"unit": 7, "fc": 3, "address": 99, "count": 5}})
check(r.get("status") == "exception" and r.get("exception") == 2, f"a Modbus exception is reported: {r}")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "t1", "modbus": {"unit": 9, "fc": 3, "address": 0, "count": 1},
                                   "timeout_ms": 300})
check(r.get("status") == "timeout", "an absent slave times out")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "b1", "modbus": {"unit": 7, "fc": 8, "address": 0}})
check(r.get("status") == "bad_request", "an unsupported function is refused in words")
r = mqtt.ask(f"{P}/serial/ro", {"ref": "ro1", "modbus": {"unit": 7, "fc": 6, "address": 1, "value": 1}})
check(r.get("status") == "refused" and ro_slave.served == 0, "a read-only port refuses a write before the bus")
r = mqtt.ask(f"{P}/serial/ro", {"ref": "ro2", "modbus": {"unit": 7, "fc": 3, "address": 0, "count": 2}})
check(r.get("registers") == [1000, 1001], "and still reads, with no TCP port at all")

print("── RS485 over MQTT: what is asked and what is answered is checked")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "c1", "modbus": {"unit": 7, "fc": 5, "address": 3, "value": 1}})
check(r.get("status") == "ok" and slave.coils[3], f"a coil written with value 1 turns ON: {r}")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "c2", "modbus": {"unit": 7, "fc": 5, "address": 3, "value": False}})
check(r.get("status") == "ok" and not slave.coils[3], "and with false OFF")
for ref, m, what in (("v1", {"fc": 5, "value": 2}, "a coil value of 2"), ("v2", {"fc": 6, "value": "1"}, "a value in text"),
                     ("v3", {"fc": 6}, "a write without a value"), ("v4", {"fc": 3, "count": 1.5}, "a count of 1.5"),
                     ("v5", {"fc": 16, "values": [1, 70000]}, "a register over 65535"), ("v6", {"unit": 300}, "unit 300")):
    r = mqtt.ask(f"{P}/serial/rs485", {"ref": ref, "modbus": {"unit": 7, "address": 0, **m}})
    check(r.get("status") == "bad_request", f"{what} is a bad request, not coerced: {r}")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "s1", "modbus": {"unit": 11, "fc": 3, "address": 0, "count": 3}})
check(r.get("status") == "bad_answer" and "registers" not in r, f"an answer short of the count is no answer: {r}")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "s2", "modbus": {"unit": 11, "fc": 6, "address": 1, "value": 5}})
check(r.get("status") == "bad_answer", f"a write echoed with another value is no answer: {r}")
babble = bytes([0x55, 3, 0, 0, 0, 1])
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "o1", "hex": (babble + crc(babble)).hex(), "timeout_ms": 2000})
check(r.get("status") == "overflow", f"an answer that fills the buffer is an overflow, not ok: {r.get('status')}")
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "o2", "modbus": {"unit": 7, "fc": 3, "address": 2, "count": 1}})
check(r.get("registers") == [1002], "and the rest of the babble reaches no one")

print("── RS485: the line has one owner")
a = socket.create_connection(("127.0.0.1", 4196), timeout=2)
time.sleep(0.2)
mqtt.send(f"{P}/serial/rs485/command", {"ref": "h2", "modbus": {"unit": 9, "fc": 3, "address": 0, "count": 1},
                                        "timeout_ms": 1500})
time.sleep(0.2)
a.sendall(bytes(600))                                       # while the transaction runs: more than the buffer
try:
    a.settimeout(2)
    gone = a.recv(16) == b""
except ConnectionResetError:
    gone = True
except socket.timeout:
    gone = False                                            # still connected: its bytes were held
check(gone, "a client that sends more than the buffer while the line is busy is dropped, not held without bound")
mqtt.wait(f"{P}/serial/rs485/state", lambda p: json.loads(p).get("ref") == "h2", 3)
a.close()
slave.delay = 0.3                                           # a slow slave
a = socket.create_connection(("127.0.0.1", 4196), timeout=2)
time.sleep(0.2)
req = bytes([7, 3, 0, 0, 0, 1])
a.sendall(req + crc(req))
time.sleep(0.05)
b = socket.create_connection(("127.0.0.1", 4196), timeout=2)  # takes over while the answer is due
r = mqtt.ask(f"{P}/serial/rs485", {"ref": "q1", "modbus": {"unit": 7, "fc": 3, "address": 20, "count": 1}})
check(r.get("registers") == [1020], f"the old client's late answer is not the transaction's: {r.get('registers')}")
b.settimeout(0.5)
try:
    late = b.recv(64)
except socket.timeout:
    late = b""
check(late == b"", f"nor the new client's: {late!r}")
slave.delay = 0.01
a.close()
b.close()

print("── RS485: MBG on TCP and MQTT at once take turns")
c = ModbusTcpClient("127.0.0.1", port=4196, framer=FramerType.RTU, timeout=2, retries=0)
check(c.connect(), "MBG connects to the bridge")
tcp_good, tcp_n = 0, 40
done = threading.Event()


def poll():
    global tcp_good
    for i in range(tcp_n):
        rr = c.read_holding_registers(i, count=4, device_id=7)
        tcp_good += (not rr.isError()) and rr.registers == slave.regs[i:i + 4]
    done.set()


threading.Thread(target=poll, daemon=True).start()
mq_good = 0
for i in range(15):
    r = mqtt.ask(f"{P}/serial/rs485", {"ref": f"a{i}", "modbus": {"unit": 7, "fc": 3, "address": 50 + i, "count": 2}})
    mq_good += r.get("registers") == [1050 + i, 1051 + i]
done.wait(30)
c.close()
check(tcp_good == tcp_n, f"every TCP read correct while MQTT ran ({tcp_good}/{tcp_n})")
check(mq_good == 15, f"every MQTT read correct while TCP ran ({mq_good}/15)")

print("── CAN: SLCAN to MBG, decoded values, sending")
s = socket.create_connection(("127.0.0.1", 4296), timeout=2)
s.sendall(b"V\rO\r")
time.sleep(0.2)
got = s.recv(100)
check(got == b"V1013\r\r", f"SLCAN version and open: {got!r}")


def bus_frames(timeout=1.0):
    os.set_blocking(can, False)
    out, end = b"", time.time() + timeout
    while time.time() < end:
        try:
            out += os.read(can, 1024)
        except BlockingIOError:
            time.sleep(0.01)
    return out.decode().split("\n")


os.write(can, b"356 0 0 701483FF\n355 0 0 005A\n359 0 0 02\n")
time.sleep(0.3)
got = s.recv(200)
check(got == b"t3564701483FF\rt3552005A\rt359102\r", f"frames reach MBG as SLCAN: {got!r}")
v = mqtt.wait(f"{P}/sensor/bms_voltage/state")
check(v is not None and abs(float(v) - 52.32) < 1e-4, f"voltage decoded, little endian × 0.01: {v}")
v = mqtt.wait(f"{P}/sensor/bms_current/state")
check(v is not None and abs(float(v) + 12.5) < 1e-4, f"current decoded, signed: {v}")
v = mqtt.wait(f"{P}/sensor/bms_soc/state")
check(v is not None and float(v) == 90, f"SOC decoded, big endian: {v}")
check(mqtt.wait(f"{P}/binary_sensor/bms_alarm_hv/state") == "ON", "an alarm bit decoded")
time.sleep(1.2)                                             # steady: past the bit's settle time
os.write(can, b"".join(b"359 0 0 %s\n" % (b"00" if i % 2 == 0 else b"02") for i in range(10)))
time.sleep(1.6)
s.settimeout(0.3)
try:
    while s.recv(4096):                                     # the flapping frames reached the SLCAN client too
        pass
except socket.timeout:
    pass
s.settimeout(2)
with mqtt.lock:
    flips = [p for t, p in mqtt.got if t == f"{P}/binary_sensor/bms_alarm_hv/state"]
    mqtt.got = [(t, p) for t, p in mqtt.got if t != f"{P}/binary_sensor/bms_alarm_hv/state"]
check(flips == ["OFF", "ON"], f"a flapping bit is throttled, its last state kept: {flips}")
s.sendall(b"t3512AABB\r")
time.sleep(0.2)
check(s.recv(10) == b"z\r" and "351 0 0 AABB" in bus_frames(), "MBG sends an allowed id over SLCAN")
s.sendall(b"t3521CC\r")
time.sleep(0.2)
check(s.recv(10) == b"\a" and not any(x.startswith("352") for x in bus_frames()), "an id not in tx_ids is refused")
r = mqtt.ask(f"{P}/can/bms", {"ref": "c1", "id": "0x351", "data": "0102"})
check(r.get("status") == "sent" and "351 0 0 0102" in bus_frames(), f"MQTT sends an allowed frame: {r}")
r = mqtt.ask(f"{P}/can/bms", {"ref": "c2", "id": 1024, "data": [1]})
check(r.get("status") == "refused", f"and is refused another id: {r}")
r = mqtt.ask(f"{P}/can/bms", {"ref": "c3", "id": "0x351", "data": "010203040506070809"})
check(r.get("status") == "bad_request", "more than 8 bytes is a bad request")
for ref, x, what in (("c4", {"id": "0x351", "data": [1, 300]}, "a byte of 300"), ("c5", {"id": "0x351", "data": [1.5]}, "a byte of 1.5"),
                     ("c6", {"id": " 849"}, "an id with a space"), ("c7", {"id": "0x351", "data": 7}, "data as one number")):
    r = mqtt.ask(f"{P}/can/bms", {"ref": ref, **x})
    check(r.get("status") == "bad_request", f"{what} is a bad request, not coerced: {r}")
check(not any(x.startswith("351") for x in bus_frames(0.3)), "and nothing of them reaches the bus")
for line, what in ((b"T0000351G2AABB\r", "an id with a non-hex character"), (b"r3512AABB\r", "a remote request with data"),
                   (b"t3512AAB\r", "a frame short of its length")):
    s.sendall(line)
    time.sleep(0.2)
    check(s.recv(10) == b"\a", f"SLCAN: {what} is refused")
check(not any(x.startswith("351") for x in bus_frames(0.3)), "and none of them reaches the bus")
s.sendall(b"F\r")
time.sleep(0.2)
check(s.recv(10) == b"F00\r", "F: no frame dropped yet")
burst = b"".join(b"356 0 0 %04X\n" % i for i in range(600))
os.set_blocking(can, True)
os.write(can, burst)
time.sleep(1.0)
s.settimeout(0.5)
rest = b""
try:
    while True:
        rest += s.recv(65536)
except socket.timeout:
    pass
s.settimeout(2)
for _ in range(20):                                         # the last frames of the burst may still come
    if mqtt.wait(f"{P}/sensor/bms_voltage/state", timeout=0.1) is None:
        break
s.sendall(b"F\r")
time.sleep(0.3)
tail = b""
try:
    s.settimeout(0.5)
    while not tail.endswith(b"\r") or b"F" not in tail:
        tail += s.recv(4096)
except socket.timeout:
    pass
s.settimeout(2)
got_frames = (rest + tail).count(b"t356")
check(got_frames < 600 and tail.endswith(b"F08\r"),
      f"F tells the client frames were dropped ({600 - got_frames} of 600): {tail[-8:]!r}")
s.sendall(b"F\r")
time.sleep(0.2)
check(s.recv(10) == b"F00\r", "and only once")
s2 = socket.create_connection(("127.0.0.1", 4296), timeout=2)
time.sleep(0.3)
try:
    gone = s.recv(10) == b""
except (ConnectionResetError, socket.timeout):
    gone = True
check(gone, "a new SLCAN client takes the bus over")
s2.close()

fw.terminate()
fw.wait(5)
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
