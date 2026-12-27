import time

from app.bootstrap import secret_value

from .conftest import ADMIN, VIEWER, make_settings


def _wait(client, job_id):
    for _ in range(100):
        j = client.get(f"/nodes/api/builds/{job_id}", headers=ADMIN).json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("the build never ended")


def test_without_the_gateway_headers_nothing_opens(client):
    assert client.get("/nodes/", follow_redirects=False).status_code == 401
    assert client.get("/nodes/api/nodes").status_code == 401
    assert client.get("/nodes/api/nodes", headers={"X-Mbg-Role": "root"}).status_code == 401


def test_a_viewer_sees_but_cannot_install(client):
    assert client.get("/nodes/", headers=VIEWER).status_code == 200
    assert client.get("/nodes/api/status", headers=VIEWER).json()["user"]["role"] == "viewer"
    assert client.post("/nodes/api/bootstrap/esp32", headers=VIEWER).status_code == 403
    assert client.get("/nodes/api/manifest/boiler.yaml", headers=VIEWER).status_code == 403
    assert client.get("/nodes/api/firmware/boiler.yaml?file=firmware.factory.bin", headers=VIEWER).status_code == 403


def test_health_needs_no_login(client):
    assert client.get("/nodes/api/health").json()["ok"] is True


def test_status_reports_the_dashboard_down(client, dash):
    dash.down = True
    s = client.get("/nodes/api/status", headers=VIEWER).json()
    assert s["esphome"]["reachable"] is False and "refused" in s["esphome"]["error"]


def test_bootstrap_writes_secrets_and_yaml_then_builds_once(client, dash):
    dash.files["secrets.yaml"] = 'wifi_ssid: "home"\n'
    r = client.post("/nodes/api/bootstrap/esp32", headers=ADMIN).json()
    assert r["configuration"] == "mbg-bootstrap-esp32.yaml" and r["built"] is False and r["chip"] == "ESP32"
    secrets = dash.files["secrets.yaml"]
    assert 'wifi_ssid: "home"' in secrets
    assert secret_value(secrets, "mbg_mqtt_username") == "nodeuser"
    ota = secret_value(secrets, "mbg_ota_password")
    assert ota and len(ota) >= 16
    assert "mbg: !include .mbg-core.yaml" in dash.files["mbg-bootstrap-esp32.yaml"]
    assert "broker: 192.0.2.10" in dash.files[".mbg-core.yaml"]

    job = client.post("/nodes/api/builds", json={"configuration": r["configuration"]}, headers=ADMIN).json()
    done = _wait(client, job["id"])
    assert done["status"] == "success" and "compiling mbg-bootstrap-esp32.yaml" in done["lines"]

    again = client.post("/nodes/api/bootstrap/esp32", headers=ADMIN).json()
    assert again["built"] is True                                  # nothing changed: no second build
    assert secret_value(dash.files["secrets.yaml"], "mbg_ota_password") == ota   # the OTA password is kept
    web = secret_value(dash.files["secrets.yaml"], "mbg_web_password")
    assert web and len(web) >= 16 and secret_value(dash.files["secrets.yaml"], "mbg_web_username") == "mbg"
    ap = secret_value(dash.files["secrets.yaml"], "mbg_ap_password")
    assert ap and len(ap) >= 16 and 'password: !secret mbg_ap_password' in dash.files[next(
        f for f in dash.files if f.startswith("mbg-bootstrap-"))]           # the setup hotspot is never open
    assert client.get("/nodes/api/node-login", headers=ADMIN).json() == {
        "username": "mbg", "password": web, "ap_ssid": "MBG node setup", "ap_password": ap}
    assert client.get("/nodes/api/node-login", headers=VIEWER).status_code == 403


def test_a_failed_build_is_not_remembered_as_built(client, dash):
    dash.exit_code = 2
    r = client.post("/nodes/api/bootstrap/esp32c3", headers=ADMIN).json()
    job = client.post("/nodes/api/builds", json={"configuration": r["configuration"]}, headers=ADMIN).json()
    assert _wait(client, job["id"])["status"] == "failed"
    assert client.post("/nodes/api/bootstrap/esp32c3", headers=ADMIN).json()["built"] is False


def test_bootstrap_refuses_without_a_broker_for_the_nodes(tmp_path, dash):
    from fastapi.testclient import TestClient

    from app.main import create_app
    app = create_app(make_settings(tmp_path, node_mqtt_host="mosquitto"), client=dash, start_mqtt=False)
    with TestClient(app) as c:
        r = c.post("/nodes/api/bootstrap/esp32", headers=ADMIN)
    assert r.status_code == 409 and "not reachable from a node" in r.json()["detail"]
    assert "mbg-bootstrap-esp32.yaml" not in dash.files


def test_unknown_family_and_bad_names(client):
    assert client.post("/nodes/api/bootstrap/esp32h2", headers=ADMIN).status_code == 404
    assert client.post("/nodes/api/builds", json={"configuration": "../etc/passwd"}, headers=ADMIN).status_code == 422
    assert client.get("/nodes/api/firmware/boiler.yaml?file=../x.bin", headers=ADMIN).status_code == 422


