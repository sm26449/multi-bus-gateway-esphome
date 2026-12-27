import copy
import json
from pathlib import Path

import pytest

from app import boards, nodespec

CHIPS = boards.load_chips()
PROFILES = boards.load_profiles(chips=CHIPS)
MAC = "aabbccddee01"


def t_relay(**kw):
    spec = nodespec.from_board(PROFILES["lilygo_t_relay_esp32"], "boiler-room", MAC)
    spec.update(kw)
    return spec


def render(spec):
    errs, _w = nodespec.check(spec, PROFILES, CHIPS)
    assert errs == [], errs
    return nodespec.render(spec, PROFILES, "192.0.2.10", 1883, "http://192.0.2.10:8091")


def test_a_new_t_relay_spec_has_its_fixed_io():
    spec = t_relay()
    assert [(x["kind"], x["gpio"]) for x in spec["io"]] == [
        ("relay", 21), ("relay", 19), ("relay", 18), ("relay", 5), ("status_led", 25)]
    assert spec["io"][-1]["inverted"] is True


def test_the_t_relay_renders_to_what_esphome_expects():
    y = render(t_relay())
    assert y.startswith("# multi-bus-gateway-esphome — node (LilyGO T-Relay ESP32 (4 relays))\n")
    for must in ("  name: boiler-room\n", "packages:\n  mbg: !include .mbg-core.yaml\n",
                 "esp32:\n  board: esp32dev\n  framework:\n    type: esp-idf\n",
                 "  topic_prefix: mbg/nodes/aabbccddee01\n",
                 "    topic: mbg/nodes/aabbccddee01/status\n    payload: online\n",
                 "status_led:\n  pin:\n    number: GPIO25\n    inverted: true\n",
                 "  - platform: gpio\n    id: relay_4\n    name: \"Relay 4\"\n    pin: GPIO5\n    restore_mode: ALWAYS_OFF\n",
                 "  mbg_firmware: configured\n", "      - delay: 60s\n", "            - switch.turn_off: relay_1\n"):
        assert must in y, must
    assert "name_add_mac_suffix" not in y                     # a configured node keeps its name literally


def test_rendering_is_deterministic_and_the_hash_follows_the_spec():
    a, b = render(t_relay()), render(t_relay())
    assert a == b
    c = render(t_relay(friendly_name="Boiler room"))
    assert nodespec.bootstrap.content_hash(a) != nodespec.bootstrap.content_hash(c)


def test_every_kind_renders():
    spec = t_relay()
    spec["io"][0]["interlock"] = "pumps"
    spec["io"][1]["interlock"] = "pumps"
    spec["io"] += [
        {"kind": "input", "id": "door", "name": "Door", "gpio": 4, "pull": "up", "inverted": True, "debounce_ms": 50},
        {"kind": "onewire", "id": "bus_1", "name": "Bus 1", "gpio": 13, "update_s": 30,
         "sensors": [{"id": "t_flow", "name": "Flow", "address": "0x1C00000000000128"}]},
        {"kind": "adc", "id": "pressure", "name": "Pressure", "gpio": 34, "multiply": 2, "offset": -0.5,
         "unit": "bar", "decimals": 2},
        {"kind": "pulse", "id": "flow_meter", "name": "Flow meter", "gpio": 27, "multiply": 0.002222, "unit": "l/min"},
        {"kind": "pwm", "id": "fan_speed", "name": "Fan", "gpio": 26, "frequency_hz": 1000},
    ]
    y = render(spec)
    for must in ("    interlock: [relay_1, relay_2]\n", "      mode:\n        input: true\n        pullup: true\n",
                 "      - delayed_on_off: 50ms\n", "one_wire:\n  - platform: gpio\n    id: bus_1\n    pin: GPIO13\n",
                 "    address: 0x1c00000000000128\n", "    attenuation: 12db\n", "      - multiply: 2\n",
                 "      - offset: -0.5\n", "    unit_of_measurement: bar\n", "  - platform: pulse_counter\n",
                 "  - platform: ledc\n    id: fan_speed_out\n", "          level: !lambda 'return x / 100.0;'\n",
                 "            - number.set:\n                id: fan_speed\n                value: 0\n"):
        assert must in y, must


