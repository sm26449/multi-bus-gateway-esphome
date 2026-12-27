"""A buzzer, comms-loss annunciation and a local frost guard on a relay
(docs/adr/0011-local-annunciation-and-frost-guard.md, docs/node-spec.md)."""
import copy
import json

import pytest
import yaml

from app import boards, mbg, nodespec

CHIPS = boards.load_chips()
PROFILES = boards.load_profiles(chips=CHIPS)
MAC = "aabbccddee02"

PLANT = {
    "version": 1, "name": "plant-a4", "friendly_name": "Plant A4 (plant room)", "board": "kincony_kc868_a4",
    "mac": MAC, "failsafe_s": 120,
    "io": [
        {"kind": "relay", "id": "pump_c1", "name": "Pump circuit 1", "gpio": 2},
        {"kind": "relay", "id": "pump_c2", "name": "Pump circuit 2", "gpio": 15},
        {"kind": "relay", "id": "pipe_heater", "name": "Pipe heater cable", "gpio": 5},
        {"kind": "relay", "id": "thermostat_out", "name": "Thermostat contact", "gpio": 4},
        {"kind": "input", "id": "input_1", "name": "Input 1 (spare)", "gpio": 36, "inverted": True, "pull": "none",
         "debounce_ms": 50},
        {"kind": "input", "id": "input_2", "name": "Input 2 (spare)", "gpio": 39, "inverted": True, "pull": "none",
         "debounce_ms": 50},
        {"kind": "adc", "id": "p_water", "name": "Water pressure", "gpio": 34, "attenuation": "12db",
         "multiply": 0.625, "offset": -2.5, "unit": "bar", "decimals": 2, "update_s": 10},
        {"kind": "onewire", "id": "ow_1", "name": "1-Wire bus", "gpio": 13, "update_s": 30, "sensors": []},
    ],
}


def plant(buzzer=True, guard=True, sensor_address=""):
    spec = copy.deepcopy(PLANT)
    if buzzer:
        spec["io"].append({"kind": "buzzer", "id": "buzzer", "name": "Buzzer", "gpio": 18,
                           "mute_input": "input_1", "comms_loss_s": 600})
    if guard:
        spec["io"][7]["sensors"].append({"id": "t_pipe", "name": "Pipe end", "address": sensor_address})
        spec["io"][2]["guard"] = {"sensor": "t_pipe", "on_below": 3.0, "off_above": 6.0}
    return spec


def check(spec):
    return nodespec.check(spec, PROFILES, CHIPS)


def render(spec):
    errs, _ = check(spec)
    assert errs == [], errs
    y = nodespec.render(spec, PROFILES, "192.0.2.10", 1883, "http://192.0.2.10:8091")
    assert nodespec.ids_twice(y) == []
    return y


def loaded(text):
    class L(yaml.SafeLoader):
        pass
    L.add_multi_constructor("!", lambda loader, suffix, node: None)
    return yaml.load(text, Loader=L)


# ── what stays as it was ─────────────────────────────────────────────────────
def test_a_spec_without_buzzer_or_guard_renders_as_before():
    y = render(plant(buzzer=False, guard=False))
    for absent in ("\nselect:", "mbg_bz_", "mbg_guarding", "\ninterval:", "\nbutton:", "\nglobals:"):
        assert absent not in y, absent


def test_the_same_spec_gives_the_same_bytes():
    assert render(plant()) == render(plant())


# ── the buzzer ───────────────────────────────────────────────────────────────
def test_the_buzzer_renders_a_pattern_select_a_mute_button_and_a_muted_state():
    doc = loaded(render(plant()))
    out = next(o for o in doc["output"] if o["id"] == "buzzer_out")
    assert out["platform"] == "gpio"
    sel = doc["select"][0]
    assert sel["id"] == "buzzer" and sel["name"] == "Buzzer"
    assert sel["options"] == ["off", "warning", "critical"]
    assert sel["initial_option"] == "off" and sel["restore_value"] is False and sel["optimistic"] is True
    assert {"button": doc["button"][0]["id"]} == {"button": "buzzer_mute"}
    muted = next(b for b in doc["binary_sensor"] if b["id"] == "buzzer_muted")
    assert muted["name"] == "Buzzer muted"
    # the mute input presses the mute button, and keeps publishing its own state
    inp = next(b for b in doc["binary_sensor"] if b["id"] == "input_1")
    assert inp["on_press"] == [{"button.press": "buzzer_mute"}]
    assert any(i["interval"] == "50ms" for i in doc["interval"])


