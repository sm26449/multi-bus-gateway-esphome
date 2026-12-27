import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

from .conftest import ADMIN, VIEWER, make_settings

MAC = "aabbccddee01"
ANN = f"mbg/nodes/{MAC}/announce"


@pytest.fixture
def env(tmp_path, dash):
    dash.configured.append({"configuration": "mbg-bootstrap-esp32.yaml", "name": "mbg-esp32",
                            "target_platform": "ESP32"})
    dash.downloads_by["mbg-bootstrap-esp32.yaml"] = [{"file": "firmware.factory.bin"}, {"file": "firmware.ota.bin"}]
    app = create_app(make_settings(tmp_path, node_ota_url="http://192.0.2.10:8091"), client=dash, start_mqtt=False)
    sent = []
    app.state.publish = lambda topic, payload, retain=False: sent.append((topic, payload, retain))
    reg = app.state.registry

    def announce(**kw):
        body = {"name": "mbg-esp32-ddee01", "chip": "esp32", "image": "mbg-bootstrap-esp32",
                "build": "b1", "commands": "restart,update,factory_reset", **kw}
        reg.handle(ANN, json.dumps(body).encode())
    with TestClient(app) as c:
        yield c, sent, announce, reg, app


def test_update_sends_a_url_on_the_baked_server_and_the_md5(env):
    c, sent, announce, reg, app = env
    announce()
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update"}, headers=ADMIN).json()
    assert r["configuration"] == "mbg-bootstrap-esp32.yaml"
    topic, payload, retain = sent[-1]
    cmd = json.loads(payload)
    assert topic == f"mbg/nodes/{MAC}/cmd" and not retain
    assert cmd["action"] == "update" and cmd["url"].startswith("http://192.0.2.10:8091/ota/")
    assert len(cmd["md5"]) == 32 and cmd["id"] == r["id"]
    assert reg.get(MAC)["pending"]["action"] == "update"
    # the APP image (the node keeps its bootloader and partitions), on the baked server
    token = cmd["url"].rsplit("/", 1)[1][:-len(".bin")]
    assert app.state.ota_store.get(token) == b"\xe9firmware.ota.bin"


def test_the_download_server_serves_a_token_once_valid(tmp_path):
    from app.ota import OtaStore, ota_app
    store = OtaStore(ttl_s=60)
    token, md5 = store.put(b"\xe9app", "x")
    with TestClient(ota_app(store)) as c:
        assert c.get(f"/ota/{token}.bin").content == b"\xe9app"
        assert c.get("/ota/nope.bin").status_code == 404
        assert c.get("/nodes/api/nodes").status_code == 404        # nothing else lives there
    expired = OtaStore(ttl_s=-1)
    t2, _ = expired.put(b"x")
    assert expired.get(t2) is None


def test_an_update_completes_when_the_new_build_announces_itself(env):
    c, sent, announce, reg, _ = env
    announce()
    c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update"}, headers=ADMIN)
    reg.handle(f"mbg/nodes/{MAC}/event", json.dumps({"action": "update", "status": "started"}).encode())
    assert reg.get(MAC)["pending"]
    announce(build="b2")
    n = reg.get(MAC)
    assert "pending" not in n and n["last_event"]["status"] == "done"


def test_a_refused_or_failed_command_ends_the_pending_one(env):
    c, sent, announce, reg, _ = env
    announce()
    cid = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update"}, headers=ADMIN).json()["id"]
    reg.handle(f"mbg/nodes/{MAC}/event", json.dumps({"id": cid, "action": "update", "status": "failed",
                                                      "detail": "the update failed"}).encode())
    n = reg.get(MAC)
    assert "pending" not in n and n["last_event"]["detail"] == "the update failed"


def test_restart_and_factory_reset(env):
    c, sent, announce, reg, _ = env
    announce()
    for action in ("restart", "factory_reset"):
        assert c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": action}, headers=ADMIN).status_code == 200
        assert json.loads(sent[-1][1]) == {"action": action, "id": json.loads(sent[-1][1])["id"]}
    cid = json.loads(sent[-1][1])["id"]
    reg.handle(f"mbg/nodes/{MAC}/event", json.dumps({"id": cid, "action": "factory_reset", "status": "done"}).encode())
    assert "pending" not in reg.get(MAC)


def test_commands_are_refused_where_they_cannot_work(env):
    c, sent, announce, reg, _ = env
    announce(commands=None)                         # an image from before commands existed
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "restart"}, headers=ADMIN)
    assert r.status_code == 409 and "over USB" in r.json()["detail"]
    announce()
    assert c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "format"}, headers=ADMIN).status_code == 422
    assert c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "restart"}, headers=VIEWER).status_code == 403
    assert c.post("/nodes/api/nodes/zz/commands", json={"action": "restart"}, headers=ADMIN).status_code == 422
    assert c.post("/nodes/api/nodes/000000000000/commands", json={"action": "restart"},
                  headers=ADMIN).status_code == 404
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update", "configuration": "boiler.yaml"},
               headers=ADMIN)
    assert r.status_code == 200      # boiler.yaml is an ESP32 config too
    c.app.state.registry.handle(ANN, json.dumps({"chip": "esp32c3", "commands": "update"}).encode())
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update", "configuration": "boiler.yaml",
                                                          "force": True}, headers=ADMIN)
    assert r.status_code == 409 and "is for ESP32" in r.json()["detail"]
    assert len([s for s in sent if json.loads(s[1] or "{}").get("action") == "update"]) == 1


