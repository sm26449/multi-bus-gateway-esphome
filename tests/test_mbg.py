"""A node in the gateway (MBG): the entities a spec publishes, the template made
from them, and sending it (app/mbg.py, docs/mbg-integration.md)."""
import copy
import json
from pathlib import Path

import pytest
import yaml

from app import boards, mbg, nodespec

CHIPS = boards.load_chips()
_ROOT = Path(__file__).resolve().parent.parent
MAC = "aabbccddee01"


def _profiles(*fixtures):
    out = dict(boards.load_profiles(chips=CHIPS))
    for f in fixtures:
        p = json.loads((_ROOT / "tests/fixtures" / f).read_text())
        out[p["id"]] = p
    return out


PROFILES = _profiles("every_chip.json", "t_can485_example.json")
_SIGNALS = [{"id": "v", "name": "Pack voltage", "can_id": "0x356", "byte": 0, "length": 2, "scale": 0.01,
             "unit": "V", "decimals": 2},
            {"id": "hv", "name": "High voltage", "can_id": "0x359", "bit": 1}]


def _loaded(text):
    class L(yaml.SafeLoader):
        pass
    L.add_multi_constructor("!", lambda loader, suffix, node: None)
    return yaml.load(text, Loader=L)


def _specs():
    """Every built-in board with everything on, the every-chip board, and CAN signals."""
    out = [nodespec.full_spec(p, "mbg-check", MAC) for p in PROFILES.values() if not p.get("generic")]
    can = nodespec.from_board(PROFILES["test_t_can485"], "can485", MAC)
    can["io"] = [{"kind": "can", "id": "bms", "name": "BMS", "bus": "can", "signals": _SIGNALS},
                 {"kind": "serial_bridge", "id": "meter", "name": "Meter bus", "bus": "rs485", "mqtt": "read"}]
    return out + [can]


@pytest.mark.parametrize("spec", _specs(), ids=lambda s: s["board"])
def test_every_entity_listed_is_in_the_configuration(spec):
    errs, _w = nodespec.check(spec, PROFILES, CHIPS)
    assert errs == [], errs
    doc = _loaded(nodespec.render(spec, PROFILES, "10.0.0.1", 1883, "http://10.0.0.1:8091"))
    named = {(sec, x.get("name")) for sec in ("switch", "binary_sensor", "sensor", "number", "select")
             for x in doc.get(sec) or [] if isinstance(x, dict) and x.get("name")}
    listed = {(e["component"], e["name"]) for e in nodespec.entities(spec, PROFILES)}
    assert listed == named


def test_object_ids_follow_esphome():
    assert nodespec.object_id("Relay 1") == "relay_1"
    assert nodespec.object_id("Tur apă (C1)") == "tur_ap___c1_"
    assert nodespec.object_id("Meter bus client") == "meter_bus_client"


def _t_relay(**kw):
    spec = nodespec.from_board(PROFILES["lilygo_t_relay_esp32"], "boiler-room", MAC)
    spec.update(kw)
    return spec


def test_the_t_relay_template():
    tpl, used = mbg.make_template(_t_relay(), PROFILES)
    t = tpl["device_template"]
    assert t["id"] == f"esphome_node_{MAC}" and t["author"] == mbg.AUTHOR
    assert t["protocol"] == {"transports": ["mqtt"], "availability": {"topic": "~/status", "online": "online",
                                                                      "offline": "offline"}}
    rows = {r["name"]: r for r in t["registers"]}
    assert rows["relay_1"] == {"address": 1, "name": "relay_1", "label": "Relay 1",
                               "topic": "~/switch/relay_1/state", "poll_group": "push", "category": "outputs",
                               "description": rows["relay_1"]["description"], "data_type": "uint16",
                               "enum": {"0": "OFF", "1": "ON"}, "write_topic": "~/switch/relay_1/command",
                               "write_payload": "${label}", "writable": True, "write_allowed": [0, 1]}
    assert rows["node_rssi"]["topic"] == "~/announce" and rows["node_rssi"]["json_path"] == "rssi"
    assert "status_led" not in rows                          # the LED is the node's own, not a reading
    assert len({r["address"] for r in t["registers"]}) == len(t["registers"])
    assert set(t["categories"]) == {"outputs", "diagnostics"}
    assert t["display"]["glance"] == ["relay_1", "relay_2", "relay_3", "relay_4"]
    assert set(used) == {f"switch:relay_{i}" for i in range(1, 5)} | {"announce:rssi", "announce:uptime"}


