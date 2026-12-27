import json

from app.registry import Registry, parse_announce

T = "mbg/nodes/A1B2C3D4E5F6/announce"


def _p(**kw):
    return json.dumps({"name": "mbg-node-d4e5f6", "chip": "esp32", "ip": "192.0.2.40", **kw}).encode()


def test_the_topic_is_the_identity():
    info = parse_announce(T, _p(mac="spoofed"))
    assert info["mac"] == "a1b2c3d4e5f6" and info["ip"] == "192.0.2.40"


def test_bad_topics_and_payloads_are_ignored(tmp_path):
    r = Registry(tmp_path / "n.json")
    r.handle("mbg/nodes/xyz/announce", _p())
    r.handle(T, b"not json")
    r.handle(T, b"[1,2]")
    assert r.list() == []


def test_online_offline_and_forget(tmp_path):
    r = Registry(tmp_path / "n.json", offline_after_s=200)
    r.handle(T, _p(), now=1000)
    assert r.list(now=1100)[0]["online"] is True
    assert r.list(now=1300)[0]["online"] is False
    r.handle(T, _p(ip="192.0.2.41"), now=1400)
    n = r.list(now=1400)[0]
    assert n["online"] and n["ip"] == "192.0.2.41" and n["first_seen"] == 1000
    r.handle(T, b"")                       # the retained topic cleared
    assert r.list() == []


def test_saved_and_loaded(tmp_path):
    r = Registry(tmp_path / "n.json")
    r.handle(T, _p(), now=5)
    r.save()
    assert Registry(tmp_path / "n.json").list(now=6)[0]["mac"] == "a1b2c3d4e5f6"


def test_build_log_lines_lose_terminal_colours():
    from app.builds import BuildJob
    j = BuildJob("x.yaml")
    j.add("\x1b[32mINFO ok\x1b[0m\n")
    j.add("\\033[32mINFO Successfully compiled program.\\033[0m")
    assert j.lines == ["INFO ok", "INFO Successfully compiled program."]


def test_the_will_says_offline_at_once_and_an_announce_brings_it_back(tmp_path):
    r = Registry(tmp_path / "n.json", offline_after_s=200)
    r.handle(T, _p(), now=1000)
    S = "mbg/nodes/A1B2C3D4E5F6/status"
    r.handle(S, b"online", now=1000)
    assert r.list(now=1010)[0]["online"] is True
    r.handle(S, b"offline", now=1020)                      # the broker's last will: the node dropped
    assert r.list(now=1021)[0]["online"] is False          # at once, not 200 s later
    r.handle(T, _p(), now=1080)                            # it came back and announced
    assert r.list(now=1081)[0]["online"] is True


def test_a_stale_retained_online_cannot_keep_a_node_alive(tmp_path):
    r = Registry(tmp_path / "n.json", offline_after_s=200)
    r.handle(T, _p(), now=1000)
    r.handle("mbg/nodes/A1B2C3D4E5F6/status", b"online", now=1000)
    assert r.list(now=1300)[0]["online"] is False           # no announcement for 300 s
    r.handle("mbg/nodes/A1B2C3D4E5F6/status", b"", now=1301)   # the retained status cleared
    assert "status" not in r.get("a1b2c3d4e5f6")


def test_states_listeners_and_what_goes_to_the_history(tmp_path):
    r = Registry(tmp_path / "n.json")
    told, hist = [], []
    stop = r.subscribe(lambda kind, mac, data: told.append((kind, mac, data.get("key"))))
    r.on_history = lambda kind, mac, fields: hist.append((kind, mac, fields))
    r.handle(T, _p(), now=1000)
    r.handle("mbg/nodes/A1B2C3D4E5F6/switch/relay_1/state", b"ON", now=1001)
    r.handle("mbg/nodes/ffffffffffff/switch/relay_1/state", b"ON", now=1001)     # an unknown node: ignored
    r.handle(T, _p(ip="192.0.2.99", build="b2"), now=1002)
    r.handle("mbg/nodes/A1B2C3D4E5F6/event", b'{"action":"restart","status":"done","detail":"restarting"}', now=1003)
    r.handle("mbg/nodes/A1B2C3D4E5F6/status", b"offline", now=1004)
    one = r.one("a1b2c3d4e5f6", now=1004)
    assert one["states"] == {"switch/relay_1": {"value": "ON", "at": 1001}}
    kinds = [(k, f) for k, _m, f in hist]
    assert kinds[0] == ("node.announced", {"first": True, "chip": "esp32", "image": None, "ip": "192.0.2.40",
                                           "build": None})
    assert ("node.announced", {"changed": {"ip": ["192.0.2.40", "192.0.2.99"], "build": [None, "b2"]}}) in kinds
    assert any(k == "node.command" and f["action"] == "restart" and f["status"] == "done" for k, f in kinds)
    assert ("node.status", {"status": "offline"}) in kinds
    assert "history" not in r.list(now=1004)[0]
    assert ("state", "a1b2c3d4e5f6", "switch/relay_1") in told and ("node", "a1b2c3d4e5f6", None) in told
    stop()
    r.handle(T, b"")
    assert told[-1][0] != "gone"                                           # unsubscribed
    assert r.one("a1b2c3d4e5f6") is None and r.states("a1b2c3d4e5f6") == {}


