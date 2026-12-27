import json


import pytest

from app import boards
from app.bootstrap import FAMILIES

from .conftest import ADMIN, VIEWER

CHIPS = boards.load_chips()


def test_every_family_has_pin_data_with_its_source():
    assert set(CHIPS) == set(FAMILIES)
    for fam, doc in CHIPS.items():
        assert doc["sources"][0]["url"], fam
        assert doc["pins"] and all("usable" in p and "warnings" in p for p in doc["pins"])


def test_known_facts_of_the_esp32():
    pins = {p["gpio"]: p for p in CHIPS["esp32"]["pins"]}
    assert not pins[6]["usable"] and not pins[11]["usable"]               # the module's flash
    assert pins[34]["input"] and not pins[34]["output"] and not pins[34]["pull"]
    assert pins[16]["usable"]                                             # free on WROOM (override)
    assert pins[0]["adc"] == "ADC2_CH1" and any("ADC2" in w for w in pins[0]["warnings"])
    assert any("strapping" in w for w in pins[5]["warnings"])
    assert pins[25]["dac"] == "DAC1" and pins[32]["touch"] == "TOUCH9"


def test_esp8266_gpio16_has_no_pwm_and_no_interrupts():
    p16 = next(p for p in CHIPS["esp8266"]["pins"] if p["gpio"] == 16)
    assert not p16["pwm"] and not p16["interrupt"]


def test_every_board_file_loads_and_matches_the_schema():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((boards.BOARDS_DIR / "schema.json").read_text())
    for f in boards.BOARDS_DIR.glob("*.json"):
        if f.name != "schema.json":
            jsonschema.validate(json.loads(f.read_text()), schema)
    profiles = boards.load_profiles(chips=CHIPS)
    assert "lilygo_t_relay_esp32" in profiles
    assert {"generic_esp32", "generic_esp8266_1mb", "generic_esp8266_4mb"} <= set(profiles)


def test_t_relay_pins():
    p = boards.load_profiles(chips=CHIPS)["lilygo_t_relay_esp32"]
    pins = {x["gpio"]: x for x in boards.pins_of(p, CHIPS)}
    assert [pins[g]["state"] for g in (21, 19, 18, 5, 25)] == ["fixed"] * 5
    assert pins[21]["fixed_id"] == "relay_1"
    assert pins[16]["state"] == "reserved" and pins[0]["state"] == "reserved"
    assert pins[12]["state"] == "free" and pins[12]["header"].startswith("P5")
    assert pins[34]["state"] == "free" and not pins[34]["output"]
    assert pins[6]["state"] == "unusable"
    assert pins[19]["state"] == "fixed"
    assert pins[20]["state"] == "unusable"                                # PICO-V3 only
    free = sorted(g for g, x in pins.items() if x["state"] == "free")
    assert free == [2, 4, 12, 13, 14, 15, 22, 23, 26, 27, 32, 33, 34, 35, 36, 39]


def test_a_broken_profile_says_what_is_wrong():
    bad = {"id": "x_board", "name": "X", "family": "esp32", "board": "esp32dev", "sources": [{"what": "a", "url": "b"}],
           "fixed": [{"kind": "relay", "id": "r1", "name": "R1", "gpio": 34},
                     {"kind": "relay", "id": "r2", "name": "R2", "gpio": 7},
                     {"kind": "led", "id": "l", "name": "L", "gpio": 25},
                     {"kind": "input", "id": "l", "name": "L2", "gpio": 25}],
           "reserved": [{"gpio": 25, "why": "?"}], "headers": [{"name": "H", "gpios": [9]}]}
    errs = " | ".join(boards.check_profile(bad, CHIPS))
    for want in ("R1: GPIO34 is input only", "R2: GPIO7 is not a usable pin", "L2: GPIO25 is already L",
                 "GPIO25 is both reserved", "header H: GPIO9", "unique"):
        assert want in errs, want


def test_boards_api(client):
    lst = client.get("/nodes/api/boards", headers=VIEWER).json()["boards"]
    ids = [b["id"] for b in lst]
    assert ids[0].startswith("generic_") and "lilygo_t_relay_esp32" in ids
    one = client.get("/nodes/api/boards/lilygo_t_relay_esp32", headers=VIEWER).json()
    assert one["board"]["module"] == "ESP32-WROVER-E" and len(one["pins"]) == 35
    assert client.get("/nodes/api/boards/nope", headers=VIEWER).status_code == 404
    assert client.get("/nodes/api/boards").status_code == 401