def test_sensors_carry_unit_and_decimals_and_buses_their_own_category():
    spec = [s for s in _specs() if s["name"] == "can485"][0]
    rows = {r["name"]: r for r in mbg.make_template(spec, PROFILES)[0]["device_template"]["registers"]}
    assert rows["v"]["unit"] == "V" and rows["v"]["suggested_display_precision"] == 2
    assert rows["v"]["topic"] == "~/sensor/pack_voltage/state" and rows["v"]["category"] == "buses"
    assert rows["hv"]["enum"] == {"0": "OFF", "1": "ON"}
    assert rows["meter_client"]["topic"] == "~/binary_sensor/meter_bus_client/state"
    assert rows["bms_client"]["topic"] == "~/binary_sensor/bms_client/state"


def test_a_meaning_names_the_register_and_never_changes_the_firmware():
    plain = _t_relay()
    meant = copy.deepcopy(plain)
    meant["io"][0]["meaning"] = "pump_c1"
    assert nodespec.spec_hash(meant) == nodespec.spec_hash(plain)          # no build needed
    rows = mbg.make_template(meant, PROFILES)[0]["device_template"]["registers"]
    assert rows[0]["name"] == "pump_c1" and rows[0]["topic"] == "~/switch/relay_1/state"


def test_meanings_are_checked():
    spec = _t_relay()
    spec["io"][0]["meaning"] = "pump_c1"
    spec["io"][1]["meaning"] = "pump_c1"
    errs, _ = nodespec.check(spec, PROFILES, CHIPS)
    assert any("once per node" in e for e in errs)
    spec["io"][1]["meaning"] = "relay_3"
    assert any("another reading's id" in e for e in nodespec.check(spec, PROFILES, CHIPS)[0])
    spec["io"][1]["meaning"] = "Bad Name"
    assert any("not a field name" in e for e in nodespec.check(spec, PROFILES, CHIPS)[0])


def test_an_entity_keeps_its_address_when_others_come_and_go():
    spec = _t_relay()
    _, first = mbg.make_template(spec, PROFILES)
    spec["io"] = [x for x in spec["io"] if x["id"] != "relay_1"]            # one gone
    spec["io"].append({"kind": "input", "id": "door", "name": "Door", "gpio": 32, "pull": "up"})
    tpl, now = mbg.make_template(spec, PROFILES, first)
    assert now["switch:relay_2"] == first["switch:relay_2"]
    assert now["binary_sensor:door"] == max(first.values()) + 1     # never a gone one's address
    assert "switch:relay_1" not in now


def test_a_renamed_entity_keeps_its_address_and_its_settings_in_mbg(tmp_path):
    fake = FakeMBG()
    link = mbg.Link(tmp_path, fake)
    spec = _t_relay()
    link.send(spec, PROFILES, "admin")
    rows = fake.selected["boiler-room"]
    pump = next(r for r in rows if r["topic"] == "~/switch/relay_2/state")
    pump["ui_show_on_dashboard"] = False                     # what the user set in MBG
    spec["io"][1]["name"] = "Pump"                           # renamed: its topic is ~/switch/pump/state now
    link.send(spec, PROFILES, "admin")
    now = next(r for r in fake.selected["boiler-room"] if r["topic"] == "~/switch/pump/state")
    assert now["address"] == pump["address"] and now["ui_show_on_dashboard"] is False
    assert len({r["address"] for r in fake.selected["boiler-room"]}) == len(fake.selected["boiler-room"])


def test_a_record_by_topic_is_taken_over_by_ids():
    spec = _t_relay()
    _, by_id = mbg.make_template(spec, PROFILES)
    legacy = {"~/switch/relay_1/state": 7, "~/switch/relay_2/state": 3, "~/announce#rssi": 9, "~/switch/old/state": 12}
    _, now = mbg.make_template(spec, PROFILES, legacy)
    assert now["switch:relay_1"] == 7 and now["switch:relay_2"] == 3 and now["announce:rssi"] == 9
    assert now["switch:relay_3"] == 13 and len(set(now.values())) == len(now)          # never a reserved one