def test_label_and_forget(env):
    c, sent, announce, reg, _ = env
    announce()
    assert c.patch(f"/nodes/api/nodes/{MAC}", json={"label": "T-Relay boiler room"}, headers=ADMIN).status_code == 200
    announce(uptime=5)                              # the node's announcement keeps our label
    assert reg.get(MAC)["label"] == "T-Relay boiler room"
    assert c.delete(f"/nodes/api/nodes/{MAC}", headers=ADMIN).json()["forgotten"] is True
    assert sent[-1] == (ANN, "", True) and reg.get(MAC) is None


def test_the_image_carries_its_update_server_and_refuses_others():
    from app import bootstrap
    core = bootstrap.core_yaml("10.0.0.1", 1883, "http://10.0.0.1:8091")
    assert 'rfind("http://10.0.0.1:8091/", 0) == 0' in core and "platform: http_request" in core
    y = bootstrap.bootstrap_yaml("esp32", "10.0.0.1", 1883, "", "http://10.0.0.1:8091")
    assert "mbg_image: mbg-bootstrap-esp32\n" in y
    assert "esp8266_disable_ssl_support: true" in bootstrap.bootstrap_yaml("esp8266", "10.0.0.1")
    with pytest.raises(ValueError):
        bootstrap.bootstrap_yaml("esp32", "10.0.0.1", 1883, "", "http://x/evil path")


def test_onewire_scan_only_for_a_node_that_announces_it(env):
    c, sent, announce, reg, app = env
    announce()                                                       # the basic image: no such command
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "onewire_scan"}, headers=ADMIN)
    assert r.status_code == 409 and "does not take 'onewire_scan'" in r.json()["detail"]
    announce(commands="restart,update,factory_reset,onewire_scan")
    assert c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "onewire_scan"}, headers=ADMIN).status_code == 200
    assert json.loads(sent[-1][1])["action"] == "onewire_scan"


# ── commands tell the truth ────────────────
def _update(c):
    return c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "update"}, headers=ADMIN)


def test_an_answer_to_a_command_not_sent_here_changes_nothing(env):
    """another instance on the same broker, or a late answer."""
    c, sent, announce, reg, app = env
    hist = []
    reg.on_history = lambda kind, mac, f: hist.append((kind, f))
    announce()
    cid = _update(c).json()["id"]
    reg.handle(f"mbg/nodes/{MAC}/event", b'{"id":"elsewhere","action":"update","status":"failed","detail":"x"}')
    reg.handle(f"mbg/nodes/{MAC}/event", json.dumps({"id": cid, "action": "restart", "status": "done"}).encode())
    n = reg.get(MAC)
    assert n["pending"]["id"] == cid                     # still waiting for its own answer
    assert not [h for h in hist if h[0] == "deploy.result"]
    answers = [f for k, f in hist if k == "node.command"]
    assert answers[0]["unsolicited"] is True and answers[0]["command_id"] == "elsewhere"
    assert "unsolicited" not in answers[1]           # the restart answer carries our id: ours, not pending
    announce(build="2099-01-01 00:00:00 +0000")          # and the update still completes
    assert reg.get(MAC)["last_event"]["status"] == "done"


def test_the_pending_command_is_recorded_before_it_is_sent(env):
    """an answer arriving before the publish call returns finds it."""
    c, sent, announce, reg, app = env
    announce()
    seen = []

    def publish(topic, payload, retain=False):
        seen.append(reg.get(MAC).get("pending"))
        sent.append((topic, payload, retain))
    app.state.publish = publish
    _update(c)
    assert seen[0] and seen[0]["action"] == "update"


def test_a_command_that_cannot_be_sent_leaves_no_pending_one(env):
    c, sent, announce, reg, app = env
    announce()

    def publish(topic, payload, retain=False):
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail="the broker is not connected")
    app.state.publish = publish
    assert _update(c).status_code == 503
    assert "pending" not in reg.get(MAC)


def test_no_second_command_while_an_update_runs(env):
    """it would take over the update's answer, or restart it mid-way."""
    c, sent, announce, reg, app = env
    announce()
    assert _update(c).status_code == 200
    for action in ("update", "restart"):
        r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": action}, headers=ADMIN)
        assert r.status_code == 409 and "being updated" in r.json()["detail"]
    r = c.post(f"/nodes/api/nodes/{MAC}/commands", json={"action": "restart", "force": True}, headers=ADMIN)
    assert r.status_code == 200


def test_an_update_is_done_only_on_the_build_that_was_sent(env):
    """another image, or an older build, is not the update."""
    c, sent, announce, reg, app = env
    app.state.builds._state["mbg-bootstrap-esp32.yaml"] = {"ok": True, "last_ok": {
        "started": 1_800_000_000, "ended": 1_800_000_100, "content": "x"}}
    announce()
    _update(c)
    announce(image="something-else", build="2099-01-01 00:00:00 +0000")
    ev = reg.get(MAC)["last_event"]
    assert ev["status"] == "failed" and "not mbg-bootstrap-esp32" in ev["detail"]
    announce(image="mbg-bootstrap-esp32", build="b1")
    _update(c)
    announce(image="mbg-bootstrap-esp32", build="2020-01-01 00:00:00 +0000")      # older than the build sent
    assert reg.get(MAC)["last_event"]["status"] == "failed"
    announce(image="mbg-bootstrap-esp32", build="b1")
    _update(c)
    announce(image="mbg-bootstrap-esp32", build="2030-01-01 00:00:00 +0000")
    assert reg.get(MAC)["last_event"]["status"] == "done"


def test_a_restart_on_the_old_build_fails_the_update(env):
    c, sent, announce, reg, app = env
    announce(boots=3)
    _update(c)
    announce(boots=4)                                     # back, same build: the update did not take
    ev = reg.get(MAC)["last_event"]
    assert ev["status"] == "failed" and "did not take" in ev["detail"] and "pending" not in reg.get(MAC)
