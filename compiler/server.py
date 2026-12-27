# multi-bus-gateway-esphome — the compiler: ESPHome's command line behind a
# small HTTP/WebSocket server, for the nodes service only.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Why this exists (docs/adr/0008-own-compiler.md): from ESPHome 2026.9 the
dashboard the service used to drive is gone (the image runs Device Builder,
whose API is internal and moving). ESPHome's command line is the stable,
public interface; this server puts exactly what the service needs on top of
it, in the shape the service already speaks:

  GET  /version                       {"version": "2026.12.2"}
  GET  /devices                       {"configured": [...], "importable": []}
  GET  /edit?configuration=x.yaml     the file;  POST: write it (body = YAML)
  POST /archive?configuration=x.yaml  move it to /config/archive/
  GET  /components                    {name: hash} of our components in /config/.mbg-components/
  PUT  /components/<name>             {"files": {…}}: replace one (written aside, then swapped in)
  GET  /downloads?configuration=      the built images: [{title, file, …}]
  GET  /download.bin?configuration=&file=   one of them
  WS   /validate, /compile            {"type":"spawn","configuration":…} →
                                      {"event":"line","data":…}… {"event":"exit","code":N}
                                      compile also takes "build" (the identity, given to the
                                      firmware as the substitution mbg_build) and "expect"
                                      ({file: sha256}: the files the identity was made of;
                                      checked once the build has its slot, exit 3 if changed)
  GET  /health                        no token

Every request but /health needs the header X-Compiler-Token (COMPILER_TOKEN).
No port is published: only the service reaches it, on a network of their own.
One build at a time (memory); validations run alongside.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path

from aiohttp import WSMsgType, web

CONFIG = Path(os.environ.get("CONFIG_DIR", "/config"))
DATA = Path(os.environ.get("ESPHOME_DATA_DIR") or CONFIG / ".esphome")
TOKEN = os.environ.get("COMPILER_TOKEN", "")
NAME_RE = re.compile(r"^\.?[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.ya?ml$")
IMAGES = ("firmware.factory.bin", "firmware.ota.bin", "firmware.bin")
BUILD_RE = re.compile(r"^[0-9a-f]{64}$")