T_RELAY = json.loads((boards.BOARDS_DIR / "lilygo_t_relay_esp32.json").read_text())


def _custom(**kw):
    p = dict(T_RELAY, id="my_t_relay", name="My T-Relay")
    p.update(kw)
    return p


def test_the_users_profiles_load_override_and_never_stop_the_service(tmp_path):
    user = tmp_path / "boards"
    user.mkdir()
    (user / "my_t_relay.json").write_text(json.dumps(_custom()))
    (user / "lilygo_t_relay_esp32.json").write_text(json.dumps(dict(T_RELAY, name="patched")))
    (user / "broken.json").write_text("{not json")
    (user / "wrong_id.json").write_text(json.dumps(_custom(id="other_id")))
    p = boards.load_profiles(chips=CHIPS, user_root=user)
    assert p["my_t_relay"]["source"] == "custom" and not p["my_t_relay"]["overrides"]
    assert p["lilygo_t_relay_esp32"]["name"] == "patched" and p["lilygo_t_relay_esp32"]["overrides"]
    assert set(boards.load_errors) == {"broken.json", "wrong_id.json"}


def test_validate_reports_shape_and_sense():
    bad = _custom(family="esp99", unknown_key=1)
    errs = " | ".join(boards.validate(bad, CHIPS))
    assert "family" in errs and "unknown_key" in errs


def test_the_profile_api(client):
    r = client.put("/nodes/api/boards/my_t_relay", json=_custom(), headers=ADMIN)
    assert r.status_code == 200 and r.json()["source"] == "custom"
    assert any(b["id"] == "my_t_relay" for b in client.get("/nodes/api/boards", headers=VIEWER).json()["boards"])
    exported = client.get("/nodes/api/boards/my_t_relay/export", headers=VIEWER)
    assert exported.json()["name"] == "My T-Relay" and "source" not in exported.json()
    bad = _custom(fixed=[{"kind": "relay", "id": "r", "name": "R", "gpio": 34}])
    r = client.put("/nodes/api/boards/my_t_relay", json=bad, headers=ADMIN)
    assert r.status_code == 422 and any("input only" in e for e in r.json()["detail"]["errors"])
    assert client.post("/nodes/api/boards/import", json=_custom(id="shared_one"), headers=ADMIN).status_code == 200
    assert client.put("/nodes/api/boards/my_t_relay", json=_custom(), headers=VIEWER).status_code == 403
    assert client.put("/nodes/api/boards/generic_esp32", json=_custom(id="generic_esp32"), headers=ADMIN).status_code == 422
    h = client.get("/nodes/api/history?kind=profile.", headers=VIEWER).json()["events"]
    assert [e["how"] for e in h if e["kind"] == "profile.saved"] == ["imported", "saved"]
    assert client.delete("/nodes/api/boards/my_t_relay", headers=ADMIN).json()["deleted"] is True
    assert client.delete("/nodes/api/boards/lilygo_t_relay_esp32", headers=ADMIN).status_code == 404   # built-in


def test_the_backup_holds_the_data(client, tmp_path):
    import io
    import zipfile
    client.put("/nodes/api/boards/my_t_relay", json=_custom(), headers=ADMIN)
    r = client.get("/nodes/api/backup", headers=ADMIN)
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "boards/my_t_relay.json" in names and any(n.startswith("history/") for n in names)
    assert client.get("/nodes/api/backup", headers=VIEWER).status_code == 403


EXAMPLES = sorted((boards.BOARDS_DIR.parent / "tests" / "fixtures").glob("*.json"))


@pytest.mark.parametrize("path", EXAMPLES, ids=[p.stem for p in EXAMPLES])
def test_every_fixture_profile_is_valid_v2(path):
    p = json.loads(path.read_text())
    assert p["id"].startswith("test_") and p["schema_version"] == 2           # never a built-in's id
    assert boards.validate(p, CHIPS) == []


def test_v2_roles_in_the_pin_map():
    a6 = json.loads((boards.BOARDS_DIR.parent / "tests" / "fixtures" / "kc868_a6_example.json").read_text())
    pins = {x["gpio"]: x for x in boards.pins_of(a6, CHIPS)}
    assert pins[4]["state"] == "reserved" and "bus i2c_a (SDA)" in pins[4]["why"]
    assert pins[27]["why"].startswith("RS485 bus rs485 (TX)")
    assert pins[36]["state"] == "fixed" and pins[36]["why"] == "A1"
    exp = boards.expander_pins(a6)
    assert len(exp) == 16 and exp[0]["why"] == "Relay 1" and exp[7]["state"] == "free"
    can = json.loads((boards.BOARDS_DIR.parent / "tests" / "fixtures" / "t_can485_example.json").read_text())
    pins = {x["gpio"]: x for x in boards.pins_of(can, CHIPS)}
    assert pins[16]["why"].startswith("held high at boot") and pins[26]["why"].startswith("CAN bus can (RX)")