@pytest.mark.parametrize("change,want", [
    (lambda s: s.update(name="Boiler Room"), "name:"),
    (lambda s: s.update(mac="zz"), "mac:"),
    (lambda s: s.update(board="nope"), "board: unknown"),
    (lambda s: s.update(failsafe_s=3), "failsafe_s"),
    (lambda s: s["io"].append({"kind": "relay", "id": "r5", "name": "R5", "gpio": 34}), "cannot be an output"),
    (lambda s: s["io"].append({"kind": "relay", "id": "r5", "name": "R5", "gpio": 16}), "reserved"),
    (lambda s: s["io"].append({"kind": "relay", "id": "r5", "name": "R5", "gpio": 6}), "not usable"),
    (lambda s: (s["io"].pop(0), s["io"].append({"kind": "input", "id": "x", "name": "X", "gpio": 21})),
     "is the board's Relay 1"),
    (lambda s: s["io"].append({"kind": "input", "id": "x", "name": "X", "gpio": 21}), "already Relay 1"),
    (lambda s: s["io"].append({"kind": "adc", "id": "a", "name": "A", "gpio": 22}), "has no ADC"),
    (lambda s: s["io"].append({"kind": "input", "id": "a", "name": "A", "gpio": 34, "pull": "up"}),
     "no internal pull"),
    (lambda s: s["io"].append({"kind": "input", "id": "relay_1", "name": "A", "gpio": 4}), "used twice"),
    (lambda s: s["io"].append({"kind": "input", "id": "a", "name": "Relay 1", "gpio": 4}), "used twice"),
    (lambda s: s["io"].append({"kind": "input", "id": "mbg_x", "name": "A", "gpio": 4}), "not mbg_"),
    (lambda s: s["io"].append({"kind": "onewire", "id": "b", "name": "B", "gpio": 13,
                               "sensors": [{"id": "t", "name": "T", "address": "28ff"}]}), "address like"),
    (lambda s: s["io"][4].update(inverted=False), "active-low"),
    (lambda s: s["io"].append({"kind": "servo", "id": "s", "name": "S", "gpio": 4}), "kind must be"),
])
def test_what_cannot_work_is_refused_in_words(change, want):
    spec = copy.deepcopy(t_relay())
    change(spec)
    errs, _ = nodespec.check(spec, PROFILES, CHIPS)
    assert any(want in e for e in errs), errs


def test_warnings_explain_without_blocking():
    spec = t_relay()
    spec["io"].append({"kind": "input", "id": "boot_trap", "name": "Trap", "gpio": 12, "pull": "none"})
    errs, warns = nodespec.check(spec, PROFILES, CHIPS)
    assert errs == []
    assert any("Trap on GPIO12" in w and "strapping" in w for w in warns)
    assert any("Relay 4 on GPIO5" in w for w in warns)


def test_esp8266_adc_is_a0():
    spec = nodespec.from_board(PROFILES["generic_esp8266_4mb"], "tank", MAC)
    spec["io"] = [{"kind": "adc", "id": "level", "name": "Level", "gpio": "A0"},
                  {"kind": "relay", "id": "pump", "name": "Pump", "gpio": 5}]
    y = render(spec)
    assert "    pin: A0\n" in y and "attenuation" not in y and "esp8266_disable_ssl_support: true" in y
    spec["io"][0]["gpio"] = 4
    assert any("A0 only" in e for e in nodespec.check(spec, PROFILES, CHIPS)[0])


def test_no_failsafe_when_off_or_nothing_to_switch():
    assert "mbg_failsafe" not in render(t_relay(failsafe_s=0))
    spec = nodespec.from_board(PROFILES["generic_esp32"], "probe", MAC)
    spec["io"] = [{"kind": "input", "id": "door", "name": "Door", "gpio": 4}]
    assert "mbg_failsafe" not in render(spec)


def test_free_text_is_quoted_safely():
    spec = t_relay()
    spec["io"][0]["name"] = 'Pompa "C1": on/off #1'
    y = render(spec)
    assert '    name: "Pompa \\"C1\\": on/off #1"\n' in y
    assert nodespec._scalar("on") == '"on"' and nodespec._scalar("yes") == '"yes"'


def test_adc_caveats_only_where_an_adc_reads():
    _, warns = nodespec.check(t_relay(), PROFILES, CHIPS)
    assert not any("Status LED" in w and "ADC" in w for w in warns)     # GPIO25 drives an LED here
    spec = t_relay()
    spec["io"].append({"kind": "adc", "id": "a", "name": "Analog", "gpio": 26})
    _, warns = nodespec.check(spec, PROFILES, CHIPS)
    assert any(w.startswith("Analog on GPIO26") and "ADC2" in w for w in warns)


def test_a_onewire_bus_reports_what_it_finds_and_can_search_again():
    spec = t_relay()
    spec["io"].append({"kind": "onewire", "id": "bus_1", "name": "Bus 1", "gpio": 4, "sensors": []})
    y = render(spec)
    assert '  mbg_extra_commands: onewire_scan\n' in y                    # announced, not refused by the core
    assert "    - script.execute: mbg_onewire_report\n" in y               # on connect
    assert "      topic: mbg/nodes/aabbccddee01/onewire/bus_1/state\n" in y
    assert "id(bus_1)->get_devices()" in y and "case 0x28: d[\"family\"] = \"DS18B20\"" in y
    assert "    - topic: mbg/nodes/aabbccddee01/cmd\n" in y and "id(bus_1)->search();" in y
    assert "status\"] = \"done\"" in y


