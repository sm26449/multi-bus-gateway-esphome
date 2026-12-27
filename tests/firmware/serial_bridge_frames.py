"""The serial bridge on the host platform: a Modbus slave on a PTY, the gateway as TCP clients."""
import os
import pty
import socket
import subprocess
import sys
import time
import tty
from pathlib import Path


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
fw_log = open("/out/fw-frames.log", "w")  # noqa: SIM115 (held while the firmware runs)
fw = subprocess.Popen([sys.argv[1]], stdout=fw_log, stderr=subprocess.STDOUT)
ok = bad = 0
def check(c, what):
    global ok, bad
    print(("ok   " if c else "FAIL ") + what, flush=True)
    ok, bad = ok + bool(c), bad + (not c)

def connect():
    for _ in range(50):
        try:
            s = socket.create_connection(("127.0.0.1", 4196), timeout=2)
            s.settimeout(1.5)
            return s
        except OSError:
            time.sleep(0.1)
    raise SystemExit("no listener")

def bus_read(n, timeout=1.5):
    os.set_blocking(master, False)
    out, end = b"", time.time() + timeout
    while len(out) < n and time.time() < end:
        try:
            out += os.read(master, n - len(out))
        except BlockingIOError:
            time.sleep(0.005)
    return out

def recv_all(s, wait=0.4):
    """Every chunk the client gets within `wait` seconds after the first."""
    chunks = []
    try:
        chunks.append(s.recv(1024))
        s.settimeout(wait)
        while True:
            d = s.recv(1024)
            if not d:
                break
            chunks.append(d)
    except TimeoutError:
        pass
    s.settimeout(1.5)
    return chunks

time.sleep(0.5)
os.write(master, b"\x01\x02stale")              # on the bus before anyone connects: discarded
a = connect()
time.sleep(0.3)
req = bytes([1, 3, 0, 0, 0, 2])
req += crc(req)
a.sendall(req)
check(bus_read(8) == req, "a request from the client reaches the bus intact")
resp = bytes([1, 3, 4, 0, 0x2A, 0, 0x2B])
resp += crc(resp)
os.write(master, resp[:4])
time.sleep(0.002)
os.write(master, resp[4:])    # a frame in two pieces, 2 ms apart
chunks = recv_all(a)
check(b"".join(chunks) == resp, "the answer reaches the client intact (no stale bytes before it)")
check(len(chunks) == 1, f"as one frame, not in pieces ({len(chunks)} chunk(s))")
# two frames 50 ms apart stay two
os.write(master, resp)
time.sleep(0.05)
os.write(master, resp)
chunks = recv_all(a)
check(chunks == [resp, resp], f"two frames 50 ms apart arrive as two ({[len(c) for c in chunks]})")
# a second client takes the line over
b = connect()
time.sleep(0.3)
try:
    a.settimeout(1.0)
    gone = a.recv(16) == b""
except (TimeoutError, ConnectionResetError):
    gone = True
check(gone, "the previous client is dropped when a new one connects")
b.sendall(req)
check(bus_read(8) == req, "the new client's request reaches the bus")
os.write(master, resp)
check(b"".join(recv_all(b)) == resp, "and its answer comes back to it")
b.close()
time.sleep(0.3)
c = connect()
time.sleep(0.2)
c.sendall(req)
check(bus_read(8) == req, "after a client leaves, the next one gets the line")
c.close()
fw.terminate()
fw.wait(5)
log = Path("/out/fw-frames.log").read_text()
check("takes the line over" in log, "the takeover is logged")
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
