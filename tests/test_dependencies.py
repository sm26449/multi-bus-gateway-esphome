"""The image installs requirements.lock: it must hold every
requirement, each pinned to one version."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _names(path):
    out = {}
    for line in (ROOT / path).read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            name = re.split(r"[<>=\[ ;]", line, 1)[0]
            out[name.lower().replace("_", "-")] = line
    return out


def test_the_lock_holds_every_requirement_pinned():
    lock, wanted = _names("requirements.lock"), _names("requirements.txt")
    assert set(wanted) <= set(lock), set(wanted) - set(lock)
    assert all(re.match(r"^[A-Za-z0-9_.-]+==[^=]+$", v) for v in lock.values())
    assert "jsonschema" in lock and "rpds-py" in lock          # the closure too, not only the top level


def test_the_image_installs_the_lock():
    df = (ROOT / "Dockerfile").read_text()
    assert "pip install --no-cache-dir --no-deps -r requirements.lock" in df
    assert "@sha256:" in (ROOT / "compiler" / "Dockerfile").read_text()