@pytest.mark.parametrize("change,want", [
    (lambda p: p["fixed"].append({"kind": "relay", "id": "r9", "name": "R9", "expander": "nope", "pin": 0}), "no expander 'nope'"),
    (lambda p: p["fixed"].append({"kind": "relay", "id": "r9", "name": "R9", "expander": "pcf_out", "pin": 9}), "pins 0–7"),
    (lambda p: p["fixed"].append({"kind": "relay", "id": "r9", "name": "R9", "expander": "pcf_out", "pin": 0}), "already Relay 1"),
    (lambda p: p["fixed"].append({"kind": "relay", "id": "r9", "name": "R9", "gpio": 4}), "already I2C bus i2c_a (SDA)"),
    (lambda p: p["expanders"].append({"id": "x", "chip": "pcf8574", "bus": "i2c_a", "address": "0x24"}), "0x24 on i2c_a is already pcf_out"),
    (lambda p: p["expanders"].append({"id": "y", "chip": "pcf8574", "bus": "rs485", "address": "0x20"}), "sits on an I2C bus"),
    (lambda p: p["buses"].append({"id": "b2", "type": "i2c", "sda": 21}), "needs its scl"),
    (lambda p: p["fixed"].append({"kind": "dac", "id": "d9", "name": "D9", "gpio": 22}), "has no DAC"),
    (lambda p: p["fixed"].append({"kind": "analog_in", "id": "a9", "name": "A9", "gpio": 22}), "has no ADC"),
])
def test_v2_mistakes_are_named(change, want):
    import copy
    a6 = copy.deepcopy(json.loads((boards.BOARDS_DIR.parent / "tests" / "fixtures" / "kc868_a6_example.json").read_text()))
    change(a6)
    errs = " | ".join(boards.check_profile(a6, CHIPS))
    assert want in errs, errs


def test_preview_maps_a_draft_and_names_its_mistakes(client):
    import copy
    a6 = json.loads((boards.BOARDS_DIR.parent / "tests" / "fixtures" / "kc868_a6_example.json").read_text())
    r = client.post("/nodes/api/boards/preview", json=a6, headers=ADMIN).json()
    assert r["errors"] == [] and len(r["expander_pins"]) == 16
    assert any(p["gpio"] == 4 and "SDA" in p["why"] for p in r["pins"])
    assert r["not_yet"] == []                                # every A6 terminal is generated
    assert {x["chip"]: x["kinds"] for x in r["expander_pins"]}["pcf8574"] == ["relay", "output", "input"]
    bad = copy.deepcopy(a6)
    bad["fixed"].append({"kind": "relay", "id": "r9", "name": "R9", "gpio": 4})
    assert any("already I2C" in e for e in client.post("/nodes/api/boards/preview", json=bad, headers=ADMIN).json()["errors"])
    assert client.post("/nodes/api/boards/preview", json=a6, headers=VIEWER).status_code == 403


def test_try_runs_esphome_validation_on_a_throwaway_configuration(client, dash):
    r = client.post("/nodes/api/boards/try", json=T_RELAY, headers=ADMIN).json()
    assert r["ok"] is True and dash.compiled[-1] == ("validate", ".mbg-try.yaml")
    assert "topic_prefix: mbg/nodes/000000000000" in dash.files[".mbg-try.yaml"]
    dash.validate_code = 1
    r = client.post("/nodes/api/boards/try", json=T_RELAY, headers=ADMIN).json()
    assert r["ok"] is False and r["problems"]


def test_octal_psram_reserves_its_pins():
    base = {"id": "s3_octal", "name": "S3 octal", "family": "esp32s3", "board": "esp32-s3-devkitc-1",
            "psram": True, "sources": [{"what": "test", "url": "x"}]}
    quad = {p["gpio"]: p for p in boards.pins_of(base, CHIPS)}
    octal = {p["gpio"]: p for p in boards.pins_of({**base, "psram_mode": "octal"}, CHIPS)}
    assert quad[35]["state"] != "reserved" and octal[35]["state"] == "reserved"
    assert "octal PSRAM" in octal[35]["why"] and octal[26]["state"] == "reserved"
    assert boards.validate({**base, "psram_mode": "octal"}, CHIPS) == []