def test_an_update_result_is_a_deploy_result(tmp_path):
    r = Registry(tmp_path / "n.json")
    hist = []
    r.on_history = lambda kind, mac, fields: hist.append((kind, fields))
    r.handle(T, _p(build="b1"), now=0)
    r.mark("a1b2c3d4e5f6", pending={"id": "c1", "action": "update", "at": 0, "configuration": "x.yaml"})
    r.handle(T, _p(build="b2"), now=10)
    assert ("deploy.result", {"status": "done", "command_id": "c1", "configuration": "x.yaml", "build": "b2"}) in hist
    r.mark("a1b2c3d4e5f6", pending={"id": "c2", "action": "update", "at": 20})
    r.handle("mbg/nodes/A1B2C3D4E5F6/event", b'{"id":"c2","action":"update","status":"failed","detail":"x"}', now=21)
    assert hist[-1][0] == "deploy.result" and hist[-1][1]["status"] == "failed"


def test_history_kept_in_the_registry_before_is_dropped_on_load(tmp_path):
    import json as _j
    (tmp_path / "n.json").write_text(_j.dumps({"a1b2c3d4e5f6": {"mac": "a1b2c3d4e5f6", "history": [{"at": 1}]}}))
    assert "history" not in Registry(tmp_path / "n.json").get("a1b2c3d4e5f6")


def test_a_listener_that_fails_breaks_nothing(tmp_path):
    r = Registry(tmp_path / "n.json")
    r.subscribe(lambda *a: 1 / 0)
    r.handle(T, _p(), now=0)
    assert r.list(now=1)[0]["online"]


def test_announced_values_are_cleaned_before_any_page_shows_them():
    """the IP becomes a link on the page; a forged announcement
    must not be able to point it at another host, nor carry markup."""
    import json as _json
    from app.registry import parse_announce
    got = parse_announce("mbg/nodes/aabbccddeeff/announce", _json.dumps({
        "ip": "evil.example/x", "chip": "<b>esp32</b>", "image": "x\" onclick=\"y", "name": "boiler\nroom",
        "rssi": "-40", "uptime": 12, "firmware": "configured", "commands": "restart,update"}).encode())
    assert "ip" not in got and "chip" not in got and "image" not in got and "rssi" not in got
    assert got["name"] == "boilerroom" and got["uptime"] == 12 and got["commands"] == "restart,update"
    ok = parse_announce("mbg/nodes/aabbccddeeff/announce", _json.dumps({"ip": "192.168.1.5", "chip": "esp32"}).encode())
    assert ok["ip"] == "192.168.1.5" and ok["chip"] == "esp32"


# ── regressions ─────────────────────────────────────────
def test_a_retained_announcement_says_who_not_that_it_is_alive(tmp_path):
    """what the broker kept, delivered on (re)subscribing."""
    r = Registry(tmp_path / "n.json", offline_after_s=200)
    r.handle(T, _p(build="b1"), now=1000, retained=True)
    n = r.list(now=1001)[0]
    assert n["build"] == "b1" and n["online"] is False
    r.handle("mbg/nodes/A1B2C3D4E5F6/status", b"offline", now=1002)
    r.handle(T, _p(build="b1"), now=1003, retained=True)          # either order: still offline
    assert r.list(now=1004)[0]["online"] is False
    r.handle(T, _p(build="b1"), now=1005)                          # the node speaking now
    assert r.list(now=1006)[0]["online"] is True


def test_a_retained_announcement_never_completes_an_update(tmp_path):
    r = Registry(tmp_path / "n.json")
    r.handle(T, _p(build="b1"), now=0)
    r.mark("a1b2c3d4e5f6", pending={"id": "c1", "action": "update", "at": 0, "from": "b1"})
    r.handle(T, _p(build="b2"), now=5, retained=True)
    assert r.get("a1b2c3d4e5f6")["pending"]["id"] == "c1"


def test_a_failed_save_is_written_by_the_next_one(tmp_path, monkeypatch):
    """what is marked saved is what reached the file."""
    from pathlib import Path
    r = Registry(tmp_path / "n.json")
    r.handle(T, _p(build="b1"), now=0)
    real = Path.write_text

    def full(self, *a, **kw):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(Path, "write_text", full)
    import pytest
    with pytest.raises(OSError):
        r.save()
    monkeypatch.setattr(Path, "write_text", real)
    r.save()
    assert "a1b2c3d4e5f6" in Registry(tmp_path / "n.json")._nodes


# ── ONEWIRE-TRUNC-1 (2026-11-25): a 1-Wire report is a document ─────────────
def test_a_one_wire_report_of_six_sensors_is_kept_whole(tmp_path):
    """Cut at 200 characters the report of a node with six sensors no longer
    parsed, and the node page said "not found" for every one of them."""
    r = Registry(tmp_path / "n.json")
    r.handle(T, _p(build="b1"), now=0)
    found = [{"address": f"0x{i:02x}00000000000128", "family": "DS18B20"} for i in range(6)]
    report = json.dumps({"found": found, "uptime": 1234}).encode()
    assert len(report) > 200
    r.handle_state("mbg/nodes/a1b2c3d4e5f6/onewire/ow_1/state", report, now=1)
    assert json.loads(r.states("a1b2c3d4e5f6")["onewire/ow_1"]["value"])["found"] == found


def test_an_entity_state_is_still_cut_at_200(tmp_path):
    r = Registry(tmp_path / "n.json")
    r.handle(T, _p(build="b1"), now=0)
    r.handle_state("mbg/nodes/a1b2c3d4e5f6/sensor/t1/state", b"9" * 500, now=1)
    assert len(r.states("a1b2c3d4e5f6")["sensor/t1"]["value"]) == 200