# ── sending, against a stand-in for MBG's API ─────────────────────────────
class FakeMBG:
    def __init__(self):
        self.templates, self.devices, self.selected, self.calls = {}, {}, {}, []

    def __call__(self):
        return self

    def get(self, path):
        return self.call("GET", path, ok=(200, 404))[1]

    def call(self, method, path, body=None, ok=(200,)):
        self.calls.append((method, path))
        if path.startswith("/api/device-templates/"):
            t = self.templates.get(path.rsplit("/", 1)[1])
            return (200, copy.deepcopy(t)) if t else (404, None)
        if path == "/api/device-templates":
            self.templates[body["device_template"]["id"]] = copy.deepcopy(body)
            return 200, {"status": "saved"}
        if path == "/api/devices" and method == "GET":
            return 200, {"devices": list(self.devices.values())}
        if path == "/api/devices":
            if getattr(self, "device_fails", "") == "before":
                raise mbg.GatewayError("MBG POST /api/devices: 500", 502)
            self.devices[body["id"]] = {**body, "data_health": "idle", "connected": False}
            if getattr(self, "device_fails", "") == "after":       # made, but the answer was lost
                self.device_fails = ""
                self.selected[body["id"]] = []
                raise mbg.GatewayError("MBG POST /api/devices: connection reset", 502)
            self.selected[body["id"]] = [dict(r) for r in self.templates[body["template"]]["device_template"]
                                         ["registers"]]
            return 200, {"status": "created"}
        if path.startswith("/api/registers/selected"):
            did = path.split("device=")[1]
            if method == "GET":
                return 200, {"registers": copy.deepcopy(self.selected[did])}
            self.selected[did] = body
            return 200, {"status": "ok"}
        raise AssertionError(path)


def test_send_makes_a_disabled_device_reading_the_gateways_broker(tmp_path):
    fake = FakeMBG()
    link = mbg.Link(tmp_path, fake)
    out = link.send(_t_relay(), PROFILES, "admin")
    assert out["status"] == "created" and out["device_id"] == "boiler-room"
    dev = fake.devices["boiler-room"]
    assert dev["enabled"] is False
    assert dev["connection"] == {"protocol": "mqtt", "broker": "@gateway", "port": 1883,
                                 "topic": f"mbg/nodes/{MAC}"}
    assert link.status(MAC)["template"] == "managed"
    assert "password" not in json.dumps(dev)


def test_an_edit_in_mbg_is_not_overwritten_unless_forced(tmp_path):
    fake = FakeMBG()
    link = mbg.Link(tmp_path, fake)
    link.send(_t_relay(), PROFILES, "admin")
    fake.templates[f"esphome_node_{MAC}"]["device_template"]["registers"][0]["label"] = "Pump"
    assert link.status(MAC)["template"] == "edited"
    with pytest.raises(mbg.GatewayError) as e:
        link.send(_t_relay(), PROFILES, "admin")
    assert e.value.status == 409
    assert link.send(_t_relay(), PROFILES, "admin", force=True)["status"] == "updated"
    assert link.status(MAC)["template"] == "managed"


def test_a_template_not_made_here_is_foreign(tmp_path):
    fake = FakeMBG()
    fake.templates[f"esphome_node_{MAC}"] = {"device_template": {"id": f"esphome_node_{MAC}"}}
    link = mbg.Link(tmp_path, fake)
    assert link.status(MAC)["template"] == "foreign"
    with pytest.raises(mbg.GatewayError):
        link.send(_t_relay(), PROFILES, "admin")


def test_a_device_id_mbg_has_already_is_refused(tmp_path):
    fake = FakeMBG()
    fake.devices["boiler-room"] = {"id": "boiler-room"}
    with pytest.raises(mbg.GatewayError) as e:
        mbg.Link(tmp_path, fake).send(_t_relay(), PROFILES, "admin")
    assert e.value.status == 409


