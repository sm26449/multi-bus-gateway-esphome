import json

import pytest
from fastapi.testclient import TestClient

from app.history import FIRMWARE_KEEP, History
from app.main import create_app

from .conftest import ADMIN, VIEWER, make_settings

MAC = "aabbccddee01"


def test_events_are_appended_and_read_newest_first(tmp_path):
    h = History(tmp_path)
    a = h.record("node.status", MAC, by="node", status="offline")
    b = h.record("config.saved", "boiler-room", by="admin", role="admin")
    assert [e["id"] for e in h.query()] == [b["id"], a["id"]]
    assert h.query(kind="config.")[0]["id"] == b["id"]                  # a family
    assert h.query(subject=MAC)[0]["status"] == "offline"
    assert h.query(before=b["at"]) == [a] or h.query(before=b["at"] + 1e-6)[0]["id"] in (a["id"], b["id"])
    assert h.get(a["id"])["kind"] == "node.status"
    with pytest.raises(ValueError):
        h.record("made.up", "x")


def test_a_torn_line_after_a_crash_is_skipped(tmp_path):
    h = History(tmp_path)
    h.record("node.status", MAC, status="online")
    month = next((tmp_path / "history").glob("*.jsonl"))
    month.write_text(month.read_text() + '{"id":"torn","at":')
    assert [e["status"] for e in h.query()] == ["online"]


def test_blobs_are_stored_once_and_read_back(tmp_path):
    h = History(tmp_path)
    s1 = h.put_blob("esphome:\n  name: x\n")
    assert h.put_blob("esphome:\n  name: x\n") == s1 and len(list((tmp_path / "blobs").iterdir())) == 1
    assert h.get_text(s1) == "esphome:\n  name: x\n"
    assert h.get_text("../../etc/passwd") is None and h.get_text("0" * 64) is None


def test_firmware_is_kept_for_rollback_and_pruned(tmp_path):
    import os
    import time
    h = History(tmp_path)
    ids = [f"{i:012x}" for i in range(FIRMWARE_KEEP + 3)]
    for i, ident in enumerate(ids):
        p = h.keep_firmware("x.yaml", ident, f"img{i}".encode(), keep_also={ids[0]})
        os.utime(p, (time.time() - 100 + i, time.time() - 100 + i))   # in order, all before "now"
    kept = {p.stem for p in (tmp_path / "firmware" / "x.yaml").glob("*.bin")}
    assert ids[0] in kept                                          # still running on a node: never pruned
    assert set(ids[-FIRMWARE_KEEP:]) <= kept and ids[1] not in kept
    assert h.firmware("x.yaml", ids[-1]) == f"img{len(ids) - 1}".encode()
    assert h.firmware("x.yaml", "../x") is None


@pytest.fixture
def env(tmp_path, dash):
    app = create_app(make_settings(tmp_path), client=dash, start_mqtt=False)
    sent = []
    app.state.publish = lambda topic, payload, retain=False: sent.append((topic, payload, retain))
    with TestClient(app) as c:
        app.state.registry.handle(f"mbg/nodes/{MAC}/announce", json.dumps(
            {"chip": "esp32", "image": "boiler-room", "firmware": "configured",
             "commands": "restart,update,factory_reset"}).encode())
        yield c, app, dash, sent


def _wait(c, job_id):
    import time
    for _ in range(100):
        j = c.get(f"/nodes/api/builds/{job_id}", headers=ADMIN).json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)


def test_versions_diff_restore_and_the_activity(env):
    c, app, dash, _sent = env
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room", "mac": MAC},
                  headers=ADMIN).json()["spec"]
    c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    spec["friendly_name"] = "Boiler room"
    c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    v = c.get("/nodes/api/specs/boiler-room/versions", headers=VIEWER).json()["versions"]
    # the name's line and the header's hashes
    assert len(v) == 2 and v[0]["diff"] == {"added": 2, "removed": 2} and v[1].get("previous_yaml") is None
    d = c.get(f"/nodes/api/specs/boiler-room/diff?a={v[1]['id']}", headers=ADMIN).text
    assert '-  friendly_name: boiler-room' in d and '+  friendly_name: "Boiler room"' in d
    assert c.get(f"/nodes/api/specs/boiler-room/diff?a={v[1]['id']}", headers=VIEWER).status_code == 403
    r = c.post("/nodes/api/specs/boiler-room/restore", json={"version": v[1]["id"]}, headers=ADMIN)
    assert r.status_code == 200 and "friendly_name: boiler-room" in dash.files["boiler-room.yaml"]
    v = c.get("/nodes/api/specs/boiler-room/versions", headers=VIEWER).json()["versions"]
    assert len(v) == 3 and v[0]["restored_from"] == v[2]["id"]
    blob = c.get(f"/nodes/api/history/blob/{v[0]['yaml']}", headers=ADMIN).text
    assert blob == dash.files["boiler-room.yaml"]
    acts = c.get("/nodes/api/history?kind=config.", headers=VIEWER).json()["events"]
    assert [e["by"] for e in acts] == ["admin"] * 3


def test_a_build_keeps_its_log_and_firmware_and_a_node_rolls_back(env):
    c, app, dash, sent = env
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room", "mac": MAC},
                  headers=ADMIN).json()["spec"]
    c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    dash.configured.append({"configuration": "boiler-room.yaml", "target_platform": "ESP32"})
    dash.downloads_by["boiler-room.yaml"] = [{"file": "firmware.factory.bin"}, {"file": "firmware.ota.bin"}]
    job = c.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    _wait(c, job["id"])
    b = c.get("/nodes/api/specs/boiler-room/versions", headers=VIEWER).json()["builds"][0]
    assert b["status"] == "success" and b["by"] == "admin" and b["firmware_kept"] is True
    assert "compiling boiler-room.yaml" in c.get(f"/nodes/api/history/blob/{b['log']}", headers=ADMIN).text
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update", "build": b["identity"]}, headers=ADMIN)
    assert r.status_code == 200
    dep = c.get(f"/nodes/api/history?kind=deploy.sent&subject={MAC}", headers=VIEWER).json()["events"][0]
    assert dep["identity"] == b["identity"] and dep["rollback"] is True and dep["by"] == "admin"
    token = json.loads(sent[-1][1])["url"].rsplit("/", 1)[1][:-4]
    assert app.state.ota_store.get(token) == b"\xe9firmware.ota.bin"
    assert c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update", "build": "0" * 12, "force": True},
                  headers=ADMIN).status_code == 404


def test_sensitive_reads_are_recorded(env):
    c, *_ = env
    c.post("/nodes/api/bootstrap/esp32", headers=ADMIN)                # makes the node login
    c.get("/nodes/api/node-login", headers=ADMIN)
    ev = c.get("/nodes/api/history?kind=auth.sensitive", headers=VIEWER).json()["events"][0]
    assert ev["by"] == "admin" and "login" in ev["what"]
