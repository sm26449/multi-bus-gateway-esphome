"""examples/generator-transfer: the logic against a simulated panel, and what its files promise each other.

The configuration itself runs in scripts/test_firmware.sh (generator)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "generator-transfer"
YAML = (EXAMPLE / "generator-transfer.yaml").read_text()
LOGIC = (EXAMPLE / "transfer.h").read_text()


@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
def test_the_logic_in_a_simulated_panel(tmp_path):
    out = tmp_path / "sim"
    subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(EXAMPLE),
                    str(REPO / "tests/generator_transfer/sim.cpp"), "-o", str(out)], check=True)
    r = subprocess.run([str(out), "200"], capture_output=True, text=True, timeout=50)
    assert r.returncode == 0 and "FAIL" not in r.stdout, r.stdout


def words(kind):
    """The texts of the states or the causes, in the order of the enum."""
    body = LOGIC.split(f"inline const char *text({kind} ")[1].split("};")[0]
    return re.findall(r'"([^"]+)"', body)


# what the gateway's template (generator_transfer_esp) shows for each number: changing the order here breaks it there
def test_the_numbers_keep_their_meaning():
    assert words("State") == ["starting up", "off", "on grid", "grid lost", "starting generator", "waiting to start again",
                              "warming up", "opening grid side", "closing generator side", "on generator",
                              "opening generator side", "cooling down", "test run", "fault"]
    assert words("Cause") == ["none", "generator did not start", "generator reports a fault", "generator stopped under load",
                              "grid contactor did not open", "generator contactor did not close",
                              "generator contactor did not open", "both contactors read closed",
                              "generator contactor not proven open", "inputs not readable",
                              "grid contactor did not close", "relays not reachable"]


def test_nothing_restarts_the_board_or_moves_a_relay_but_the_logic():
    assert YAML.count("reboot_timeout: 0s") == 2                      # wifi and mqtt
    assert "disabled: true" in YAML.split("\nsafe_mode:")[1][:40]      # it would wait there with the relays as they were
    assert "discovery: false" in YAML and "\napi:" not in YAML and "web_server" not in YAML and "\nswitch:" not in YAML
    assert "holds_grid() ? 0xFE : 0xFF" in YAML
    assert YAML.count("id(relays).write(") == 2                       # the logic's, and all off before an update


def test_an_unread_expander_is_never_taken_for_closed_contacts():
    assert "in.valid = id(inputs).write(&release, 1) == i2c::ERROR_OK && id(inputs).read(&di, 1) == i2c::ERROR_OK;" in YAML
    assert "taken = id(relays).write(&ry, 1) == i2c::ERROR_OK;" in YAML


@pytest.mark.parametrize("name", ["README.md", "README.ro.md"])
def test_the_guide_names_every_fault_state_and_time(name):
    text = (EXAMPLE / name).read_text()
    for w in words("Cause")[1:] + words("State")[2:5] + words("State")[6:12]:
        assert w in text, w
    for t in ("dead_time", "grid_back"):
        assert t in text and f"  {t}:" in YAML