def test_an_update_keeps_what_the_user_set_and_follows_the_node(tmp_path):
    fake = FakeMBG()
    link = mbg.Link(tmp_path, fake)
    spec = _t_relay()
    link.send(spec, PROFILES, "admin")
    sel = fake.selected["boiler-room"]
    sel[1]["ui_show_on_dashboard"] = False                    # the user's choice on relay_2
    spec["io"] = [x for x in spec["io"] if x["id"] != "relay_1"]
    spec["io"].append({"kind": "input", "id": "door", "name": "Door", "gpio": 32, "pull": "up"})
    spec["io"][0]["meaning"] = "pump_c1"
    assert link.send(spec, PROFILES, "admin")["status"] == "updated"
    rows = {r["topic"]: r for r in fake.selected["boiler-room"]}
    assert "~/switch/relay_1/state" not in rows
    assert rows["~/switch/relay_2/state"]["ui_show_on_dashboard"] is False
    assert rows["~/switch/relay_2/state"]["name"] == "pump_c1"
    assert rows["~/binary_sensor/door/state"]["enum"] == {"0": "OFF", "1": "ON"}
    assert link.record(MAC)["version"] == 2


def test_outdated_follows_the_spec(tmp_path):
    fake = FakeMBG()
    link = mbg.Link(tmp_path, fake)
    spec = _t_relay()
    link.send(spec, PROFILES, "admin")
    rec = link.record(MAC)
    assert mbg.rows_sha(spec, PROFILES, rec) == rec["rows_sha"]
    spec["io"][0]["meaning"] = "pump_c1"
    assert mbg.rows_sha(spec, PROFILES, rec) != rec["rows_sha"]


def test_a_friendly_name_alone_is_a_change_and_the_category_follows(tmp_path):
    fake = FakeMBG()
    link = mbg.Link(tmp_path, fake)
    spec = _t_relay()
    link.send(spec, PROFILES, "admin")
    assert not mbg.outdated(spec, PROFILES, link.record(MAC))
    spec["friendly_name"] = "Boiler room relays"
    assert mbg.outdated(spec, PROFILES, link.record(MAC))
    old = {k: v for k, v in link.record(MAC).items() if k != "content_sha"}    # sent before content_sha
    assert not mbg.outdated(spec, PROFILES, old)
    for r in fake.selected["boiler-room"]:
        r["category"] = "stale"
    link.send(spec, PROFILES, "admin")
    assert {r["category"] for r in fake.selected["boiler-room"]} == {"outputs", "diagnostics"}


def test_without_a_token_nothing_is_sent():
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.settings import Settings
    s = Settings()
    s.auth_mode, s.mbg_token = "none", ""
    c = TestClient(create_app(s, start_mqtt=False))
    assert c.get("/nodes/api/mbg").json()["configured"] is False
    assert c.get("/nodes/api/mbg/fields").status_code == 503


def test_the_routes_send_a_node_and_record_it(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    from .conftest import ADMIN, VIEWER, FakeDashboard, make_settings
    app = create_app(make_settings(tmp_path, mbg_token="mbgst_test"), client=FakeDashboard(), start_mqtt=False)
    fake = FakeMBG()
    app.state.mbg._gw = fake
    with TestClient(app) as c:
        app.state.registry.handle("mbg/nodes/aabbccddee01/announce", json.dumps(
            {"name": "boiler-room", "chip": "esp32", "firmware": "configured", "image": "boiler-room"}).encode())
        assert c.post(f"/nodes/api/nodes/{MAC}/mbg", json={}, headers=ADMIN).status_code == 404   # no configuration yet
        spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room",
                                                    "mac": MAC}, headers=ADMIN).json()["spec"]
        assert c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN).status_code == 200
        assert c.post(f"/nodes/api/nodes/{MAC}/mbg", json={}, headers=VIEWER).status_code == 403
        r = c.post(f"/nodes/api/nodes/{MAC}/mbg", json={}, headers=ADMIN)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "created"
        st = c.get(f"/nodes/api/nodes/{MAC}/mbg", headers=VIEWER).json()
        assert st["template"] == "managed" and st["outdated"] is False and st["device"]["enabled"] is False
        hist = c.get("/nodes/api/history", params={"kind": "mbg.sent"}, headers=VIEWER).json()
        assert hist["events"][0]["device_id"] == "boiler-room"
        spec["io"][0]["meaning"] = "pump_c1"                                   # a meaning: no build, but outdated
        c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
        assert c.get(f"/nodes/api/nodes/{MAC}/mbg", headers=VIEWER).json()["outdated"] is True


