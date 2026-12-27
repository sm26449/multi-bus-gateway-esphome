"""Host-platform firmware made from the generator's own bus sections.

nodespec.bus_sections() gives the YAML a node gets for its serial bridges, CAN
buses, decoded signals and MQTT commands. This keeps all of it and swaps only
what the host platform has not:
- UART and CAN pins → pseudo-terminals (/tmp/tty_<id>), CAN through mbg_test_can;
- mqtt.publish and MQTT commands → mbg_test_mqtt, a stand-in on /tmp/tty_mqtt
  (ESPHome's mqtt does not run on the host);
- each decoded value is also written there, as ESPHome would publish its state.

Usage: python3 tests/firmware/host_config.py > buses-host.yaml
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from app import boards, nodespec  # noqa: E402
from app.nodespec import Raw, dump  # noqa: E402

PREFIX = "mbg/nodes/aabbccddee09"


def test_spec(board):
    """A T-CAN485: its RS485 with MQTT read/write and a TCP port, a second
    UART with MQTT reads only, and its CAN with decoded signals and sending."""
    spec = nodespec.from_board(board, "buses-host", PREFIX.rsplit("/", 1)[1])
    spec["io"] = [
        {"kind": "serial_bridge", "id": "rs485", "name": "RS485", "bus": "rs485", "mqtt": "read_write",
         "answer_ms": 600},
        {"kind": "serial_bridge", "id": "ro", "name": "Read only", "tx": 32, "rx": 33, "mqtt": "read", "tcp": False},
        {"kind": "can", "id": "bms", "name": "BMS", "bus": "can", "allow_tx": True, "tx_ids": ["0x351"],
         "mqtt_send": True, "signals": [
             {"id": "bms_voltage", "name": "Battery voltage", "can_id": "0x356", "byte": 0, "length": 2,
              "scale": 0.01, "unit": "V"},
             {"id": "bms_current", "name": "Battery current", "can_id": "0x356", "byte": 2, "length": 2,
              "signed": True, "scale": 0.1, "unit": "A", "throttle_s": 0},
             {"id": "bms_soc", "name": "SOC", "can_id": "0x355", "byte": 0, "length": 2, "order": "big"},
             {"id": "bms_alarm_hv", "name": "Alarm high voltage", "can_id": "0x359", "byte": 0, "bit": 1}]},
    ]
    return spec


def host_yaml() -> str:
    chips = boards.load_chips()
    board = json.loads((REPO / "tests/fixtures/t_can485_example.json").read_text())
    spec = test_spec(board)
    errs, _ = nodespec.check(spec, {**boards.load_profiles(chips=chips), board["id"]: board}, chips)
    assert errs == [], errs
    sec, handlers = nodespec.bus_sections(spec, board, PREFIX)
    for u in sec.get("uart", []):
        for k in ("tx_pin", "rx_pin", "flow_control_pin"):
            u.pop(k, None)
        u["port"] = f"/tmp/tty_{u['id']}"
    for c in sec.get("canbus", []):
        for k in ("tx_pin", "rx_pin", "spi_id", "cs_pin", "clock"):
            c.pop(k, None)
        c["platform"] = "mbg_test_can"
        c["path"] = f"/tmp/tty_{c['id']}"
    sec.pop("spi", None)

    def stub(actions):
        for a in actions:
            if "mqtt.publish" in a:
                topic = a.pop("mqtt.publish")["topic"]
                a["lambda"] = Raw(f"'id(mqtt_stub).publish(\"{topic}\", x);'")

    for b in sec.get("mbg_serial_bridge", []):
        stub(b.get("on_reply", []))
    for b in sec.get("mbg_can_bridge", []):
        stub(b.get("on_result", []))
        b["buffer_size"] = 256              # the least: a burst of frames overflows it (buses.py, F)
    for s in sec.get("sensor", []):
        s["on_value"] = [{"lambda": Raw(f"'id(mqtt_stub).publish(\"{PREFIX}/sensor/{s['id']}/state\", to_string(x));'")}]
    for s in sec.get("binary_sensor", []):
        if "lambda" not in s:                       # a decoded bit (not a client sensor)
            # ESPHome's MQTT publishes the first state too; on_state skips it unless told
            s["trigger_on_initial_state"] = True
            s["on_state"] = [{"lambda": Raw(
                f"'id(mqtt_stub).publish(\"{PREFIX}/binary_sensor/{s['id']}/state\", x ? \"ON\" : \"OFF\");'")}]
    head = {
        "esphome": {"name": "buses-host"}, "host": {}, "logger": {"level": "DEBUG"}, "network": {},
        "external_components": [
            {"source": {"type": "local", "path": "/comp"}, "components": Raw("[mbg_can_bridge, mbg_serial_bridge]")},
            {"source": {"type": "local", "path": "/testcomp"}, "components": Raw("[mbg_test_can, mbg_test_mqtt]")}],
        "mbg_test_mqtt": {"id": "mqtt_stub", "path": "/tmp/tty_mqtt", "on_json_message": handlers},
    }
    return dump(head) + "".join("\n" + dump({k: v}) for k, v in sec.items())


if __name__ == "__main__":
    sys.stdout.write(host_yaml())
