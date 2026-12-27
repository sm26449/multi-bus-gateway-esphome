#!/usr/bin/env python3
# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""Generate boards/_chips/<family>.json — what every GPIO of a chip can do.

ESP32 family: from Espressif's machine-readable pin tables in esp-hal's
`esp-metadata` (MIT OR Apache-2.0), at a pinned commit, so the output is
reproducible and its provenance is recorded in each file. ESP8266: not in
esp-metadata; a hand-written table below, with its sources.

Facts the data does not encode (UART0, native USB, ADC2 caveats) are added as
notes here, each with its source. They become warnings in the wizard, never
blocks: ESPHome's own `validate` stays the authority.

    python3 scripts/gen_chips.py            # the pinned commit below
    python3 scripts/gen_chips.py --commit <sha>

Commit the regenerated files with the new commit in the message.
"""
from __future__ import annotations

import argparse
import json
import tomllib
import urllib.request
from pathlib import Path

ESP_HAL_COMMIT = "f8ad3c38ad9e1db5be6efe4845a441f0d5b5638b"     # 2026-10-09
RAW = "https://raw.githubusercontent.com/esp-rs/esp-hal/{commit}/esp-metadata/devices/{chip}/gpio.toml"
OUT = Path(__file__).resolve().parent.parent / "boards" / "_chips"
FAMILIES = ("esp32", "esp32s2", "esp32s3", "esp32c3", "esp32c6")

# what each esp-metadata limitation means for someone wiring a board
LIMITATION_TEXT = {
    "strapping": "strapping pin: its level at reset selects the boot mode — a load that pulls it at power-on can "
                 "stop the chip from booting, and it may toggle during boot",
    "input_only": "input only: no output, no internal pull-up or pull-down",
    "spi_flash": "wired to the module's flash: not usable",
    "spi_psram": "wired to the PSRAM on modules that have it (e.g. WROVER, …R2/R8): free only on modules without PSRAM",
    "octal_flash": "wired to octal flash on modules that have it (…N16R8 and similar): free only on quad-flash modules",
    "octal_psram": "wired to octal PSRAM on modules that have it (…R8): free only on modules without octal PSRAM",
    "usb_jtag": "the native USB (D-/D+): using it disables USB serial/JTAG — the board's own USB port stops working "
                "for logs and flashing",
    "esp32_pico_v3": "exists only on the ESP32-PICO-V3",
}
UNUSABLE = {"spi_flash", "esp32_pico_v3"}

# facts esp-metadata does not carry, with their sources
NOTES = {
    "esp32": {
        1: "UART0 TX: the boot log and USB-serial flashing use it",
        # esp-metadata marks 16 like 6–11 (spi_flash), true only for the
        # PICO-D4 / D2WD packages; on WROOM it is free, on WROVER it is PSRAM
        16: "flash on ESP32-PICO-D4 / D2WD packages, PSRAM on WROVER; free on WROOM modules",
        "_usable": {16: True},
        3: "UART0 RX: USB-serial flashing uses it",
        "_adc2": "ADC2 shares its hardware with Wi-Fi: on the ESP32 a read fails while Wi-Fi uses it — prefer ADC1 "
                 "(GPIO 32–39). Espressif ESP-IDF, ADC oneshot, \"Hardware Limitations\"",
        "_source": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/peripherals/gpio.html",
    },
    "esp32s2": {
        19: "native USB D-", 20: "native USB D+",
        43: "UART0 TX: the boot log uses it", 44: "UART0 RX",
        "_adc2": "ADC2 shares its hardware with Wi-Fi: reads can fail while Wi-Fi is busy — prefer ADC1",
        "_source": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32s2/api-reference/peripherals/gpio.html",
    },
    "esp32s3": {
        43: "UART0 TX: the boot log uses it", 44: "UART0 RX",
        "_adc2": "ADC2 is shared with Wi-Fi arbitration — prefer ADC1 (GPIO 1–10)",
        "_source": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/peripherals/gpio.html",
    },
    "esp32c3": {
        18: "native USB D-: using it disables the USB serial/JTAG port",
        19: "native USB D+: using it disables the USB serial/JTAG port",
        20: "UART0 RX", 21: "UART0 TX: the boot log uses it",
        "_adc2": "ADC2 (GPIO5) is not recommended on the ESP32-C3 (Espressif errata) — prefer ADC1 (GPIO 0–4)",
        "_source": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32c3/api-reference/peripherals/gpio.html",
    },
    "esp32c6": {
        12: "native USB D-: using it disables the USB serial/JTAG port",
        13: "native USB D+: using it disables the USB serial/JTAG port",
        16: "UART0 TX: the boot log uses it", 17: "UART0 RX",
        "_source": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/peripherals/gpio.html",
    },
}

# ESP8266 — not in esp-metadata. Sources: Espressif ESP8266EX datasheet (pin
# list, strapping), ESPHome esphome/components/esp8266/gpio.py (MIT): the
# flash pins 6–11 are refused, GPIO16 has no PWM and no interrupts.
ESP8266 = {
    "_source": "Espressif ESP8266EX datasheet; ESPHome esphome/components/esp8266/gpio.py",
    "pins": [
        {"gpio": 0, "limitations": ["strapping"], "note": "pulled low at reset = flashing mode; the BOOT/FLASH button"},
        {"gpio": 1, "note": "UART0 TX: the boot log and USB-serial flashing use it"},
        {"gpio": 2, "limitations": ["strapping"], "note": "must be high at boot; the on-module LED on many boards"},
        {"gpio": 3, "note": "UART0 RX: USB-serial flashing uses it"},
        {"gpio": 4}, {"gpio": 5},
        *({"gpio": n, "limitations": ["spi_flash"]} for n in range(6, 12)),
        {"gpio": 12}, {"gpio": 13}, {"gpio": 14},
        {"gpio": 15, "limitations": ["strapping"], "note": "must be low at boot (a pull-down on most boards)"},
        {"gpio": 16, "no_pwm": True, "no_interrupt": True,
         "note": "no PWM, no interrupts (pulse counters will not work); deep-sleep wake (wire to RST)"},
    ],
    "analog": {"pin": "A0", "note": "the only ADC: 0–1.0 V on the bare chip (many boards divide 3.3 V down to it)"},
}


def fetch(chip: str, commit: str) -> dict:
    with urllib.request.urlopen(RAW.format(commit=commit, chip=chip), timeout=30) as r:
        return tomllib.loads(r.read().decode())


def _pin_entry(p: dict, notes: dict) -> dict:
    lims = list(p.get("limitations") or [])
    analog = {str(v) for v in (p.get("analog") or {}).values()}
    adc = next((a for a in sorted(analog) if a.startswith(("ADC1_", "ADC2_"))), None)
    touch = next((a for a in sorted(analog) if a.startswith("TOUCH")), None)
    dac = next((a for a in sorted(analog) if a.startswith("DAC")), None)
    out = {
        "gpio": p["pin"],
        "usable": notes.get("_usable", {}).get(p["pin"], not (set(lims) & UNUSABLE)),
        "input": True,
        "output": "input_only" not in lims,
        "pull": "input_only" not in lims,
        "pwm": "input_only" not in lims,
        "adc": adc, "touch": touch, "dac": dac,
        "limitations": lims,
    }
    warnings = [LIMITATION_TEXT.get(x, x) for x in lims]
    if adc and adc.startswith("ADC2_") and notes.get("_adc2"):
        warnings.append(notes["_adc2"])
    if p["pin"] in notes:
        warnings.append(notes[p["pin"]])
    out["warnings"] = warnings
    return out


def build_family(family: str, commit: str) -> dict:
    data = fetch(family, commit)
    notes = NOTES.get(family, {})
    return {
        "family": family,
        "generated_by": "scripts/gen_chips.py",
        "sources": [{"what": "pin table", "url": RAW.format(commit=commit, chip=family),
                     "licence": "MIT OR Apache-2.0 (esp-rs/esp-hal)"},
                    {"what": "notes", "url": notes.get("_source", "")}],
        "pins": [_pin_entry(p, notes) for p in sorted(data["pins"], key=lambda x: x["pin"])],
    }


def build_esp8266() -> dict:
    pins = []
    for p in ESP8266["pins"]:
        lims = list(p.get("limitations") or [])
        warnings = [LIMITATION_TEXT.get(x, x) for x in lims] + ([p["note"]] if p.get("note") else [])
        pins.append({"gpio": p["gpio"], "usable": "spi_flash" not in lims, "input": True, "output": True,
                     "pull": True, "pwm": not p.get("no_pwm"), "interrupt": not p.get("no_interrupt"),
                     "adc": None, "touch": None, "dac": None, "limitations": lims, "warnings": warnings})
    return {"family": "esp8266", "generated_by": "scripts/gen_chips.py",
            "sources": [{"what": "pin table and notes", "url": ESP8266["_source"], "licence": "facts (datasheet)"}],
            "pins": pins, "analog": ESP8266["analog"]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--commit", default=ESP_HAL_COMMIT)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for fam in FAMILIES:
        doc = build_family(fam, args.commit)
        (OUT / f"{fam}.json").write_text(json.dumps(doc, indent=1) + "\n")
        print(f"{fam}: {len(doc['pins'])} pins")
    (OUT / "esp8266.json").write_text(json.dumps(build_esp8266(), indent=1) + "\n")
    print("esp8266: hand-written")


if __name__ == "__main__":
    main()