def test_the_pattern_player_plays_mbgs_pattern_and_the_comms_loss_warning():
    y = render(plant())
    player = y[y.index("interval:"):]
    assert "mqtt::global_mqtt_client->is_connected()" in player
    assert "600000" in player                                       # comms_loss_s, in ms
    assert "id(buzzer_out).turn_on();" in player and "id(buzzer_out).turn_off();" in player
    # a reboot never leaves it sounding: boots off, nothing restored
    assert "restore_value: true" not in y[y.index("select:"):y.index("select:") + 400]


def test_comms_loss_off_leaves_only_mbgs_pattern():
    spec = plant()
    spec["io"][-1]["comms_loss_s"] = 0
    y = render(spec)
    assert "is_connected()" not in y[y.index("interval:"):]


def test_a_passive_buzzer_gets_a_tone():
    spec = plant()
    spec["io"][-1]["tone_hz"] = 2700
    doc = loaded(render(spec))
    out = next(o for o in doc["output"] if o["id"] == "buzzer_out")
    assert out["platform"] == "ledc" and out["frequency"] == "2700Hz"
    assert "id(buzzer_out).set_level(0.5);" in render(spec)


def test_a_new_kc868_a4_spec_has_its_buzzer():
    spec = nodespec.from_board(PROFILES["kincony_kc868_a4"], "a4", MAC)
    bz = [x for x in spec["io"] if x["kind"] == "buzzer"]
    assert bz == [{"kind": "buzzer", "id": "buzzer", "name": "Buzzer", "gpio": 18}]
    assert "buzzer" not in {f["kind"] for f in nodespec.not_yet(PROFILES["kincony_kc868_a4"])}
    render(spec)


@pytest.mark.parametrize("change, error", [
    (lambda s: s["io"].append({"kind": "buzzer", "id": "bz2", "name": "Buzzer 2", "gpio": 39}), "one buzzer per node"),
    (lambda s: s["io"][-1].update(gpio=21), "is the board's 433 MHz transmitter (rf_tx), not a buzzer"),
    (lambda s: s["io"][-1].update(mute_input="nope"), "mute_input: 'nope' is not an input of this node"),
    (lambda s: s["io"][-1].update(mute_input="pump_c1"), "mute_input: 'pump_c1' is not an input of this node"),
    (lambda s: s["io"][-1].update(comms_loss_s=30), "comms_loss_s: 0 (off) or 60–86400"),
    (lambda s: s["io"][-1].update(comms_loss_s="600"), "comms_loss_s: 0 (off) or 60–86400"),
    (lambda s: s["io"][-1].update(tone_hz=50000), "tone_hz: 0 (an active buzzer) or 100–20000"),
])
def test_buzzer_mistakes_are_refused_in_words(change, error):
    spec = plant()
    change(spec)
    errs, _ = check(spec)
    assert any(error in e for e in errs), errs


def test_a_buzzer_on_a_free_output_pin():
    spec = nodespec.from_board(PROFILES["lilygo_t_relay_esp32"], "boiler", MAC)
    spec["io"].append({"kind": "buzzer", "id": "beeper", "name": "Beeper", "gpio": 26})
    render(spec)
    spec["io"][-1]["gpio"] = 34                                     # input only
    errs, _ = check(spec)
    assert any("GPIO34 cannot be an output pin" in e for e in errs), errs


def test_the_buzzer_in_mbg():
    tpl, _ = mbg.make_template(plant(), PROFILES)
    regs = {r["name"]: r for r in tpl["device_template"]["registers"]}
    assert regs["buzzer"]["topic"] == "~/select/buzzer/state"
    assert regs["buzzer"]["enum"] == {"0": "off", "1": "warning", "2": "critical"}
    assert regs["buzzer"]["category"] == "outputs"
    assert regs["buzzer_muted"]["topic"] == "~/binary_sensor/buzzer_muted/state"
    assert not any("button" in r["topic"] for r in regs.values())   # a button has no state


