#!/usr/bin/env bash
# The names of ESPHome's integrations, from the compiler image: ESPHome refuses
# an id equal to one ("ID 'spi' conflicts with the name of an esphome
# integration"), so the wizard and the profile checks refuse it first, in words.
# Run after every ESPHome upgrade (docs/operations.md), then commit the file.
#   scripts/gen_esphome_names.sh [image]   (default mbg-esphome-compiler:latest)
set -euo pipefail
IMG=${1:-mbg-esphome-compiler:latest}
OUT=$(cd "$(dirname "$0")/.." && pwd)/app/esphome_integrations.txt
docker run --rm --entrypoint python3 "$IMG" -c '
import esphome.components, esphome.const, os
d = os.path.dirname(esphome.components.__file__)
names = sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n)) and not n.startswith("_"))
print("# ESPHome", esphome.const.__version__, "integrations: an id may not be one of these (scripts/gen_esphome_names.sh)")
print("\n".join(names))' > "$OUT"
echo "$(grep -vc '^#' "$OUT") names → $OUT"
