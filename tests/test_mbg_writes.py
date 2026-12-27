"""MBG writes to a node (docs/adr/0012-mbg-writes-to-a-node.md,
docs/mbg-integration.md §2). The template says where MBG publishes each
output's ESPHome command and has a command per output, verified by the
entity's state; inputs, sensors and diagnostics are never written."""
import copy
import hashlib
import json

import pytest

from app import mbg, nodespec
from tests.test_annunciation import plant
from tests.test_mbg import PROFILES, _specs, _t_relay

WRITE_KEYS = {"write_topic", "write_payload", "writable", "write_min", "write_max", "write_allowed"}


def _tpl(spec):
    return mbg.make_template(spec, PROFILES)[0]["device_template"]


def _rows(t):
    return {r["name"]: r for r in t["registers"]}


def test_a_relay_takes_esphomes_switch_command_and_is_verified_by_its_state():
    t = _tpl(_t_relay())
    r = _rows(t)["relay_1"]
    assert r["address"] == 1 and r["topic"] == "~/switch/relay_1/state"      # its address and reading unchanged
    assert r["write_topic"] == "~/switch/relay_1/command"
    assert r["write_payload"] == "${label}" and r["enum"] == {"0": "OFF", "1": "ON"}    # publishes OFF / ON
    assert r["writable"] is True and r["write_allowed"] == [0, 1]
    assert t["commands"]["relay_1"] == {
        "label": "Relay 1", "params": {"value": {"label": "Relay 1", "required": True, "min": 0, "max": 1}},
        "writes": [{"register": "relay_1", "value": "${value}"}], "settle_s": mbg.SETTLE_S,
        "verify": [{"read": "relay_1", "expect": "${value}"}], "confirm": True, "on": "${value} == 1"}
    assert set(t["commands"]) == {f"relay_{i}" for i in range(1, 5)}


def test_a_command_is_named_like_its_register_a_meaning_included():
    spec = _t_relay()
    spec["io"][0]["meaning"] = "pump_c1"
    t = _tpl(spec)
    assert t["commands"]["pump_c1"]["writes"] == [{"register": "pump_c1", "value": "${value}"}]
    assert _rows(t)["pump_c1"]["write_topic"] == "~/switch/relay_1/command"      # the topic stays the entity's


def test_the_plant_a4_buzzer_pattern_and_mute():
    t = _tpl(plant())
    assert set(t["commands"]) == {"pump_c1", "pump_c2", "pipe_heater", "thermostat_out", "buzzer", "buzzer_muted"}
    rows = _rows(t)
    bz = rows["buzzer"]
    assert bz["write_topic"] == "~/select/buzzer/command" and bz["write_payload"] == "${label}"
    assert bz["write_allowed"] == [0, 1, 2]                    # off / warning / critical
    assert t["commands"]["buzzer"]["params"]["value"] == {"label": "Buzzer", "required": True, "min": 0, "max": 2}
    assert t["commands"]["buzzer"]["verify"] == [{"read": "buzzer", "expect": "${value}"}]
    assert "on" not in t["commands"]["buzzer"]
    muted = rows["buzzer_muted"]
    assert muted["topic"] == "~/binary_sensor/buzzer_muted/state"
    assert muted["write_topic"] == "~/button/buzzer_mute/command" and muted["write_payload"] == "PRESS"
    assert muted["write_allowed"] == [1] and "writable" not in muted          # a press, not a value to set
    mute = t["commands"]["buzzer_muted"]
    assert mute == {"label": "Buzzer mute", "writes": [{"register": "buzzer_muted", "value": 1}],
                    "settle_s": 0, "confirm": False, "coalesce": False}
    assert "verify" not in mute and "params" not in mute    # muted reads OFF at pattern off: nothing to verify


def test_the_mute_follows_the_buttons_object_id():
    spec = plant()
    spec["io"][-1]["name"] = "Alarm horn"
    t = _tpl(spec)
    assert _rows(t)["buzzer_muted"]["write_topic"] == "~/button/alarm_horn_mute/command"
    assert {b["object_id"] for b in nodespec.buttons(spec)} == {"alarm_horn_mute"}


def test_a_level_is_written_within_its_numbers_range():
    spec = nodespec.full_spec(PROFILES["kincony_kc868_a4"], "a4", "aabbccddee02")
    spec["io"].append({"kind": "pwm", "id": "blower", "name": "Blower", "gpio": 32})
    t = _tpl(spec)
    dacs = [e for e in nodespec.entities(spec, PROFILES) if e["kind"] == "dac"]
    assert dacs, "the KC868-A4 has 0-10 V outputs"
    d = _rows(t)[dacs[0]["id"]]
    assert d["write_topic"] == f"~/number/{dacs[0]['object_id']}/command" and d["write_payload"] == "${value}"
    assert (d["write_min"], d["write_max"], d["unit"]) == (0, 10, "V")
    c = t["commands"][dacs[0]["id"]]
    assert c["params"]["value"] == {"label": dacs[0]["name"], "required": True, "unit": "V", "min": 0, "max": 10}
    assert c["verify"] == [{"read": dacs[0]["id"], "expect": "${value}", "tolerance": 0.05}]   # half its 0.1 V step
    pwm = t["commands"]["blower"]
    assert (pwm["params"]["value"]["max"], pwm["params"]["value"]["unit"]) == (100, "%")
    assert pwm["verify"][0]["tolerance"] == 0.5


@pytest.mark.parametrize("spec", _specs(), ids=lambda s: s["board"])
def test_only_outputs_are_written(spec):
    t = _tpl(spec)
    by_name = {r["name"]: r for r in t["registers"]}
    entities = {(e["meaning"] or (f"{e['id']}_client" if e["kind"] == "bridge_client" else e["id"])): e
                for e in nodespec.entities(spec, PROFILES)}
    for name, r in by_name.items():
        e = entities.get(name)
        writes = e is not None and (e["component"] in ("switch", "select", "number") or e.get("button"))
        assert bool(WRITE_KEYS & set(r)) == bool(writes), name
        if writes:
            assert r["category"] == "outputs" and r["write_topic"].endswith("/command"), name
    for cname, c in (t.get("commands") or {}).items():
        assert cname in by_name and by_name[cname].get("write_topic"), cname
        assert all(by_name[w["register"]].get("write_topic") for w in c["writes"]), cname
        assert all(v["read"] in by_name for v in c.get("verify") or []), cname


def test_a_node_with_no_outputs_gets_the_template_it_always_had():
    spec = copy.deepcopy(_t_relay())
    spec["io"] = [{"kind": "input", "id": "door", "name": "Door", "gpio": 32, "pull": "up"}]
    t = _tpl(spec)
    assert "commands" not in t
    assert not any(WRITE_KEYS & set(r) for r in t["registers"])
    assert [r["name"] for r in t["registers"]] == ["door", "node_rssi", "node_uptime"]


def test_writes_make_a_node_sent_before_outdated():
    spec = _t_relay()
    tpl, used = mbg.make_template(spec, PROFILES)
    t = dict(tpl["device_template"])
    t.pop("commands")                                       # what was sent before commands
    for r in t["registers"]:
        for k in WRITE_KEYS:
            r.pop(k, None)
    t.pop("version")
    old = hashlib.sha256(json.dumps(t, sort_keys=True).encode()).hexdigest()[:16]
    assert mbg.outdated(spec, PROFILES, {"content_sha": old, "addresses": used})
