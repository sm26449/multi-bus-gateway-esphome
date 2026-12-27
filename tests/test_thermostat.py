"""A local thermostat on a relay: a frost guard in mode "always"
(docs/adr/0013-local-thermostat-guard.md)."""
import copy

import pytest

from app import mbg, nodespec
from tests.test_annunciation import CHIPS, PROFILES, check, plant, loaded, render

A1, A2 = "0x2200000000000228", "0x3300000000000328"


def thermo(**guard):
    spec = plant(sensor_address=A1)
    spec["io"][7]["sensors"].append({"id": "t_pipe_2", "name": "Pipe end 2", "address": A2})
    spec["io"][2]["guard"] = {"sensor": "t_pipe", "more_sensors": ["t_pipe_2"],
                              "on_below": 4.0, "off_above": 8.0, "mode": "always", **guard}
    return spec


def _interval(y, rid="pipe_heater"):
    return next(x["then"][0]["lambda"] for x in loaded(y)["interval"] if f"// {rid}: local thermostat" in
                x["then"][0]["lambda"])


def _failsafe_loop(doc):
    script = next(s for s in doc["script"] if s["id"] == "mbg_failsafe")
    return script["then"][1]["while"]["then"]


# ── what stays as it was ─────────────────────────────────────────────────────
def test_a_guard_without_mode_is_the_failsafe_guard_byte_for_byte():
    a = plant(sensor_address=A1)
    b = copy.deepcopy(a)
    b["io"][2]["guard"]["mode"] = "failsafe"
    assert "mbg_th_" not in render(a)
    # an explicit "failsafe" changes the spec hash only, not what runs
    strip = lambda y: y[y.index("\n", y.index("spec ")):]        # noqa: E731
    assert strip(render(a)) == strip(render(b))


def test_the_same_spec_gives_the_same_bytes():
    assert render(thermo()) == render(thermo())


# ── the thermostat ───────────────────────────────────────────────────────────
def test_the_relay_has_a_mode_select_that_boots_auto_and_is_never_restored():
    doc = loaded(render(thermo()))
    sel = next(x for x in doc["select"] if x["id"] == "pipe_heater_mode")
    assert sel["name"] == "Pipe heater cable mode"
    assert sel["options"] == ["auto", "on", "off"]
    assert sel["initial_option"] == "auto" and sel["restore_value"] is False and sel["optimistic"] is True
    assert "id(mbg_th_pipe_heater_mode) = (int) i;" in sel["on_value"][0]["lambda"]
    assert {"id": "mbg_th_pipe_heater_mode", "type": "int", "initial_value": "0"} in doc["globals"]


def test_auto_follows_the_coldest_sensor_and_a_missing_one_means_on():
    body = _interval(render(thermo()))
    assert "for (float v : {id(t_pipe).state, id(t_pipe_2).state})" in body
    assert "else if (std::isnan(t) || v < t) t = v;" in body           # the coldest
    assert "if (missing || t < 4.0f) want = true;" in body
    assert "else if (t > 8.0f) want = false;" in body
    assert "bool want = id(pipe_heater).state;" in body               # between: as it is


def test_a_forced_mode_returns_to_auto_after_force_s():
    body = _interval(render(thermo(force_s=3600)))
    assert "if (m != 0 && now - id(mbg_th_pipe_heater_at) >= 3600000UL)" in body
    assert 'id(pipe_heater_mode).make_call().set_option("auto").perform();' in body
    assert ">= 43200000UL" in _interval(render(thermo()))               # 12 h by default


def test_the_thermostat_runs_whatever_mqtt_does():
    doc = loaded(render(thermo()))
    loop = _failsafe_loop(doc)
    assert {"switch.turn_off": "pipe_heater"} not in loop             # the fail-safe leaves it to its sensors
    assert {"switch.turn_off": "pump_c1"} in loop
    auto = [a["lambda"] for a in loop if "lambda" in a and "pipe_heater" in a["lambda"]]
    assert auto and 'set_option("auto")' in auto[0]                    # a forced OFF does not outlive the gateway
    assert "mbg_guarding" not in render(thermo())                       # no hand-back: it never stopped
    assert not any("if" in a for a in doc["mqtt"]["on_connect"])


def test_a_placeholder_sensor_reads_nan_so_auto_is_on():
    spec = thermo()
    spec["io"][7]["sensors"][1]["address"] = ""
    body = _interval(render(spec))
    assert "for (float v : {id(t_pipe).state, NAN})" in body
    _, warns = check(spec)
    assert any("t_pipe_2 has no address yet" in w for w in warns), warns


def test_it_warns_in_words():
    _, warns = check(thermo())
    w = next(w for w in warns if "local thermostat" in w)
    assert "coldest of t_pipe, t_pipe_2" in w and "ON below 4" in w and "OFF above 8" in w
    assert "returns to auto after 43200 s" in w


def test_it_needs_the_failsafe_that_ends_a_forced_mode():
    """A forced OFF must not outlive the gateway (review 2026-11-25)."""
    spec = thermo()
    spec["failsafe_s"] = 0
    errs, _ = check(spec)
    assert any("a local thermostat needs the fail-safe" in e for e in errs), errs


@pytest.mark.parametrize("change, error", [
    (lambda g: g.update(mode="sometimes"), "guard: mode is one of failsafe, always"),
    (lambda g: g.update(more_sensors="t_pipe_2"), "more_sensors is a list"),
    (lambda g: g.update(more_sensors=["nope"]), "guard: 'nope' is not a 1-Wire sensor"),
    (lambda g: g.update(more_sensors=["t_pipe"]), "a sensor is named twice"),
    (lambda g: g.update(force_s=10), "force_s is 60–86400 s"),
    (lambda g: g.update(mode="failsafe", force_s=600), "force_s is for mode always"),
    (lambda g: g.update(mode="failsafe"), "more_sensors is for mode always"),
])
def test_mistakes_are_refused_in_words(change, error):
    spec = thermo()
    change(spec["io"][2]["guard"])
    errs, _ = check(spec)
    assert any(error in e for e in errs), errs


# ── in MBG ───────────────────────────────────────────────────────────────────
def test_mbg_writes_the_mode_not_the_relay():
    tpl, _ = mbg.make_template(thermo(), PROFILES)
    regs = {r["name"]: r for r in tpl["device_template"]["registers"]}
    relay = next(r for r in regs.values() if r["topic"] == "~/switch/pipe_heater_cable/state")
    mode = next(r for r in regs.values() if r["topic"] == "~/select/pipe_heater_cable_mode/state")
    assert not relay.get("writable") and "write_topic" not in relay
    assert mode["write_topic"] == "~/select/pipe_heater_cable_mode/command"
    assert mode["enum"] == {"0": "auto", "1": "on", "2": "off"}
    cmds = tpl["device_template"].get("commands") or {}
    assert any(c["writes"][0]["register"] == mode["name"] for c in cmds.values())
    assert not any(c["writes"][0]["register"] == relay["name"] for c in cmds.values())


def test_every_entity_listed_is_in_the_configuration():
    spec = thermo()
    doc = loaded(render(spec))
    named = {(sec, x.get("name")) for sec in ("switch", "binary_sensor", "sensor", "number", "select")
             for x in doc.get(sec) or [] if isinstance(x, dict) and x.get("name")}
    assert {(e["component"], e["name"]) for e in nodespec.entities(spec, PROFILES)} == named


def test_chips_and_profiles_load():
    assert CHIPS and PROFILES
