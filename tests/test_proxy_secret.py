"""G10: the login headers are believed only from the proxy. Any container on the
gateway's network can write them; only the proxy knows PROXY_SECRET."""
import logging

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

from .conftest import ADMIN, VIEWER, make_settings

SECRET = "made-up-" * 4          # made up here: the export refuses a literal that looks real
PROXY = {"X-Mbg-Proxy-Secret": SECRET}


@pytest.fixture
def guarded(tmp_path, dash):
    with TestClient(create_app(make_settings(tmp_path, proxy_secret=SECRET), client=dash, start_mqtt=False)) as c:
        yield c


@pytest.mark.parametrize("sent", [
    {},
    {"X-Mbg-Proxy-Secret": ""},
    {"X-Mbg-Proxy-Secret": SECRET[:-1]},
    {"X-Mbg-Proxy-Secret": SECRET + "0"},
    {"X-Mbg-Proxy-Secret": SECRET.upper()},
    {"X-Mbg-Proxy-Secret": b"\xc3\xa9\xff"},                # not ASCII: refused, not a server error
])
def test_forged_login_headers_without_the_secret_are_refused(guarded, sent):
    for path in ("/nodes/", "/nodes/api/whoami", "/nodes/api/status", "/nodes/api/nodes", "/nodes/api/backup",
                 "/nodes/api/node-login", "/nodes/docs/history.md"):
        r = guarded.get(path, headers={**ADMIN, **sent})
        assert r.status_code == 401, (path, r.status_code)
    assert guarded.post("/nodes/api/bootstrap/esp32", headers={**ADMIN, **sent}).status_code == 401


def test_the_refusal_says_what_is_wrong_and_never_the_secret(guarded):
    r = guarded.get("/nodes/api/whoami", headers={**ADMIN, "X-Mbg-Proxy-Secret": "a-wrong-one"})
    assert r.status_code == 401 and "X-Mbg-Proxy-Secret" in r.text
    assert SECRET not in r.text and "a-wrong-one" not in r.text


def test_the_proxys_requests_keep_their_role(guarded):
    assert guarded.get("/nodes/api/whoami", headers={**ADMIN, **PROXY}).json() == {"user": "admin", "role": "admin"}
    assert guarded.get("/nodes/api/whoami", headers={**VIEWER, **PROXY}).json()["role"] == "viewer"
    assert guarded.post("/nodes/api/bootstrap/esp32", headers={**VIEWER, **PROXY}).status_code == 403


def test_the_secret_alone_is_not_a_login(guarded):
    assert guarded.get("/nodes/api/whoami", headers=PROXY).status_code == 401


def test_the_comparison_is_constant_time(guarded, monkeypatch):
    import hmac
    seen, real = [], hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: seen.append((a, b)) or real(a, b))
    guarded.get("/nodes/api/whoami", headers={**ADMIN, "X-Mbg-Proxy-Secret": "x"})
    assert seen == [(b"x", SECRET.encode())]


def test_with_the_secret_set_nothing_is_reported(guarded):
    assert guarded.get("/nodes/api/health").json() == {"ok": True, "service": guarded.app.version}
    s = guarded.get("/nodes/api/status", headers={**ADMIN, **PROXY})
    assert not [p for p in s.json()["problems"] if "PROXY_SECRET" in p] and SECRET not in s.text


def test_an_installation_without_the_secret_works_and_says_so(tmp_path, dash, caplog):
    with caplog.at_level(logging.WARNING), \
         TestClient(create_app(make_settings(tmp_path), client=dash, start_mqtt=False)) as c:
        assert c.get("/nodes/api/whoami", headers=ADMIN).json()["role"] == "admin"
        h = c.get("/nodes/api/health")
        assert h.status_code == 200 and h.json()["ok"] is True          # it works: the container stays healthy
        assert any("PROXY_SECRET is not set" in w for w in h.json()["warnings"])
        assert any("PROXY_SECRET is not set" in p
                   for p in c.get("/nodes/api/status", headers=ADMIN).json()["problems"])
        # an administrator's to fix: a viewer is not told how to become admin
        assert not any("PROXY_SECRET" in p for p in c.get("/nodes/api/status", headers=VIEWER).json()["problems"])
        assert c.post("/nodes/api/bootstrap/esp32", headers=ADMIN).status_code == 200      # said, never blocking
    assert "PROXY_SECRET is not set" in caplog.text


def test_a_short_secret_is_enforced_and_reported(tmp_path, dash):
    with TestClient(create_app(make_settings(tmp_path, proxy_secret="short"), client=dash, start_mqtt=False)) as c:
        assert c.get("/nodes/api/whoami", headers=ADMIN).status_code == 401
        r = c.get("/nodes/api/status", headers={**ADMIN, "X-Mbg-Proxy-Secret": "short"}).json()
        assert any("PROXY_SECRET is shorter than" in p for p in r["problems"])


def test_a_test_copy_without_a_login_needs_no_secret(tmp_path, dash):
    s = make_settings(tmp_path, auth_mode="none")
    with TestClient(create_app(s, client=dash, start_mqtt=False)) as c:
        assert c.get("/nodes/api/whoami").json()["role"] == "admin"
        assert "warnings" not in c.get("/nodes/api/health").json()


def test_the_secret_comes_from_the_environment(monkeypatch):
    from app.settings import Settings
    monkeypatch.setenv("PROXY_SECRET", f" {SECRET}\n")
    s = Settings()
    assert s.proxy_secret == SECRET and SECRET not in repr(s)
