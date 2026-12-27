"""The checks and the generator: what a spec may
hold, what its configuration publishes as a whole, the board's own pins, and
what the YAML says for the board. Each test fails on the code before the batch."""
import copy

from app import boards, bootstrap, nodespec

from .test_nodespec import CHIPS, MAC, PROFILES, t_relay


def errors(spec, profiles=PROFILES):
    return nodespec.check(spec, profiles, CHIPS)[0]


def render(spec, profiles=PROFILES):
    assert errors(spec, profiles) == []
    return nodespec.render(spec, profiles, "192.0.2.10", 1883, "http://192.0.2.10:8091")


# ── what a spec may hold ──────────────────────────────────────────────
def test_numbers_are_finite_numbers_and_entries_objects():
    for bad in (float("nan"), float("inf"), "50", True):
        spec = t_relay()
        spec["io"].append({"kind": "input", "id": "door", "name": "Door", "gpio": 32, "debounce_ms": bad})
        assert any("debounce_ms" in e for e in errors(spec)), bad
    spec = t_relay()
    spec["io"].append("relay")
    assert any("IO #6: an object" in e for e in errors(spec))
    spec = t_relay()
    spec["io"].append({"kind": "onewire", "id": "bus", "name": "Bus", "gpio": 32, "sensors": ["0x28aa"]})
    assert any("sensors is a list of objects" in e for e in errors(spec))


# ── the configuration as a whole ─────────────────────────────────
def test_two_names_of_one_topic_are_refused():
    spec = t_relay()
    spec["io"][0]["name"], spec["io"][1]["name"] = "Pump 1", "Pump_1"
    assert any("same topic" in e and "pump_1" in e for e in errors(spec))
    spec["io"][0]["name"], spec["io"][1]["name"] = "Tur apă", "Tur apâ"
    assert any("same topic" in e for e in errors(spec))


def test_an_id_another_generates_is_refused():
    spec = t_relay()
    spec["io"].append({"kind": "pwm", "id": "blower", "name": "Blower", "gpio": 32})
    spec["io"].append({"kind": "input", "id": "blower_out", "name": "Blower out", "gpio": 33})
    text = nodespec.render(spec, PROFILES, "192.0.2.10", 1883, "http://192.0.2.10:8091")
    assert any("'blower_out'" in e for e in nodespec.ids_twice(text))
    assert nodespec.ids_twice(render(t_relay())) == []


def test_no_board_declares_an_id_twice_and_references_are_not_declarations():
    for pid, board in PROFILES.items():
        for spec in (nodespec.full_spec(board, "every", MAC), nodespec.from_board(board, "every", MAC)):
            if errors(spec):
                continue
            text = nodespec.render(spec, PROFILES, "192.0.2.10", 1883, "http://192.0.2.10:8091")
            assert nodespec.ids_twice(text) == [], pid
    spec = t_relay()
    spec["io"].append({"kind": "pwm", "id": "blower", "name": "Blower", "gpio": 32})   # number.set: {id: blower}
    assert nodespec.ids_twice(render(spec)) == []


def test_a_register_name_mbg_has_already_is_refused():
    spec = t_relay()
    spec["io"][0]["meaning"] = "node_rssi"
    assert any("node_rssi" in e and "MBG" in e for e in errors(spec))


def test_the_api_refuses_an_id_declared_twice(client):
    from .conftest import ADMIN
    spec = t_relay()
    spec["io"].append({"kind": "pwm", "id": "blower", "name": "Blower", "gpio": 32})
    spec["io"].append({"kind": "input", "id": "blower_out", "name": "Blower out", "gpio": 33})
    r = client.post("/nodes/api/specs/preview", json={"spec": spec}, headers=ADMIN).json()
    assert any("'blower_out'" in e for e in r["errors"]) and r["yaml"] == ""


# ── the board's pins ─────────────────────────────────────────────
def test_a_uart_and_a_can_of_one_group_are_refused_in_either_order():
    board = PROFILES["lilygo_t_connect"]
    uart = {"kind": "serial_bridge", "id": "meter", "name": "Meter", "bus": "ch1_rs485"}
    can = {"kind": "can", "id": "bms", "name": "BMS", "bus": "ch1_can"}
    for first, second in ((uart, can), (can, uart)):
        spec = nodespec.from_board(board, "connect", MAC)
        spec["io"] = [x for x in spec["io"] if x["kind"] not in ("serial_bridge", "can")] + \
            [copy.deepcopy(first), copy.deepcopy(second)]
        assert any("shares 'ch1'" in e for e in errors(spec)), first["kind"]


def test_the_modules_psram_pins_are_never_the_boards():
    p = copy.deepcopy(PROFILES["lilygo_t_relay_esp32"])
    gpio16 = next(x for x in boards.pins_of(p, CHIPS) if x["gpio"] == 16)
    assert gpio16["state"] == "reserved" and "PSRAM" in gpio16["why"]
    p["fixed"].append({"id": "extra", "name": "Extra", "kind": "relay", "gpio": 16})
    assert any("GPIO16 is the PSRAM" in e for e in boards.check_profile(p, CHIPS))


# ── what the YAML says for the board ────────────────────────
def test_the_boards_flash_mode_is_written():
    board = PROFILES["kincony_kc868_a16v3"]
    y = render(nodespec.from_board(board, "a16", MAC))
    assert "  platformio_options:\n    board_build.flash_mode: dio\n" in y
    assert "platformio_options" not in render(t_relay())


def test_a_usb_serial_chip_gets_the_log_and_improv_on_uart0():
    p = copy.deepcopy(PROFILES["kincony_kc868_a6v3"])
    p.update(id="a6v3_ch340", usb="ch340")
    profiles = {**PROFILES, p["id"]: p}
    y = render(nodespec.from_board(p, "a6", MAC), profiles)
    assert "logger:\n  hardware_uart: UART0\n" in y
    assert "hardware_uart" not in render(nodespec.from_board(PROFILES["kincony_kc868_a6v3"], "a6", MAC))
    assert "hardware_uart" not in render(t_relay())                     # an ESP32: UART0 is its only log


def test_a_broker_away_does_not_restart_the_node():
    core = bootstrap.core_yaml("192.0.2.10")
    mqtt = core[core.index("\nmqtt:\n"):]
    assert "\n  reboot_timeout: 0s\n" in mqtt[:mqtt.index("\n\n")]


def test_a_spec_the_checks_now_refuse_says_so_in_its_build_log(tmp_path, dash):
    from fastapi.testclient import TestClient

    from app.main import create_app

    from .conftest import ADMIN, make_settings
    from .test_history import _wait
    app = create_app(make_settings(tmp_path), client=dash, start_mqtt=False)
    with TestClient(app) as c:
        spec = c.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": "boiler-room", "mac": MAC},
                      headers=ADMIN).json()["spec"]
        assert c.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN).status_code == 200
        dash.configured.append({"configuration": "boiler-room.yaml", "target_platform": "ESP32"})
        # saved before a check that refuses it now (two names of one topic): the file is still the wizard's
        spec["io"][0]["name"], spec["io"][1]["name"] = "Pump 1", "Pump_1"
        app.state.specs.save("boiler-room", spec, dash.files["boiler-room.yaml"], "admin")
        job = c.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
        lines = _wait(c, job["id"])["lines"]
        assert lines[0].startswith("WARNING: boiler-room.yaml was not written again") and \
            any("same topic" in x for x in lines[:4])
        again = c.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
        assert _wait(c, again["id"])["lines"][0].startswith("WARNING")      # every build, while it holds