def test_no_extra_commands_without_a_bus():
    y = render(t_relay())
    assert '  mbg_extra_commands: ""\n' in y and "mbg_onewire_report" not in y and "on_json_message" not in y


def test_the_core_knows_extra_commands():
    from app import bootstrap
    core = bootstrap.core_yaml("10.0.0.1")
    assert 'std::string extra = "${mbg_extra_commands}";' in core
    assert 'std::string extra = ",${mbg_extra_commands},";' in core
    assert '  mbg_extra_commands: ""\n' in bootstrap.bootstrap_yaml("esp32", "10.0.0.1")


def test_a_v2_board_with_expander_io_is_generated_whole():
    import json as _j
    a6 = _j.loads((boards.BOARDS_DIR.parent / "tests" / "fixtures" / "kc868_a6_example.json").read_text())
    spec = nodespec.from_board(a6, "a6", MAC)
    assert len(spec["io"]) == 20 and nodespec.not_yet(a6) == []   # all of it is generated
    errs, _ = nodespec.check(dict(spec, io=[{"kind": "relay", "id": "r", "name": "R", "gpio": 21}]),
                             {**PROFILES, a6["id"]: a6}, CHIPS)
    assert errs == []                                        # a free GPIO of the A6 can still be used


# ── expanders, scaled analog, DAC, 1-Wire ports, boot-time lines ────
_ROOT = Path(__file__).resolve().parent.parent


def _profile(path):
    p = json.loads((_ROOT / path).read_text())
    assert boards.validate(p, CHIPS) == []
    return {**PROFILES, p["id"]: p}, p


def _rendered(profiles, spec):
    errs, warns = nodespec.check(spec, profiles, CHIPS)
    assert errs == [], errs
    return nodespec.render(spec, profiles, "192.0.2.10", 1883, "http://192.0.2.10:8091"), warns


def test_the_kc868_a6_prefills_everything_on_its_expanders():
    profiles, a6 = _profile("tests/fixtures/kc868_a6_example.json")
    spec = nodespec.from_board(a6, "a6", MAC)
    assert nodespec.not_yet(a6) == []
    kinds = [x["kind"] for x in spec["io"]]
    assert kinds.count("relay") == 6 and kinds.count("input") == 6 and kinds.count("adc") == 4
    assert kinds.count("dac") == 2 and kinds.count("onewire") == 2
    y, warns = _rendered(profiles, spec)
    # only the bus the IO needs, the board's strapping SCL silenced, the chip's own pin syntax
    assert "i2c:\n  - id: i2c_a\n    sda: GPIO4\n    scl:\n      number: GPIO15\n      ignore_strapping_warning: true\n" in y
    assert "pcf8574:\n  - id: pcf_out\n    i2c_id: i2c_a\n    address: 0x24\n    pcf8575: false\n" in y
    assert ("    pin:\n      pcf8574: pcf_out\n      number: 0\n      mode:\n        output: true\n"
            "      inverted: true\n    restore_mode: ALWAYS_OFF\n") in y
    assert "      pcf8574: pcf_in\n      number: 5\n      mode:\n        input: true\n      inverted: true\n" in y
    # the fail-safe turns the expander relays off and the DACs to 0
    assert "            - switch.turn_off: relay_6\n" in y
    assert "            - number.set:\n                id: da1\n                value: 0\n" in y
    # a 0–10 V DAC is set in volts
    assert "    max_value: 10\n    step: 0.1\n" in y and "return x / 10.0;" in y
    # the board's disputed facts and missing scale reach the user; "input only" does not, on an input
    assert any("A1: the board's facts are disputed" in w for w in warns)
    assert any("A1: the board gives no scale" in w for w in warns)
    assert not any("input only" in w for w in warns)


