"""The server side: the live page's streams, what
is read again and how often, what is kept, and stopping cleanly.
Each test fails on the code before the batch."""
import asyncio
import json
import logging
import time

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import main as main_mod
from app.main import create_app
from app.ota import OtaStore, make_server, ota_app
from app.registry import Registry
from app.specs import Specs

from .conftest import ADMIN, VIEWER, make_settings

MAC = "aabbccddee01"
OPERATOR = {"X-Mbg-User": "ops", "X-Mbg-Role": "operator"}


@pytest.fixture
def env(tmp_path, dash):
    app = create_app(make_settings(tmp_path), client=dash, start_mqtt=False)
    app.state.publish = lambda topic, payload, retain=False: None
    with TestClient(app) as c:
        app.state.registry.handle(f"mbg/nodes/{MAC}/announce", json.dumps(
            {"chip": "esp32", "image": "boiler-room", "firmware": "configured",
             "commands": "restart,update,log_level"}).encode())
        yield c, app, dash


def _open(app, path, **kw):
    """A stream route's body, as the page would read it, and a way to close it."""
    route = next(r for r in app.routes if getattr(r, "path", "") == path)
    gone = asyncio.Event()

    async def receive():
        await gone.wait()
        return {"type": "http.disconnect"}
    req = Request({"type": "http", "method": "GET", "path": path, "headers": []}, receive)

    async def start():
        return (await route.endpoint(req, me={"user": "v", "role": "viewer"}, **kw)).body_iterator
    return start, gone


# ── the streams ─────────────────────────────────────────────────────────────
def test_a_client_that_lost_events_is_told_at_once(env):
    _c, app, _d = env
    reg = app.state.registry
    start, gone = _open(app, "/nodes/api/stream")

    async def run():
        it = await start()
        assert (await it.__anext__()).startswith("event: hello")
        for i in range(2100):                                  # more than the client's queue holds
            reg.handle(f"mbg/nodes/{MAC}/switch/relay_1/state", b"ON" if i % 2 else b"OFF")
        await asyncio.sleep(0.05)
        nxt = await asyncio.wait_for(it.__anext__(), 2)
        assert nxt.startswith("event: resync")                  # not 1999 states, then nothing
        gone.set()
        await it.aclose()
    asyncio.run(run())


def test_log_lines_go_only_to_that_nodes_log_stream(env):
    _c, app, _d = env
    reg = app.state.registry
    other = "aabbccddeeff"
    reg.handle(f"mbg/nodes/{other}/announce", b'{"chip":"esp32","firmware":"configured"}')
    start_all, gone_all = _open(app, "/nodes/api/stream")
    start_log, gone_log = _open(app, "/nodes/api/nodes/{mac}/log/stream", mac=MAC)

    async def run():
        page, log = await start_all(), await start_log()
        await page.__anext__()                                   # hello
        reg.handle(f"mbg/nodes/{other}/log", b"[W][x]: not this one")
        reg.handle(f"mbg/nodes/{MAC}/log", b"[W][x]: this one")
        reg.handle(f"mbg/nodes/{MAC}/switch/relay_1/state", b"ON")
        first = await asyncio.wait_for(log.__anext__(), 2)
        assert first.startswith("event: log") and "this one" in first and "not this one" not in first
        assert (await asyncio.wait_for(page.__anext__(), 2)).startswith("event: state")   # no log lines here
        gone_all.set()
        gone_log.set()
        await page.aclose()
        await log.aclose()
    asyncio.run(run())


# ── what is read, and how often ─────────────────────────────────────────────
def test_the_specs_are_read_from_disk_once_per_change(tmp_path, monkeypatch):
    specs = Specs(tmp_path / "specs")
    for n in ("a", "b"):
        specs.save(n, {"name": n, "mac": f"00000000000{n == 'b' and 1 or 0}"}, "x: 1\n", "admin")
    reads = []
    real = Specs.get
    monkeypatch.setattr(Specs, "get", lambda self, name: reads.append(name) or real(self, name))
    for _ in range(5):
        specs.records()
    assert sorted(reads) == ["a", "b"]                           # once, not per call
    specs.save("a", {"name": "a", "mac": "000000000002"}, "x: 2\n", "admin")
    assert specs.records()["a"]["spec"]["mac"] == "000000000002" and specs.for_mac("000000000002") == "a"


