"""IO presets (app/presets.py) and a node's site and tags."""
import json

import pytest

from app.presets import PresetError, Presets, clean
from app.nodespec import KINDS


def test_the_builtin_presets_load_and_are_clean(tmp_path):
    out, errors = Presets(tmp_path / "user").all()
    assert errors == {}
    assert {"pump_circuit", "shutter", "door_window_contacts", "energy_meter_s0"} <= set(out)
    for p in out.values():
        assert p["source"] == "builtin" and p["description"]
        for x in p["io"]:
            assert x["kind"] in KINDS and "gpio" not in x and "sensors" not in x


def test_a_preset_says_what_never_where():
    p = clean({"id": "mine", "name": "Mine", "io": [
        {"kind": "relay", "name": "Pump", "gpio": 21, "id": "pump", "interlock": "a", "enabled": True,
         "inverted": True, "restore_mode": "ALWAYS_OFF", "baud": 9600},
        {"kind": "onewire", "name": "Temps", "gpio": 4, "sensors": [{"address": "0x28aa"}], "update_s": 30}]})
    assert p["io"] == [{"kind": "relay", "name": "Pump", "interlock": "a"},
                       {"kind": "onewire", "name": "Temps", "update_s": 30}]


@pytest.mark.parametrize("bad,why", [
    ({"id": "X!", "name": "n", "io": [{"kind": "relay", "name": "a"}]}, "id"),
    ({"id": "ok", "name": "", "io": [{"kind": "relay", "name": "a"}]}, "name"),
    ({"id": "ok", "name": "n", "io": []}, "io"),
    ({"id": "ok", "name": "n", "io": [{"kind": "can", "name": "a"}]}, "buses belong to a board"),
    ({"id": "ok", "name": "n", "io": [{"kind": "relay", "name": "a"}, {"kind": "input", "name": "A"}]}, "twice"),
    ({"id": "ok", "name": "n", "io": [{"kind": "relay", "name": "a", "meaning": "Bad"}]}, "field name"),
])
def test_bad_presets_are_refused_in_words(bad, why):
    with pytest.raises(PresetError) as e:
        clean(bad)
    assert why in str(e.value)


def test_the_users_presets_beside_the_builtin_ones(tmp_path):
    ps = Presets(tmp_path / "user")
    ps.save({"id": "boiler", "name": "Boiler", "io": [{"kind": "relay", "name": "Burner"}]})
    with pytest.raises(PresetError):
        ps.save({"id": "shutter", "name": "Mine", "io": [{"kind": "relay", "name": "x"}]})
    (tmp_path / "user" / "broken.json").write_text("{nope")
    out, errors = ps.all()
    assert out["boiler"]["source"] == "custom" and "broken.json" in errors
    assert ps.delete("boiler") and not ps.delete("boiler") and not ps.delete("shutter")


def test_the_routes(client):
    from .conftest import ADMIN, VIEWER
    lst = client.get("/nodes/api/presets", headers=VIEWER).json()
    assert lst["presets"][0]["source"] == "builtin"
    body = {"id": "boiler", "name": "Boiler", "io": [{"kind": "relay", "name": "Burner"}]}
    assert client.put("/nodes/api/presets/boiler", json=body, headers=VIEWER).status_code == 403
    assert client.put("/nodes/api/presets/other", json=body, headers=ADMIN).status_code == 422
    assert client.put("/nodes/api/presets/boiler", json=body, headers=ADMIN).json()["source"] == "custom"
    r = client.get("/nodes/api/presets/boiler/export", headers=VIEWER)
    assert "attachment" in r.headers["content-disposition"] and json.loads(r.text)["io"][0]["name"] == "Burner"
    bad = client.put("/nodes/api/presets/boiler", json={**body, "io": [{"kind": "can", "name": "x"}]}, headers=ADMIN)
    assert bad.status_code == 422 and bad.json()["detail"]["errors"]
    assert client.delete("/nodes/api/presets/shutter", headers=ADMIN).status_code == 404
    assert client.delete("/nodes/api/presets/boiler", headers=ADMIN).status_code == 200
    kinds = [e["kind"] for e in client.get("/nodes/api/history", headers=ADMIN).json()["events"]]
    assert "preset.saved" in kinds and "preset.deleted" in kinds


def test_a_nodes_site_and_tags(client):
    from .conftest import ADMIN, VIEWER
    reg = client.app.state.registry
    mac = "aabbccddee01"
    reg.handle(f"mbg/nodes/{mac}/announce", json.dumps({"name": "n", "chip": "esp32"}).encode())
    r = client.patch(f"/nodes/api/nodes/{mac}", json={"site": " Boiler room ", "tags": "Heating, pumps, heating"},
                     headers=ADMIN).json()
    assert r["site"] == "Boiler room" and r["tags"] == ["heating", "pumps"]
    # an announcement keeps them
    reg.handle(f"mbg/nodes/{mac}/announce", json.dumps({"name": "n", "chip": "esp32", "uptime": 5}).encode())
    n = client.get(f"/nodes/api/nodes/{mac}", headers=VIEWER).json()
    assert n["site"] == "Boiler room" and n["tags"] == ["heating", "pumps"]
    assert client.patch(f"/nodes/api/nodes/{mac}", json={"tags": ["bad/tag"]}, headers=ADMIN).status_code == 422
    assert client.patch(f"/nodes/api/nodes/{mac}", json={}, headers=ADMIN).status_code == 422
    assert client.patch(f"/nodes/api/nodes/{mac}", json={"site": ""}, headers=ADMIN).json()["site"] is None
    assert client.patch(f"/nodes/api/nodes/{mac}", json={"label": "x"}, headers=VIEWER).status_code == 403