def test_every_expander_chip_renders():
    profiles, b = _profile("tests/fixtures/every_chip.json")
    spec = nodespec.from_board(b, "every-chip", MAC)
    assert nodespec.not_yet(b) == []                                   # a buzzer is generated (ADR 0011)
    spec["io"] += [{"kind": "pwm", "id": "fan_speed", "name": "Fan", "expander": "pwm_a", "pin": 3},
                   {"kind": "input", "id": "door", "name": "Door", "expander": "mcp_a", "pin": 8, "pull": "up"}]
    y, _ = _rendered(profiles, spec)
    assert "i2c_b" not in y and "pcf_unused" not in y                 # nothing the IO does not use
    assert "      sn74hc595: sr_a\n      number: 0\n    restore_mode" in y   # no mode on a shift register
    assert "    pcf8575: true\n" in y and "      mcp23xxx: mcp_a\n" in y
    assert "        input: true\n        pullup: true\n" in y
    assert "gp8403:\n  - id: dac_a\n    i2c_id: i2c_a\n    address: 0x58\n    voltage: 10V\n" in y
    assert "  - platform: gp8403\n    id: ao1_out\n    gp8403_id: dac_a\n    channel: 0\n" in y
    assert "  - platform: esp32_dac\n    id: ao2_out\n    pin: GPIO25\n" in y
    assert "  - platform: pca9685\n    id: fan_speed_out\n    pca9685_id: pwm_a\n    channel: 3\n" in y
    # the board's scale before anything the user adds, and its unit
    assert "      - calibrate_linear:\n          - 0.6 -> 4.0\n          - 3.0 -> 20.0\n" in y
    assert "      - multiply: 3.2\n    unit_of_measurement: V\n" in y
    # boot-time lines: held, internal, never in the fail-safe; a pulse on boot
    assert "    id: mbg_init_16\n    pin: GPIO16\n    internal: true\n    restore_mode: ALWAYS_ON\n" in y
    assert ("  on_boot:\n    - priority: 750\n      then:\n        - lambda: |-\n"
            "            delay(50);  // a reset pulse\n            id(mbg_init_17).toggle();\n") in y
    assert "switch.turn_off: mbg_init" not in y


@pytest.mark.parametrize("change, error", [
    ({"expander": "nope", "pin": 0}, "has no expander 'nope'"),
    ({"expander": "pcf_out", "pin": 8}, "a pcf8574 has pins 0–7"),
    ({"expander": "pcf_in", "pin": 0, "kind": "relay"}, "is the board's Input 1 (input), not a relay"),
    ({"expander": "pcf_out", "pin": 0, "inverted": False}, "is wired active-low on this board"),
    ({"expander": "pcf_out", "pin": 1}, "pcf_out pin 1 is already"),
    ({"expander": "pcf_in", "pin": 7, "kind": "input", "pull": "up"}, "has no internal pull-up"),
])
def test_expander_mistakes_are_refused_in_words(change, error):
    profiles, a6 = _profile("tests/fixtures/kc868_a6_example.json")
    spec = nodespec.from_board(a6, "a6", MAC)
    spec["io"][0].update(change)
    errs, _ = nodespec.check(spec, profiles, CHIPS)
    assert any(error in e for e in errs), errs


def test_a_chip_carries_only_its_kinds_and_a_dac_needs_a_dac_pin():
    profiles, b = _profile("tests/fixtures/every_chip.json")
    spec = nodespec.from_board(b, "every-chip", MAC)
    spec["io"] += [{"kind": "input", "id": "x1", "name": "X1", "expander": "sr_a", "pin": 5},
                   {"kind": "relay", "id": "x2", "name": "X2", "expander": "dac_a", "pin": 1},
                   {"kind": "dac", "id": "x3", "name": "X3", "gpio": 34}]
    errs, _ = nodespec.check(spec, profiles, CHIPS)
    assert any("a 74hc595 pin cannot be a input" in e for e in errs), errs
    assert any("a gp8403 pin cannot be a relay" in e for e in errs), errs
    assert any("GPIO34 has no DAC" in e for e in errs), errs


def test_the_t_relay_configuration_is_unchanged_by_step_d():
    # its YAML hash decides "update available" on a real node: same spec, same bytes
    y = render(t_relay())
    for absent in ("i2c:", "pcf8574", "priority: 750", "mbg_init_", "\nnumber:"):
        assert absent not in y


def test_the_fail_safe_covers_the_start_and_keeps_outputs_off():
    """armed only when the broker dropped, and OFF only once.
    Now armed at start too, and repeated every 5 s while the broker is gone."""
    y = render(t_relay())
    assert "  on_boot:\n    - priority: -100\n" in y and "script.execute: mbg_failsafe" in y
    fs = y[y.index("id: mbg_failsafe"):]
    assert "while:" in fs and "switch.turn_off: relay_1" in fs and "delay: 5s" in fs
    assert "on_disconnect:" in y and "script.stop: mbg_failsafe" in y
    off = render(t_relay(failsafe_s=0))
    assert "mbg_failsafe" not in off and "on_boot" not in off
    errs, _ = nodespec.check(t_relay(failsafe_s=None), PROFILES, CHIPS)
    assert any("failsafe_s" in e for e in errs)             # off is 0, said on purpose


