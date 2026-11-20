"""Emit the verified visual-command/PPU ABI used by scenario effects.

The output is deliberately structural: names are only assigned where the
65816 path reaches a specific PPU shadow or a proven palette operation.
"""
from __future__ import annotations

import json
from pathlib import Path

from romlib import load_rom, lorom_to_file


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/scenario/disasm/visual_effect_queue_v000.json"


def assert_bytes(rom: bytes, address: int, expected: str) -> None:
    raw = bytes.fromhex(expected)
    off = lorom_to_file(address)
    got = rom[off:off + len(raw)]
    if got != raw:
        raise AssertionError(
            f"${address >> 16:02X}:{address & 0xFFFF:04X}: "
            f"expected {raw.hex(' ')}, got {got.hex(' ')}"
        )


def main() -> None:
    rom = load_rom()

    # Queue table, scenario entry points, palette stepper calls, PPU flush.
    checks = {
        0x01CD82: "6d d9 92 cd a2 ce 7e d1 a5 d1 38 ce 85 d0 b0 ce",
        0x00B0FE: "a9 0e 00 85 00",
        0x00B1AC: "a9 0c 00 85 00",
        0x01D060: "22 ec d2 01",
        0x01D0EA: "22 d8 d2 01",
        0x008370: "a6 77 8e 2c 21 a6 79 8e 2e 21",
        0x02DF88: "a5 10 8d 00 21",
    }
    for address, expected in checks.items():
        assert_bytes(rom, address, expected)

    data = {
        "source": "original.smc",
        "queue": {
            "producer": "$01:D24D",
            "consumer": "$01:CD4E",
            "records": "$7E:0928/$7E:092A",
            "write_index": "$7E:0926",
            "read_index": "$7E:0924",
            "capacity": 4,
            "dispatch_table": "$01:CD82",
            "commands": [
                {"command": "$00", "handler": "$01:D96D", "semantic": "renderer_state_command"},
                {"command": "$02", "handler": "$01:CD92", "semantic": "renderer_resource_command"},
                {"command": "$04", "handler": "$01:CEA2", "semantic": "wait_renderer_flag_0399_bit13"},
                {"command": "$06", "handler": "$01:D17E", "semantic": "flush_pending_display_layers"},
                {"command": "$08", "handler": "$01:D1A5", "semantic": "flush_overlay_tiles"},
                {"command": "$0A", "handler": "$01:CE38", "semantic": "renderer_mode_command"},
                {
                    "command": "$0C", "handler": "$01:D085",
                    "scenario_tokens": ["$1028", "$102A"],
                    "semantic": "background_palette_fade_out_to_black",
                    "palette_stepper": "$01:D2D8",
                },
                {
                    "command": "$0E", "handler": "$01:CEB0",
                    "scenario_tokens": ["$1027", "$1029"],
                    "semantic": "load_background_and_palette_fade_in_from_black",
                    "palette_stepper": "$01:D2EC",
                },
            ],
        },
        "background_transition": {
            "fade_out": {
                "tokens": ["$1028", "$102A"],
                "handlers": ["$00:B186", "$00:B1D6"],
                "queue_command": "$0C",
                "algorithm": (
                    "copy the current 256-color palette to $7E:2000, then repeatedly "
                    "raise a component threshold and write max(component-threshold, 0) "
                    "to the live palette until black"
                ),
                "parameter": "low byte selects the per-step delta used by the palette stepper",
                "bit8_variant": "$102A sets bit 8 before entering the common handler",
            },
            "fade_in": {
                "tokens": ["$1027", "$1029"],
                "handlers": ["$00:B0D9", "$00:B133"],
                "queue_command": "$0E",
                "algorithm": (
                    "load the new background resources, derive the maximum B/G/R component "
                    "threshold, then repeatedly lower it and write "
                    "max(component-threshold, 0) until the original palette is restored"
                ),
                "parameters": "arg1 is the fade-step selector; arg2 is the background ID",
                "variant": "$1029 increments arg1 before the common transition path",
            },
            "color_format": "SNES CGRAM 15-bit BGR (5 bits per component)",
            "palette_source_copy": "$7E:2000-$7E:21FF",
            "palette_work_buffer": "$000100-$0002FF in the renderer task direct page",
            "component_bounds_scanner": "$01:D27E",
            "fade_out_stepper": "$01:D2D8",
            "fade_in_stepper": "$01:D2EC",
        },
        "ppu_layer_shadows": {
            "$7E:0377": {
                "ppu_register": "$212C TM",
                "meaning": "main-screen layer designation",
                "bits": {"0": "BG1", "1": "BG2", "2": "BG3", "3": "BG4", "4": "OBJ"},
            },
            "$7E:0378": {
                "ppu_register": "$212D TS",
                "meaning": "sub-screen layer designation",
                "bits": {"0": "BG1", "1": "BG2", "2": "BG3", "3": "BG4", "4": "OBJ"},
            },
            "$7E:0379": {"ppu_register": "$212E TMW", "meaning": "main-screen window mask"},
            "$7E:037A": {"ppu_register": "$212F TSW", "meaning": "sub-screen window mask"},
            "flush": "$00:8370-$00:8379",
        },
        "brightness": {
            "shadow": "$7E:1810",
            "ppu_register": "$2100 INIDISP",
            "nmi_write": "$02:DF88-$02:DF8D",
            "scenario_fade_implementation": (
                "the normal scenario BG fade paths do not ramp INIDISP; they ramp palette "
                "components through $01:D2D8/$01:D2EC"
            ),
        },
        "display_helpers": {
            "$00:B1DE": "set $0377 bit 2: enable BG3 on the main screen",
            "$00:B1ED": "clear $0377 bit 2: disable BG3 on the main screen",
            "$00:B1FC": "assign $0377=$04: show only BG3 on the main screen",
            "note": "these helper entries are not directly assigned to standard scenario tokens",
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
