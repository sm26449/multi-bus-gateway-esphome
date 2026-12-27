"""What docker-compose.yml and the proxy examples must keep: the page has no
login of its own, so it is never published, and a proxy replaces its headers."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]


def test_only_the_downloads_and_the_proxy_are_published():
    ports = {name: s.get("ports", []) for name, s in SERVICES.items()}
    assert ports.pop("mbg-esphome") == ["${OTA_BIND:-0.0.0.0}:${OTA_PORT:-8091}:8091"]
    assert ports.pop("proxy") == ["${HTTPS_BIND:-0.0.0.0}:${HTTPS_PORT:-443}:443"]
    assert not any(ports.values()), ports
    assert not any("network_mode" in s for s in SERVICES.values())


def test_the_service_always_asks_for_the_gateways_login():
    assert SERVICES["mbg-esphome"]["environment"]["AUTH_MODE"] == "forward"


def test_the_compiler_shares_a_network_with_the_service_only():
    assert SERVICES["esphome-compiler"]["networks"] == ["compiler"]
    assert [n for n, s in SERVICES.items() if "compiler" in s["networks"]] == ["mbg-esphome", "esphome-compiler"]


def test_no_secret_has_a_default():
    env = (ROOT / ".env.example").read_text()
    for name in ("COMPILER_TOKEN", "PROXY_SECRET", "MQTT_PASSWORD", "NODE_MQTT_PASSWORD"):
        assert re.search(rf"^{name}=$", env, re.M), name
        assert f"${{{name}:?" in SERVICES["mbg-esphome"]["environment"][name]
    assert "MBG_TOKEN=\n" in env


def test_the_proxy_waits_for_the_login_check():
    assert SERVICES["proxy"]["depends_on"]["login-check"] == {"condition": "service_completed_successfully"}
    assert "@sha256:" in SERVICES["proxy"]["image"]


def test_traefik_replaces_both_headers():
    text = (ROOT / "examples/traefik/dynamic/nodes.yml").read_text()
    # Traefik reads the file as a template first: braces in a comment break it whole
    assert not [ln for ln in text.splitlines() if ln.lstrip().startswith("#") and "{{" in ln]
    http = yaml.safe_load(text)["http"]
    assert http["middlewares"]["mbg-login"]["forwardAuth"]["authResponseHeaders"] == ["X-Mbg-User", "X-Mbg-Role"]
    to_us = [r for r in http["routers"].values() if r["service"] == "mbg-esphome"]
    # the login first, then the secret that says the request came through this proxy (security.md, G10)
    assert to_us and all(r["middlewares"] == ["mbg-login", "mbg-proxy-secret"] for r in to_us)
    sent = http["middlewares"]["mbg-proxy-secret"]["headers"]["customRequestHeaders"]
    assert sent == {"X-Mbg-Proxy-Secret": '{{ env "PROXY_SECRET" }}'}
    gateway = [r for r in http["routers"].values() if r["service"] != "mbg-esphome"]
    assert gateway and not any("mbg-proxy-secret" in r.get("middlewares", []) for r in gateway)


def test_the_service_and_the_proxy_share_a_required_secret():
    for name in ("mbg-esphome", "proxy"):
        assert SERVICES[name]["environment"]["PROXY_SECRET"].startswith("${PROXY_SECRET:?"), name
    others = [n for n, s in SERVICES.items() if "PROXY_SECRET" in s.get("environment", {})]
    assert others == ["mbg-esphome", "proxy"]


def test_caddy_drops_the_clients_headers_before_it_asks():
    text = (ROOT / "examples/caddy/Caddyfile").read_text()
    asks = text.index("forward_auth multi")
    assert text.index("route {") < text.index("request_header -X-Mbg-User")      # else Caddy sorts the lines
    assert text.index("request_header -X-Mbg-User") < asks and text.index("request_header -X-Mbg-Role") < asks
    assert "copy_headers X-Mbg-User X-Mbg-Role" in text and asks < text.index("reverse_proxy mbg-esphome:8090")


def test_caddy_sends_the_secret_to_this_service_only():
    text = (ROOT / "examples/caddy/Caddyfile").read_text()
    ours = text[text.index("reverse_proxy mbg-esphome:8090"):text.index("reverse_proxy multi-bus-gateway")]
    assert "header_up X-Mbg-Proxy-Secret {env.PROXY_SECRET}" in ours
    assert text.count("PROXY_SECRET}") == 1