def test_a_failed_reconnection_does_not_start_the_fail_safe_again():
    """ESPHome reports each failed attempt as a disconnection (every 5 s or more):
    a count that starts again each time never ends, and the outputs stay on."""
    y = render(t_relay())
    lost = y[y.index("  on_disconnect:"):y.index("  on_connect:")]
    assert "script.is_running: mbg_failsafe" in lost and "not:" in lost
    assert lost.index("script.is_running") < lost.index("script.execute: mbg_failsafe")


# ── the RS485 bridge (firmware/components/mbg_serial_bridge) ─────────
def _a6_with(*bridges):
    profiles, a6 = _profile("tests/fixtures/kc868_a6_example.json")
    spec = nodespec.from_board(a6, "a6", MAC)
    spec["io"] += list(bridges)
    return profiles, spec


def test_a_bridge_on_the_boards_uart_bus_renders_with_its_component():
    profiles, spec = _a6_with({"kind": "serial_bridge", "id": "rs485", "name": "RS485", "bus": "rs485"},
                              {"kind": "serial_bridge", "id": "rs232", "name": "RS232", "bus": "rs232",
                               "baud": 19200, "parity": "EVEN", "port": 4197})
    y, warns = _rendered(profiles, spec)
    assert ("external_components:\n  - source:\n      type: local\n      path: .mbg-components\n"
            "    components: [mbg_serial_bridge]\n") in y
    assert ("uart:\n  - id: rs485_uart\n    tx_pin: GPIO27\n    rx_pin: GPIO14\n    baud_rate: 9600\n"
            "    parity: NONE\n    data_bits: 8\n    stop_bits: 1\n    rx_buffer_size: 512\n") in y
    assert "  - id: rs232_uart\n    tx_pin: GPIO17\n    rx_pin: GPIO16\n    baud_rate: 19200\n    parity: EVEN\n" in y
    assert "mbg_serial_bridge:\n  - id: rs485\n    uart_id: rs485_uart\n    port: 4196\n" in y
    assert "    name: \"RS485 client\"\n    device_class: connectivity\n    lambda: 'return id(rs485).has_client();'\n" in y
    assert "switch.turn_off: rs485" not in y                                  # not part of the fail-safe
    assert nodespec.components_of(spec) == ["mbg_serial_bridge"]
    assert nodespec.components.used_in(y) == ["mbg_serial_bridge"]          # the identity reads the same from the file
    # the board's own doubt about its RS232 pins reaches the user
    assert any("RS232: the board says: the forum and the ESPHome devices page" in w for w in warns)
    assert not any("RS232: the board names no DE pin" in w for w in warns)       # RS232 does not turn around


def test_a_bridge_owns_the_line_for_the_answer_time_it_is_given():
    profiles, spec = _a6_with({"kind": "serial_bridge", "id": "rs485", "name": "RS485", "bus": "rs485",
                               "answer_ms": 1500})
    y, _ = _rendered(profiles, spec)
    assert "    port: 4196\n    client_timeout: 1500ms\n" in y
    spec["io"][-1]["answer_ms"] = 50
    errs, _ = nodespec.check(spec, profiles, boards.load_chips())
    assert any("answer_ms 100–10000" in e for e in errs)
    del spec["io"][-1]["answer_ms"]                              # unset: the component's own (3 s)
    assert "client_timeout" not in _rendered(profiles, spec)[0]


def test_a_bridge_on_its_own_pins_with_a_de_pin():
    spec = t_relay(io=[{"kind": "serial_bridge", "id": "bus", "name": "Bus", "tx": 22, "rx": 23,
                        "flow_control": 4, "baud": 4800, "data_bits": 8, "stop_bits": 2}])
    y = render(spec)
    assert ("  - id: bus_uart\n    tx_pin: GPIO22\n    rx_pin: GPIO23\n    flow_control_pin: GPIO4\n"
            "    baud_rate: 4800\n") in y and "    stop_bits: 2\n" in y
    bad = t_relay(io=[{"kind": "serial_bridge", "id": "bus", "name": "Bus", "tx": 36, "rx": 23}])
    assert any("tx GPIO36 cannot be an output" in e for e in nodespec.check(bad, PROFILES, CHIPS)[0])


