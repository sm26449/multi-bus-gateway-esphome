# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""The service: a page under /nodes and its API under /nodes/api.

The page does the USB work in the user's browser (Web Serial): it identifies
the chip, then installs the basic image, a full configuration from the ESPHome
dashboard, or a firmware file of the user's own. This side prepares what the
browser writes: it builds images through ESPHome, serves them with an
esp-web-tools manifest, and lists the nodes that announce themselves.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import logging
import time
import uuid
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import boards as boards_mod
from . import bootstrap, components, firmware, mbg
from .health import Alertd, Health
from .presets import PresetError, Presets
from .rollout import NODE_TIMEOUT_S, Rollout
from . import nodespec
from .specs import Specs, diff_stats, file_hash, ownership
from .auth import need, who
from .builds import Builds
from .esphome import EsphomeDashboard, EsphomeError, EsphomeNotFound
from .history import History
from .ota import OtaStore, make_server
from .registry import Registry, start_listener
from .settings import Settings

__version__ = "0.1.0"
logger = logging.getLogger("mbg-esphome")
STATIC = Path(__file__).resolve().parent.parent / "static"
_CONFIG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}\.ya?ml$")
_MAC_RE = re.compile(r"^[0-9a-fA-F]{12}$")
COMMANDS = ("restart", "update", "factory_reset", "onewire_scan")
_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
# ESPHome's target_platform → the chip family esp-web-tools matches against
_CHIP_FAMILIES = {
    "esp8266": "ESP8266", "esp32": "ESP32", "esp32s2": "ESP32-S2", "esp32s3": "ESP32-S3",
    "esp32c3": "ESP32-C3", "esp32c6": "ESP32-C6", "esp32h2": "ESP32-H2", "esp32c2": "ESP32-C2",
}


def _secrets_fp(text: str) -> str:
    """A fingerprint of the service's secrets (the mbg_ keys) as the compiler
    holds them: a rotated password changes it, and with it every build's
    identity. The values themselves never leave here."""
    keys = sorted(set(re.findall(r"^(mbg_[A-Za-z0-9_]+)\s*:", text or "", re.M)))
    return file_hash("\n".join(f"{k}={bootstrap.secret_value(text, k)}" for k in keys))[:16]


