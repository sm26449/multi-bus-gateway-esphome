"""The fleet API: node view, entities, bulk commands, deleting a
configuration, the live stream."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

from .conftest import ADMIN, VIEWER, make_settings

OPERATOR = {"X-Mbg-User": "ops", "X-Mbg-Role": "operator"}
MAC = "aabbccddee01"


@pytest.fixture
def env(tmp_path, dash):
    app = create_app(make_settings(tmp_path), client=dash, start_mqtt=False)
    sent = []
    app.state.publish = lambda topic, payload, retain=False: sent.append((topic, payload, retain))
    with TestClient(app) as c:
        reg = app.state.registry
        reg.handle(f"mbg/nodes/{MAC}/announce", json.dumps(
            {"chip": "esp32", "image": "boiler-room", "firmware": "configured", "build": "2026-10-10 22:48:53 +0100",
             "commands": "restart,update,factory_reset"}).encode())
        reg.handle(f"mbg/nodes/{MAC}/switch/relay_1/state", b"OFF")
        reg.handle(f"mbg/nodes/{MAC}/number/fan/state", b"0")
        yield c, sent, reg, app, dash


def test_one_node_has_history_and_states(env):
    c, *_ = env
    n = c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()
    assert n["states"]["switch/relay_1"]["value"] == "OFF"
    assert n["history"][0]["kind"] == "node.announced" and n["history"][0]["first"] is True
    assert n["firmware_state"]["state"] == "unknown"           # no build of boiler-room.yaml yet
    assert c.get("/nodes/api/nodes/000000000000", headers=VIEWER).status_code == 404


def test_an_operator_switches_a_relay_a_viewer_cannot(env):
    c, sent, reg, *_ = env
    r = c.post(f"/nodes/api/nodes/{MAC}/entities/switch/relay_1", json={"command": "on"}, headers=OPERATOR)
    assert r.status_code == 200 and sent[-1] == (f"mbg/nodes/{MAC}/switch/relay_1/command", "ON", False)
    ev = env[3].state.history.query(subject=MAC, kind="node.command")[0]
    assert (ev["entity"], ev["value"], ev["by"], ev["role"]) == ("switch/relay_1", "ON", "ops", "operator")
    assert c.post(f"/nodes/api/nodes/{MAC}/entities/number/fan", json={"command": 40}, headers=OPERATOR).json()[
        "command"] == "40.0"
    assert c.post(f"/nodes/api/nodes/{MAC}/entities/switch/relay_1", json={"command": "ON"},
                  headers=VIEWER).status_code == 403
    for path, body, code in (("switch/relay_9", {"command": "ON"}, 404), ("switch/relay_1", {"command": "BLINK"}, 422),
                             ("number/fan", {"command": "x"}, 422)):
        assert c.post(f"/nodes/api/nodes/{MAC}/entities/{path}", json=body, headers=OPERATOR).status_code == code


def test_update_available_from_the_last_good_build(env):
    c, _sent, _reg, app, _dash = env
    from app import firmware
    app.state.builds._state["boiler-room.yaml"] = {"ok": True, "last_ok": {
        "started": firmware.build_time("2026-10-10 23:30:00 +0100"), "ended": 0, "content": "x"}}
    assert c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["firmware_state"]["state"] == "update_available"
    app.state.builds._state["boiler-room.yaml"]["last_ok"]["started"] = firmware.build_time("2026-10-10 22:48:40 +0100")
    lst = c.get("/nodes/api/nodes", headers=VIEWER).json()["nodes"]
    assert lst[0]["firmware_state"]["state"] == "up_to_date"


def test_bulk_restart_goes_to_every_node_and_refuses_unknown_ones(env):
    c, sent, reg, *_ = env
    reg.handle("mbg/nodes/aabbccddeeff/announce", json.dumps({"chip": "esp32", "commands": "restart"}).encode())
    r = c.post("/nodes/api/nodes/commands", json={"action": "restart", "macs": [MAC, "aabbccddeeff", "000000000000"]},
               headers=ADMIN).json()
    assert r["nodes"][MAC] == "queued" and r["nodes"]["000000000000"].startswith("refused")
    import time
    for _ in range(50):
        if len([s for s in sent if s[0].endswith("/cmd")]) == 2:
            break
        time.sleep(0.02)
    assert sorted(s[0] for s in sent if s[0].endswith("/cmd")) == sorted([f"mbg/nodes/{MAC}/cmd", "mbg/nodes/aabbccddeeff/cmd"])
    assert c.post("/nodes/api/nodes/commands", json={"action": "factory_reset", "macs": [MAC]},
                  headers=ADMIN).status_code == 422
    assert c.post("/nodes/api/nodes/commands", json={"action": "restart", "macs": [MAC]},
                  headers=OPERATOR).status_code == 403


def test_deleting_a_configuration_archives_its_yaml(env):
    c, _s, _r, _a, dash = env
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room", "mac": MAC},
                  headers=ADMIN).json()["spec"]
    c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    assert c.delete("/nodes/api/specs/boiler-room", headers=VIEWER).status_code == 403
    assert c.delete("/nodes/api/specs/boiler-room", headers=ADMIN).json()["archived"] is True
    assert dash.archived == ["boiler-room.yaml"] and "boiler-room.yaml" not in dash.files
    assert c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["config"] is None
    assert c.delete("/nodes/api/specs/boiler-room", headers=ADMIN).status_code == 404


def test_the_stream_says_hello_then_what_changes(env):
    _c, _s, reg, app, _d = env
    import asyncio

    from starlette.requests import Request

    route = next(r for r in app.routes if getattr(r, "path", "") == "/nodes/api/stream")

    async def run():
        disconnected = asyncio.Event()

        async def receive():
            await disconnected.wait()
            return {"type": "http.disconnect"}
        req = Request({"type": "http", "method": "GET", "path": "/nodes/api/stream", "headers": []}, receive)
        resp = await route.endpoint(req, me={"user": "v", "role": "viewer"})
        it = resp.body_iterator
        first = await it.__anext__()
        assert first.startswith("event: hello") and MAC in first
        assert '"states":{"aabbccddee01":{"switch/relay_1":{"value":"OFF"' in first      # what it reported before
        reg.handle(f"mbg/nodes/{MAC}/switch/relay_1/state", b"ON")
        second = await asyncio.wait_for(it.__anext__(), 2)
        assert second.startswith("event: state") and '"key":"switch/relay_1"' in second and '"value":"ON"' in second
        reg.handle(f"mbg/nodes/{MAC}/status", b"offline")
        third = await asyncio.wait_for(it.__anext__(), 2)
        assert third.startswith("event: node") and '"online":false' in third
        disconnected.set()
        await it.aclose()
    asyncio.run(run())


def test_silence_takes_a_node_offline_for_the_listeners(tmp_path):
    from app.registry import Registry
    r = Registry(tmp_path / "n.json", offline_after_s=200)
    told = []
    r.subscribe(lambda kind, mac, data: told.append((kind, mac)))
    r.handle(f"mbg/nodes/{MAC}/announce", b'{"chip":"esp32"}', now=1000)
    assert r.tick(now=1010) == []
    assert r.tick(now=1300) == [MAC] and told[-1] == ("node", MAC)


def test_saving_a_configuration_tells_the_live_page(env):
    c, _s, reg, _a, _d = env
    told = []
    reg.subscribe(lambda kind, mac, data: told.append((kind, mac)))
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room", "mac": MAC},
                  headers=ADMIN).json()["spec"]
    c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    assert ("node", MAC) in told
    told.clear()
    c.delete("/nodes/api/specs/boiler-room", headers=ADMIN)
    assert ("node", MAC) in told


def test_a_changed_core_makes_a_configured_node_need_a_build(env):
    c, _s, reg, app, dash = env
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room", "mac": MAC},
                  headers=ADMIN).json()["spec"]
    c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    from app import firmware
    from app.specs import file_hash
    sha = file_hash(dash.files["boiler-room.yaml"])
    started = firmware.build_time("2026-10-10 22:48:40 +0100")
    # a build of this file with the CURRENT core: up to date
    app.state.builds._state["boiler-room.yaml"] = {"ok": True, "last_ok": {
        "started": started, "ended": 0, "content": app.state.build_identity(sha)}}
    assert c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["firmware_state"]["state"] == "up_to_date"
    # the same file built with another core: a build is needed
    app.state.builds._state["boiler-room.yaml"]["last_ok"]["content"] = file_hash(f"{sha} core 000000000000")
    assert c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["firmware_state"]["state"] == "build_needed"


# ── regressions ─────────────────────────────────────────
def _built(c, app, dash):
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room", "mac": MAC},
                  headers=ADMIN).json()["spec"]
    c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    job = c.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    import time
    for _ in range(100):
        if c.get(f"/nodes/api/builds/{job['id']}", headers=ADMIN).json()["status"] != "running":
            break
        time.sleep(0.02)
    # the node runs that build
    app.state.builds._state["boiler-room.yaml"]["last_ok"]["started"] = 0
    return spec


def test_an_edited_file_once_built_is_not_build_needed_for_ever(env):
    """the state compares with the file as built, not the wizard's."""
    c, _s, reg, app, dash = env
    _built(c, app, dash)
    view = lambda: c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["firmware_state"]["state"]  # noqa: E731
    assert view() == "up_to_date"
    dash.files["boiler-room.yaml"] += "# edited in ESPHome Builder\n"
    c.get("/nodes/api/specs", headers=VIEWER)                    # the page reads it: now known edited
    assert view() == "build_needed"
    job = c.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    import time
    while c.get(f"/nodes/api/builds/{job['id']}", headers=ADMIN).json()["status"] == "running":
        time.sleep(0.02)
    app.state.builds._state["boiler-room.yaml"]["last_ok"]["started"] = 0
    assert view() == "up_to_date"


