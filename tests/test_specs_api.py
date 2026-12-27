from .conftest import ADMIN, VIEWER

MAC = "aabbccddee01"


def _new(client, name="boiler-room"):
    r = client.post("/nodes/api/specs/new", json={"board": "lilygo_t_relay_esp32", "name": name,
                                                  "mac": "AA:BB:CC:DD:EE:01"}, headers=ADMIN)
    assert r.status_code == 200
    return r.json()["spec"]


def _wait(client, job_id):
    import time
    for _ in range(100):
        j = client.get(f"/nodes/api/builds/{job_id}", headers=ADMIN).json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("never ended")


def test_new_preview_save_build(client, dash):
    spec = _new(client)
    assert spec["mac"] == MAC and len(spec["io"]) == 5
    pv = client.post("/nodes/api/specs/preview", json={"spec": spec}, headers=ADMIN).json()
    assert pv["errors"] == [] and "topic_prefix: mbg/nodes/aabbccddee01" in pv["yaml"]
    assert any("Relay 4 on GPIO5" in w for w in pv["warnings"])
    r = client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN).json()
    assert r["configuration"] == "boiler-room.yaml" and r["replaced"] is None
    assert dash.files["boiler-room.yaml"] == pv["yaml"] and ".mbg-core.yaml" in dash.files
    lst = client.get("/nodes/api/specs", headers=VIEWER).json()["specs"]
    assert lst == [{**lst[0], "name": "boiler-room", "board": "lilygo_t_relay_esp32", "mac": MAC, "io": 5,
                    "state": "managed"}]
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    done = _wait(client, job["id"])
    assert done["status"] == "success" and "validating boiler-room.yaml" in done["lines"]
    assert dash.compiled == [("validate", "boiler-room.yaml"), ("compile", "boiler-room.yaml")]


def test_an_invalid_config_stops_before_compiling(client, dash):
    spec = _new(client)
    client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    dash.validate_code = 2
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    done = _wait(client, job["id"])
    assert done["status"] == "failed" and "not valid" in done["error"]
    assert ("compile", "boiler-room.yaml") not in dash.compiled


def test_errors_are_refused_with_words(client):
    spec = _new(client)
    spec["io"].append({"kind": "relay", "id": "r5", "name": "R5", "gpio": 34})
    r = client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    assert r.status_code == 422 and any("cannot be an output" in e for e in r.json()["detail"]["errors"])
    assert client.put("/nodes/api/specs/other", json={"spec": spec}, headers=ADMIN).status_code == 422


def test_hand_edits_are_never_overwritten_silently(client, dash):
    spec = _new(client)
    client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    dash.files["boiler-room.yaml"] += "\n# a hand edit in ESPHome Builder\n"
    assert client.get("/nodes/api/specs/boiler-room", headers=VIEWER).json()["state"] == "edited"
    spec["friendly_name"] = "Boiler room"
    r = client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    assert r.status_code == 409 and "outside the wizard" in r.json()["detail"]
    assert "a hand edit" in dash.files["boiler-room.yaml"]
    r = client.put("/nodes/api/specs/boiler-room", json={"spec": spec, "force": True}, headers=ADMIN).json()
    assert r["replaced"] == "edited" and "a hand edit" not in dash.files["boiler-room.yaml"]


def test_a_file_the_wizard_never_wrote_is_foreign(client, dash):
    dash.files["boiler-room.yaml"] = "esphome:\n  name: boiler-room\n"
    spec = _new(client)
    r = client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    assert r.status_code == 409 and "foreign" in r.json()["detail"]


def test_viewers_read_but_never_write(client):
    spec = _new(client)
    assert client.post("/nodes/api/specs/preview", json={"spec": spec}, headers=VIEWER).status_code == 403
    assert client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=VIEWER).status_code == 403
    assert client.post("/nodes/api/specs/new", json={"board": "x"}, headers=VIEWER).status_code == 403


def test_one_node_one_configuration(client):
    spec = _new(client)
    assert client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN).status_code == 200
    other = dict(spec, name="second-name")
    r = client.put("/nodes/api/specs/second-name", json={"spec": other}, headers=ADMIN)
    assert r.status_code == 409 and "already has the configuration 'boiler-room'" in r.json()["detail"]


