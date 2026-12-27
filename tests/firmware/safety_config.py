"""Host-platform firmware of a node's safety behaviour, from the generator's own YAML.

nodespec.render() gives a node with relays, an interlock, a frost guard
(docs/adr/0011), a local thermostat (docs/adr/0013), a buzzer and a PWM. This
keeps its switches, selects, scripts, intervals, globals and MQTT automations as
they are, and swaps only what the host platform has not:
- mqtt → mbg_test_mqtt, whose broker comes and goes as the test says;
- DS18B20 sensors → template sensors the test sets; the PWM's pin → a log line.
A GPIO on the host is a log line too ("Setting pin 16 to HIGH"): safety.py reads them.

Usage: python3 tests/firmware/safety_config.py > safety-host.yaml
"""
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from app import boards, nodespec  # noqa: E402

BOARD, MAC = "generic_esp32", "aabbccddee0a"
KEPT = ("switch", "output", "number", "select", "button", "script", "globals", "interval")


class Tagged(str):
    """A scalar with ESPHome's tag (!lambda)."""


class Loader(yaml.SafeLoader):
    pass


class Dumper(yaml.SafeDumper):
    pass


Loader.add_multi_constructor("!", lambda ld, suffix, node: Tagged(node.value))
Dumper.add_representer(Tagged, lambda d, v: d.represent_scalar("!lambda", str(v)))


def safety_spec(board):
    def sensor(n):
        return {"id": f"t{n}", "name": f"Temp {n}", "address": f"0x000000000000{n:02x}28"}
    relays = [{"kind": "relay", "id": f"r{n}", "name": f"Relay {n}", "gpio": 15 + n} for n in (1, 2, 3, 4)]
    relays[0]["guard"] = {"sensor": "t1", "on_below": 5, "off_above": 8}
    relays[1]["guard"] = {"mode": "always", "sensor": "t1", "more_sensors": ["t2"], "on_below": 3, "off_above": 6,
                          "force_s": 60}
    relays[2]["interlock"] = relays[3]["interlock"] = "direction"
    spec = nodespec.from_board(board, "safety-host", MAC)
    spec["failsafe_s"] = 10
    spec["io"] = relays + [
        {"kind": "onewire", "id": "ow", "name": "1-Wire", "gpio": 4, "sensors": [sensor(1), sensor(2)]},
        {"kind": "pwm", "id": "pw", "name": "PWM", "gpio": 22},
        {"kind": "buzzer", "id": "bz", "name": "Buzzer", "gpio": 21, "comms_loss_s": 60}]
    return spec


def on_host(x):
    """The generated actions, their MQTT words turned to the stand-in's."""
    if isinstance(x, dict):
        return {k.replace("mqtt.connected", "mbg_test_mqtt.connected"): on_host(v) for k, v in x.items()}
    if isinstance(x, list):
        return [on_host(v) for v in x if not (isinstance(v, dict) and v.get("script.execute") == "mbg_onewire_report")]
    if isinstance(x, str):
        return type(x)(x.replace("mqtt::global_mqtt_client->is_connected()", "id(mqtt_stub).is_connected()"))
    return x


def host_yaml() -> str:
    chips = boards.load_chips()
    profiles = boards.load_profiles(chips=chips)
    spec = safety_spec(profiles[BOARD])
    errs, _ = nodespec.check(spec, profiles, chips)
    assert errs == [], errs
    doc = yaml.load(nodespec.render(spec, profiles, "192.0.2.10", 1883, "http://192.0.2.10:8091"), Loader=Loader)
    doc["script"] = [s for s in doc["script"] if s["id"] != "mbg_onewire_report"]
    for o in doc["output"]:
        if o["platform"] == "ledc":
            o.clear()
            o.update({"platform": "template", "id": "pw_out", "type": "float",
                      "write_action": [{"lambda": 'ESP_LOGD("pwm", "PWM %.2f", state);'}]})
    commands = [{"topic": f"switch/{s['id']}", "then": [
        {"lambda": f"if (x[\"on\"]) id({s['id']}).turn_on(); else id({s['id']}).turn_off();"}]} for s in doc["switch"]]
    commands += [{"topic": f"select/{s['id']}", "then": [
        {"lambda": f"id({s['id']}).make_call().set_option(x[\"option\"].as<const char *>()).perform();"}]}
        for s in doc["select"]]
    commands += [{"topic": f"sensor/{s['id']}", "then": [
        {"lambda": f"id({s['id']}).publish_state(x[\"v\"].isNull() ? NAN : x[\"v\"].as<float>());"}]}
        for s in doc["sensor"]]
    commands += [{"topic": "number/pw", "then": [
                     {"lambda": "id(pw).make_call().set_value(x[\"v\"].as<float>()).perform();"}]},
                 {"topic": "button/bz_mute", "then": [{"lambda": "id(bz_mute).press();"}]}]
    out = {
        "esphome": {"name": "safety-host", "on_boot": doc["esphome"]["on_boot"]},
        "host": {}, "logger": {"level": "DEBUG"}, "network": {},
        "external_components": [{"source": {"type": "local", "path": "/testcomp"}, "components": ["mbg_test_mqtt"]}],
        "mbg_test_mqtt": {"id": "mqtt_stub", "path": "/tmp/tty_mqtt", "on_connect": doc["mqtt"]["on_connect"],
                          "on_disconnect": doc["mqtt"]["on_disconnect"], "on_json_message": commands},
        "sensor": [{"platform": "template", "id": s["id"], "name": s["name"], "update_interval": "never"}
                   for s in doc["sensor"]],
        **{k: doc[k] for k in KEPT},
    }
    return yaml.dump(on_host(out), Dumper=Dumper, sort_keys=False, width=1000)


if __name__ == "__main__":
    sys.stdout.write(host_yaml())
