"""what a build is of, and what a node runs.
Each test fails on the code before the batch."""
import hashlib
import json
import threading

import pytest
from fastapi.testclient import TestClient

from app import bootstrap, components, firmware
from app.main import create_app
from app.registry import Registry, _restarted
from app.specs import file_hash

from .conftest import ADMIN, VIEWER, make_settings
from .test_history import _wait

MAC = "aabbccddee01"
ANN = f"mbg/nodes/{MAC}/announce"


# ── the node says what it runs ─────────────────────────────────────
def test_a_node_that_says_what_it_runs_is_compared_by_that():
    last = {"started": 1000, "content": "a" * 64}
    later = {"image": "x", "build_ts": 5000}                     # compiled after the last good build started
    assert firmware.state({**later, "build_id": "b" * 64}, last)["state"] == "update_available"
    assert firmware.state({**later, "build_id": "a" * 64}, last)["state"] == "up_to_date"
    elsewhere = firmware.state({**later, "build_id": ""}, last)
    assert elsewhere["state"] == "update_available" and "not made by this service" in elsewhere["detail"]
    assert firmware.state(later, last)["state"] == "up_to_date"     # an older core: by its build time, as before


def test_an_update_is_done_only_on_the_build_sent(tmp_path):
    r = Registry(tmp_path / "n.json")
    r.handle(ANN, json.dumps({"image": "x", "build": "b1", "build_id": "a" * 64, "boots": 1}).encode(), now=1)
    r.mark(MAC, pending={"id": "c1", "action": "update", "at": 1, "from": "b1",
                         "expect": {"image": "x", "after": 0, "identity": "c" * 64}})
    r.handle(ANN, json.dumps({"image": "x", "build": "b2", "build_id": "d" * 64, "boots": 2}).encode(), now=2)
    ev = r.get(MAC)["last_event"]
    assert ev["status"] == "failed" and "not the one sent" in ev["detail"]


def test_restarts_a_counter_that_went_back_and_not_a_wrapped_uptime():
    b = {"build": "b1"}
    assert _restarted({**b, "boots": 12}, {**b, "boots": 1})               # an ESP8266 after a power cut
    assert _restarted({**b, "boots": 12}, {**b, "boots": 12}) is None
    assert _restarted({**b, "uptime": 4294967}, {**b, "uptime": 12}) is None  # millis() wrapped
    assert _restarted({**b, "uptime": 5000}, {**b, "uptime": 12})


def test_component_use_is_read_from_the_structure():
    block = ("external_components:\n  - source:\n      type: local\n      path: .mbg-components\n"
             "    components:\n      - mbg_can_bridge\n")
    assert components.used_in(block) == ["mbg_can_bridge"]                # a block list
    every = "external_components:\n  - source: {type: local, path: .mbg-components}\n"
    assert components.used_in(every) == components.names()                # none listed: all of that folder
    other = "external_components:\n  - source: github://someone/x\n    components: [mbg_can_bridge]\n"
    assert components.used_in(other) == []
    assert components.used_in("wifi:\n  password: !secret x\n" + block) == ["mbg_can_bridge"]   # tags ignored


# ── builds through the API ──────────────────────────────────────────────────
@pytest.fixture
def env(tmp_path, dash):
    app = create_app(make_settings(tmp_path), client=dash, start_mqtt=False)
    sent = []
    app.state.publish = lambda topic, payload, retain=False: sent.append((topic, payload, retain))
    with TestClient(app) as c:
        yield c, app, dash, sent


def _configured(c, dash, name="boiler-room", platform="ESP32"):
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": name, "mac": MAC},
                  headers=ADMIN).json()["spec"]
    assert c.put(f"/nodes/api/specs/{name}", json={"spec": spec}, headers=ADMIN).status_code == 200
    dash.configured.append({"configuration": f"{name}.yaml", "target_platform": platform})
    dash.downloads_by[f"{name}.yaml"] = [{"file": "firmware.factory.bin"}, {"file": "firmware.ota.bin"}]
    return spec


def _build(c, name="boiler-room"):
    job = c.post("/nodes/api/builds", json={"configuration": name if name.endswith(".yaml") else f"{name}.yaml"},
                 headers=ADMIN).json()
    return _wait(c, job["id"])


def _announce(app, **kw):
    app.state.registry.handle(ANN, json.dumps({"chip": "esp32", "image": "boiler-room", "firmware": "configured",
                                               "commands": "restart,update,factory_reset", **kw}).encode())


def test_a_build_gives_the_firmware_its_identity_and_the_files_it_was_made_of(env):
    c, app, dash, _ = env
    _configured(c, dash)
    assert _build(c)["status"] == "success"
    spawn = dash.spawns[-1]
    assert spawn["build"] == app.state.builds.last_ok("boiler-room.yaml")["content"]          # announced
    assert spawn["expect"] == {"boiler-room.yaml": file_hash(dash.files["boiler-room.yaml"]),  # checked
                               bootstrap.CORE_FILE: file_hash(dash.files[bootstrap.CORE_FILE])}
    dash.exit_code = 3                                       # the compiler: a file changed while it waited
    j = _build(c)
    assert j["status"] == "failed" and "changed while the build waited" in j["error"]