@pytest.mark.parametrize("bridges, error", [
    ([{"bus": "nope"}], "'nope' is not a UART bus of this board"),
    ([{"bus": "rs485"}, {"bus": "rs485", "port": 4197}], "bus rs485 is already"),
    ([{"bus": "rs485"}, {"bus": "rs232", "port": 4196}], "port 4196 is already"),
    ([{"bus": "rs485"}, {"bus": "rs232", "port": 4197}, {"tx": 21, "rx": 22, "port": 4198}], "has 2 UART(s)"),
    ([{"bus": "rs485", "port": 3232}], "port 3232 is OTA's"),
    ([{"bus": "rs485", "port": 80}], "port 1024–65535"),
    ([{"bus": "rs485", "baud": 7}], "baud is one of"),
    ([{"bus": "rs485", "parity": "MARK"}], "parity is NONE, EVEN or ODD"),
    ([{"tx": 36, "rx": 22}], "tx GPIO36 is already A1"),
    ([{"tx": 4, "rx": 32}], "tx GPIO4 is reserved (I2C bus i2c_a (SDA))"),
    ([{"tx": 23, "rx": 32}], "rx GPIO32 is already 1-Wire 1"),
    ([{"rx": 22}], "a tx pin (or a UART bus of the board)"),
])
def test_bridge_mistakes_are_refused_in_words(bridges, error):
    profiles, spec = _a6_with(*[{"kind": "serial_bridge", "id": f"b{i}", "name": f"B{i}", **b}
                                for i, b in enumerate(bridges)])
    errs, _ = nodespec.check(spec, profiles, CHIPS)
    assert any(error in e for e in errs), errs


def test_no_bridge_on_an_esp8266_and_one_on_a_c3():
    for board, ok in (("generic_esp8266_4mb", False), ("generic_esp32c3", True)):
        spec = nodespec.from_board(PROFILES[board], "n", MAC)
        spec["io"] = [{"kind": "serial_bridge", "id": "b", "name": "B", "tx": 4, "rx": 5}]
        errs, _ = nodespec.check(spec, PROFILES, CHIPS)
        assert (errs == []) == ok, errs
    spec["io"].append({"kind": "serial_bridge", "id": "c", "name": "C", "tx": 6, "rx": 7, "port": 4197})
    assert any("has 1 UART(s)" in e for e in nodespec.check(spec, PROFILES, CHIPS)[0])


def test_board_buses_in_an_exclusive_group_are_one_at_a_time():
    profiles, a6 = _profile("tests/fixtures/kc868_a6_example.json")
    for b in a6["buses"]:
        if b["type"] == "uart":
            b["exclusive_group"] = "shared_socket"
    spec = nodespec.from_board(a6, "a6", MAC)
    spec["io"] += [{"kind": "serial_bridge", "id": "x", "name": "X", "bus": "rs485"},
                   {"kind": "serial_bridge", "id": "y", "name": "Y", "bus": "rs232", "port": 4197}]
    errs, _ = nodespec.check(spec, {**profiles, a6["id"]: a6}, CHIPS)
    assert any("shares 'shared_socket' with X's" in e for e in errs), errs


# ── CAN, decoded signals, MQTT on both buses ─────────────────────────
def _can485(*io):
    profiles, b = _profile("tests/fixtures/t_can485_example.json")
    spec = nodespec.from_board(b, "can485", MAC)
    spec["io"] = list(io)
    return profiles, spec


_SIGNALS = [{"id": "v", "name": "Voltage", "can_id": "0x356", "byte": 0, "length": 2, "scale": 0.01, "unit": "V"},
            {"id": "i", "name": "Current", "can_id": "0x356", "byte": 2, "length": 2, "signed": True, "scale": 0.1},
            {"id": "soc", "name": "SOC", "can_id": 0x355, "order": "big", "throttle_s": 0},
            {"id": "hv", "name": "High voltage", "can_id": "0x359", "bit": 1},
            {"id": "ext", "name": "Ext", "can_id": "0x18FF50E5", "ext": True, "byte": 4, "length": 4}]


def test_a_listen_only_can_bus_with_decoded_signals():
    profiles, spec = _can485({"kind": "can", "id": "bms", "name": "BMS", "bus": "can", "signals": _SIGNALS})
    y, warns = _rendered(profiles, spec)
    assert ("canbus:\n  - platform: esp32_can\n    id: bms\n    tx_pin: GPIO27\n    rx_pin: GPIO26\n    can_id: 0\n"
            "    bit_rate: 500KBPS\n    mode: LISTENONLY\n") in y
    assert "      - can_id: 0x356\n        then:\n          - lambda: |-\n" in y
    assert "uint64_t r = ((uint64_t) x[1] << 8) | ((uint64_t) x[0] << 0); id(v).publish_state((double) r * 0.01);" in y
    assert "id(i).publish_state((double) ((int64_t) (r << 48) >> 48) * 0.1);" in y
    assert "uint64_t r = ((uint64_t) x[0] << 8) | ((uint64_t) x[1] << 0); id(soc)" in y       # big endian
    assert "if (x.size() > 0) id(hv).publish_state((x[0] >> 1) & 1);" in y
    assert "      - can_id: 0x18FF50E5\n        use_extended_id: true\n" in y
    assert "    update_interval: never\n    filters:\n      - throttle: 1s\n" in y
    # a bit is throttled too, without losing its last state
    assert "  - platform: template\n    id: hv\n    name: \"High voltage\"\n    filters:\n      - settle: 1s\n" in y
    assert "    id: soc\n    name: SOC\n    update_interval: never\n\n" in y or \
        "    id: soc\n    name: SOC\n    update_interval: never\n  -" in y                     # throttle 0: none
    assert "mbg_can_bridge:\n  - id: bms_bridge\n    canbus_id: bms\n    port: 4296\n    allow_tx: false\n" in y
    assert "/can/bms/command" not in y                                                       # no MQTT sending
    assert nodespec.components_of(spec) == ["mbg_can_bridge"]
    assert any("listen-only" in w for w in warns)


