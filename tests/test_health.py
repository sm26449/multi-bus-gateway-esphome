"""Node health: restarts and logs from MQTT (app/registry.py), samples and the
alerts sent to alertd (app/health.py)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from app import health as health_mod
from app.health import Alertd, Health
from app.registry import Registry

MAC = "aabbccddee01"
T = f"mbg/nodes/{MAC}"


def _announce(reg, now, **kw):
    base = {"name": "boiler", "chip": "esp32", "firmware": "configured", "image": "boiler", "build": "b1",
            "uptime": 100, "commands": "restart,update,factory_reset,log_level"}
    reg.handle(f"{T}/announce", json.dumps({**base, **kw}).encode(), now=now)


def _registry(tmp_path):
    reg = Registry(Path(tmp_path) / "nodes.json")
    notes = []
    reg.on_history = lambda kind, mac, f: notes.append((kind, f))
    return reg, notes


# ── restarts and logs (the registry) ───────────────────────────────────────
def test_a_restart_is_noticed_from_the_boot_counter(tmp_path):
    reg, notes = _registry(tmp_path)
    _announce(reg, 1000, boots=4, uptime=500)
    _announce(reg, 1060, boots=4, uptime=560)
    assert not [n for n in notes if n[0] == "node.restarted"]
    _announce(reg, 1120, boots=5, uptime=8, reset="watchdog")
    r = [f for k, f in notes if k == "node.restarted"]
    assert r == [{"reset": "watchdog", "boots": 5, "uptime_before": 560}]


def test_an_older_core_restarts_by_its_uptime_and_an_update_is_not_a_restart(tmp_path):
    reg, notes = _registry(tmp_path)
    _announce(reg, 1000, uptime=900)
    _announce(reg, 1060, uptime=5)
    assert [f["reset"] for k, f in notes if k == "node.restarted"] == ["unknown"]
    _announce(reg, 1120, uptime=1, build="b2")                     # a new build: the update's own event
    assert len([1 for k, _ in notes if k == "node.restarted"]) == 1


def test_log_lines_are_kept_plain_and_bounded(tmp_path):
    reg, _ = _registry(tmp_path)
    seen = []
    reg.subscribe(lambda kind, mac, data: seen.append(kind))
    reg.handle("mbg/nodes/aaaaaaaaaaaa/log", b"[W][x]: not a known node", now=1)
    assert reg.logs("aaaaaaaaaaaa") == []
    _announce(reg, 1000)
    reg.handle(f"{T}/log", b"\x1b[0;33m[W][wifi:123]: weak signal\x1b[0m", now=1001)
    assert reg.logs(MAC) == [{"at": 1001, "level": "warn", "line": "[W][wifi:123]: weak signal"}]
    assert "log" in seen
    for i in range(400):
        reg.handle(f"{T}/log", f"[D][x]: {i}".encode(), now=2000 + i)
    assert len(reg.logs(MAC)) == 300 and reg.logs(MAC)[-1]["line"] == "[D][x]: 399"


# ── alerts (health) ──────────────────────────────────────────────────────
class FakeAlertd(Alertd):
    def __init__(self):
        super().__init__("http://alertd:5090", "k")
        self.fired = []

    def fire(self, type_, context, done=None):
        self.fired.append((type_, context))
        if done:
            done(True, "sent")


def _health(tmp_path, offline_s=300):
    hist = []
    h = Health(Path(tmp_path) / "health.json", FakeAlertd(), offline_s, on_history=lambda k, m, f: hist.append((k, f)))
    return h, hist


def node(online=True, last_seen=0, firmware="configured", **kw):
    return {"mac": MAC, "online": online, "last_seen": last_seen, "firmware": firmware, "name": "boiler",
            "config": {"friendly_name": "Boiler room"}, "rssi": -60, "heap": 150000, **kw}


def test_offline_for_five_minutes_then_back(tmp_path):
    h, hist = _health(tmp_path)
    h.tick([node(last_seen=1000)], now=1000)
    h.tick([node(online=False, last_seen=1000)], now=1200)        # seen offline (silence): the outage starts
    h.tick([node(online=False, last_seen=1000)], now=1450)
    assert h.alertd.fired == []                                   # 250 s offline: not yet
    h.tick([node(online=False, last_seen=1000)], now=1501)
    h.tick([node(online=False, last_seen=1000)], now=1600)        # once
    assert [t for t, _ in h.alertd.fired] == ["mbg_node_offline"]
    assert h.alertd.fired[0][1]["node"] == "Boiler room" and h.alertd.fired[0][1]["minutes"] == 5
    h.tick([node(last_seen=1700)], now=1700)
    assert [t for t, _ in h.alertd.fired] == ["mbg_node_offline", "mbg_node_online"]
    assert [k for k, _ in hist] == ["node.alert", "node.alert"] and hist[0][1]["sent"] is True


def test_a_node_being_set_up_is_not_alerted_on(tmp_path):
    h, _ = _health(tmp_path)
    h.tick([node(firmware="bootstrap", last_seen=0)], now=0)
    h.tick([node(online=False, firmware="bootstrap", last_seen=0)], now=10000)
    assert h.alertd.fired == []


def test_flapping(tmp_path):
    h, _ = _health(tmp_path)
    t = 1000
    for _ in range(3):
        h.tick([node(last_seen=t)], now=t)
        h.tick([node(online=False, last_seen=t)], now=t + 60)
        t += 120
    assert [x for x, _ in h.alertd.fired] == ["mbg_node_flapping"]
    h.tick([node(last_seen=t)], now=t)
    h.tick([node(online=False, last_seen=t)], now=t + 60)        # again within the hour: not repeated
    assert [x for x, _ in h.alertd.fired] == ["mbg_node_flapping"]


def test_a_crash_and_a_restart_loop(tmp_path):
    h, _ = _health(tmp_path)
    h.observe("node.restarted", MAC, {"reset": "software"}, node(), now=1000)
    assert h.alertd.fired == []                                   # a restart asked for
    h.observe("node.restarted", MAC, {"reset": "panic"}, node(), now=1100)
    assert [x for x, _ in h.alertd.fired] == ["mbg_node_crashed"]
    h.observe("node.restarted", MAC, {"reset": "brownout"}, node(), now=1200)
    assert [x for x, _ in h.alertd.fired] == ["mbg_node_crashed", "mbg_node_restarting"]   # a crash again within 30 min: once
    assert h.of(MAC)["restarts"] == [[1000, "software"], [1100, "panic"], [1200, "brownout"]]


def test_samples_every_ten_minutes_and_kept_across_restarts(tmp_path):
    h, _ = _health(tmp_path)
    for t in range(0, 3600, 10):
        h.tick([node(last_seen=t, rssi=-50 - t // 600)], now=t)
    s = h.of(MAC, now=3600)["samples"]
    assert [x[0] for x in s] == [0, 600, 1200, 1800, 2400, 3000] and s[1][1] == -51
    h.save()
    again = Health(Path(tmp_path) / "health.json", FakeAlertd())
    assert again.of(MAC, now=3600)["samples"] == s


def test_the_last_day_is_a_day_by_time(tmp_path):
    h, _ = _health(tmp_path)
    for t in range(0, 7200, 600):
        h.tick([node(last_seen=t)], now=t)
    h.observe("node.status", MAC, {"status": "offline"}, node(), now=7200)
    week = 7200 + 7 * 86400                                # offline for a week since
    assert h.of(MAC, now=7300)["samples"] and h.of(MAC, now=7300)["offline"] == [7200]
    assert h.of(MAC, now=week)["samples"] == [] and h.of(MAC, now=week)["offline"] == []


def test_alertd_gets_its_fire_call(tmp_path):
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            got["path"], got["key"] = self.path, self.headers.get("X-API-Key")
            got["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(202)
            self.end_headers()
            self.wfile.write(b'{"status":"sent"}')

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    a = Alertd(f"http://127.0.0.1:{srv.server_port}", "secret-key")
    done = threading.Event()
    result = {}
    a.fire("mbg_node_offline", {"node": "Boiler"}, lambda ok, d: (result.update(ok=ok, d=d), done.set()))
    assert done.wait(5)
    assert result == {"ok": True, "d": "sent"} and a.sent == 1
    assert got == {"path": "/v1/fire", "key": "secret-key",
                   "body": {"type": "mbg_node_offline", "context": {"node": "Boiler"}, "source": "mbg-esphome"}}
    srv.server_close()


def test_without_alertd_nothing_is_sent():
    a = Alertd("", "")
    res = {}
    a.fire("mbg_node_offline", {}, lambda ok, d: res.update(ok=ok, d=d))
    assert a.configured is False and res["ok"] is False and "not set up" in res["d"]


def test_every_alert_type_is_documented():
    doc = (Path(__file__).resolve().parent.parent / "docs/health-and-alerts.md").read_text()
    for t in health_mod.TYPES:
        assert f"`{t}`" in doc, t


# ── the routes ─────────────────────────────────────────────────────────────
def test_log_level_and_health_routes(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    from .conftest import ADMIN, VIEWER, FakeDashboard, make_settings
    app = create_app(make_settings(tmp_path), client=FakeDashboard(), start_mqtt=False)
    sent = []
    with TestClient(app) as c:
        app.state.publish = lambda topic, payload, **kw: sent.append((topic, json.loads(payload)))
        _announce(app.state.registry, 1000, commands="restart,update,factory_reset")
        r = c.post(f"/nodes/api/nodes/{MAC}/log-level", json={"level": "debug"}, headers=ADMIN)
        assert r.status_code == 409 and "update it once" in r.json()["detail"]
        _announce(app.state.registry, 1060)
        assert c.post(f"/nodes/api/nodes/{MAC}/log-level", json={"level": "loud"}, headers=ADMIN).status_code == 422
        assert c.post(f"/nodes/api/nodes/{MAC}/log-level", json={"level": "debug"}, headers=VIEWER).status_code == 403
        operator = {"X-Mbg-User": "op", "X-Mbg-Role": "operator"}
        r = c.post(f"/nodes/api/nodes/{MAC}/log-level", json={"level": "debug", "minutes": 99}, headers=operator)
        assert r.status_code == 200 and r.json()["minutes"] == 60
        assert sent[-1][0] == f"{T}/cmd" and sent[-1][1]["action"] == "log_level" and sent[-1][1]["level"] == "debug"
        app.state.registry.handle(f"{T}/log", b"[E][x]: boom", now=1100)
        assert c.get(f"/nodes/api/nodes/{MAC}/log", headers=VIEWER).json()["lines"][-1]["level"] == "error"
        h = c.get(f"/nodes/api/nodes/{MAC}/health", headers=VIEWER).json()
        assert h["alerts_configured"] is False and h["samples"] == []
        assert c.get("/nodes/api/status", headers=VIEWER).json()["alerts"]["configured"] is False


# ── regressions, second set ───────────────────────────────────────────────
class DownAlertd(FakeAlertd):
    """alertd that does not take anything until told."""
    def __init__(self):
        super().__init__()
        self.up = False

    def fire(self, type_, context, done=None):
        self.fired.append((type_, context))
        if done:
            done(self.up, "sent" if self.up else "HTTP 503")


def test_blips_between_ticks_are_each_a_flap(tmp_path):
    h, _ = _health(tmp_path)
    n = node()
    h.tick([n], now=0)
    for t in (5, 15, 25):                                    # three will-driven drops, each back within seconds
        h.observe("node.status", MAC, {"status": "offline"}, n, now=t)
        h.observe("node.status", MAC, {"status": "online"}, n, now=t + 3)
    assert len(h.of(MAC, now=30)["offline"]) == 3            # a tick every 10 s saw none of them
    assert [t for t, _ in h.alertd.fired] == ["mbg_node_flapping"]


def test_an_outage_starts_when_the_node_goes_and_outlives_a_restart(tmp_path):
    h, _ = _health(tmp_path)
    h.tick([node(last_seen=900)], now=1000)
    h.observe("node.status", MAC, {"status": "offline"}, node(), now=1050)   # its will, 150 s after it last spoke
    h.save()
    h2, _ = _health(tmp_path)                                # the service restarts
    h2.tick([node(online=False, last_seen=900)], now=1300)
    assert h2.alertd.fired == []                             # 250 s since it went, not 400 since it spoke
    h2.tick([node(online=False, last_seen=900)], now=1351)
    assert [t for t, _ in h2.alertd.fired] == ["mbg_node_offline"] and h2.of(MAC)["down_since"] == 1050


def test_an_alert_alertd_did_not_take_is_not_sent_and_is_tried_again(tmp_path):
    hist = []
    h = Health(Path(tmp_path) / "health.json", DownAlertd(), 300, on_history=lambda k, m, f: hist.append((k, f)))
    h.tick([node(last_seen=0)], now=0)
    h.tick([node(online=False, last_seen=0)], now=10)
    h.tick([node(online=False, last_seen=0)], now=320)
    h.tick([node(online=False, last_seen=0)], now=330)       # within the retry time: not again
    assert [t for t, _ in h.alertd.fired] == ["mbg_node_offline"] and "mbg_node_offline" not in h.of(MAC)["alerted"]
    h.alertd.up = True
    h.tick([node(online=False, last_seen=0)], now=640)       # tried again, taken
    assert [t for t, _ in h.alertd.fired] == ["mbg_node_offline"] * 2 and h.of(MAC)["alerted"]["mbg_node_offline"] == 640
    h.tick([node(last_seen=700)], now=700)
    assert h.alertd.fired[-1][0] == "mbg_node_online"


def test_no_online_alert_after_an_offline_one_that_never_arrived(tmp_path):
    h, _ = _health(tmp_path)
    h.alertd = DownAlertd()
    h.tick([node(last_seen=0)], now=0)
    h.tick([node(online=False, last_seen=0)], now=10)
    h.tick([node(online=False, last_seen=0)], now=320)
    h.tick([node(last_seen=400)], now=400)
    assert [t for t, _ in h.alertd.fired] == ["mbg_node_offline"]
