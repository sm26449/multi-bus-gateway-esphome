"""Staged updates (app/rollout.py): one node at a time, each back on its new
build before the next; the first failure stops the rest."""
import asyncio

from app.rollout import Rollout

A, B, C = "aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"


class Fleet:
    """Nodes that answer an update the way each is told to."""

    def __init__(self, **how):
        self.how = how                       # mac → done | failed | silent | offline | current | nobuild
        self.view = {m: {"mac": m, "online": h != "offline",
                         "firmware_state": {"state": "up_to_date" if h == "current" else "update_available"}}
                     for m, h in how.items()}
        self.sent = []

    def node(self, mac):
        return self.view.get(mac)

    async def send(self, node):
        mac = node["mac"]
        if self.how[mac] == "nobuild":
            raise ValueError("no build of its configuration yet")
        self.sent.append(mac)
        cid = f"id-{mac[:2]}"
        v = self.view[mac]
        v["pending"] = {"id": cid}
        h = self.how[mac]
        if h in ("done", "failed"):
            v.pop("pending")
            v["last_event"] = {"id": cid, "status": h, "detail": "running its new build" if h == "done" else "the update failed"}
        return cid


def run(fleet, macs, **kw):
    r = Rollout(macs, "admin")
    asyncio.run(r.run(fleet.node, fleet.send, timeout_s=kw.get("timeout_s", 0.05), poll_s=0.01))
    return r


def test_every_node_in_turn_when_all_come_back():
    f = Fleet(**{A: "done", B: "done", C: "done"})
    r = run(f, [A, B, C])
    assert f.sent == [A, B, C] and r.status == "done"
    assert [n["status"] for n in r.nodes] == ["done", "done", "done"]


def test_the_first_failure_stops_the_rest():
    f = Fleet(**{A: "done", B: "failed", C: "done"})
    r = run(f, [A, B, C])
    assert f.sent == [A, B] and r.status == "stopped"
    assert [n["status"] for n in r.nodes] == ["done", "failed", "not started"]
    assert "the update failed" in r.nodes[1]["detail"] and B in r.reason


def test_a_node_that_does_not_come_back_stops_it():
    f = Fleet(**{A: "silent", B: "done"})
    r = run(f, [A, B])
    assert f.sent == [A] and r.status == "stopped" and "did not come back" in r.nodes[0]["detail"]


def test_offline_current_and_unbuilt_nodes_are_skipped_not_failures():
    f = Fleet(**{A: "offline", B: "current", C: "nobuild"})
    r = run(f, [A, B, C])
    assert f.sent == [] and r.status == "done"
    assert [(n["status"], n["detail"]) for n in r.nodes] == [
        ("skipped", "offline"), ("skipped", "already up to date"), ("skipped", "no build of its configuration yet")]


def test_cancel_stops_before_the_next_node():
    f = Fleet(**{A: "done", B: "done"})
    r = Rollout([A, B], "admin")

    async def go():
        async def send(node):
            r.cancel_asked = True             # asked while the first one updates
            return await f.send(node)
        await r.run(f.node, send, timeout_s=0.05, poll_s=0.01)
    asyncio.run(go())
    assert f.sent == [A] and r.status == "cancelled" and r.nodes[1]["status"] == "waiting"


def test_the_route_starts_one_rollout_at_a_time(tmp_path):
    import json

    from fastapi.testclient import TestClient

    from app.main import create_app

    from .conftest import ADMIN, VIEWER, FakeDashboard, make_settings
    app = create_app(make_settings(tmp_path), client=FakeDashboard(), start_mqtt=False)
    with TestClient(app) as c:
        app.state.publish = lambda *a, **k: None
        app.state.registry.handle(f"mbg/nodes/{A}/announce", json.dumps(
            {"name": "a", "chip": "esp32", "firmware": "configured", "image": "a",
             "commands": "restart,update,factory_reset"}).encode())
        assert c.get("/nodes/api/rollouts/current", headers=VIEWER).json() is None
        r = c.post("/nodes/api/nodes/commands", json={"action": "update", "macs": [A]}, headers=ADMIN).json()
        assert r["rollout"]
        cur = c.get("/nodes/api/rollouts/current", headers=VIEWER).json()
        assert cur["id"] == r["rollout"] and cur["nodes"][0]["mac"] == A
        assert c.post("/nodes/api/rollouts/current/cancel", headers=VIEWER).status_code == 403


# ── regressions ─────────────────────────────────────────
def test_a_node_without_an_update_to_install_is_skipped():
    """unknown or build needed — the update could never be confirmed."""
    f = Fleet(**{A: "done", B: "done"})
    f.view[A]["firmware_state"] = {"state": "unknown", "detail": "the node's build time cannot be read"}
    f.view[B]["firmware_state"] = {"state": "build_needed", "detail": "the configuration changed since its last build"}
    r = run(f, [A, B])
    assert f.sent == [] and r.status == "done"
    assert all(n["status"] == "skipped" and n["detail"].startswith("no update to install") for n in r.nodes)


def test_done_counts_only_once_the_node_is_seen_online():
    """the next node waits for this one to be running."""
    f = Fleet(**{A: "done"})
    real = f.send

    async def send(node):
        cid = await real(node)
        f.view[A]["online"] = False
        return cid
    r = Rollout([A], "admin")
    asyncio.run(r.run(f.node, send, timeout_s=0.05, poll_s=0.01))
    assert r.status == "stopped" and "did not come back" in r.nodes[0]["detail"]