def test_the_configurations_are_read_side_by_side(env):
    c, app, dash = env
    for n in ("a-node", "b-node", "c-node"):
        spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": n,
                                                    "mac": f"c049ef25606{n[0]}"}, headers=ADMIN).json()["spec"]
        assert c.put(f"/nodes/api/specs/{n}", json={"spec": spec}, headers=ADMIN).status_code == 200
    dash.read_delay = 0.4
    t0 = time.monotonic()
    assert len(c.get("/nodes/api/specs", headers=VIEWER).json()["specs"]) == 3
    assert time.monotonic() - t0 < 1.0                           # not 3 × 0.4 s one after another


def test_a_profile_reload_never_shows_an_empty_list(env, monkeypatch):
    c, app, _d = env
    from app import boards
    seen = []
    real = boards.load_profiles
    monkeypatch.setattr(main_mod.boards_mod, "load_profiles",
                        lambda **kw: seen.append(len(app.state.profiles)) or real(**kw))
    from .test_boards import _custom
    assert c.put("/nodes/api/boards/my_t_relay", json=_custom(), headers=ADMIN).status_code == 200
    assert seen and min(seen) > 0                               # read while the old ones still serve
    assert "my_t_relay" in app.state.profiles


# ── what is kept ────────────────────────────────────────────────────────────
def test_a_node_keeps_at_most_so_many_states_and_hyphens_are_names(tmp_path):
    from app.registry import STATE_KEYS
    r = Registry(tmp_path / "n.json")
    r.handle(f"mbg/nodes/{MAC}/announce", b'{"chip":"esp32"}', now=1)
    r.handle(f"mbg/nodes/{MAC}/switch/pump-1/state", b"ON", now=2)
    assert r.states(MAC)["switch/pump-1"]["value"] == "ON"         # ESPHome keeps "-"
    for i in range(STATE_KEYS + 50):
        r.handle(f"mbg/nodes/{MAC}/sensor/s{i}/state", b"1", now=10 + i)
    st = r.states(MAC)
    assert len(st) == STATE_KEYS and f"sensor/s{STATE_KEYS + 49}" in st and "switch/pump-1" not in st


def test_a_number_is_a_finite_number(env):
    c, app, _d = env
    app.state.registry.handle(f"mbg/nodes/{MAC}/number/fan/state", b"0")
    for bad in ("nan", "inf", "-Infinity"):
        assert c.post(f"/nodes/api/nodes/{MAC}/entities/number/fan", json={"command": bad},
                      headers=OPERATOR).status_code == 422


def test_the_update_link_is_not_written_to_the_log(caplog):
    store = OtaStore()
    token, _ = store.put(b"\xe9image")
    with caplog.at_level(logging.INFO):
        assert TestClient(ota_app(store)).get(f"/ota/{token}.bin").status_code == 200
    ours = " ".join(r.getMessage() for r in caplog.records if r.name.startswith("app"))
    assert token not in ours and token[:6] in ours
    assert make_server(store, 0).config.access_log is False        # uvicorn's own line has the URL


def test_the_history_kinds_are_the_ones_recorded():
    from app.history import KINDS
    assert "config.restored" not in KINDS                        # a restore is a config.saved


# ── stopping ────────────────────────────────────────────────────────────────
def test_a_build_running_when_the_service_stops_is_recorded_as_stopped(tmp_path, dash):
    app = create_app(make_settings(tmp_path), client=dash, start_mqtt=False)
    with TestClient(app) as c:
        spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room",
                                                    "mac": MAC}, headers=ADMIN).json()["spec"]
        c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
        dash.configured.append({"configuration": "boiler-room.yaml", "target_platform": "ESP32"})
        dash.hang = True
        job = c.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
        until = time.monotonic() + 5
        while not dash.spawns and time.monotonic() < until:
            time.sleep(0.05)
    ev = app.state.history.query(kind="build.finished")[0]               # recorded before it closed
    assert ev["status"] == "failed" and "service stopped" in ev["error"]
    assert app.state.builds.get(job["id"]).status == "failed"
