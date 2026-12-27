"""Every built-in board profile (boards/*.json), used the way a user would: the
schema and the checks, a new configuration from the board (its fixed IO
pre-filled), a bridge on each of its buses, rendered. ESPHome's own validation
of the same configurations: scripts/validate_profiles.py."""
import pytest

from app import boards, nodespec

CHIPS = boards.load_chips()
PROFILES = boards.load_profiles(chips=CHIPS)
BUILTIN = sorted(p["id"] for p in PROFILES.values() if not p.get("generic"))
MAC = "aabbccddeeff"


def full_spec(board):
    """The board's fixed IO, plus one bridge per bus the chip can carry."""
    return nodespec.full_spec(board, "profile-check", MAC)


@pytest.mark.parametrize("pid", BUILTIN)
def test_a_builtin_profile_is_valid_and_complete(pid):
    p = boards.clean(PROFILES[pid])
    assert boards.validate(p, CHIPS) == []
    assert p.get("schema_version") == 2 and p.get("version") and p.get("revision") and p.get("identify")
    assert all(s.get("checked") for s in p["sources"]), "every source says when it was checked"
    left = {f["kind"] for f in nodespec.not_yet(p)}
    assert left <= {"buzzer", "ir_rx", "ir_tx", "rf_rx", "rf_tx"}, left


@pytest.mark.parametrize("pid", BUILTIN)
def test_a_builtin_profile_makes_a_valid_configuration(pid):
    board = PROFILES[pid]
    spec = full_spec(board)
    errs, _ = nodespec.check(spec, PROFILES, CHIPS)
    assert errs == [], errs
    y = nodespec.render(spec, PROFILES, "192.0.2.10", 1883, "http://192.0.2.10:8091")
    assert f"  board: {board['board']}\n" in y
    if board.get("network", "wifi") != "wifi":
        assert "\nethernet:\n" in y


def test_the_boards_readme_lists_every_builtin():
    from pathlib import Path
    text = (Path(boards.BOARDS_DIR) / "README.md").read_text()
    assert [pid for pid in BUILTIN if f"`{pid}`" not in text] == [], "run scripts/boards_table.py --write"
