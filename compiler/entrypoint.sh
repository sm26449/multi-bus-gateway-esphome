#!/usr/bin/env bash
# multi-bus-gateway-esphome compiler: the stock image's toolchain cache setup
# (its /entrypoint.sh), then our server instead of the dashboard.
pio_cache_base=/config/.esphome/platformio
[[ -d /cache ]] && pio_cache_base=/cache/platformio
mkdir -p "${pio_cache_base}"
export PLATFORMIO_PLATFORMS_DIR="${pio_cache_base}/platforms"
export PLATFORMIO_PACKAGES_DIR="${pio_cache_base}/packages"
export PLATFORMIO_CACHE_DIR="${pio_cache_base}/cache"
export ESPHOME_ESP_IDF_PREFIX="$(dirname "${pio_cache_base}")/idf"
export ESPHOME_SDK_NRF_PREFIX="$(dirname "${pio_cache_base}")/sdk-nrf"
# the native toolchains of the ESP8266 and the host platform (ESPHome 2026.10)
export ESPHOME_ARDUINO8266_PREFIX="$(dirname "${pio_cache_base}")/arduino8266"
export ESPHOME_HOST_PREFIX="$(dirname "${pio_cache_base}")/host"
export ESPHOME_PLATFORMIO_CCACHE_DIR="$(dirname "${pio_cache_base}")/platformio-ccache"
[[ -d /build ]] && export ESPHOME_BUILD_PATH=/build
exec python3 /srv/server.py