def test_a_can_bus_that_sends_from_mqtt_and_an_rs485_with_mqtt():
    profiles, spec = _can485(
        {"kind": "can", "id": "bms", "name": "BMS", "bus": "can", "allow_tx": True, "tx_ids": ["0x351", 0x35E],
         "mqtt_send": True, "tcp": False},
        {"kind": "serial_bridge", "id": "rs485", "name": "RS485", "bus": "rs485", "mqtt": "read"})
    y, warns = _rendered(profiles, spec)
    assert "    mode: NORMAL\n" in y
    assert ("  - id: bms_bridge\n    canbus_id: bms\n    port: 0\n    allow_tx: true\n    tx_ids: [0x351, 0x35E]\n"
            "    on_result:\n      - mqtt.publish:\n          topic: mbg/nodes/aabbccddee01/can/bms/state\n") in y
    assert ("    - topic: mbg/nodes/aabbccddee01/can/bms/command\n      then:\n"
            "        - lambda: 'id(bms_bridge).command(x);'\n") in y
    assert "    transactions: READ\n    on_reply:\n      - mqtt.publish:\n          topic: mbg/nodes/aabbccddee01/serial/rs485/state\n" in y
    assert "BMS client" not in y                                       # no TCP port, no client sensor
    assert nodespec.components_of(spec) == ["mbg_can_bridge", "mbg_serial_bridge"]
    assert any("may transmit on this bus (only 0x351, 0x35E)" in w for w in warns)


def test_an_mcp2515_brings_its_spi_bus():
    profiles, b = _profile("tests/fixtures/every_chip.json")
    spec = nodespec.from_board(b, "every-chip", MAC)
    spec["io"].append({"kind": "can", "id": "can2", "name": "CAN2", "bus": "can_b", "bit_rate": "250KBPS"})
    y, _ = _rendered(profiles, spec)
    assert "spi:\n  - id: spi_a\n    clk_pin: GPIO18\n    mosi_pin: GPIO23\n    miso_pin: GPIO19\n" in y
    assert ("  - platform: mcp2515\n    id: can2\n    spi_id: spi_a\n    cs_pin:\n      number: GPIO5\n"
            "      ignore_strapping_warning: true\n    clock: 16MHZ\n    setup_priority: 700\n    can_id: 0\n"
            "    bit_rate: 250KBPS\n") in y                      # after the board's reset pulse (on_boot 750)


@pytest.mark.parametrize("can, error", [
    ({"bus": "rs485"}, "'rs485' is not a CAN bus of this board"),
    ({"bus": "can", "bit_rate": "300KBPS"}, "bit_rate is one of"),
    ({"bus": "can", "mqtt_send": True}, "sending from MQTT needs allow_tx"),
    ({"bus": "can", "allow_tx": True, "tx_ids": ["nope"]}, "tx_ids are CAN ids"),
    ({"bus": "can", "tcp": False}, "nothing would use this bus"),
    ({"bus": "can", "port": 4196, "_rs485": True}, "port 4196 is already RS485"),
    ({"bus": "can", "signals": [{"id": "a", "name": "A", "can_id": "0x800"}]}, "can_id: 11 bits"),
    ({"bus": "can", "signals": [{"id": "a", "name": "A", "can_id": 1, "byte": 6, "length": 4}]}, "within the frame's 8"),
    ({"bus": "can", "signals": [{"id": "a", "name": "A", "can_id": 1, "bit": 9}]}, "bit 0–7"),
    ({"bus": "can", "signals": [{"id": "a", "name": "A", "can_id": 1, "order": "middle"}]}, "order is little or big"),
    ({"bus": "can", "signals": [{"id": "rs485", "name": "A", "can_id": 1}], "_rs485": True}, "id 'rs485' is used twice"),
    ({"bus": "can", "signals": [{"id": "a", "name": "RS485", "can_id": 1}], "_rs485": True}, "the name 'RS485' is used twice"),
])
def test_can_mistakes_are_refused_in_words(can, error):
    io = [{"kind": "can", "id": "bms", "name": "BMS", **{k: v for k, v in can.items() if not k.startswith("_")}}]
    if can.get("_rs485"):
        io.insert(0, {"kind": "serial_bridge", "id": "rs485", "name": "RS485", "bus": "rs485"})
    profiles, spec = _can485(*io)
    errs, _ = nodespec.check(spec, profiles, CHIPS)
    assert any(error in e for e in errs), errs