def test_the_node_list_names_each_nodes_configuration(client):
    import json as _json
    spec = _new(client)
    spec["friendly_name"] = "Boiler room"
    client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    reg = client.app.state.registry
    reg.handle(f"mbg/nodes/{MAC}/announce", _json.dumps({"chip": "esp32"}).encode())
    reg.handle("mbg/nodes/aabbccddeeff/announce", _json.dumps({"chip": "esp32"}).encode())
    nodes = {n["mac"]: n for n in client.get("/nodes/api/nodes", headers=VIEWER).json()["nodes"]}
    assert nodes[MAC]["config"] == {"name": "boiler-room", "friendly_name": "Boiler room",
                                    "board": "lilygo_t_relay_esp32"}
    assert nodes["aabbccddeeff"]["config"] is None


def test_a_configuration_without_a_network_is_never_built(client, dash):
    dash.files["old-node.yaml"] = "esphome:\n  name: old-node\npackages:\n  mbg: !include .mbg-core.yaml\n"
    r = client.post("/nodes/api/builds", json={"configuration": "old-node.yaml"}, headers=ADMIN)
    assert r.status_code == 409 and "has no network" in r.json()["detail"]
    spec = _new(client)
    client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)       # the wizard adds it
    assert "\nwifi:\n" in dash.files["boiler-room.yaml"]
    assert client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).status_code == 200


def test_a_build_compiles_the_current_core_not_the_dashboards_old_copy(client, dash):
    """2026-10-11: the core changed with a service update, nothing was saved since,
    and a build compiled the dashboard's older .mbg-core.yaml while recording
    the new core's identity. A build writes the core (and components) first."""
    spec = _new(client)
    assert client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN).status_code == 200
    dash.files[".mbg-core.yaml"] = "# an older core\n"
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    _wait(client, job["id"])
    assert "mbg_boots" in dash.files[".mbg-core.yaml"]


def test_a_managed_configuration_is_regenerated_before_its_build(client, dash):
    """A service update that adds to the generated YAML (2026-10-11: the node's
    log topic) reaches a node at its next build; a hand-edited file does not change."""
    spec = _new(client)
    client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    fresh = dash.files["boiler-room.yaml"]
    # as if written by an older generator: the managed record describes this text
    old = fresh.replace("  log_topic:\n    topic: mbg/nodes/aabbccddee01/log\n    level: WARN\n", "")
    assert old != fresh
    import json as _json
    from pathlib import Path
    root = Path(client.app.state.specs.root)
    rec = _json.loads((root / "boiler-room.json").read_text())
    from app.specs import file_hash
    rec["file_sha256"] = file_hash(old)
    (root / "boiler-room.json").write_text(_json.dumps(rec))
    dash.files["boiler-room.yaml"] = old
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    _wait(client, job["id"])
    assert dash.files["boiler-room.yaml"] == fresh
    ev = client.get("/nodes/api/history", params={"kind": "config.saved"}, headers=ADMIN).json()["events"][0]
    assert ev["by"] == "service" and ev["regenerated"] is True
    # a hand edit: built as it is
    dash.files["boiler-room.yaml"] = fresh + "# my own line\n"
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    _wait(client, job["id"])
    assert dash.files["boiler-room.yaml"].endswith("# my own line\n")


def test_the_esphome_builder_round_trip(client, dash):
    """Edited outside the wizard: see the edits, keep them (advanced: built as
    they are, never regenerated), or take the wizard's back."""
    spec = _new(client)
    client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN)
    mine = dash.files["boiler-room.yaml"]
    dash.files["boiler-room.yaml"] = mine + "\nsensor:\n  - platform: uptime\n    name: Uptime\n"
    ed = client.get("/nodes/api/specs/boiler-room/edits", headers=VIEWER).json()
    assert ed["state"] == "edited" and ed["added"] == 4 and ed["removed"] == 0
    assert "+  - platform: uptime" in ed["diff"] and ed["wizard_by"] == "admin"
    assert client.post("/nodes/api/specs/boiler-room/keep", headers=VIEWER).status_code == 403
    assert client.post("/nodes/api/specs/boiler-room/keep", headers=ADMIN).json()["state"] == "advanced"
    # further edits in ESPHome Builder stay the user's
    dash.files["boiler-room.yaml"] += "# more\n"
    assert client.get("/nodes/api/specs/boiler-room", headers=VIEWER).json()["state"] == "advanced"
    assert client.put("/nodes/api/specs/boiler-room", json={"spec": spec}, headers=ADMIN).status_code == 409
    # built as it is
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    _wait(client, job["id"])
    assert dash.files["boiler-room.yaml"].endswith("# more\n")
    kinds = [e["kind"] for e in client.get("/nodes/api/history", params={"subject": "boiler-room"}, headers=ADMIN).json()["events"]]
    assert "config.advanced" in kinds
    # taken back
    r = client.put("/nodes/api/specs/boiler-room", json={"spec": spec, "force": True}, headers=ADMIN).json()
    assert r["replaced"] == "advanced" and dash.files["boiler-room.yaml"] == mine
    assert client.get("/nodes/api/specs/boiler-room", headers=VIEWER).json()["state"] == "managed"
    assert client.post("/nodes/api/specs/boiler-room/keep", headers=ADMIN).status_code == 409   # nothing to keep


