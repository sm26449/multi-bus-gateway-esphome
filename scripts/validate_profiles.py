#!/usr/bin/env python3
"""ESPHome's own validation (`esphome config`) of every built-in board profile,
or of the profile files given: each board with everything on (its fixed IO and
a bridge on each bus: nodespec.full_spec), rendered as the wizard would with this
repository's node core, checked
by the compiler container's ESPHome. Optionally compiled (--compile).

Runs on the host that has the compiler (docker exec), in the container named by
COMPILER_CONTAINER (default mbg-esphome-compiler). Works in a folder of its own
under the compiler's /config, with made-up secrets (the deployed ones are never
read), and removes it at the end.

  python3 scripts/validate_profiles.py [--compile] [profile.json …]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app import boards, bootstrap, nodespec  # noqa: E402

COMPILER = os.environ.get("COMPILER_CONTAINER", "mbg-esphome-compiler")
WORK = "/config/.mbg-validate"
ENV = ("b=/cache/platformio; export PLATFORMIO_PLATFORMS_DIR=$b/platforms PLATFORMIO_PACKAGES_DIR=$b/packages "
       "PLATFORMIO_CACHE_DIR=$b/cache ESPHOME_ESP_IDF_PREFIX=/cache/idf ESPHOME_SDK_NRF_PREFIX=/cache/sdk-nrf "
       "ESPHOME_ARDUINO8266_PREFIX=/cache/arduino8266; "
       "[ -d /build ] && export ESPHOME_BUILD_PATH=/build; ")


def sh(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--compile", action="store_true", help="also compile each one (slow)")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    chips = boards.load_chips()
    profiles = boards.load_profiles(chips=chips)
    extra = [json.loads(Path(f).read_text()) for f in a.files]
    for p in extra:
        profiles[p["id"]] = p
    todo = extra or [p for p in profiles.values() if not p.get("generic")]
    sh("docker", "exec", COMPILER, "mkdir", "-p", f"{WORK}/.mbg-components")
    for comp in (REPO / "firmware/components").iterdir():
        sh("docker", "cp", str(comp), f"{COMPILER}:{WORK}/.mbg-components/")
    bad = 0
    try:
        with tempfile.TemporaryDirectory() as tmp:
            # this repository's node core, not the one deployed: a change to
            # the core is checked here before it reaches a node
            secrets = Path(tmp) / "secrets.yaml"
            secrets.write_text("".join(f'{k}: "validate-only"\n' for k in bootstrap.SECRET_KEYS))
            sh("docker", "cp", str(secrets), f"{COMPILER}:{WORK}/secrets.yaml")
            core = Path(tmp) / bootstrap.CORE_FILE
            core.write_text(bootstrap.core_yaml("192.0.2.10", 1883, "http://192.0.2.10:8091"))
            sh("docker", "cp", str(core), f"{COMPILER}:{WORK}/{bootstrap.CORE_FILE}")
            for p in sorted(todo, key=lambda p: p["id"]):
                name = "v-" + re.sub(r"[^a-z0-9]+", "-", p["id"])[:22]
                spec = nodespec.full_spec(p, name, "aabbccddeeff")
                errs, _ = nodespec.check(spec, profiles, chips)
                if errs:
                    print(f"FAIL {p['id']}: the wizard's checks: {errs}")
                    bad += 1
                    continue
                f = Path(tmp) / f"{name}.yaml"
                f.write_text(nodespec.render(spec, profiles, "192.0.2.10", 1883, "http://192.0.2.10:8091"))
                sh("docker", "cp", str(f), f"{COMPILER}:{WORK}/{f.name}")
                verb = "compile" if a.compile else "config"
                r = sh("docker", "exec", COMPILER, "bash", "-c", f"{ENV}esphome {verb} {WORK}/{f.name} 2>&1", check=False)
                out = re.sub(r"\x1b\[[0-9;]*[mK]", "", r.stdout).replace("\r", "\n")
                if r.returncode == 0:
                    size = re.search(r"Flash: \[.*?\]\s+([\d.]+%)", out)
                    print(f"ok   {p['id']} ({len(spec['io'])} IO){' flash ' + size.group(1) if size else ''}")
                else:
                    bad += 1
                    why = [x for x in out.splitlines() if re.search(r"ERROR|error:|Failed config|\[source", x)]
                    print(f"FAIL {p['id']}:\n  " + "\n  ".join(why[:12]))
    finally:
        sh("docker", "exec", COMPILER, "rm", "-rf", WORK, check=False)
        for p in todo:
            name = "v-" + re.sub(r"[^a-z0-9]+", "-", p["id"])[:22]
            sh("docker", "exec", COMPILER, "rm", "-rf", f"/data/build/{name}",
               f"/data/storage/{name}.yaml.json", f"/data/storage/{name}.yaml.validated.json", check=False)
    print(f"{len(todo) - bad} valid, {bad} failed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