def test_one_twai_per_chip_and_no_can_on_an_esp8266():
    spec = t_relay(io=[{"kind": "can", "id": "a", "name": "A", "tx": 22, "rx": 23},
                       {"kind": "can", "id": "b", "name": "B", "tx": 4, "rx": 13, "port": 4297}])
    errs, warns = nodespec.check(spec, PROFILES, CHIPS)
    assert any("one CAN controller (TWAI), already A" in e for e in errs), errs
    assert any("needs a transceiver" in w for w in warns)
    spec = nodespec.from_board(PROFILES["generic_esp8266_4mb"], "n", MAC)
    spec["io"] = [{"kind": "can", "id": "a", "name": "A", "tx": 4, "rx": 5}]
    assert any("no CAN controller" in e for e in nodespec.check(spec, PROFILES, CHIPS)[0])


def test_serial_bridge_mqtt_options_are_checked():
    profiles, spec = _can485({"kind": "serial_bridge", "id": "r", "name": "R", "bus": "rs485", "tcp": False})
    assert any("neither a TCP port nor MQTT" in e for e in nodespec.check(spec, profiles, CHIPS)[0])
    spec["io"][0]["mqtt"] = "everything"
    assert any("mqtt is none, read or read_write" in e for e in nodespec.check(spec, profiles, CHIPS)[0])
    spec["io"][0]["mqtt"] = "read_write"
    errs, warns = nodespec.check(spec, profiles, CHIPS)
    assert errs == [] and any("MQTT may write to the bus" in w for w in warns)



def test_an_id_that_is_an_esphome_integration_is_refused():
    spec = t_relay()
    spec["io"].append({"kind": "input", "id": "uart", "name": "UART", "gpio": 4})
    errs, _ = nodespec.check(spec, PROFILES, CHIPS)
    assert any("'uart' is the name of an ESPHome integration" in e for e in errs), errs
    b = boards.clean(PROFILES["lilygo_t_2can"])
    b["buses"][1]["id"] = "spi"
    assert any("'spi' is the name of an ESPHome integration" in e for e in boards.check_profile(b, CHIPS))


def test_profile_and_spec_values_can_never_add_yaml():
    """a multi-line board name, an Ethernet key, a CAN clock
    or an init line's reason could carry new YAML (or a !include) into the file."""
    import pytest as _pytest
    profiles, b = _profile("tests/fixtures/t_can485_example.json")
    bad = dict(b, name="x)\nexternal_components:\n  - source: github://evil/x\n#")
    spec = nodespec.from_board(bad, "inj", MAC)
    spec["io"] = []
    y = nodespec.render(spec, {**profiles, b["id"]: bad}, "10.0.0.1", 1883, "http://10.0.0.1:8091")
    assert "\nexternal_components" not in y
    with _pytest.raises(ValueError):
        nodespec.dump({"ethernet": {"type: W5500\nexternal_components": 1}})
    with _pytest.raises(ValueError):
        nodespec._tok("!include secrets.yaml")
    with _pytest.raises(ValueError):
        nodespec._tok("8MHZ\nexternal_components:")
    assert nodespec._tok("8MHZ") == "8MHZ" and nodespec._tok("0x28aa00") == "0x28aa00"
    assert nodespec.one_line("reset\n}\nevil();") == "reset } evil();"


def test_an_active_low_terminal_stays_active_low_when_the_spec_says_nothing():
    """the check inherited the board's polarity, the YAML did
    not: OFF on an active-low relay would have energised it."""
    profiles, b = _profile("tests/fixtures/kc868_a6_example.json")
    low = next(f for f in b["fixed"] if f.get("inverted") and f["kind"] in ("relay", "output"))
    spec = nodespec.from_board(b, "pol", MAC)
    io = next(x for x in spec["io"] if x["id"] == low["id"])
    io.pop("inverted", None)                           # as an API client or an older spec might send it
    y, _w = _rendered(profiles, spec)
    block = y[y.index(f"id: {low['id']}"):]
    block = block[:block.index("restore_mode")]
    assert "inverted: true" in block, block