def file_sha(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""
log = logging.getLogger("compiler")
build_slot = asyncio.Semaphore(1)


def esphome_version() -> str:
    from esphome.const import __version__
    return __version__


def config_path(name: str) -> Path:
    if not NAME_RE.match(name or "") or "/" in name or ".." in name:
        raise web.HTTPUnprocessableEntity(text="configuration: a YAML file name in /config")
    return CONFIG / name


def storage(name: str) -> dict:
    try:
        return json.loads((DATA / "storage" / f"{name}.json").read_text())
    except (OSError, ValueError):
        return {}


@web.middleware
async def guard(request, handler):
    # no token, no access: an empty COMPILER_TOKEN never means "open" (it refuses to start, below)
    if request.path != "/health" and (not TOKEN or not hmac.compare_digest(
            request.headers.get("X-Compiler-Token", ""), TOKEN)):
        raise web.HTTPUnauthorized(text="X-Compiler-Token")
    return await handler(request)


async def health(_):
    return web.json_response({"ok": True, "esphome": esphome_version()})


async def version(_):
    return web.json_response({"version": esphome_version()})


async def devices(_):
    out = []
    for f in sorted(CONFIG.glob("*.y*ml")):
        if f.name.startswith(".") or f.name in ("secrets.yaml", "secrets.yml"):
            continue
        st = storage(f.name)
        out.append({"configuration": f.name, "name": st.get("name") or f.stem,
                    "friendly_name": st.get("friendly_name"), "target_platform": st.get("esp_platform"),
                    "deployed_version": st.get("esphome_version"), "current_version": esphome_version(),
                    "address": st.get("address")})
    return web.json_response({"configured": out, "importable": []})


async def edit_get(request):
    path = config_path(request.query.get("configuration", ""))
    if not path.is_file():
        raise web.HTTPNotFound(text="no such configuration")
    return web.Response(text=path.read_text(encoding="utf-8"), content_type="application/yaml")


async def edit_post(request):
    path = config_path(request.query.get("configuration", ""))
    body = await request.read()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(body)
    tmp.replace(path)
    log.info("wrote %s (%d bytes)", path.name, len(body))
    return web.Response(text="ok")


COMPONENTS = CONFIG / ".mbg-components"           # our own components (app/components.py)
COMPONENT_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
COMPONENT_FILE_RE = re.compile(r"^[a-z0-9_]+\.(py|h|cpp)$")


def files_hash(fs: dict) -> str:
    h = hashlib.sha256()
    for fn in sorted(fs):
        h.update(fn.encode() + b"\0" + fs[fn].encode() + b"\0")
    return h.hexdigest()[:16]


async def components_get(_):
    """{name: hash} of the components the service shipped here."""
    out = {}
    if COMPONENTS.is_dir():
        for d in sorted(COMPONENTS.iterdir()):
            if d.is_dir() and COMPONENT_RE.match(d.name):
                out[d.name] = files_hash({f.name: f.read_text(encoding="utf-8") for f in d.iterdir()
                                          if COMPONENT_FILE_RE.match(f.name)})
    return web.json_response(out)


async def components_put(request):
    """Replace one component with {"files": {name: text}}: written aside, then
    swapped in, so a compile never sees half of it."""
    name = request.match_info["name"]
    if not COMPONENT_RE.match(name):
        raise web.HTTPBadRequest(text="bad component name")
    body = await request.json()
    fs = body.get("files") if isinstance(body, dict) else None
    if not isinstance(fs, dict) or not fs or "__init__.py" not in fs or \
            not all(COMPONENT_FILE_RE.match(str(k)) and isinstance(v, str) for k, v in fs.items()):
        raise web.HTTPBadRequest(text="files: {name.py|.h|.cpp: text}, with __init__.py")
    COMPONENTS.mkdir(exist_ok=True)
    new, old, final = COMPONENTS / f".{name}.new", COMPONENTS / f".{name}.old", COMPONENTS / name
    for d in (new, old):
        shutil.rmtree(d, ignore_errors=True)
    new.mkdir()
    for fn, text in fs.items():
        (new / fn).write_text(text, encoding="utf-8")
    if final.exists():
        final.rename(old)
    new.rename(final)
    shutil.rmtree(old, ignore_errors=True)
    log.info("component %s written (%s)", name, files_hash(fs))
    return web.json_response({"name": name, "sha": files_hash(fs)})


async def archive(request):
    name = request.query.get("configuration", "")
    path = config_path(name)
    if not path.is_file():
        raise web.HTTPNotFound(text="no such configuration")
    (CONFIG / "archive").mkdir(exist_ok=True)
    target = CONFIG / "archive" / name
    if target.exists():                 # an earlier archive of the same name stays
        target = target.with_name(f"{target.stem}.{time.strftime('%Y%m%d-%H%M%S')}{target.suffix}")
    shutil.move(str(path), str(target))
    build = storage(name).get("build_path")
    if build and Path(build).is_dir() and str(Path(build).resolve()).startswith(str(DATA.resolve())):
        shutil.rmtree(build, ignore_errors=True)
    (DATA / "storage" / f"{name}.json").unlink(missing_ok=True)
    log.info("archived %s", name)
    return web.Response(text="ok")


def image_dir(name: str) -> Path | None:
    st = storage(name)
    fw = st.get("firmware_bin_path")
    return Path(fw).parent if fw else None


async def downloads(request):
    name = request.query.get("configuration", "")
    config_path(name)
    d = image_dir(name)
    out = []
    for f in IMAGES:
        if d and (d / f).is_file():
            out.append({"title": f, "description": "", "file": f, "download": f"{Path(name).stem}-{f}"})
    return web.json_response(out)


async def download_bin(request):
    name = request.query.get("configuration", "")
    config_path(name)
    file = request.query.get("file", "")
    d = image_dir(name)
    if file not in IMAGES or not d or not (d / file).is_file():
        raise web.HTTPNotFound(text="not built")
    return web.Response(body=(d / file).read_bytes(), content_type="application/octet-stream")


def command(kind: str):
    async def run(request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        msg = await ws.receive()
        if msg.type != WSMsgType.TEXT:
            await ws.close()
            return ws
        try:
            spawn = json.loads(msg.data)
            path = config_path(str(spawn.get("configuration") or ""))
        except (ValueError, web.HTTPException):
            await ws.send_json({"event": "line", "data": "bad request\n"})
            await ws.send_json({"event": "exit", "code": 2})
            await ws.close()
            return ws
        verb = "config" if kind == "validate" else "compile"
        build = str(spawn.get("build") or "")
        expect = spawn.get("expect") if isinstance(spawn.get("expect"), dict) else {}
        if (build and not BUILD_RE.match(build)) or not all(NAME_RE.match(str(f)) for f in expect):
            await ws.send_json({"event": "line", "data": "bad request: build or expect\n"})
            await ws.send_json({"event": "exit", "code": 2})
            await ws.close()
            return ws
        slot = build_slot if verb == "compile" else _NoSlot()
        async with slot:
            # what the build was asked for must be what is compiled: a file
            # changed while the build waited for its slot is not built
            changed = [f for f, sha in expect.items() if file_sha(CONFIG / f) != sha]
            if changed:
                await ws.send_json({"event": "line", "data": f"changed while the build waited: {', '.join(changed)}\n"})
                await ws.send_json({"event": "exit", "code": 3})
                await ws.close()
                return ws
            args = ["esphome"] + (["-s", "mbg_build", build] if build and verb == "compile" else []) + [verb, str(path)]
            proc = await asyncio.create_subprocess_exec(
                *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, cwd=str(CONFIG))
            log.info("%s %s (pid %s)", verb, path.name, proc.pid)

            async def drain():
                # read what the client sends: that is what answers its pings
                # (aiohttp answers them only while someone reads) and what
                # tells us it left — a long compile is silent for minutes
                async for _ in ws:
                    pass

            async def relay():
                async for line in lines_of(proc.stdout):
                    if ws.closed:
                        return
                    await ws.send_json({"event": "line", "data": line})
            reader = asyncio.create_task(drain())
            output = asyncio.create_task(relay())
            try:
                # whichever ends first: the output (the process is done) or the
                # client (it left: the build stops now, never held by a full pipe)
                await asyncio.wait([reader, output], return_when=asyncio.FIRST_COMPLETED)
                if output.done():
                    code = await proc.wait()
                    if not ws.closed:
                        await ws.send_json({"event": "exit", "code": code})
                    log.info("%s %s: exit %s", verb, path.name, code)
            finally:
                reader.cancel()
                if proc.returncode is None:                 # the client went away: stop the build
                    log.info("%s %s: the client left, stopping it", verb, path.name)
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), 10)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()
                output.cancel()
        await ws.close()
        return ws
    return run


