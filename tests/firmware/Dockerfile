# The image the firmware tests run in: the compiler (same ESPHome) plus the
# gateway's Modbus client. Built by scripts/test_firmware.sh; tests run without network.
ARG BASE=mbg-esphome-compiler:latest
FROM ${BASE}
RUN pip install --no-cache-dir pymodbus==3.15.0