def create_app(settings: Optional[Settings] = None, client=None, start_mqtt: bool = True) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for w in settings.warnings() + settings.admin_warnings():
            logger.warning(w)
        mqtt = start_listener(registry, settings) if start_mqtt else None
        app.state.mqtt = mqtt
        ota_server = make_server(ota_store, settings.ota_port) if start_mqtt else None
        ota_task = asyncio.get_running_loop().create_task(ota_server.serve()) if ota_server else None

        async def _esphome_version() -> None:
            try:
                app.state.esphome_version = await asyncio.to_thread(lambda: esphome().version())
                text = await asyncio.to_thread(esphome().get_config, "secrets.yaml")
                app.state.secrets_fp = _secrets_fp(text)
            except EsphomeNotFound:
                pass                            # no secrets yet: made by the first image prepared
            except EsphomeError as e:
                logger.warning("the compiler's version or secrets are not known yet: %s", e)

        async def _tick(n: int) -> None:
            """One maintenance tick. Never raises: one bad tick never ends the loop."""
            try:
                # the build identity includes the compiler's version: known, or the
                # nodes' firmware state says it is not; refreshed every 5 min
                if not app.state.esphome_version or n % 30 == 0:
                    await _esphome_version()
                registry.tick()                 # online → offline by silence, for the live page
                configs = _configs_by_mac()
                fleet_health.tick([_node_view(x, configs) for x in registry.list()])
                if n % 3 == 0:
                    await asyncio.to_thread(registry.save)
                    await asyncio.to_thread(fleet_health.save)
                app.state.tick_error = ""
            except Exception as e:  # noqa: BLE001
                logger.exception("the maintenance tick failed")
                app.state.tick_error = f"{type(e).__name__}: {e}"
            app.state.tick_at = time.time()
        app.state.tick = _tick

        async def _persist():
            n = 0
            while True:
                await asyncio.sleep(10)
                n += 1
                await _tick(n)
        app.state.tick_at, app.state.tick_error = time.time(), ""
        await _esphome_version()
        persist = asyncio.get_running_loop().create_task(_persist())
        yield
        # what runs ends first, each with its verdict in the history; then the
        # transports; then the last saves
        persist.cancel()
        await asyncio.wait([persist], timeout=5)
        await builds.shutdown()
        for name in ("rollout_task", "bulk"):
            task = getattr(app.state, name, None)
            if task is not None and not task.done():
                task.cancel()
                await asyncio.wait([task], timeout=5)
        if ota_server is not None:
            ota_server.should_exit = True
            await asyncio.wait([ota_task], timeout=5)
        if mqtt is not None:
            mqtt.loop_stop()
            mqtt.disconnect()
        registry.save()
        fleet_health.save()

    app = FastAPI(title="multi-bus-gateway-esphome", version=__version__, lifespan=lifespan,
                  docs_url="/nodes/api/docs", openapi_url="/nodes/api/openapi.json", redoc_url=None)
    viewer, operator, admin = need("viewer", settings), need("operator", settings), need("admin", settings)

    def esphome() -> EsphomeDashboard:
        return client or EsphomeDashboard(settings.esphome_url, settings.esphome_username,
                                          settings.esphome_password, settings.compiler_token)

    async def call(fn, *a):
        """A blocking dashboard call off the event loop, its failure as a 502."""
        try:
            return await asyncio.to_thread(fn, *a)
        except EsphomeError as e:
            raise HTTPException(status_code=502, detail=str(e))

    builds = Builds(esphome, settings.data_dir / "builds.json", settings.build_timeout_s)

    def build_identity(file_sha: str, used: Optional[List[str]] = None) -> str:
        """What a build of a configuration is of: its file, the node core it
        includes, the ESPHome that compiles it, our components it loads, and the
        values of the service's secrets (the broker account, the passwords) — a
        changed core, component, ESPHome or secret changes the image, though no
        file did. The same for the basic images and the configurations."""
        core = bootstrap.content_hash(bootstrap.core_yaml(settings.node_mqtt_host, settings.node_mqtt_port,
                                                          settings.ota_base))
        comps = f" components {components.identity(used)}" if used else ""
        return file_hash(f"{file_sha} core {core} esphome {app.state.esphome_version}{comps} "
                         f"secrets {app.state.secrets_fp}")
    app.state.esphome_version = ""          # the compiler's, refreshed by /status and every build
    app.state.secrets_fp = ""               # a fingerprint of the service's secrets as the compiler holds them
    app.state.build_identity = build_identity
    ota_store = OtaStore()
    registry = Registry(settings.data_dir / "nodes.json", settings.offline_after_s)
    history = History(settings.data_dir)
    app.state.history = history
    # health and alerts (app/health.py): samples, restarts, offline; alertd
    fleet_health = Health(settings.data_dir / "health.json", Alertd(settings.alertd_url, settings.alertd_api_key),
                    settings.alert_offline_s, on_history=lambda kind, mac, f: history.record(kind, mac, by="health", **f))
    app.state.health = fleet_health

    def _on_history(kind: str, mac: str, fields: Dict) -> None:
        # what nodes do (first seen, changes, answers, online/offline, restarts) goes to the history
        history.record(kind, mac, by="node", **fields)
        if kind in ("node.status", "node.restarted"):       # the only ones health looks at
            fleet_health.observe(kind, mac, fields, app.state.node_view(mac))
    registry.on_history = _on_history

    def _protected() -> set:
        """Kept images no pruning removes: what each node was last sent, and
        what it says it runs — however long ago that was."""
        out = set()
        for n in registry.list():
            last = history.query(kind="deploy.sent", subject=n["mac"], limit=1)
            if last:
                out.update(x for x in (last[0].get("artifact"), last[0].get("identity")) if x)
            if n.get("build_id"):
                out.add(n["build_id"])
        return out

    async def _build_finished(job, content: str, esphome_version: str) -> None:
        """A build into the history: its log (blob) and, when it succeeded, its
        app image kept under its own SHA-256 (two builds of one identity are two
        binaries) with the chip it is for, for rolling a node back to it."""
        kept = artifact = chip = None
        if job.status == "success" and content:
            try:
                cli = esphome()
                entry = next((c for c in (await asyncio.to_thread(cli.devices))["configured"]
                              if c.get("configuration") == job.config), {})
                chip = _CHIP_FAMILIES.get(re.sub(r"[^a-z0-9]", "", str(entry.get("target_platform") or "").lower()))
                files = [str(f.get("file") or "") for f in await asyncio.to_thread(cli.downloads, job.config)]
                part = next((f for f in files if f.endswith("ota.bin")), None) or \
                    next((f for f in files if f.endswith(".bin") and "factory" not in f), None)
                if part:
                    data, _ = await asyncio.to_thread(cli.download_bin, job.config, part)
                    artifact = hashlib.sha256(data).hexdigest()
                    history.keep_firmware(job.config, artifact, data, keep_also=_protected())
                    kept = len(data)
            except EsphomeError as e:
                logger.warning("could not keep the firmware of %s: %s", job.config, e)
        history.record("build.finished", job.config, by=builds.by.pop(job.id, ""), status=job.status,
                       step=job.step, code=job.code, error=job.error or None, identity=content or None,
                       esphome=esphome_version, started=job.started, ended=job.ended,
                       log=history.put_blob("\n".join(job.lines)), firmware_kept=kept, artifact=artifact, chip=chip)
    builds.on_finished = _build_finished
    app.state.settings, app.state.builds, app.state.registry = settings, builds, registry
    app.state.ota_store = ota_store

    # ── the page ─────────────────────────────────────────────────────────────
    @app.get("/nodes")
    def _slash():
        return RedirectResponse("/nodes/")

    @app.get("/nodes/")
    def page(me: Dict = Depends(viewer)):
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/nodes/static", StaticFiles(directory=STATIC), name="static")

    # ── state ────────────────────────────────────────────────────────────────
    @app.get("/nodes/api/status")
    async def status(request: Request, me: Dict = Depends(viewer)):
        try:
            version = await asyncio.to_thread(lambda: esphome().version())
            app.state.esphome_version = version
            es = {"reachable": True, "version": version}
        except EsphomeError as e:
            es = {"reachable": False, "error": str(e)}
        alerts = {"configured": fleet_health.alertd.configured, "sent": fleet_health.alertd.sent,
                  "error": fleet_health.alertd.last_error}
        return {"service": __version__, "user": me, "esphome": es, "alerts": alerts,
                "mqtt": {"connected": registry.mqtt_connected, "error": registry.mqtt_error,
                         "node_broker": f"{settings.node_mqtt_host}:{settings.node_mqtt_port}"},
                "problems": settings.problems() + settings.warnings() + (
                    settings.admin_warnings() if me["role"] == "admin" else []) + (
                    [f"the maintenance loop failed: {app.state.tick_error} (see the service log)"]
                    if getattr(app.state, "tick_error", "") else []),
                "builder_url": settings.builder_url}

    @app.get("/nodes/api/esphome/names")
    def esphome_names(me: Dict = Depends(viewer)):
        """ESPHome's integration names: an id may not be one (the wizard avoids them)."""
        return {"names": sorted(boards_mod.ESPHOME_NAMES)}

    @app.get("/nodes/api/families")
    def families(me: Dict = Depends(viewer)):
        return {"families": [{"id": k, **{x: v[x] for x in ("label", "chip")},
                              "flash_options": list((v.get("flash") or {}).keys())}
                             for k, v in bootstrap.FAMILIES.items()],
                "unsupported": bootstrap.UNSUPPORTED}

    # ── boards ───────────────────────────────────────────────────────────────
    chips = boards_mod.load_chips()
    user_boards = settings.data_dir / "boards"
    profiles = boards_mod.load_profiles(chips=chips, user_root=user_boards)

    def _reload_profiles() -> None:
        # read first, then swap in place (every route holds this same dict): no
        # request sees it empty while the files are read
        new = boards_mod.load_profiles(chips=chips, user_root=user_boards)
        for k in [k for k in profiles if k not in new]:
            profiles.pop(k, None)
        profiles.update(new)
    app.state.profiles = profiles

    @app.get("/nodes/api/boards")
    def boards(me: Dict = Depends(viewer)):
        """The board profiles: one generic per chip family, the built-in
        boards, then the user's ("custom"; one with a built-in's id overrides
        it). `errors`: the user's files that could not be loaded, and why."""
        return {"boards": [boards_mod.summary(p) for p in profiles.values()],
                "errors": dict(boards_mod.load_errors)}

    def _save_profile(p: Dict, me: Dict, how: str) -> Dict:
        bid = str(p.get("id") or "")
        if not re.match(r"^[a-z0-9_]{3,48}$", bid):
            raise HTTPException(status_code=422, detail="id: 3–48 of a–z, 0–9, _ (it is the file name)")
        if bid.startswith("generic_"):
            raise HTTPException(status_code=422, detail="generic_… ids belong to the service")
        p = boards_mod.clean(p)
        errs = boards_mod.validate(p, chips)
        if errs:
            raise HTTPException(status_code=422, detail={"errors": errs})
        user_boards.mkdir(parents=True, exist_ok=True)
        path = user_boards / f"{bid}.json"
        previous = path.read_text() if path.exists() else None
        text = json.dumps(p, indent=1, ensure_ascii=False) + "\n"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text)
        tmp.replace(path)
        _reload_profiles()
        history.record("profile.saved", bid, by=me["user"], role=me["role"], how=how,
                       profile=history.put_blob(text), previous=history.put_blob(previous) if previous else None,
                       overrides=profiles[bid].get("overrides"))
        logger.info("board profile %s %s by %s", bid, how, me["user"])
        return boards_mod.summary(profiles[bid])

    @app.put("/nodes/api/boards/{board_id}")
    def board_save(board_id: str, payload: Dict = Body(...), me: Dict = Depends(admin)):
        """Save a profile of the user's (the service's volume). Same id as a
        built-in: it overrides it, until deleted."""
        if payload.get("id") != board_id:
            raise HTTPException(status_code=422, detail="the profile's id must match the URL")
        return _save_profile(payload, me, "saved")

    @app.post("/nodes/api/boards/import")
    def board_import(payload: Dict = Body(...), me: Dict = Depends(admin)):
        """A profile from a file someone shared (its JSON, as the body):
        validated, never executed, then the user's."""
        return _save_profile(payload, me, "imported")

    @app.delete("/nodes/api/boards/{board_id}")
    def board_delete(board_id: str, me: Dict = Depends(admin)):
        """Delete a profile of the user's (a built-in one it overrode comes back)."""
        path = user_boards / f"{board_id}.json"
        if not re.match(r"^[a-z0-9_]{3,48}$", board_id) or not path.exists():
            raise HTTPException(status_code=404, detail="no profile of yours by that id (built-in ones cannot be deleted)")
        text = path.read_text()
        path.unlink()
        _reload_profiles()
        history.record("profile.deleted", board_id, by=me["user"], role=me["role"], profile=history.put_blob(text))
        return {"id": board_id, "deleted": True, "builtin_back": board_id in profiles}

    @app.post("/nodes/api/boards/preview")
    def board_preview(payload: Dict = Body(...), me: Dict = Depends(admin)):
        """A draft profile as the editor shows it, saving nothing: what is
        wrong (in words), every GPIO with its role, every expander pin."""
        p = boards_mod.clean(payload)
        errors = boards_mod.validate(p, chips)
        out = {"errors": errors, "pins": [], "expander_pins": []}
        if p.get("family") in chips:
            try:
                out["pins"] = boards_mod.pins_of(p, chips)
                out["expander_pins"] = boards_mod.expander_pins(p)
            except (KeyError, TypeError, ValueError):
                pass                                # a draft too broken to map: its errors say why
        out["not_yet"] = [{"id": f.get("id"), "name": f.get("name"), "kind": f.get("kind")}
                          for f in nodespec.not_yet(p)] if not errors else []
        return out

    @app.post("/nodes/api/boards/try")
    async def board_try(payload: Dict = Body(...), me: Dict = Depends(admin)):
        """Try a draft profile without a node: a configuration with the IO the
        wizard can generate on it, the node core and the board's network, run
        through ESPHome's own validation. Written as .mbg-try.yaml (hidden,
        overwritten by the next try)."""
        p = boards_mod.clean(payload)
        errors = boards_mod.validate(p, chips)
        if errors:
            raise HTTPException(status_code=422, detail={"errors": errors})
        draft = {**p, "id": p["id"]}
        spec = nodespec.full_spec(draft, "mbg-try", "000000000000")   # its IO and a bridge on each bus
        errs, _w = nodespec.check(spec, {p["id"]: draft}, chips)
        if errs:
            raise HTTPException(status_code=422, detail={"errors": errs})
        await _ensure_secrets()
        await _ensure_core()
        try:
            text = nodespec.render(spec, {p["id"]: draft}, settings.node_mqtt_host, settings.node_mqtt_port,
                                   settings.ota_base)
        except ValueError as e:                   # a value of the profile's that is not plain data
            raise HTTPException(status_code=422, detail={"errors": [f"the profile: {e}"]})
        await call(esphome().save_config, ".mbg-try.yaml", text)
        lines, code = [], None
        try:
            async for msg in esphome().stream_command("validate", ".mbg-try.yaml"):
                if msg.get("event") == "line":
                    lines.append(re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", str(msg.get("data", ""))).rstrip())
                elif msg.get("event") == "exit":
                    code = int(msg.get("code", 1))
        except EsphomeError as e:
            raise HTTPException(status_code=502, detail=str(e))
        problems = [ln for ln in lines if re.search(r"\b(ERROR|Failed config|\[source)", ln)] or \
            ([] if code == 0 else lines[-15:])
        return {"ok": code == 0, "code": code, "problems": problems, "lines": len(lines), "yaml": text}

    @app.get("/nodes/api/boards/{board_id}/export")
    def board_export(board_id: str, me: Dict = Depends(viewer)):
        """A profile as a file, to share or to propose upstream."""
        p = profiles.get(board_id)
        if p is None or p.get("generic"):
            raise HTTPException(status_code=404, detail="no such board profile (generic ones are not files)")
        return Response(content=json.dumps(boards_mod.clean(p), indent=1, ensure_ascii=False) + "\n",
                        media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{board_id}.json"'})

    @app.get("/nodes/api/boards/{board_id}")
    def board(board_id: str, me: Dict = Depends(viewer)):
        """One board: its profile and every GPIO — free, fixed, reserved or
        unusable — with what it can do and what to watch out for."""
        p = profiles.get(board_id)
        if p is None:
            raise HTTPException(status_code=404, detail="no such board")
        return {"board": p, "pins": boards_mod.pins_of(p, chips), "expander_pins": boards_mod.expander_pins(p)}

    # ── node specs: the wizard ───────────────────────────────────────────────
    specs = Specs(settings.data_dir / "specs")
    app.state.specs = specs

    def _render(spec: Dict) -> Dict:
        errors, warnings = nodespec.check(spec, profiles, chips)
        text = ""
        if not errors:
            try:
                text = nodespec.render(spec, profiles, settings.node_mqtt_host,
                                       settings.node_mqtt_port, settings.ota_base)
            except ValueError as e:               # a value that is not plain data: never into the YAML
                errors = [f"cannot be written as configuration: {e}"]
            errors = errors or nodespec.ids_twice(text)
            if errors:
                text = ""
        return {"errors": errors, "warnings": warnings, "yaml": text}

    # one change of the configurations at a time: a save, a retire, a keep and a
    # build's reading of its inputs never interleave
    config_lock = asyncio.Lock()

    async def _current(name: str) -> Optional[str]:
        """The configuration's file on the compiler, or None when there is none.
        A compiler that cannot be read is not a missing file: 502, and
        nothing that would act on "missing" (retire, save) goes ahead."""
        try:
            text = await asyncio.to_thread(esphome().get_config, f"{name}.yaml")
        except EsphomeNotFound:
            return None
        except EsphomeError as e:
            raise HTTPException(status_code=502, detail=f"the compiler cannot be read, so {name}.yaml is not known: {e}")
        specs.note_file(name, text)
        return text

    async def _current_or_unknown(name: str) -> Tuple[Optional[str], Optional[str]]:
        """(text, None), or (None, "unknown") while the compiler cannot be read."""
        try:
            return await _current(name), None
        except HTTPException:
            return None, "unknown"

    @app.post("/nodes/api/specs/new")
    def spec_new(payload: Dict = Body(...), me: Dict = Depends(admin)):
        """A new spec for a board, its fixed IO pre-filled (nothing is saved)."""
        board = profiles.get(str(payload.get("board") or ""))
        if board is None:
            raise HTTPException(status_code=404, detail="no such board")
        return {"spec": nodespec.from_board(board, str(payload.get("name") or ""),
                                            str(payload.get("mac") or "").lower().replace(":", "")),
                "not_yet": [{"id": f["id"], "name": f["name"], "kind": f["kind"]} for f in nodespec.not_yet(board)]}

    @app.post("/nodes/api/specs/preview")
    def spec_preview(payload: Dict = Body(...), me: Dict = Depends(admin)):
        """What a spec would become: errors, warnings, the YAML."""
        return _render(payload.get("spec") or {})

    @app.get("/nodes/api/specs")
    async def spec_list(me: Dict = Depends(viewer)):
        recs = specs.records()
        # the files read side by side, not one compiler round trip after another
        files = await asyncio.gather(*(_current_or_unknown(name) for name in recs))
        out = []
        for (name, rec), (text, unknown) in zip(recs.items(), files):
            sp = rec.get("spec") or {}
            out.append({"name": name, "board": sp.get("board"), "mac": sp.get("mac"),
                        "io": len(sp.get("io") or []), "saved_at": rec.get("saved_at"), "by": rec.get("by"),
                        "state": unknown or ownership(rec, text)})
        return {"specs": out}

    # every /specs/<name>… route reads or writes <name>.yaml on the compiler:
    # only a configuration's name, never the compiler's own files (secrets.yaml)
    _SPEC_PATH = re.compile(r"^/nodes/api/specs/([^/]+)")

    @app.middleware("http")
    async def _spec_names_only(request: Request, call_next):
        m = _SPEC_PATH.match(request.url.path)
        if m and m.group(1) not in ("new", "preview"):
            name = m.group(1)
            if name in nodespec.RESERVED_NAMES or not nodespec._NAME_RE.match(name):
                return JSONResponse({"detail": "no such node configuration"}, status_code=404)
        return await call_next(request)

    @app.delete("/nodes/api/specs/{name}")
    async def spec_delete(name: str, me: Dict = Depends(admin)):
        """Retire a configuration: its YAML goes to the dashboard's archive
        (kept, restorable there), the saved spec goes. The node itself is not
        touched — it keeps running what it has."""
        async with config_lock:
            rec = specs.get(name)
            if rec is None:
                raise HTTPException(status_code=404, detail="no such node configuration")
            last = await _current(name)                       # what is archived, kept in the history too
            if last is not None:
                # only once the file is in the archive does the spec go: a failed
                # archive leaves both, and says so
                try:
                    await asyncio.to_thread(esphome().archive, f"{name}.yaml")
                except EsphomeNotFound:
                    pass                                      # gone meanwhile: nothing left to archive
                except EsphomeError as e:
                    raise HTTPException(status_code=502, detail=str(e))
            specs.delete(name)
            mac = str((rec.get("spec") or {}).get("mac") or "")
            if mac:
                link.retire(mac)                         # MBG keeps its device: the record says so
            registry.notify(mac)
            history.record("config.retired", name, by=me["user"], role=me["role"],
                           yaml=history.put_blob(last) if last else None, mac=(rec.get("spec") or {}).get("mac"))
            logger.info("node configuration %s retired by %s", name, me["user"])
            return {"name": name, "archived": True}

    @app.get("/nodes/api/specs/{name}")
    async def spec_get(name: str, me: Dict = Depends(viewer)):
        rec = specs.get(name)
        current, unknown = await _current_or_unknown(name)
        if rec is None and current is None:
            raise HTTPException(status_code=404 if not unknown else 502,
                                detail="no such node configuration" if not unknown else "the compiler cannot be read")
        return {"name": name, "spec": (rec or {}).get("spec"), "state": unknown or ownership(rec, current),
                "yaml": current}

    @app.put("/nodes/api/specs/{name}")
    async def spec_save(name: str, payload: Dict = Body(...), me: Dict = Depends(admin)):
        """Check, render and write the configuration to the dashboard. A file
        edited since (ESPHome Builder) or not made by the wizard is kept unless
        `force` is true — the wizard never silently overwrites hand edits."""
        spec = payload.get("spec") or {}
        if spec.get("name") != name:
            raise HTTPException(status_code=422, detail="the spec's name must match the URL")
        if settings.problems():
            raise HTTPException(status_code=409, detail="; ".join(settings.problems()))
        out = _render(spec)
        if out["errors"]:
            raise HTTPException(status_code=422, detail={"errors": out["errors"], "warnings": out["warnings"]})
        async with config_lock:
            other = specs.for_mac(spec.get("mac", ""))
            if other and other != name:
                # one node, one configuration: two would publish under the same mbg/nodes/<mac>/…
                raise HTTPException(status_code=409, detail=(
                    f"the node {spec.get('mac')} already has the configuration {other!r}: open that one "
                    "(or change its MAC first)"))
            current = await _current(name)
            if payload.get("create") and (specs.get(name) is not None or current is not None):
                # a new configuration (Start, a clone) never replaces one by the same name
                raise HTTPException(status_code=409, detail=(
                    f"a configuration named {name!r} exists already: choose another network name"))
            state = ownership(specs.get(name), current)
            if state in ("edited", "foreign", "advanced") and not payload.get("force"):
                raise HTTPException(status_code=409, detail=(
                    f"{name}.yaml was changed outside the wizard ({state}): saving would discard those edits. "
                    "Send force: true to replace it, or edit it in ESPHome Builder."))
            await _ensure_secrets()
            await _ensure_core()
            if current != out["yaml"]:
                await call(esphome().save_config, f"{name}.yaml", out["yaml"])
            saved = {**spec, "version": nodespec.SPEC_VERSION}
            specs.save(name, saved, out["yaml"], me["user"])
            registry.notify(str(spec.get("mac") or ""))          # its node now has this configuration
            history.record("config.saved", name, by=me["user"], role=me["role"],
                           spec=history.put_blob(json.dumps(saved, indent=1, sort_keys=True)),
                           yaml=history.put_blob(out["yaml"]),
                           previous_yaml=history.put_blob(current) if current else None,
                           diff=diff_stats(current or "", out["yaml"]), replaced=state if state in ("edited", "foreign", "advanced") else None,
                           restored_from=payload.get("restored_from"), mac=spec.get("mac"), board=spec.get("board"))
            logger.info("node configuration %s saved by %s (%d IO)", name, me["user"], len(spec.get("io") or []))
            return {"configuration": f"{name}.yaml", "content": bootstrap.content_hash(out["yaml"]),
                    "warnings": out["warnings"], "replaced": state if state in ("edited", "foreign", "advanced") else None}

    def _configs_by_mac() -> Dict[str, Dict]:
        out = {}
        for name, rec in specs.records().items():        # read from disk once per change
            sp = rec.get("spec") or {}
            if sp.get("mac"):
                # the file as the service last read it (an edited or advanced one is
                # built as it is), else as the wizard wrote it
                out[str(sp["mac"]).lower()] = {"name": name, "friendly_name": sp.get("friendly_name") or name,
                                               "board": sp.get("board"),
                                               "file_sha256": rec.get("file_now") or rec.get("file_sha256"),
                                               "components": nodespec.components_of(sp)}
        return out

    def _node_view(n: Dict, configs: Dict[str, Dict]) -> Dict:
        """A node as the page shows it: its configuration (if the wizard made
        one) and whether it runs the latest build of its image."""
        cfg = configs.get(n["mac"])
        n["config"] = {k: v for k, v in cfg.items() if k not in ("file_sha256", "components")} if cfg else None
        image = n.get("image")
        mine = bool(cfg and image == cfg["name"] and cfg.get("file_sha256"))
        if mine and not (app.state.esphome_version and app.state.secrets_fp):
            # the identity includes the compiler's version and secrets: without them
            # every configuration would read "build needed"
            n["firmware_state"] = {"state": "unknown",
                                   "detail": "the compiler's version is not known yet (is it reachable?)"}
            return n
        saved = build_identity(cfg["file_sha256"], cfg.get("components")) if mine else None
        n["firmware_state"] = firmware.state(n, builds.last_ok(f"{image}.yaml") if image else None, saved)
        return n
    app.state.node_view = lambda mac: (lambda n: _node_view(n, _configs_by_mac()) if n else None)(
        next((x for x in registry.list() if x["mac"] == mac), None))

    @app.get("/nodes/api/nodes")
    def nodes(me: Dict = Depends(viewer)):
        """The nodes, each with its configuration and firmware state."""
        configs = _configs_by_mac()
        return {"nodes": [_node_view(n, configs) for n in registry.list()]}

    @app.get("/nodes/api/nodes/{mac}")
    def node_one(mac: str, me: Dict = Depends(viewer)):
        """One node: as in the list, plus its history and live entity states."""
        if not _MAC_RE.match(mac or ""):
            raise HTTPException(status_code=422, detail="a node is its MAC: 12 hex digits")
        n = registry.one(mac)
        if n is None:
            raise HTTPException(status_code=404, detail="no such node")
        n["history"] = history.query(subject=mac.lower(), limit=100)
        view = _node_view(n, _configs_by_mac())
        # each entity's key (component/object id, as the node publishes it) and its
        # name: the page never computes an object id itself
        sp = ((specs.get(view["config"]["name"]) or {}).get("spec") if view.get("config") else None) or {}
        try:
            view["entities"] = ([{"key": f"{e['component']}/{e['object_id']}", "name": e["name"],
                                  **({"options": e["options"]} if e.get("options") else {})}
                                 for e in nodespec.entities(sp, profiles)]
                                + [{"key": f"button/{b['object_id']}", "name": b["name"], "press": True}
                                   for b in nodespec.buttons(sp)]) if sp else []
        except (KeyError, TypeError, ValueError):
            view["entities"] = []                     # a spec of a board no longer known: ids only
        return view

    def _sse(event: str, data: Dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"

    def _events(request: Request, wanted: Callable[[str, str], bool], first: Callable[[], List[str]],
                write: Callable[[str, str, Dict], Optional[str]]):
        """A Server-Sent Events response: `first()`, then each registry change
        `wanted(kind, mac)` as `write` makes it. A client too slow to take them
        loses some: it is told at once (`resync`, it reloads), never left with
        a picture missing a change. A comment every 15 s keeps proxies
        from closing it."""
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        dropped = False

        def put(item):
            nonlocal dropped
            try:
                q.put_nowait(item)
            except asyncio.QueueFull:
                dropped = True
        unsubscribe = registry.subscribe(
            lambda kind, mac, data: loop.call_soon_threadsafe(put, (kind, mac, data)) if wanted(kind, mac) else None)

        async def events():
            nonlocal dropped
            try:
                for chunk in first():
                    yield chunk
                while not await request.is_disconnected():
                    if dropped:
                        while not q.empty():
                            q.get_nowait()
                        dropped = False
                        yield _sse("resync", {})
                        continue
                    try:
                        kind, mac, data = await asyncio.wait_for(q.get(), 15)
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    out = write(kind, mac, data)
                    if out:
                        yield out
            finally:
                unsubscribe()
        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/nodes/api/stream")
    async def stream(request: Request, me: Dict = Depends(viewer)):
        """Server-Sent Events: `hello` (every node and its states), then `node` (a node
        changed: its whole view), `state` (an entity's value), `gone`, `resync`.
        A node's log lines have their own stream."""
        def first():
            configs = _configs_by_mac()
            # every node and every state it has reported so far (a retained
            # report may predate this page): the page starts complete
            return [_sse("hello", {"nodes": [_node_view(n, configs) for n in registry.list()],
                                   "states": registry.all_states()})]

        def write(kind, mac, data):
            if kind == "state":
                return _sse("state", {"mac": mac, **data})
            if kind == "gone":
                return _sse("gone", {"mac": mac})
            view = app.state.node_view(mac)
            return _sse("node", view) if view else _sse("gone", {"mac": mac})
        return _events(request, lambda kind, mac: kind != "log", first, write)

    @app.get("/nodes/api/nodes/{mac}/log/stream")
    async def node_log_stream(request: Request, mac: str, me: Dict = Depends(viewer)):
        """One node's log lines as it writes them (`log` events), opened by its
        Log tab only: no other page is sent lines it does not show."""
        mac = _node(mac)["mac"]
        return _events(request, lambda kind, m: kind == "log" and m == mac, lambda: [],
                       lambda kind, m, data: _sse("log", {"mac": m, **data}))

    @app.get("/nodes/api/configs")
    async def configs(me: Dict = Depends(viewer)):
        """The configurations on the ESPHome dashboard (a full image to install)."""
        d = await call(lambda: esphome().devices())
        out = []
        for c in d["configured"]:
            name = str(c.get("configuration") or "")
            if name.startswith("mbg-bootstrap-"):
                continue                          # the basic images have their own choice
            plat = re.sub(r"[^a-z0-9]", "", str(c.get("target_platform") or "").lower())
            out.append({"configuration": name, "name": c.get("friendly_name") or c.get("name"),
                        "chip": _CHIP_FAMILIES.get(plat), "current_version": c.get("current_version"),
                        "deployed_version": c.get("deployed_version"), "address": c.get("address")})
        return {"configs": out}

    # ── the basic image ──────────────────────────────────────────────────────
    async def _ensure_secrets() -> None:
        """Our keys in the dashboard's secrets.yaml: the broker account (from the
        environment), the OTA password and the node page's login (random, made
        once and kept)."""
        cli = esphome()
        try:
            text = await asyncio.to_thread(cli.get_config, "secrets.yaml")
        except EsphomeNotFound:
            text = ""                     # a first start: made now
        except EsphomeError as e:
            # unreadable is not empty: rewriting it would replace the passwords
            # and drop every other secret in the file
            raise HTTPException(status_code=502, detail=f"secrets.yaml cannot be read, so it is left alone: {e}")
        ota = bootstrap.secret_value(text, "mbg_ota_password") or bootstrap.new_ota_password()
        web = bootstrap.secret_value(text, "mbg_web_password") or bootstrap.new_ota_password()
        ap = bootstrap.secret_value(text, "mbg_ap_password") or bootstrap.new_ota_password()
        wanted = {"mbg_ota_password": ota, "mbg_mqtt_username": settings.node_mqtt_username,
                  "mbg_mqtt_password": settings.node_mqtt_password,
                  "mbg_web_username": bootstrap.WEB_USERNAME, "mbg_web_password": web,
                  "mbg_ap_password": ap}
        new, changed = bootstrap.merge_secrets(text, wanted)
        if changed:
            await call(cli.save_config, "secrets.yaml", new)
        app.state.secrets_fp = _secrets_fp(new)

    async def _ensure_core() -> None:
        """The node core package on the dashboard, rendered for this
        deployment's broker and update server (rewritten only when it changed)."""
        cli = esphome()
        text = bootstrap.core_yaml(settings.node_mqtt_host, settings.node_mqtt_port, settings.ota_base)
        try:
            current = await asyncio.to_thread(cli.get_config, bootstrap.CORE_FILE)
        except EsphomeError:
            current = ""
        if current != text:
            await call(cli.save_config, bootstrap.CORE_FILE, text)
            logger.info("node core written (%s)", bootstrap.content_hash(text))
        # and our components beside it (firmware/components/), each when it differs
        held = await call(cli.components)
        for name in components.names():
            if held.get(name) != components.sha(name):
                await call(cli.put_component, name, components.files(name))
                logger.info("component %s written (%s)", name, components.sha(name))

    @app.post("/nodes/api/bootstrap/{family}")
    async def prepare_bootstrap(family: str, flash: str = Query(""), me: Dict = Depends(admin)):
        """Write the basic image's configuration for a chip family (and, for an
        ESP8266, its flash size). Says whether a build is still needed."""
        if family not in bootstrap.FAMILIES:
            raise HTTPException(status_code=404, detail=f"unknown chip family {family!r}")
        if settings.problems():
            raise HTTPException(status_code=409, detail="; ".join(settings.problems()))
        await _ensure_secrets()
        await _ensure_core()
        name = bootstrap.config_name(family, flash)
        yaml_text = bootstrap.bootstrap_yaml(family, settings.node_mqtt_host, settings.node_mqtt_port, flash,
                                             settings.ota_base)
        cli = esphome()
        try:
            current = await asyncio.to_thread(cli.get_config, name)
        except EsphomeError:
            current = ""
        if current != yaml_text:
            await call(cli.save_config, name, yaml_text)
        version = await call(cli.version)
        app.state.esphome_version = version
        # the same identity a build of it is recorded under
        content = build_identity(file_hash(yaml_text), components.used_in(yaml_text))
        return {"configuration": name, "chip": bootstrap.FAMILIES[family]["chip"],
                "built": builds.is_current(name, content, version),
                "content": content, "esphome": version}

    # ── builds ───────────────────────────────────────────────────────────────
    async def _regenerated(name: str, text: str) -> Tuple[str, List[str]]:
        """A configuration the wizard owns (managed), written again from its
        spec when the generator now writes something else (a service update
        that adds to the YAML): what is built is what the wizard would write
        today. A file edited by hand is never touched. Returns the text to
        build, and what the build's log must say first: a spec the checks
        now refuse is built as its file was, and the log says why."""
        spec_name = name[:-5] if name.endswith(".yaml") else name
        rec = specs.get(spec_name)
        if not rec or ownership(rec, text) != "managed":
            return text, []
        out = _render(rec["spec"])
        if out["errors"]:
            logger.warning("%s not regenerated before its build: %s", name, "; ".join(out["errors"]))
            return text, [f"WARNING: {name} was not written again from its spec: the checks now refuse it. It is "
                          "built as the file was. Open it in the wizard to see what to fix; the next save writes it."] + \
                [f"WARNING:   {e}" for e in out["errors"]]
        if out["yaml"] == text:
            return text, []
        await call(esphome().save_config, name, out["yaml"])
        specs.save(spec_name, rec["spec"], out["yaml"], "service")
        history.record("config.saved", spec_name, by="service", role="", regenerated=True,
                       spec=history.put_blob(json.dumps(rec["spec"], indent=1, sort_keys=True)),
                       yaml=history.put_blob(out["yaml"]), previous_yaml=history.put_blob(text),
                       diff=diff_stats(text, out["yaml"]), mac=rec["spec"].get("mac"), board=rec["spec"].get("board"))
        logger.info("%s regenerated before its build (the generator changed)", name)
        return out["yaml"], []

    @app.post("/nodes/api/builds")
    async def start_build(payload: Dict = Body(...), me: Dict = Depends(admin)):
        name = str(payload.get("configuration") or "")
        if not _CONFIG_RE.match(name):
            raise HTTPException(status_code=422, detail="configuration must be a YAML file name from the dashboard")
        async with config_lock:
            job = await _start_build(name)
        builds.by.setdefault(job.id, me["user"])
        return job.view()

    async def _start_build(name: str):
        cli = esphome()
        # what the build is of: the file's whole text (a hand edit keeps the
        # header as it was), with the core, ESPHome, our components and the secrets
        text = await call(cli.get_config, name)
        if bootstrap.CORE_FILE in text and not re.search(r"^(wifi|ethernet):", text, re.M):
            # since 2026-10-11 the network is the configuration's, not the core's:
            # built as it is, this image would leave its node unreachable
            raise HTTPException(status_code=409, detail=(
                f"{name} includes the node core but has no network (wifi: or ethernet:) — since 2026-10-11 each "
                "configuration declares its own. Open it in the wizard and save it (that adds its board's network), "
                "or add the network by hand."))
        text, notes = await _regenerated(name, text)
        if name.endswith(".yaml"):
            specs.note_file(name[:-5], text)           # what this build is of: the node's state compares with it
        expect = {name: file_hash(text)}
        if bootstrap.CORE_FILE in text or components.used_in(text):
            # the core, our components and the secrets the identity names must be
            # the ones compiled: written now, or a build after a service update
            # would compile the compiler's older copy and be recorded as the new one
            await _ensure_secrets()
            await _ensure_core()
            expect[bootstrap.CORE_FILE] = file_hash(bootstrap.core_yaml(
                settings.node_mqtt_host, settings.node_mqtt_port, settings.ota_base))
        version = await call(cli.version)          # first: the identity includes it
        app.state.esphome_version = version
        content = build_identity(file_hash(text), components.used_in(text))
        # the firmware announces this identity (the substitution mbg_build), and
        # the compiler builds only the files it was made of
        return builds.start(name, content, version, spawn={"build": content, "expect": expect}, notes=notes)

    @app.get("/nodes/api/builds/{job_id}")
    def build_status(job_id: str, since: int = Query(0), me: Dict = Depends(admin)):
        job = builds.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="no such build (the service restarted?)")
        return job.view(since)

    # ── what the browser writes ──────────────────────────────────────────────
    @app.get("/nodes/api/manifest/{config}")
    async def manifest(config: str, me: Dict = Depends(admin)):
        """The esp-web-tools manifest for one built configuration. A new install
        writes the factory image at 0 (bootloader, partitions and app in one)."""
        if not _CONFIG_RE.match(config):
            raise HTTPException(status_code=422, detail="bad configuration name")
        cli = esphome()
        d = await call(lambda: cli.devices())
        entry = next((c for c in d["configured"] if c.get("configuration") == config), None)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"{config} is not on the ESPHome dashboard")
        plat = re.sub(r"[^a-z0-9]", "", str(entry.get("target_platform") or "").lower())
        chip = _CHIP_FAMILIES.get(plat)
        if chip is None:
            raise HTTPException(status_code=422, detail=f"unknown chip for {config}: build it first")
        files = [str(f.get("file") or "") for f in await call(lambda: cli.downloads(config))]
        part = next((f for f in files if f.endswith("factory.bin")), None) or \
            next((f for f in files if f.endswith(".bin") and "ota" not in f), None)
        if part is None:
            raise HTTPException(status_code=409, detail=f"{config} has no firmware yet: build it first")
        return {"name": entry.get("friendly_name") or entry.get("name") or config,
                "version": str(entry.get("current_version") or ""),
                "new_install_prompt_erase": True,
                "builds": [{"chipFamily": chip,
                            "parts": [{"path": f"/nodes/api/firmware/{config}?file={part}", "offset": 0}]}]}

    @app.get("/nodes/api/firmware/{config}")
    async def firmware_file(config: str, file: str = Query(...), me: Dict = Depends(admin)):
        """A built image (it carries the broker account and the OTA password:
        admin only)."""
        if not _CONFIG_RE.match(config) or not _FILE_RE.match(file) or ".." in file:
            raise HTTPException(status_code=422, detail="bad configuration or file name")
        data, name = await call(lambda: esphome().download_bin(config, file))
        history.record("auth.sensitive", config, by=me["user"], role=me["role"], what=f"downloaded {file}")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(name or "firmware.bin"))[:128]
        return Response(content=data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{safe}"',
                                 "Cache-Control": "no-store"})

    # ── node commands ────────────────────────────────────────────────────────
    def publish(topic: str, payload: str, retain: bool = False) -> None:
        """Over the service's own broker connection (a test swaps it)."""
        client = getattr(app.state, "mqtt", None)
        if client is None or not registry.mqtt_connected:
            raise HTTPException(status_code=503, detail="the broker is not connected: the node cannot be told")
        info = client.publish(topic, payload, qos=1, retain=retain)
        if getattr(info, "rc", 0) != 0:
            raise HTTPException(status_code=503, detail=f"publishing failed ({info.rc})")
    app.state.publish = publish

    def _node(mac: str) -> Dict:
        if not _MAC_RE.match(mac or ""):
            raise HTTPException(status_code=422, detail="a node is its MAC: 12 hex digits")
        node = next((n for n in registry.list() if n["mac"] == mac.lower()), None)
        if node is None:
            raise HTTPException(status_code=404, detail="no such node")
        return node

    def _image_for(node: Dict, configuration: str) -> str:
        """The configuration to update a node to: the one asked for, else the
        image it runs (it says which), else its family's basic image."""
        if configuration:
            return configuration
        if node.get("image"):
            return f"{node['image']}.yaml"
        fam = node.get("chip")
        if fam in bootstrap.FAMILIES and not bootstrap.FAMILIES[fam].get("flash"):
            return bootstrap.config_name(fam)
        raise HTTPException(status_code=409, detail="this node does not say which image it runs: choose one")

    async def _prepare_update(node: Dict, configuration: str, build: str = "") -> Dict:
        cfg = _image_for(node, configuration)
        fam = bootstrap.FAMILIES.get(str(node.get("chip") or ""))
        if build:
            # a rollback: an earlier build of this configuration, kept by the history,
            # named by its image's SHA-256 (or, kept before 2026-10-12, its identity)
            ev = next((e for e in history.query(kind="build.finished", subject=cfg, limit=500)
                       if e.get("status") == "success" and build in (e.get("artifact"), e.get("identity"))), {})
            data = history.firmware(cfg, ev.get("artifact") or build)
            if data is None:
                raise HTTPException(status_code=404, detail=f"build {build[:12]} of {cfg} is not kept (the last "
                                                            "five per configuration are)")
            chip = ev.get("chip")
            if chip is None:                      # kept before builds named their chip: the configuration's
                entry = next((c for c in (await call(lambda: esphome().devices()))["configured"]
                              if c.get("configuration") == cfg), {})
                chip = _CHIP_FAMILIES.get(re.sub(r"[^a-z0-9]", "", str(entry.get("target_platform") or "").lower()))
            # the same check as an update: never another chip's image
            if fam and chip and chip != fam["chip"]:
                raise HTTPException(status_code=409, detail=f"that build of {cfg} is for {chip}, the node is {fam['chip']}")
            identity = ev.get("identity")
            token, md5 = ota_store.put(data, f"{node['mac']} {cfg} {build[:12]}")
            return {"configuration": cfg, "url": f"{settings.ota_base}/ota/{token}.bin", "md5": md5,
                    "size": len(data), "identity": identity, "artifact": ev.get("artifact"),
                    "rollback": True, "expect": {"image": cfg[:-5], **({"identity": identity} if identity else {})}}
        if not _CONFIG_RE.match(cfg):
            raise HTTPException(status_code=422, detail="bad configuration name")
        cli = esphome()
        d = await call(lambda: cli.devices())
        entry = next((c for c in d["configured"] if c.get("configuration") == cfg), None)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"{cfg} is not on the ESPHome dashboard")
        plat = re.sub(r"[^a-z0-9]", "", str(entry.get("target_platform") or "").lower())
        if fam and _CHIP_FAMILIES.get(plat) and _CHIP_FAMILIES[plat] != fam["chip"]:
            raise HTTPException(status_code=409, detail=f"{cfg} is for {_CHIP_FAMILIES[plat]}, the node is {fam['chip']}")
        files = [str(f.get("file") or "") for f in await call(lambda: cli.downloads(cfg))]
        # the app image alone: the node keeps its bootloader and partitions
        part = next((f for f in files if f.endswith("ota.bin")), None) or \
            next((f for f in files if f.endswith(".bin") and "factory" not in f), None)
        if part is None:
            raise HTTPException(status_code=409, detail=f"{cfg} has no firmware yet: build it first")
        data, _name = await call(lambda: cli.download_bin(cfg, part))
        token, md5 = ota_store.put(data, f"{node['mac']} {cfg}")
        last = builds.last_ok(cfg) or {}
        return {"configuration": cfg, "url": f"{settings.ota_base}/ota/{token}.bin", "md5": md5, "size": len(data),
                "identity": last.get("content"), "artifact": hashlib.sha256(data).hexdigest(),
                # the node runs it when it announces this image and this identity
                # (a core from 2026-10-12), or a build no older than this one (before)
                "expect": {"image": cfg[:-5], "after": last.get("started"),
                           **({"identity": last["content"]} if last.get("content") else {})}}

    async def _send(node: Dict, action: str, configuration: str, user: str, build: str = "",
                    force: bool = False) -> Dict:
        """One command to one node; the answer comes later, as its event."""
        offered = [a for a in str(node.get("commands") or "").split(",") if a]
        if action not in COMMANDS:
            raise HTTPException(status_code=422, detail=f"action must be one of {', '.join(COMMANDS)}")
        if offered and action not in offered:
            raise HTTPException(status_code=409, detail=f"this node's firmware does not take {action!r}")
        if not offered:
            raise HTTPException(status_code=409, detail="this node's firmware takes no commands: install the "
                                                        "current basic image over USB once")
        prev = (registry.get(node["mac"]) or {}).get("pending")
        if prev and prev.get("action") == "update" and time.time() - float(prev.get("at") or 0) < NODE_TIMEOUT_S \
                and not force:
            # one update at a time: a second command would take over its answer
            # (a rollout waiting on it would time out) or restart it mid-way
            raise HTTPException(status_code=409, detail=(
                f"this node is being updated (sent {int(time.time() - float(prev.get('at') or 0))} s ago by "
                f"{prev.get('by') or '?'}): wait for its answer"))
        cmd = {"action": action, "id": uuid.uuid4().hex[:8]}
        extra: Dict = {}
        if action == "update":
            extra = await _prepare_update(node, configuration, build)
            cmd.update(url=extra["url"], md5=extra["md5"])
        what = action + (f" to {extra['configuration']}" if extra.get("configuration") else "")
        pending = {"id": cmd["id"], "action": action, "at": time.time(), "configuration": extra.get("configuration"),
                   "by": user}
        if action == "update":
            # what the node must come back running for the update to be done
            pending.update(**{"from": node.get("build"), "expect": extra.get("expect")})
        # recorded before it is sent: a fast answer finds it; undone if it cannot be sent
        registry.mark(node["mac"], pending=pending)
        registry.sent(node["mac"], cmd["id"])
        try:
            app.state.publish(f"mbg/nodes/{node['mac']}/cmd", json.dumps(cmd))
        except Exception:
            registry.mark(node["mac"], pending=prev)
            raise
        if action == "update":
            history.record("deploy.sent", node["mac"], by=user, command_id=cmd["id"], transport="ota",
                           configuration=extra.get("configuration"), identity=extra.get("identity"),
                           artifact=extra.get("artifact"),
                           size=extra.get("size"), md5=extra.get("md5"), rollback=extra.get("rollback"))
        else:
            history.record("node.command", node["mac"], by=user, command_id=cmd["id"], action=action)
        logger.info("node %s: %s (%s) by %s", node["mac"], what, cmd["id"], user)
        return {"id": cmd["id"], "action": action, "configuration": extra.get("configuration"),
                "size": extra.get("size"), "online": node.get("online", True)}

    @app.post("/nodes/api/nodes/{mac}/commands")
    async def node_command(mac: str, payload: Dict = Body(...), me: Dict = Depends(admin)):
        """Tell a node to restart, update (it downloads the image itself) or
        erase its settings. The answer comes later, as the node's event."""
        return await _send(_node(mac), str(payload.get("action") or ""),
                           str(payload.get("configuration") or ""), me["user"], str(payload.get("build") or ""),
                           force=bool(payload.get("force")))

    @app.post("/nodes/api/nodes/commands")
    async def nodes_command(payload: Dict = Body(...), me: Dict = Depends(admin)):
        """The same command to several nodes. Restarts go at once; updates are
        a staged rollout (app/rollout.py): one at a time, each back on its new
        build before the next, stopped at the first that fails or does not
        come back. The answer per node is what was queued."""
        action = str(payload.get("action") or "")
        if action not in ("restart", "update"):
            raise HTTPException(status_code=422, detail="bulk actions are restart and update")
        macs = [str(m).lower() for m in payload.get("macs") or []]
        if not macs or len(macs) > 200:
            raise HTTPException(status_code=422, detail="macs: 1–200 nodes")
        nodes = []
        result = {}
        for mac in macs:
            try:
                nodes.append(_node(mac))
                result[mac] = "queued"
            except HTTPException as e:
                result[mac] = f"refused: {e.detail}"

        if action == "update":
            r = _start_rollout([n["mac"] for n in nodes], me["user"])
            return {"action": action, "nodes": result, "rollout": r.id}

        async def run():
            for n in nodes:
                try:
                    await _send(n, action, "", me["user"])
                except HTTPException as e:
                    history.record("node.command", n["mac"], by=me["user"], action=action, bulk=True,
                                   status="refused", detail=str(e.detail))
                except Exception:  # noqa: BLE001 — one node never stops the others
                    logger.exception("bulk %s on %s failed", action, n["mac"])
        app.state.bulk = asyncio.get_running_loop().create_task(run())
        return {"action": action, "nodes": result}

    def _start_rollout(macs: List[str], user: str) -> Rollout:
        cur = getattr(app.state, "rollout", None)
        if cur is not None and cur.status == "running":
            raise HTTPException(status_code=409, detail="a rollout is running: wait for it, or cancel it")
        r = Rollout(macs, user)
        app.state.rollout = r

        async def send(node: Dict) -> str:
            try:
                return (await _send(node, "update", "", user))["id"]
            except HTTPException as e:
                raise ValueError(str(e.detail))

        async def go():
            try:
                await r.run(app.state.node_view, send)
            except asyncio.CancelledError:
                r._end("stopped", "the service stopped during the rollout: the nodes after it were not updated")
                for n in r.nodes:
                    if n["status"] == "waiting":
                        n.update(status="not started")
            except Exception:  # noqa: BLE001 — a rollout that breaks says so
                logger.exception("rollout %s failed", r.id)
                r._end("stopped", "the rollout itself failed: see the service log")
            history.record("rollout.finished", r.id, by=user, **r.summary())
            logger.info("rollout %s %s", r.id, r.status)
        app.state.rollout_task = asyncio.get_running_loop().create_task(go())
        return r

    @app.get("/nodes/api/rollouts/current")
    def rollout_current(me: Dict = Depends(viewer)):
        """The running rollout, or the last one (null before the first)."""
        r = getattr(app.state, "rollout", None)
        return r.view() if r else None

    @app.post("/nodes/api/rollouts/current/cancel")
    def rollout_cancel(me: Dict = Depends(admin)):
        """Stop after the node being updated now (that one is left to finish)."""
        r = getattr(app.state, "rollout", None)
        if r is None or r.status != "running":
            raise HTTPException(status_code=409, detail="no rollout is running")
        r.cancel_asked = True
        return r.view()

    @app.post("/nodes/api/nodes/{mac}/entities/{component}/{object_id}")
    def node_entity(mac: str, component: str, object_id: str, payload: Dict = Body(...),
                    me: Dict = Depends(operator)):
        """Switch an entity of a configured node: a switch ON/OFF/TOGGLE, a
        number, a select's option (a buzzer's pattern), or press a button (its
        mute). The operator's live action, as in the gateway; the node's state
        topic confirms it (a button has none)."""
        node = _node(mac)
        key = f"{component}/{object_id}"
        if component == "button":
            # a button publishes no state: it must be one the node's configuration has
            name = specs.for_mac(node["mac"])
            sp = (specs.get(name) or {}).get("spec") if name else None
            if not sp or object_id not in {b["object_id"] for b in nodespec.buttons(sp)}:
                raise HTTPException(status_code=404, detail=f"the node's configuration has no {key}")
        elif key not in registry.states(node["mac"]):
            raise HTTPException(status_code=404, detail=f"the node reports no {key}")
        command = str(payload.get("command") if payload.get("command") is not None else "").strip()
        if component == "switch":
            command = command.upper()
            if command not in ("ON", "OFF", "TOGGLE"):
                raise HTTPException(status_code=422, detail="a switch takes ON, OFF or TOGGLE")
        elif component == "number":
            try:
                value = float(command)
            except ValueError:
                value = math.nan
            if not math.isfinite(value):
                raise HTTPException(status_code=422, detail="a number takes a number")
            command = repr(value)
        elif component == "select":
            # the node refuses an option it does not have; this keeps the payload a word
            if not re.match(r"^[a-z0-9_]{1,32}$", command):
                raise HTTPException(status_code=422, detail="a select takes one of its options (a word)")
        elif component == "button":
            command = "PRESS"
        else:
            raise HTTPException(status_code=422, detail="only switches, numbers, selects and buttons can be set from here")
        app.state.publish(f"mbg/nodes/{node['mac']}/{key}/command", command)
        history.record("node.command", node["mac"], by=me["user"], role=me["role"], action="entity",
                       entity=key, value=command)
        logger.info("node %s: %s → %s by %s", node["mac"], key, command, me["user"])
        return {"mac": node["mac"], "entity": key, "command": command}

    @app.patch("/nodes/api/nodes/{mac}")
    def node_label(mac: str, payload: Dict = Body(...), me: Dict = Depends(admin)):
        """Ours about a node, whichever are given: `label` (a name for the list;
        the node's own stays), `site` (where it is) and `tags` (to find and
        act on several). The node's own name and configuration are untouched."""
        node = _node(mac)
        change: Dict[str, Any] = {}
        if "label" in payload:
            change["label"] = str(payload.get("label") or "").strip()[:60] or None
        if "site" in payload:
            change["site"] = str(payload.get("site") or "").strip()[:40] or None
        if "tags" in payload:
            raw = payload.get("tags") or []
            if isinstance(raw, str):
                raw = re.split(r"[,;]", raw)
            tags = []
            for t in raw:
                t = str(t).strip().lower()[:24]
                if t and not re.match(r"^[\w][\w .-]*$", t):
                    raise HTTPException(status_code=422, detail=f"tag {t!r}: letters, digits, space, . - _")
                if t and t not in tags:
                    tags.append(t)
            if len(tags) > 12:
                raise HTTPException(status_code=422, detail="at most 12 tags")
            change["tags"] = tags or None
        if not change:
            raise HTTPException(status_code=422, detail="give label, site or tags")
        registry.mark(node["mac"], **change)
        history.record("node.label", node["mac"], by=me["user"], **{k: v for k, v in change.items()},
                       previous={k: node.get(k) for k in change})
        return {"mac": node["mac"], **{k: change.get(k, node.get(k)) for k in ("label", "site", "tags")}}

    @app.delete("/nodes/api/nodes/{mac}")
    def node_forget(mac: str, me: Dict = Depends(admin)):
        """Forget a node: clear its retained announcement (a live node
        announces itself again within a minute)."""
        node = _node(mac)
        app.state.publish(f"mbg/nodes/{node['mac']}/announce", "", retain=True)
        registry.forget(node["mac"])
        fleet_health.forget(node["mac"])
        history.record("node.forgotten", node["mac"], by=me["user"], name=node.get("name"), ip=node.get("ip"))
        return {"mac": node["mac"], "forgotten": True}

    @app.get("/nodes/api/node-login")
    async def node_login(me: Dict = Depends(admin)):
        """The login of the nodes' own pages (http://<ip>/), for a look on
        site. Admin only; read from the dashboard's secrets.yaml."""
        text = await call(esphome().get_config, "secrets.yaml")
        password = bootstrap.secret_value(text, "mbg_web_password")
        if not password:
            raise HTTPException(status_code=404, detail="not made yet: prepare an image first")
        logger.info("node page login read by %s", me["user"])
        history.record("auth.sensitive", "node-login", by=me["user"], role=me["role"], what="read the node page login")
        return {"username": bootstrap.secret_value(text, "mbg_web_username") or bootstrap.WEB_USERNAME,
                "password": password,
                # the setup hotspot "MBG node setup" (it comes up whenever a node cannot join its network)
                "ap_ssid": "MBG node setup", "ap_password": bootstrap.secret_value(text, "mbg_ap_password") or ""}

    # ── the gateway (MBG): a node's template and device ─────────────────────
    def _gateway() -> mbg.Gateway:
        if not settings.mbg_token:
            raise mbg.GatewayError("MBG_TOKEN is not set: make a service token in MBG (Settings → Security → "
                                   "Service tokens, role admin) and give it to this service", 503)
        return mbg.Gateway(settings.mbg_url, settings.mbg_token)
    link = mbg.Link(settings.data_dir / "mbg", _gateway)
    app.state.mbg = link
    _fields_cache: Dict[str, Any] = {"at": 0.0, "fields": None}

    async def mbg_call(fn, *a, **kw):
        try:
            return await asyncio.to_thread(fn, *a, **kw)
        except mbg.GatewayError as e:
            raise HTTPException(status_code=e.status, detail=str(e))

    def _spec_of(mac: str) -> Dict:
        name = specs.for_mac(mac)
        spec = (specs.get(name) or {}).get("spec") if name else None
        if not spec:
            raise HTTPException(status_code=404, detail="this node has no configuration made here: make one first")
        return spec

    @app.get("/nodes/api/mbg")
    def mbg_info(me: Dict = Depends(viewer)):
        """Whether nodes can be sent to the gateway, and where."""
        return {"configured": bool(settings.mbg_token), "url": settings.mbg_url}

    @app.get("/nodes/api/mbg/fields")
    async def mbg_fields(me: Dict = Depends(viewer)):
        """MBG's canonical and user fields: what a reading may mean (the
        wizard's Meaning). Read from MBG, kept a minute."""
        if _fields_cache["fields"] is None or time.monotonic() - _fields_cache["at"] > 60:
            _fields_cache["fields"] = await mbg_call(link.fields)
            _fields_cache["at"] = time.monotonic()
        return {"fields": _fields_cache["fields"]}

    @app.get("/nodes/api/nodes/{mac}/mbg")
    async def node_mbg(mac: str, me: Dict = Depends(viewer)):
        """The node in MBG: its template (managed / edited / foreign / missing
        / none) and its device, live from MBG."""
        node = _node(mac)
        out = await mbg_call(link.status, node["mac"])
        rec = out.get("record") or {}
        name = specs.for_mac(node["mac"])
        spec = (specs.get(name) or {}).get("spec") if name else None
        # the node changed since it was sent (an IO, a name, a meaning)
        out["outdated"] = mbg.outdated(spec, profiles, rec)
        out.pop("record", None)
        out["sent"] = {k: rec.get(k) for k in ("sent_at", "by", "version", "device_id", "spec", "retired")} \
            if rec else None
        # the template is made from the wizard's spec: an edited or advanced file may
        # no longer be what the spec says
        out["config_state"] = None
        if name:
            text, unknown = await _current_or_unknown(name)
            out["config_state"] = unknown or ownership(specs.get(name), text)
        return out

    @app.post("/nodes/api/nodes/{mac}/mbg")
    async def node_mbg_send(mac: str, payload: Dict = Body(default={}), me: Dict = Depends(admin)):
        """Send the node to MBG: its template, and its device the first time
        (disabled). A template edited in MBG is kept unless `force`."""
        node = _node(mac)
        spec = _spec_of(node["mac"])
        errors, _w = nodespec.check(spec, profiles, chips)
        if errors:
            raise HTTPException(status_code=422, detail={"errors": errors})
        state = ownership(specs.get(spec["name"]), await _current(spec["name"]))
        if state in ("edited", "advanced") and not payload.get("force"):
            # the template comes from the wizard's spec, not from the file the node is built from
            raise HTTPException(status_code=409, detail=(
                f"{spec['name']}.yaml was changed outside the wizard ({state}): MBG's template is made from the "
                "wizard's spec, so entities renamed or removed in the file would stay in MBG and read nothing. "
                "Send with force to send the spec anyway."))
        out = await mbg_call(link.send, spec, profiles, me["user"], str(payload.get("device_id") or ""),
                             bool(payload.get("force")))
        history.record("mbg.sent", node["mac"], by=me["user"], role=me["role"], **out,
                       forced=bool(payload.get("force")) or None)
        logger.info("node %s sent to MBG by %s: %s", node["mac"], me["user"], out["status"])
        return out

    # ── IO presets (app/presets.py) ─────────────────────────────────────────
    presets = Presets(settings.data_dir / "presets")

    @app.get("/nodes/api/presets")
    def presets_list(me: Dict = Depends(viewer)):
        """Every preset: the built-in ones and the user's (source builtin | custom)."""
        out, errors = presets.all()
        return {"presets": sorted(out.values(), key=lambda p: (p["source"] != "builtin", p["name"].lower())),
                "errors": errors}

    @app.put("/nodes/api/presets/{pid}")
    def preset_save(pid: str, payload: Dict = Body(...), me: Dict = Depends(admin)):
        """Save (or import) a preset of the user's; a built-in's id is refused."""
        if payload.get("id") != pid:
            raise HTTPException(status_code=422, detail="the preset's id must match the URL")
        try:
            p = presets.save(payload)
        except PresetError as e:
            raise HTTPException(status_code=422, detail={"errors": str(e).split("; ")})
        history.record("preset.saved", pid, by=me["user"], role=me["role"], name=p["name"], io=len(p["io"]))
        return p

    @app.delete("/nodes/api/presets/{pid}")
    def preset_delete(pid: str, me: Dict = Depends(admin)):
        if not presets.delete(pid):
            raise HTTPException(status_code=404, detail="no preset of yours by that id (a built-in cannot be deleted)")
        history.record("preset.deleted", pid, by=me["user"], role=me["role"])
        return {"deleted": pid}

    @app.get("/nodes/api/presets/{pid}/export")
    def preset_export(pid: str, me: Dict = Depends(viewer)):
        out, _ = presets.all()
        p = out.get(pid)
        if not p:
            raise HTTPException(status_code=404, detail="no such preset")
        body = json.dumps({k: v for k, v in p.items() if k != "source"}, indent=1, ensure_ascii=False)
        return Response(content=body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{pid}.json"'})

    # ── health and logs ─────────────────────────────────────────────────────
    @app.get("/nodes/api/nodes/{mac}/health")
    def node_health(mac: str, me: Dict = Depends(viewer)):
        """The node's health: samples [at, rssi, heap] (every 10 min, a day),
        restarts [at, reason], when it went offline, and its alerts."""
        node = _node(mac)
        return {**fleet_health.of(node["mac"]), "alerts_configured": fleet_health.alertd.configured}

    @app.get("/nodes/api/nodes/{mac}/log")
    def node_log(mac: str, me: Dict = Depends(viewer)):
        """The node's last log lines (memory only; live ones come on its log stream)."""
        node = _node(mac)
        return {"lines": registry.logs(node["mac"]), "has_log": node.get("firmware") == "configured"}

    @app.post("/nodes/api/nodes/{mac}/log-level")
    def node_log_level(mac: str, payload: Dict = Body(...), me: Dict = Depends(operator)):
        """How much the node logs: warn (the default), info or debug, for
        `minutes` (1–60, default 10), then back to warn."""
        node = _node(mac)
        level = str(payload.get("level") or "warn")
        if level not in ("warn", "info", "debug"):
            raise HTTPException(status_code=422, detail="level: warn, info or debug")
        if "log_level" not in str(node.get("commands") or "").split(","):
            raise HTTPException(status_code=409, detail="this node's firmware has no log level command: build and "
                                                        "update it once (cores from 2026-10-11)")
        minutes = max(1, min(60, int(payload.get("minutes") or 10)))
        cmd = {"action": "log_level", "id": uuid.uuid4().hex[:8], "level": level, "minutes": minutes}
        registry.sent(node["mac"], cmd["id"])           # its answer is ours, though nothing waits on it
        app.state.publish(f"mbg/nodes/{node['mac']}/cmd", json.dumps(cmd))
        history.record("node.log_level", node["mac"], by=me["user"], role=me["role"], level=level, minutes=minutes)
        return {"id": cmd["id"], "level": level, "minutes": minutes}

    # ── the history ──────────────────────────────────────────────────────────
    @app.get("/nodes/api/history")
    def history_list(kind: str = Query(""), subject: str = Query(""), by: str = Query(""),
                     before: Optional[float] = Query(None), limit: int = Query(100, ge=1, le=1000),
                     me: Dict = Depends(viewer)):
        """What happened, newest first. `kind` may be a family ("config.");
        `before` pages back (the `at` of the last event seen)."""
        return {"events": history.query(kind=kind, subject=subject, by=by, before=before, limit=limit)}

    @app.get("/nodes/api/history/blob/{sha}")
    def history_blob(sha: str, me: Dict = Depends(admin)):
        """A stored text — a configuration's YAML or spec, a build log, a
        profile (admin: a YAML names secrets, a log shows the network)."""
        text = history.get_text(sha)
        if text is None:
            raise HTTPException(status_code=404, detail="no such blob")
        return Response(content=text, media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})

    @app.get("/nodes/api/specs/{name}/versions")
    def spec_versions(name: str, me: Dict = Depends(viewer)):
        """Every saved version of a configuration, newest first, and its builds."""
        return {"versions": history.query(kind="config.saved", subject=name, limit=200),
                "builds": [dict(b, firmware_kept=bool(b.get("artifact") or b.get("identity")) and
                                history.firmware(f"{name}.yaml", b.get("artifact") or b["identity"]) is not None)
                           for b in history.query(kind="build.finished", subject=f"{name}.yaml", limit=50)]}

    def _wizard_yaml(name: str) -> Tuple[Optional[str], Optional[Dict]]:
        """What the wizard (or the service) last wrote for a configuration,
        from the history: (text, its event)."""
        for ev in history.query(kind="config.saved", subject=name, limit=50):
            if ev.get("yaml"):
                return history.get_text(ev["yaml"]), ev
        return None, None

    @app.get("/nodes/api/specs/{name}/edits")
    async def spec_edits(name: str, me: Dict = Depends(viewer)):
        """The ESPHome Builder round trip: how the file differs from what the
        wizard last wrote (a unified diff), and its state (edited, advanced…)."""
        rec = specs.get(name)
        current = await _current(name)
        if rec is None or current is None:
            raise HTTPException(status_code=404, detail="no configuration of the wizard's by that name")
        mine, ev = _wizard_yaml(name)
        if mine is None:                       # older than the history: what the wizard would write now
            mine = _render(rec["spec"])["yaml"]
        import difflib
        diff = "\n".join(difflib.unified_diff(mine.splitlines(), current.splitlines(), fromfile="the wizard's",
                                              tofile="the file now", lineterm=""))
        return {"name": name, "state": ownership(rec, current), "diff": diff + ("\n" if diff else ""),
                **diff_stats(mine, current), "wizard_at": (ev or {}).get("at"), "wizard_by": (ev or {}).get("by"),
                "advanced_at": rec.get("advanced_at"), "advanced_by": rec.get("advanced_by")}

    @app.post("/nodes/api/specs/{name}/keep")
    async def spec_keep(name: str, me: Dict = Depends(admin)):
        """Keep the edits made outside the wizard: the configuration becomes
        "advanced". The wizard shows it read-only and never regenerates it;
        it is built as it is. Saving from the wizard (with force) takes it back."""
        async with config_lock:
            rec = specs.get(name)
            current = await _current(name)
            if rec is None or current is None:
                raise HTTPException(status_code=404, detail="no configuration of the wizard's by that name")
            state = ownership(rec, current)
            if state not in ("edited", "advanced"):
                raise HTTPException(status_code=409, detail=f"{name}.yaml has no edits of its own to keep ({state})")
            mine, _ev = _wizard_yaml(name)
            specs.keep_edits(name, current, me["user"])
            history.record("config.advanced", name, by=me["user"], role=me["role"], yaml=history.put_blob(current),
                           previous_yaml=history.put_blob(mine) if mine else None,
                           diff=diff_stats(mine or "", current), mac=rec["spec"].get("mac"))
            registry.notify(str(rec["spec"].get("mac") or ""))
            return {"name": name, "state": "advanced"}

    @app.get("/nodes/api/specs/{name}/diff")
    async def spec_diff(name: str, a: str = Query(...), b: str = Query("current"), me: Dict = Depends(admin)):
        """A unified diff of the YAML between two saved versions (event ids),
        or between a version and the file as it is now ("current")."""
        def text_of(ref: str) -> str:
            ev = history.get(ref)
            if not ev or ev.get("subject") != name or not ev.get("yaml"):
                raise HTTPException(status_code=404, detail=f"no saved version {ref} of {name}")
            return history.get_text(ev["yaml"]) or ""
        old = text_of(a)
        new = (await _current(name) or "") if b == "current" else text_of(b)
        import difflib
        lines = difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile=a, tofile=b, lineterm="")
        return Response(content="\n".join(lines) + "\n", media_type="text/plain; charset=utf-8")

    @app.post("/nodes/api/specs/{name}/restore")
    async def spec_restore(name: str, payload: Dict = Body(...), me: Dict = Depends(admin)):
        """Make an earlier version the current one: its spec is saved again (a
        new version, so the restore is itself in the history)."""
        ev = history.get(str(payload.get("version") or ""))
        if not ev or ev.get("subject") != name or ev.get("kind") != "config.saved" or not ev.get("spec"):
            raise HTTPException(status_code=404, detail="no such version of this configuration")
        spec = json.loads(history.get_text(ev["spec"]) or "{}")
        return await spec_save(name, {"spec": spec, "force": bool(payload.get("force")), "restored_from": ev["id"]}, me)

    @app.get("/nodes/api/backup")
    async def backup(me: Dict = Depends(admin)):
        """Everything needed to rebuild this service, as one zip: its data
        folder (the node list, the configurations' specs, the user's board
        profiles, the history with its blobs and kept firmware, the build state,
        health) and, under compiler/, the compiler's secrets.yaml and every
        configuration file (an advanced one exists only there). Each file is
        whole: the lists and health are written first, the history is read as
        one moment. Restoring: docs/history.md."""
        import io
        import zipfile
        await asyncio.to_thread(registry.save)
        await asyncio.to_thread(fleet_health.save)
        compiler_files: Dict[str, str] = {}
        missing = ""
        try:
            cli = esphome()
            names = ["secrets.yaml"] + [str(c.get("configuration") or "")
                                        for c in (await asyncio.to_thread(cli.devices))["configured"]]
            for n in names:
                try:
                    compiler_files[n] = await asyncio.to_thread(cli.get_config, n)
                except EsphomeNotFound:
                    pass
        except EsphomeError as e:
            missing = str(e)

        def build() -> io.BytesIO:
            buf = io.BytesIO()
            root = settings.data_dir
            with history._lock:              # no event is half-written while the month files are read
                events = {p: p.read_bytes() for p in history.events_dir.glob("*.jsonl")} \
                    if history.events_dir.exists() else {}
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for path in sorted(root.rglob("*")):
                    if not path.is_file() or path.name.endswith(".tmp"):
                        continue
                    rel = path.relative_to(root).as_posix()
                    if path in events:
                        z.writestr(rel, events[path])
                    else:
                        z.write(path, rel)
                for n, text in sorted(compiler_files.items()):
                    z.writestr(f"compiler/{n}", text)
                if missing:
                    z.writestr("compiler/NOT-INCLUDED.txt",
                               f"The compiler could not be read when this backup was made: {missing}\n"
                               "Its secrets.yaml and configuration files are NOT in this backup.\n")
            return buf
        buf = await asyncio.to_thread(build)
        history.record("auth.sensitive", "backup", by=me["user"], role=me["role"],
                       what=f"downloaded the backup ({buf.tell()} bytes)" + (" without the compiler's files" if missing else ""))
        stamp = time.strftime("%Y%m%d-%H%M%S")
        headers = {"Content-Disposition": f'attachment; filename="mbg-nodes-backup-{stamp}.zip"',
                   "Cache-Control": "no-store"}
        if missing:
            headers["X-Backup-Incomplete"] = "the compiler's files are missing"
        return Response(content=buf.getvalue(), media_type="application/zip", headers=headers)

    DOCS = STATIC.parent / "docs"

    @app.get("/nodes/docs/{path:path}")
    def docs(path: str, me: Dict = Depends(viewer)):
        """The service's documentation (docs/*.md, docs/adr/*.md), read-only:
        the page's help links open it."""
        if not re.match(r"^(adr/)?[a-z0-9][a-z0-9_.-]*\.md$", path) or ".." in path:
            raise HTTPException(status_code=404, detail="no such document")
        f = DOCS / path
        if not f.is_file():
            raise HTTPException(status_code=404, detail="no such document")
        return Response(content=f.read_text(encoding="utf-8"), media_type="text/markdown; charset=utf-8")

    @app.get("/nodes/api/health")
    def health():
        """For the container's healthcheck: no login, nothing private. Unhealthy
        when the maintenance loop has not ticked for a minute."""
        age = time.time() - float(getattr(app.state, "tick_at", 0) or time.time())
        if age > 60:
            return JSONResponse({"ok": False, "service": __version__,
                                 "detail": f"the maintenance loop last ran {int(age)} s ago"}, status_code=503)
        out = {"ok": True, "service": __version__}
        if settings.admin_warnings():           # it works, so it stays healthy
            out["warnings"] = settings.admin_warnings()
        return out

    @app.get("/nodes/api/whoami")
    def whoami(request: Request):
        return who(request, settings)

    return app


app = create_app()