async def lines_of(stream, cap: int = 4000):
    """A process's output as lines, read in chunks. A progress bar redraws
    itself with \r and never ends a line (a toolchain download makes one of
    megabytes), so \r ends a line too, and an endless line is cut at `cap`."""
    buf = ""
    while True:
        chunk = await stream.read(8192)
        if not chunk:
            break
        buf += chunk.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
        *done, buf = buf.split("\n")
        for line in done:
            if line.strip():
                yield line[:cap] + "\n"
        if len(buf) > cap:
            yield buf[:cap] + "\n"
            buf = ""
    if buf.strip():
        yield buf[:cap] + "\n"


class _NoSlot:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def make_app() -> web.Application:
    app = web.Application(middlewares=[guard], client_max_size=4 * 1024 * 1024)
    app.add_routes([
        web.get("/health", health), web.get("/version", version), web.get("/devices", devices),
        web.get("/edit", edit_get), web.post("/edit", edit_post), web.post("/archive", archive),
        web.get("/downloads", downloads), web.get("/download.bin", download_bin),
        web.get("/compile", command("compile")), web.get("/validate", command("validate")),
        web.get("/components", components_get), web.put("/components/{name}", components_put),
    ])
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if len(TOKEN) < 16:
        # fail closed: a compiler anyone could drive reads secrets.yaml and writes code that is built
        log.error("COMPILER_TOKEN is missing or shorter than 16 characters: refusing to start")
        raise SystemExit(2)
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "6052")), access_log=None)