def test_manifest_points_at_the_factory_image(client):
    m = client.get("/nodes/api/manifest/boiler.yaml", headers=ADMIN).json()
    assert m["name"] == "Boiler" and m["new_install_prompt_erase"] is True
    assert m["builds"] == [{"chipFamily": "ESP32", "parts": [
        {"path": "/nodes/api/firmware/boiler.yaml?file=firmware.factory.bin", "offset": 0}]}]


def test_manifest_of_an_unbuilt_config(client, dash):
    dash.downloads_by["boiler.yaml"] = []
    assert client.get("/nodes/api/manifest/boiler.yaml", headers=ADMIN).status_code == 409
    assert client.get("/nodes/api/manifest/nope.yaml", headers=ADMIN).status_code == 404


def test_firmware_is_served_uncached(client):
    r = client.get("/nodes/api/firmware/boiler.yaml?file=firmware.factory.bin", headers=ADMIN)
    assert r.status_code == 200 and r.content == b"\xe9firmware.factory.bin"
    assert r.headers["cache-control"] == "no-store"


def test_configs_hide_the_basic_images(client, dash):
    dash.configured.append({"configuration": "mbg-bootstrap-esp32.yaml", "target_platform": "ESP32"})
    names = [c["configuration"] for c in client.get("/nodes/api/configs", headers=VIEWER).json()["configs"]]
    assert names == ["boiler.yaml"]


def test_auth_none_is_admin(tmp_path, dash):
    from fastapi.testclient import TestClient

    from app.main import create_app
    with TestClient(create_app(make_settings(tmp_path, auth_mode="none"), client=dash, start_mqtt=False)) as c:
        assert c.get("/nodes/api/whoami").json() == {"user": "local", "role": "admin"}


def test_the_nodes_never_get_the_services_broker_account(tmp_path, dash):
    from fastapi.testclient import TestClient

    from app.main import create_app
    for kw, why in (({"node_mqtt_username": "", "node_mqtt_password": ""}, "are not set"),
                    ({"node_mqtt_username": "svc"}, "the service's broker account")):
        with TestClient(create_app(make_settings(tmp_path, **kw), client=dash, start_mqtt=False)) as c:
            r = c.post("/nodes/api/bootstrap/esp32", headers=ADMIN)
        assert r.status_code == 409 and why in r.json()["detail"]
    assert "secrets.yaml" not in dash.files


def test_the_docs_are_served_read_only(client):
    r = client.get("/nodes/docs/history.md", headers=VIEWER)
    assert r.status_code == 200 and r.text.startswith("# History")
    assert client.get("/nodes/docs/adr/0008-own-compiler.md", headers=VIEWER).status_code == 200
    for bad in ("../app/main.py", "x.py", "adr/../../LICENSE.md", "nope.md"):
        assert client.get(f"/nodes/docs/{bad}", headers=VIEWER).status_code == 404
    assert client.get("/nodes/docs/history.md").status_code == 401


def test_an_unreadable_secrets_file_is_never_rewritten(client, dash):
    """any read error used to mean "empty", and the next save
    wrote a secrets.yaml with new passwords and none of the other secrets."""
    from app.esphome import EsphomeError
    dash.files["secrets.yaml"] = 'wifi_ssid: "home"\nmbg_web_password: "keep-me-123"\n'
    real = dash.get_config

    def flaky(name):
        if name == "secrets.yaml":
            raise EsphomeError("ESPHome GET /edit -> HTTP 500")
        return real(name)
    dash.get_config = flaky
    r = client.post("/nodes/api/bootstrap/esp32", headers=ADMIN)
    assert r.status_code == 502 and "left alone" in r.text
    assert dash.files["secrets.yaml"].startswith('wifi_ssid: "home"')


def test_auth_mode_none_is_a_reported_problem(tmp_path, dash):
    from .conftest import make_settings
    s = make_settings(tmp_path, auth_mode="none")
    assert any("AUTH_MODE=none" in p for p in s.warnings()) and not s.problems()   # shown, never blocking
    assert not make_settings(tmp_path, proxy_secret="x" * 32).warnings()


# ── regressions ─────────────────────────────────────────
def test_the_maintenance_loop_survives_a_bad_tick_and_the_healthcheck_sees_it(client, monkeypatch):
    """one exception never ends the loop silently."""
    import time
    app = client.app
    assert client.get("/nodes/api/health").json()["ok"] is True
    app.state.tick_at = time.time() - 120
    r = client.get("/nodes/api/health")
    assert r.status_code == 503 and "maintenance loop" in r.json()["detail"]
    app.state.tick_at, app.state.tick_error = time.time(), "AttributeError: x"
    assert any("maintenance loop failed" in p for p in client.get("/nodes/api/status", headers=ADMIN).json()["problems"])


def test_a_tick_that_fails_is_reported_and_the_next_one_runs(client, monkeypatch):
    import asyncio
    app = client.app
    reg = app.state.registry

    def broken(*a, **kw):
        raise AttributeError("a spec file edited by hand")
    monkeypatch.setattr(reg, "tick", broken)
    asyncio.run(app.state.tick(1))                       # does not raise
    assert "AttributeError" in app.state.tick_error
    monkeypatch.undo()
    asyncio.run(app.state.tick(2))
    assert app.state.tick_error == ""