def test_every_buzzer_entity_listed_is_in_the_configuration():
    spec = plant(sensor_address="0x1100000000000128")
    doc = loaded(render(spec))
    named = {(sec, x.get("name")) for sec in ("switch", "binary_sensor", "sensor", "number", "select")
             for x in doc.get(sec) or [] if isinstance(x, dict) and x.get("name")}
    assert {(e["component"], e["name"]) for e in nodespec.entities(spec, PROFILES)} == named
    assert nodespec.buttons(spec) == [{"component": "button", "object_id": "buzzer_mute", "id": "buzzer_mute",
                                       "name": "Buzzer mute"}]


# ── the frost guard ──────────────────────────────────────────────────────────
def _failsafe(y):
    return y[y.index("  - id: mbg_failsafe"):]


def test_the_guarded_relay_is_exempt_from_the_failsafe_and_driven_by_its_sensor():
    y = render(plant(sensor_address="0x1100000000000128"))
    fs = _failsafe(y)
    fs = fs[:fs.index("\n  - id:", 5)] if "\n  - id:" in fs[5:] else fs
    for r in ("pump_c1", "pump_c2", "thermostat"):
        assert f"switch.turn_off: {r}" in fs, r
    assert "switch.turn_off: pipe_heater" not in fs
    assert "float t = id(t_pipe).state;" in fs
    assert "if (std::isnan(t) || t < 3.0f) id(pipe_heater).turn_on();" in fs
    assert "else if (t > 6.0f) id(pipe_heater).turn_off();" in fs
    assert "id(mbg_guarding) = true;" in fs


def test_when_mqtt_returns_the_guarded_relay_goes_off_and_mbg_decides_again():
    doc = loaded(render(plant(sensor_address="0x1100000000000128")))
    on_connect = doc["mqtt"]["on_connect"]
    assert {"script.stop": "mbg_failsafe"} in on_connect
    hand_back = next(a for a in on_connect if "if" in a)["if"]
    assert hand_back["condition"] == {"lambda": "return id(mbg_guarding);"}
    assert {"switch.turn_off": "pipe_heater"} in hand_back["then"]


def test_a_placeholder_sensor_is_not_rendered_and_the_guard_fails_toward_frost_protection():
    spec = plant()
    y = render(spec)
    assert not any(x.get("id") == "t_pipe" for x in loaded(y).get("sensor") or [])
    assert "float t = NAN;" in _failsafe(y)
    _, warns = check(spec)
    assert any("Pipe heater cable" in w and "t_pipe" in w and "ON" in w for w in warns), warns
    assert not any(e["id"] == "t_pipe" for e in nodespec.entities(spec, PROFILES))


def test_the_guard_warns_that_a_missing_sensor_means_on():
    _, warns = check(plant(sensor_address="0x1100000000000128"))
    assert any("frost guard" in w and "missing or unreadable" in w and "ON" in w for w in warns), warns


@pytest.mark.parametrize("change, error", [
    (lambda s: s["io"][2]["guard"].update(sensor="nope"), "guard: 'nope' is not a 1-Wire sensor of this node"),
    (lambda s: s["io"][2]["guard"].update(on_below=6.0), "guard: on_below must be below off_above"),
    (lambda s: s["io"][2]["guard"].update(on_below=-80), "guard: on_below and off_above"),
    (lambda s: s["io"][2]["guard"].update(off_above="6"), "guard: on_below and off_above"),
    (lambda s: s["io"][4].update(guard={"sensor": "t_pipe", "on_below": 3, "off_above": 6}),
     "a guard is for a relay or an output"),
    (lambda s: s.update(failsafe_s=0), "guard: it takes over when the fail-safe does: set failsafe_s"),
    (lambda s: s["io"][2].update(guard="t_pipe"), "guard: {sensor, on_below, off_above}"),
])
def test_guard_mistakes_are_refused_in_words(change, error):
    spec = plant()
    change(spec)
    errs, _ = check(spec)
    assert any(error in e for e in errs), errs


def test_a_sensor_address_still_has_to_be_an_address():
    spec = plant(sensor_address="0x12")
    errs, _ = check(spec)
    assert any("address like 0x1100000000000128" in e for e in errs), errs


def test_the_plant_a4_spec_saved_in_the_service_still_checks():
    spec = copy.deepcopy(PLANT)
    errs, _ = check(spec)
    assert errs == []
    assert nodespec.spec_hash(spec) == nodespec.spec_hash(json.loads(json.dumps(spec)))