def test_a_rotated_secret_asks_for_a_build(env):
    c, app, dash, _ = env
    _configured(c, dash)
    _build(c)
    _announce(app, build="b1", build_id=app.state.builds.last_ok("boiler-room.yaml")["content"])
    assert c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["firmware_state"]["state"] == "up_to_date"
    old = bootstrap.secret_value(dash.files["secrets.yaml"], "mbg_mqtt_password")
    dash.files["secrets.yaml"] = dash.files["secrets.yaml"].replace(old, "rotated-password")
    c.portal.call(app.state.tick, 30)                       # the maintenance tick reads the secrets again
    assert c.get(f"/nodes/api/nodes/{MAC}", headers=VIEWER).json()["firmware_state"]["state"] == "build_needed"


def test_a_basic_image_built_directly_is_recorded_under_its_full_identity(env):
    c, app, dash, _ = env
    r = c.post("/nodes/api/bootstrap/esp32", headers=ADMIN).json()
    name = r["configuration"]
    dash.configured.append({"configuration": name, "target_platform": "ESP32"})
    assert _build(c, name)["status"] == "success"
    text = dash.files[name]
    # the core, ESPHome and the secrets it was built with, not the stamp in its header
    assert app.state.builds.last_ok(name)["content"] == app.state.build_identity(file_hash(text), [])
    assert c.post("/nodes/api/bootstrap/esp32", headers=ADMIN).json()["built"] is True


def test_two_saves_at_once_cannot_both_claim_one_node(env):
    c, app, dash, _ = env
    specs = {n: c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": n, "mac": MAC},
                       headers=ADMIN).json()["spec"] for n in ("a-node", "b-node")}
    dash.read_delay = 0.3                                    # both pass the MAC check before either is saved
    codes = []

    def put(name):
        codes.append(c.put(f"/nodes/api/specs/{name}", json={"spec": specs[name]}, headers=ADMIN).status_code)
    threads = [threading.Thread(target=put, args=(n,)) for n in specs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200, 409]                       # one node, one configuration


def test_a_step_that_never_ends_is_stopped(env):
    c, app, dash, _ = env
    _configured(c, dash)
    app.state.builds.timeout_s = 0.3
    dash.hang = True
    j = _build(c)
    assert j and j["status"] == "failed" and "took longer than" in j["error"]


# ── kept images ──────────────────────────────────────────────────────────────
def test_two_builds_of_one_identity_are_two_images(env):
    c, app, dash, sent = env
    _configured(c, dash)
    _announce(app, build="b0")
    dash.binary = b"first"
    _build(c)
    dash.binary = b"second"                                  # nothing changed, and yet another binary
    _build(c)
    newest, older = c.get("/nodes/api/specs/boiler-room/versions", headers=VIEWER).json()["builds"][:2]
    assert newest["identity"] == older["identity"] and newest["artifact"] != older["artifact"]
    assert newest["artifact"] == hashlib.sha256(b"\xe9firmware.ota.binsecond").hexdigest()
    assert c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update", "build": older["artifact"]},
                  headers=ADMIN).status_code == 200
    token = json.loads(sent[-1][1])["url"].rsplit("/", 1)[1][:-4]
    assert app.state.ota_store.get(token) == b"\xe9firmware.ota.binfirst"    # that build's own bytes


def test_what_a_node_was_last_sent_is_kept_however_long_ago(env):
    c, app, dash, _ = env
    _configured(c, dash)
    _announce(app, build="b0")
    dash.binary = b"0"
    _build(c)
    first = c.get("/nodes/api/specs/boiler-room/versions", headers=VIEWER).json()["builds"][0]["artifact"]
    assert c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update", "build": first},
                  headers=ADMIN).status_code == 200
    for _ in range(501):                                     # a busy fleet: 500 deployments since
        app.state.history.record("deploy.sent", "aabbccddeeff", identity="f" * 64)
    for i in range(1, 7):
        dash.binary = str(i).encode()
        _build(c)
    assert app.state.history.firmware("boiler-room.yaml", first) is not None


def test_a_rollback_never_sends_another_chips_image(env):
    c, app, dash, _ = env
    _configured(c, dash, platform="ESP32S3")
    _announce(app, build="b0")
    _build(c)
    b = c.get("/nodes/api/specs/boiler-room/versions", headers=VIEWER).json()["builds"][0]
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update", "build": b["artifact"]}, headers=ADMIN)
    assert r.status_code == 409 and "ESP32-S3" in r.json()["detail"]


# ── the backup ────────────────────────────────────────────────────
def test_the_backup_holds_the_compilers_files_and_what_was_not_yet_written(env):
    import io
    import zipfile
    c, app, dash, _ = env
    _configured(c, dash)
    app.state.health.observe("node.restarted", MAC, {"reset": "panic"})     # in memory, not yet on disk
    z = zipfile.ZipFile(io.BytesIO(c.get("/nodes/api/backup", headers=ADMIN).content))
    names = set(z.namelist())
    assert {"compiler/secrets.yaml", "compiler/boiler-room.yaml"} <= names
    assert z.read("compiler/secrets.yaml").decode() == dash.files["secrets.yaml"]
    assert MAC in json.loads(z.read("health.json"))                          # flushed first
    dash.down = True
    r = c.get("/nodes/api/backup", headers=ADMIN)
    assert r.headers.get("X-Backup-Incomplete") and \
        "compiler/NOT-INCLUDED.txt" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