def test_without_the_compilers_version_the_state_is_unknown(env):
    """never "build needed" for every node because a version is not known yet."""
    c, _s, reg, app, dash = env
    assert app.state.esphome_version == "2026.5.3"             # read at start, no page needed
    _built(c, app, dash)
    app.state.esphome_version = ""
    fs = c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["firmware_state"]
    assert fs["state"] == "unknown" and "version" in fs["detail"]


def test_an_operator_sets_a_buzzer_pattern_and_presses_its_mute(env):
    """ADR 0011: a select takes one of its options (a word), a button a press;
    a button publishes no state, so it must be one of the node's configuration."""
    c, sent, reg, app, _dash = env
    press = f"/nodes/api/nodes/{MAC}/entities/button/buzzer_mute"
    assert c.post(press, json={}, headers=OPERATOR).status_code == 404            # no configuration yet
    spec = {"version": 1, "name": "boiler-room", "board": "kincony_kc868_a4", "mac": MAC, "failsafe_s": 60,
            "io": [{"kind": "buzzer", "id": "buzzer", "name": "Buzzer", "gpio": 18}]}
    app.state.specs.save("boiler-room", spec, "", by="test")
    reg.handle(f"mbg/nodes/{MAC}/select/buzzer/state", b"off")
    r = c.post(f"/nodes/api/nodes/{MAC}/entities/select/buzzer", json={"command": "critical"}, headers=OPERATOR)
    assert r.status_code == 200 and sent[-1] == (f"mbg/nodes/{MAC}/select/buzzer/command", "critical", False)
    assert c.post(f"/nodes/api/nodes/{MAC}/entities/select/buzzer", json={"command": "x; y"},
                  headers=OPERATOR).status_code == 422
    assert c.post(press, json={}, headers=OPERATOR).status_code == 200
    assert sent[-1] == (f"mbg/nodes/{MAC}/button/buzzer_mute/command", "PRESS", False)
    assert c.post(press, json={}, headers=VIEWER).status_code == 403
    assert c.post(f"/nodes/api/nodes/{MAC}/entities/button/other", json={}, headers=OPERATOR).status_code == 404
    ents = {e["key"]: e for e in c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["entities"]}
    assert ents["select/buzzer"]["options"] == ["off", "warning", "critical"]
    assert ents["button/buzzer_mute"]["press"] is True