def test_the_compilers_own_files_are_never_a_configuration(client, dash):
    """GET specs/secrets returned secrets.yaml to a viewer."""
    dash.files["secrets.yaml"] = "mbg_mqtt_password: s3cret\n"
    dash.files[".mbg-core.yaml"] = "# core\n"
    for path in ("/nodes/api/specs/secrets", "/nodes/api/specs/.mbg-core", "/nodes/api/specs/secrets/versions",
                 "/nodes/api/specs/secrets/edits", "/nodes/api/specs/..", "/nodes/api/specs/Secrets"):
        r = client.get(path, headers=ADMIN)
        assert r.status_code == 404 and "s3cret" not in r.text, path
    spec = _new(client)
    spec["name"] = "secrets"
    assert client.put("/nodes/api/specs/secrets", json={"spec": spec}, headers=ADMIN).status_code == 404
    assert dash.files["secrets.yaml"] == "mbg_mqtt_password: s3cret\n"
    from app import boards, nodespec
    assert any("reserved" in e for e in nodespec.check(spec, client.app.state.profiles, boards.load_chips())[0])


# ── regressions ─────────────────────────────────────────
def test_a_compiler_that_cannot_be_read_is_not_a_missing_file(client, dash):
    """Configurations says the compiler is unreachable, not "file missing"."""
    client.put("/nodes/api/specs/boiler-room", json={"spec": _new(client)}, headers=ADMIN)
    dash.down = True
    assert client.get("/nodes/api/specs", headers=VIEWER).json()["specs"][0]["state"] == "unknown"
    one = client.get("/nodes/api/specs/boiler-room", headers=VIEWER).json()
    assert one["state"] == "unknown" and one["spec"]["name"] == "boiler-room"


def test_retiring_keeps_everything_when_the_archive_fails(client, dash):
    """the spec goes only once the file is in the archive."""
    client.put("/nodes/api/specs/boiler-room", json={"spec": _new(client)}, headers=ADMIN)
    dash.archive_fails = True
    assert client.delete("/nodes/api/specs/boiler-room", headers=ADMIN).status_code == 502
    assert client.get("/nodes/api/specs/boiler-room", headers=VIEWER).json()["state"] == "managed"
    dash.archive_fails = False
    dash.down = True                             # unreadable: not taken for missing either
    assert client.delete("/nodes/api/specs/boiler-room", headers=ADMIN).status_code == 502
    dash.down = False
    assert client.delete("/nodes/api/specs/boiler-room", headers=ADMIN).status_code == 200
    assert "boiler-room.yaml" in dash.archived


def test_a_new_configuration_never_replaces_one_by_the_same_name(client, dash):
    """a clone or a Start sends create, and is refused over an existing name."""
    spec = _new(client)
    assert client.put("/nodes/api/specs/boiler-room", json={"spec": spec, "create": True}, headers=ADMIN).status_code == 200
    r = client.put("/nodes/api/specs/boiler-room", json={"spec": spec, "create": True}, headers=ADMIN)
    assert r.status_code == 409 and "exists already" in r.json()["detail"]
    dash.files["foreign.yaml"] = "esphome:\n  name: foreign\n"          # a file the wizard never wrote, too
    other = {**_new(client, "foreign"), "mac": "aabbccddeeff"}
    assert client.put("/nodes/api/specs/foreign", json={"spec": other, "create": True}, headers=ADMIN).status_code == 409


def test_a_build_ending_without_its_verdict_is_a_failure(client, dash):
    """validate's 0 does not carry over to a compile that never said how it ended."""
    client.put("/nodes/api/specs/boiler-room", json={"spec": _new(client)}, headers=ADMIN)

    async def cut(command, configuration, port="OTA", extra=None):
        yield {"event": "line", "data": f"{command}\n"}
        if command == "validate":
            yield {"event": "exit", "code": 0}
    dash.stream_command = cut
    job = client.post("/nodes/api/builds", json={"configuration": "boiler-room.yaml"}, headers=ADMIN).json()
    done = _wait(client, job["id"])
    assert done["status"] == "failed" and "outcome is unknown" in done["error"] and done["code"] is None
    assert client.app.state.builds.last_ok("boiler-room.yaml") is None