# ── regressions, second set ───────────────────────────────────────────────
def test_a_refused_send_writes_nothing_to_mbg(tmp_path):
    fake = FakeMBG()
    fake.devices["boiler-room"] = {"id": "boiler-room"}
    with pytest.raises(mbg.GatewayError):
        mbg.Link(tmp_path, fake).send(_t_relay(), PROFILES, "admin")
    assert not [c for c in fake.calls if c[0] == "POST"]                   # the template not touched


@pytest.mark.parametrize("how", ["before", "after"])
def test_a_send_that_broke_off_can_be_sent_again(tmp_path, how):
    fake = FakeMBG()
    link = mbg.Link(tmp_path, fake)
    fake.device_fails = how                     # the device not made, or made with its answer lost
    with pytest.raises(mbg.GatewayError):
        link.send(_t_relay(), PROFILES, "admin")
    assert link.status(MAC)["template"] == "managed"                      # recorded: not "foreign" now
    fake.device_fails = ""
    out = link.send(_t_relay(), PROFILES, "admin")                        # not "a device it did not make"
    assert out["device_id"] == "boiler-room" and link.record(MAC)["device_id"] == "boiler-room"
    assert "pending_device" not in link.record(MAC)


def _app_with_mbg(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    from .conftest import FakeDashboard, make_settings
    dash = FakeDashboard()
    app = create_app(make_settings(tmp_path, mbg_token="mbgst_test"), client=dash, start_mqtt=False)
    fake = FakeMBG()
    app.state.mbg._gw = fake
    c = TestClient(app)
    c.__enter__()
    app.state.registry.handle(f"mbg/nodes/{MAC}/announce", json.dumps(
        {"name": "boiler-room", "chip": "esp32", "firmware": "configured", "image": "boiler-room"}).encode())
    return c, dash, fake


def _new(c, name):
    from .conftest import ADMIN
    spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": name, "mac": MAC},
                  headers=ADMIN).json()["spec"]
    assert c.put(f"/nodes/api/specs/{name}", json={"spec": spec}, headers=ADMIN).status_code == 200
    return spec


def test_a_retired_configuration_stays_in_mbg_and_is_not_inherited(tmp_path):
    from .conftest import ADMIN, VIEWER
    c, dash, fake = _app_with_mbg(tmp_path)
    _new(c, "boiler-room")
    assert c.post(f"/nodes/api/nodes/{MAC}/mbg", json={}, headers=ADMIN).status_code == 200
    assert c.delete("/nodes/api/specs/boiler-room", headers=ADMIN).status_code == 200
    _new(c, "pump-room")                                                  # the same node, configured anew
    sent = c.get(f"/nodes/api/nodes/{MAC}/mbg", headers=VIEWER).json()["sent"]
    assert sent["retired"] is True and sent["spec"] == "boiler-room"
    r = c.post(f"/nodes/api/nodes/{MAC}/mbg", json={}, headers=ADMIN)
    assert r.status_code == 409 and "boiler-room" in r.json()["detail"]
    assert c.post(f"/nodes/api/nodes/{MAC}/mbg", json={"force": True}, headers=ADMIN).status_code == 200
    assert c.get(f"/nodes/api/nodes/{MAC}/mbg", headers=VIEWER).json()["sent"]["retired"] is None


def test_an_edited_file_is_not_sent_from_the_spec_unless_forced(tmp_path):
    from .conftest import ADMIN, VIEWER
    c, dash, fake = _app_with_mbg(tmp_path)
    _new(c, "boiler-room")
    dash.files["boiler-room.yaml"] += "\n# renamed a relay in ESPHome Builder\n"
    assert c.get(f"/nodes/api/nodes/{MAC}/mbg", headers=VIEWER).json()["config_state"] == "edited"
    r = c.post(f"/nodes/api/nodes/{MAC}/mbg", json={}, headers=ADMIN)
    assert r.status_code == 409 and "changed outside the wizard" in r.json()["detail"]
    assert not fake.templates
    assert c.post(f"/nodes/api/nodes/{MAC}/mbg", json={"force": True}, headers=ADMIN).status_code == 200
