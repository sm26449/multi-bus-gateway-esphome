import pytest
from fastapi.testclient import TestClient

from app.esphome import EsphomeError, EsphomeNotFound
from app.main import create_app
from app.settings import Settings


class FakeDashboard:
    """The ESPHome dashboard, in memory."""

    def __init__(self):
        self.files = {}
        self.configured = [{"configuration": "boiler.yaml", "name": "boiler", "friendly_name": "Boiler",
                            "target_platform": "ESP32", "current_version": "2026.5.3"}]
        self.downloads_by = {"boiler.yaml": [{"file": "firmware.factory.bin"}, {"file": "firmware.ota.bin"}]}
        self.compiled = []
        self.exit_code = 0
        self.validate_code = 0
        self.down = False
        self.spawns = []          # what each compile was given besides the file (build, expect)
        self.hang = False         # a compile that never ends
        self.read_delay = 0.0     # get_config takes this long (two requests interleave)
        self.binary = b""         # appended to every image: two builds, two binaries

    def version(self):
        if self.down:
            raise EsphomeError("connection refused")
        return "2026.5.3"

    def devices(self):
        return {"configured": self.configured, "importable": []}

    def get_config(self, name):
        if self.down:
            raise EsphomeError("connection refused")
        if self.read_delay:
            import time
            time.sleep(self.read_delay)
        if name not in self.files:
            raise EsphomeNotFound("404")
        return self.files[name]

    def save_config(self, name, content):
        self.files[name] = content

    def components(self):
        from app.components import files_hash
        return {n: files_hash(fs) for n, fs in getattr(self, "comps", {}).items()}

    def put_component(self, name, files):
        self.comps = {**getattr(self, "comps", {}), name: files}

    def archive(self, name):
        if self.down or getattr(self, "archive_fails", False):
            raise EsphomeError("archiving failed: HTTP 500")
        self.archived = getattr(self, "archived", []) + [name]
        self.files.pop(name, None)

    def downloads(self, cfg):
        return self.downloads_by.get(cfg, [])

    def download_bin(self, cfg, file, download=""):
        return b"\xe9" + file.encode() + self.binary, file

    async def stream_command(self, command, configuration, port="OTA", extra=None):
        self.compiled.append((command, configuration))
        if command == "compile":
            self.spawns.append(extra or {})
            if self.hang:
                import asyncio
                yield {"event": "line", "data": "compiling, for ever\n"}
                await asyncio.sleep(3600)
        verb = "compiling" if command == "compile" else "validating"
        yield {"event": "line", "data": f"{verb} {configuration}\n"}
        yield {"event": "exit", "code": self.exit_code if command == "compile" else self.validate_code}


@pytest.fixture
def dash():
    return FakeDashboard()


def make_settings(tmp_path, **kw):
    base = dict(node_mqtt_host="192.0.2.10", mqtt_username="svc", mqtt_password="svcpass",
                node_mqtt_username="nodeuser", node_mqtt_password="nodepass",
                data_dir=tmp_path, auth_mode="forward")
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def client(tmp_path, dash):
    app = create_app(make_settings(tmp_path), client=dash, start_mqtt=False)
    with TestClient(app) as c:
        yield c


ADMIN = {"X-Mbg-User": "admin", "X-Mbg-Role": "admin"}
VIEWER = {"X-Mbg-User": "viewer", "X-Mbg-Role": "viewer"}
