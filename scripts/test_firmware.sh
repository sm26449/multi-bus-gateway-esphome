#!/usr/bin/env bash
# Our ESPHome components (firmware/components/) without hardware: built for
# ESPHome's host platform in an image made from the compiler (same ESPHome),
# then run in containers WITHOUT network against buses simulated on
# pseudo-terminals (tests/firmware/):
#   frames    the serial bridge: frames whole and apart, takeover, stale bytes
#   pymodbus  the gateway's own client through the serial bridge: 50 reads, an absent slave
#   buses     the generator's bus sections (host_config.py): RS485 over MQTT
#             (Modbus, raw, exceptions, read-only, fields and answers checked,
#             overflow), one owner of the line (late answers, takeover, flooding),
#             MBG and MQTT taking turns on one bus, CAN as SLCAN, decoded signals
#             (a flapping bit), sending and its allow-list, strict input, F
#   safety    what the generator's node does with its outputs (safety_config.py):
#             the fail-safe, the interlock, the frost guard, the local
#             thermostat, the buzzer, with a broker that comes and goes (6 minutes)
#   generator examples/generator-transfer as written (generator_config.py), with a panel played by the test
# Usage: scripts/test_firmware.sh [compiler image]   (default mbg-esphome-compiler:latest)
#        DOCKER_ARGS="--cpus=3" is added to every docker run
#        KEEP=1 keeps the work folder (configurations, build logs, firmware logs) and prints where
set -euo pipefail
BASE=${1:-mbg-esphome-compiler:latest}
REPO=$(cd "$(dirname "$0")/.." && pwd)
IMG=mbg-esphome-firmware-test
WORK=$(mktemp -d)
cleanup() {
  docker run --rm -v "$WORK":/out --entrypoint sh "$IMG" -c "chmod -R a+rwX /out" >/dev/null 2>&1 || true
  if [[ -n "${KEEP:-}" ]]; then echo "kept: $WORK"; else rm -rf "$WORK"; fi
}
trap cleanup EXIT
docker build -q --build-arg BASE="$BASE" -t "$IMG" "$REPO/tests/firmware" >/dev/null
cp "$REPO"/tests/firmware/serial_bridge_* "$REPO"/tests/firmware/{buses,safety,generator}.py "$WORK"/
python3 "$REPO/tests/firmware/host_config.py" > "$WORK/buses-host.yaml"
python3 "$REPO/tests/firmware/safety_config.py" > "$WORK/safety-host.yaml"
python3 "$REPO/tests/firmware/generator_config.py" > "$WORK/generator-host.yaml"
cp "$REPO/examples/generator-transfer/transfer.h" "$WORK"/
read -ra ARGS <<< "${DOCKER_ARGS:-}"
docker run --rm "${ARGS[@]}" --entrypoint bash -v "$REPO/firmware/components":/comp:ro \
  -v "$REPO/tests/firmware/components":/testcomp:ro -v "$WORK":/out "$IMG" -c '
  for y in serial_bridge_host buses-host safety-host generator-host; do
    esphome compile /out/$y.yaml > /out/compile-$y.log 2>&1 || { tail -40 /out/compile-$y.log; exit 1; }
  done'
SB=/out/.esphome/build/sb-host/.pioenvs/sb-host/program
BH=/out/.esphome/build/buses-host/.pioenvs/buses-host/program
SH=/out/.esphome/build/safety-host/.pioenvs/safety-host/program
GH=/out/.esphome/build/generator-host/.pioenvs/generator-host/program
run() { docker run --rm "${ARGS[@]}" --network none --entrypoint bash -v "$WORK":/out "$IMG" -c "timeout 600 python3 -I /out/$1 $2 /usr/local/lib/python3.14/site-packages"; }
echo "── frames";   run serial_bridge_frames.py "$SB"
echo "── pymodbus"; run serial_bridge_pymodbus.py "$SB"
echo "── buses";    run buses.py "$BH"
echo "── safety";   run safety.py "$SH"
echo "── generator"; run generator.py "$GH"
