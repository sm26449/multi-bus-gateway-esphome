from app import components
from tests.test_specs_api import ADMIN, _new, _wait


def test_our_components_are_found_hashed_and_read_from_yaml():
    assert components.names() == ["mbg_can_bridge", "mbg_serial_bridge"]
    fs = components.files("mbg_serial_bridge")
    assert sorted(fs) == ["__init__.py", "mbg_serial_bridge.cpp", "mbg_serial_bridge.h"]
    assert components.sha("mbg_serial_bridge") == components.files_hash(fs) and len(components.sha("mbg_serial_bridge")) == 16
    y = components.yaml_block(["mbg_serial_bridge"])
    assert components.used_in(y) == ["mbg_serial_bridge"]
    assert components.used_in("external_components:\n  - source: github://x/y\n    components: [other]\n") == []
    assert components.yaml_block([]) == ""
    assert components.identity(["mbg_serial_bridge"]) == f"mbg_serial_bridge={components.sha('mbg_serial_bridge')}"


def test_saving_ships_our_components_and_a_bridge_build_carries_their_hash(client, dash):
    spec = _new(client)
    spec["io"].append({"kind": "serial_bridge", "id": "rs485", "name": "RS485", "tx": 22, "rx": 23})
    assert client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN).status_code == 200
    assert dash.comps["mbg_serial_bridge"] == components.files("mbg_serial_bridge")
    # held with the same hash: not written again
    dash.comps = {k: dict(v) for k, v in dash.comps.items()}
    before = dash.comps
    client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    assert dash.comps is before
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    assert _wait(client, job["id"])["status"] == "success"
    from app.specs import file_hash
    app = client.app
    sha = file_hash(dash.files["boiler-room.yaml"])
    content = app.state.builds._state["boiler-room.yaml"]["last_ok"]["content"]
    assert content == app.state.build_identity(sha, ["mbg_serial_bridge"]) != app.state.build_identity(sha)
