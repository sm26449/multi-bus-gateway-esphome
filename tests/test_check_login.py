"""The proxy starts only in front of a gateway whose login is on."""
import http.server
import threading

import pytest

from app import check_login


@pytest.fixture
def gateway():
    class H(http.server.BaseHTTPRequestHandler):
        code = 401

        def do_GET(self):
            assert self.path == "/api/auth/forward"
            self.send_response(self.code)
            if self.code == 302:
                self.send_header("Location", "https://gateway.example.com/")
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield H, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


@pytest.mark.parametrize("code,want", [(401, True), (302, True), (200, False), (404, None), (500, None)])
def test_only_a_refusal_is_a_login(gateway, code, want):
    gateway[0].code = code
    assert check_login.verdict(gateway[1])[0] is want


@pytest.mark.parametrize("code,exit_code", [(401, 0), (200, 1), (404, 1)])
def test_the_exit_code(gateway, monkeypatch, code, exit_code):
    gateway[0].code = code
    monkeypatch.setenv("MBG_URL", gateway[1])
    monkeypatch.setenv("WAIT_S", "0.01")
    assert check_login.main() == exit_code


def test_no_gateway_is_not_a_login(monkeypatch):
    monkeypatch.setenv("MBG_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("WAIT_S", "0.01")
    assert check_login.main() == 1
