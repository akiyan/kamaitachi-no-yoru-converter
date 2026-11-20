"""Extract scenario palette override and interpolation-effect facts."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from romlib import load_rom, lorom_to_file


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "disasm" / "palette_effects_v000.json"
DELTA_TABLE = lorom_to_file(0x5FE19A)


def expect(rom: bytes, address: int, expected_hex: str) -> None:
    expected = bytes.fromhex(expected_hex)
    off = lorom_to_file(address)
    actual = rom[off:off + len(expected)]
    if actual != expected:
        raise AssertionError(
            f"signature mismatch at ${address >> 16:02X}:{address & 0xFFFF:04X}: "
            f"{actual.hex(' ')} != {expected.hex(' ')}"
        )


def signed(v: int) -> int:
    return v - 0x100 if v & 0x80 else v


def analyze() -> dict:
    rom = load_rom()
    expect(rom, 0x00B405, "a2 00 00 22 0c 8d 02 60")
    expect(rom, 0x00B40D, "a2 02 00 22 0c 8d 02 60")
    expect(rom, 0x00B415, "a2 04 00 22 0c 8d 02 60")
    expect(rom, 0x02_8D0C, "08 c2 30 48 da 5a ad d6 15 c9 20 00")
    expect(rom, 0x00B469, "a9 80 00 2c 1c 09 f0 06")
    expect(rom, 0x01D1A5, "ad 1c 09 29 04 00 d0 12 ad f2 15 29 04 00")
    expect(rom, 0x03C997, "8b f4 7e 7e ab ab 0b a9 00 1c 5b 20 a8 c9")
    expect(rom, 0x03C9A8, "a5 a8 29 00 f8 eb 0a 0a 0a 85 a4")

    modes = []
    for mode in range(32):
        raw = rom[DELTA_TABLE + mode * 64:DELTA_TABLE + (mode + 1) * 64]
        modes.append({
            "mode": f"${mode:02X}",
            "difference_domain": "index = target_component - current_component + 32",
            "signed_delta_for_difference_minus32_to_plus31": [signed(v) for v in raw],
            "sample": {
                str(d): signed(raw[d + 32]) for d in (-31, -16, -8, -4, -1, 0, 1, 4, 8, 16, 31)
            },
        })

    return {
        "source": {
            "component_command": "$02:8D0C",
            "palette_effect_request": "$00:B469",
            "queue_worker": "$01:D1A5-$01:D24C",
            "palette_interpolator": "$03:C997/$03:C9A8",
            "signed_delta_table": "$5F:E19A, 32 modes * 64 differences",
        },
        "scenario_component_tokens": [
            {"token": "$1015", "handler": "$00:B405", "component": "blue", "bits": "10-14", "argument": "none; reuse current $15D6"},
            {"token": "$103C", "handler": "$00:B405", "component": "blue", "bits": "10-14"},
            {"token": "$103D", "handler": "$00:B40D", "component": "green", "bits": "5-9"},
            {"token": "$103E", "handler": "$00:B415", "component": "red", "bits": "0-4"},
        ],
        "component_behavior": {
            "input": "min(argument, $1F)",
            "state": "$1613 = bit15 override-enable | SNES 15-bit BGR color",
            "consumer": "$02:8242/$02:890C/$02:8933 applies the override to selected palette entries",
        },
        "scenario_interpolation_token": {
            "token": "$103F",
            "handler": "$00:B469",
            "input": "argument low byte; interpolation uses low five bits as mode $00-$1F",
            "state": "$091E/$0BA0; request bit $15F2.2",
            "operation": "for every selected CGRAM color component, add a table-selected signed delta from current toward target",
            "current_palette": "$7E:5904",
            "target_palette": "$7E:5704",
            "output_palette": "$7E:0100",
            "processed_byte_offsets": "$20-$FF (palette entries 16-127)",
            "mode_00": "all deltas zero",
            "mode_1f": "delta equals full target-current difference (one-step snap)",
        },
        "important_distinction": (
            "$103F is a general palette interpolation/morph request.  "
            "$1027-$102A use the separate black-threshold BG fade worker."
        ),
        "modes": modes,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = analyze()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(args.output)
    print(f"palette modes={len(result['modes'])}")


if __name__ == "__main__":
    main()
