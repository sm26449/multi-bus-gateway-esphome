"""examples/generator-transfer on the host platform: its own interval, inputs, relays and commands.

Swapped, because the host platform has not got them: the two expanders (a byte the test sets, a byte that is logged when
it changes, and for each a word that says whether it answered), MQTT (mbg_test_mqtt; what
is published is logged). Times are cut to seconds.

Usage: python3 tests/firmware/generator_config.py > generator-host.yaml
"""
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "firmware"))

from safety_config import Dumper, Loader  # noqa: E402

FAST = {"grid_lost": "1", "start_timeout": "3", "start_attempts": "2", "start_pause": "1", "warm_up": "1", "dead_time": "0.5",
        "grid_back": "2", "cool_down": "2", "test_run": "20"}


def host_yaml() -> str:
    text = (REPO / "examples/generator-transfer/generator-transfer.yaml").read_text()
    doc = yaml.load(text, Loader=Loader)
    lam = doc["interval"][0]["then"][0]["lambda"]
    swaps = [("id(inputs).write(&release, 1) == i2c::ERROR_OK && id(inputs).read(&di, 1) == i2c::ERROR_OK", "(di = id(contacts), !id(unread) && release)"),
             ("id(relays).write(&ry, 1) == i2c::ERROR_OK",
              '!id(deaf) && (id(coils) == ry || (ESP_LOGI("relays", "now %02X", ry), id(coils) = ry, true))'),
             ("App.safe_reboot()", 'ESP_LOGE("board", "restart")'),
             ('id(mqtt_client).publish("${topic}/state", std::string(s), 1, true)', '(ESP_LOGI("state", "%s", s), true)')]
    for old, new in swaps:
        assert old in lam, old
        lam = lam.replace(old, new)
    on_message = doc["mqtt"]["on_message"][0]["then"][0]["lambda"]
    handlers = [{"topic": "contacts", "then": [{"lambda": 'id(contacts) = x["v"].as<int>();'}]},
                {"topic": "unread", "then": [{"lambda": 'id(unread) = x["v"].as<bool>();'}]},
                {"topic": "deaf", "then": [{"lambda": 'id(deaf) = x["v"].as<bool>();'}]},
                {"topic": "cmd", "then": [{"lambda": "[](std::string x) {\n" + on_message + "\n}(x[\"x\"].as<std::string>());"}]}]
    assert [(d["id"], d["address"]) for d in doc["i2c_device"]] == [("relays", 0x24), ("inputs", 0x22)]
    out = {
        "substitutions": {**doc["substitutions"], **FAST},
        "esphome": {"name": "generator-host", "includes": ["/out/transfer.h"]},
        "host": {}, "logger": {"level": "DEBUG"}, "network": {},
        "external_components": [{"source": {"type": "local", "path": "/testcomp"}, "components": ["mbg_test_mqtt"]}],
        "mbg_test_mqtt": {"id": "mqtt_client", "path": "/tmp/tty_mqtt", "on_connect": doc["mqtt"]["on_connect"],
                          "on_json_message": handlers},
        "globals": [*doc["globals"], {"id": "unread", "type": "bool", "initial_value": "false"}, {"id": "deaf", "type": "bool", "initial_value": "false"},
                    {"id": "contacts", "type": "uint8_t", "initial_value": "0xFF"}, {"id": "coils", "type": "uint8_t", "initial_value": "0x00"}],
        "interval": [{"interval": doc["interval"][0]["interval"], "then": [{"lambda": lam}]}],
    }
    text = yaml.dump(out, Dumper=Dumper, sort_keys=False, width=1000)
    return re.sub(r"restore_value: true", "restore_value: false", text)      # nothing is kept between two runs of the test


if __name__ == "__main__":
    sys.stdout.write(host_yaml())
