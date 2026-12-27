# multi-bus-gateway-esphome — the compiler's smoke test, run inside its image
# against the running server (it uses the real ESPHome CLI):
#   docker exec <compiler> python3 /srv/smoke_test.py
# It writes and validates a throwaway configuration (.mbg-smoke-*.yaml, removed
# at the end); it never compiles to the end (one compile starts and is left at
# its first line: the server must stop it).
import asyncio
import hashlib
import json
import shutil
import os
import sys
import time

import aiohttp

BASE = "http://127.0.0.1:6052"
TOKEN = os.environ.get("COMPILER_TOKEN", "")
NAME = f"mbg-smoke-{os.getpid()}.yaml"
YAML = "esphome:\n  name: mbg-smoke\nesp32:\n  board: esp32dev\n  framework:\n    type: esp-idf\nlogger:\n"
failures = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


async def main():
    h = {"X-Compiler-Token": TOKEN}
    async with aiohttp.ClientSession() as s:
        async with s.get(BASE + "/health") as r:
            check(r.status == 200 and (await r.json())["ok"], "health answers without a token")
        async with s.get(BASE + "/version") as r:
            check(r.status == 401, "no token: 401")
        async with s.get(BASE + "/version", headers=h) as r:
            v = (await r.json())["version"]
            check(r.status == 200 and v.count(".") == 2, f"version {v}")
        async with s.post(BASE + f"/edit?configuration={NAME}", data=YAML, headers=h) as r:
            check(r.status == 200, "write a configuration")
        async with s.get(BASE + f"/edit?configuration={NAME}", headers=h) as r:
            check(await r.text() == YAML, "read it back unchanged")
        for bad in ("../etc/passwd", "x/y.yaml", "a.txt", ""):
            async with s.get(BASE + f"/edit?configuration={bad}", headers=h) as r:
                check(r.status == 422, f"refuses the name {bad!r}")
        async with s.get(BASE + "/devices", headers=h) as r:
            names = [d["configuration"] for d in (await r.json())["configured"]]
            check(NAME in names and "secrets.yaml" not in names, "listed, secrets.yaml not")
        async with s.ws_connect(BASE + "/validate", headers=h, heartbeat=20) as ws:
            await ws.send_json({"type": "spawn", "configuration": NAME})
            lines, code = 0, None
            async for m in ws:
                d = json.loads(m.data)
                if d["event"] == "line":
                    lines += 1
                else:
                    code = d["code"]
                    break
            check(code == 0 and lines > 0, f"validate streams {lines} lines and exits {code}")
        async def compile_(spawn, leave_after_first_line=False):
            async with s.ws_connect(BASE + "/compile", headers=h, heartbeat=20) as ws:
                await ws.send_json({"type": "spawn", "configuration": NAME, **spawn})
                async for m in ws:
                    d = json.loads(m.data)
                    if d["event"] == "exit":
                        return d["code"]
                    if leave_after_first_line:
                        return "left"
            return None
        # a file that changed since the build was asked for is not compiled
        code = await compile_({"expect": {NAME: "0" * 64}})
        check(code == 3, f"a changed file is not compiled: exit {code}")
        code = await compile_({"build": "not-hex"})
        check(code == 2, f"a malformed build identity is refused: exit {code}")
        # a client that leaves stops its build at once: the only slot is free again
        good = hashlib.sha256(YAML.encode()).hexdigest()
        left = await compile_({"build": "a" * 64, "expect": {NAME: good}}, leave_after_first_line=True)
        t0 = time.monotonic()
        code = await asyncio.wait_for(compile_({"expect": {NAME: "0" * 64}}), 60)
        check(left == "left" and code == 3 and time.monotonic() - t0 < 20,
              f"a build whose client left gives its slot back ({time.monotonic() - t0:.1f} s)")
        # our components: written aside and swapped in, listed by hash, bad input refused
        comp = {"__init__.py": "# smoke\n", "smoke.h": "#pragma once\n"}
        async with s.put(BASE + "/components/mbg_smoke", json={"files": comp}, headers=h) as r:
            sha = (await r.json()).get("sha") if r.status == 200 else None
            check(r.status == 200 and sha, "a component written")
        async with s.get(BASE + "/components", headers=h) as r:
            check((await r.json()).get("mbg_smoke") == sha, "listed with the same hash")
        for name, files in (("../x", comp), ("Bad", comp), ("mbg_smoke", {"x.sh": "x"}),
                            ("mbg_smoke", {"smoke.h": "x"})):
            async with s.put(BASE + f"/components/{name}", json={"files": files}, headers=h) as r:
                check(r.status in (400, 404), f"refuses {name!r} {sorted(files)}")
        shutil.rmtree("/config/.mbg-components/mbg_smoke", ignore_errors=True)
        async with s.get(BASE + f"/downloads?configuration={NAME}", headers=h) as r:
            check(await r.json() == [], "nothing built: no downloads")
        async with s.post(BASE + f"/archive?configuration={NAME}", headers=h) as r:
            check(r.status == 200, "archive it")
        # the same name again, archived again: the first archive stays
        async with s.post(BASE + f"/edit?configuration={NAME}", data=YAML + "# again\n", headers=h) as r:
            check(r.status == 200, "the same name written again")
        async with s.post(BASE + f"/archive?configuration={NAME}", headers=h) as r:
            check(r.status == 200, "archived again")
    stem = NAME[:-len(".yaml")]
    kept = sorted(f for f in os.listdir("/config/archive") if f == NAME or f.startswith(stem + "."))
    check(len(kept) == 2 and open(f"/config/archive/{NAME}").read() == YAML, f"both archives kept, the first as it was: {kept}")
    for f in kept:
        os.remove(f"/config/archive/{f}")
    for d in ("/config/.esphome/build/mbg-smoke", "/build/mbg-smoke"):    # the build that was left
        shutil.rmtree(d, ignore_errors=True)


asyncio.run(main())
print(f"{len(failures)} failed" if failures else "all passed")
sys.exit(1 if failures else 0)
