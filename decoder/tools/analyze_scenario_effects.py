"""Extract the scenario effect dispatch ABI directly from the ROM.

The output deliberately separates byte-level facts from semantic labels.  Old
Otogirisou token names are not evidence: Kamaitachi uses different token IDs.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from romlib import load_rom, lorom_to_file


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "disasm" / "scenario_effects_v000.json"
DESC = lorom_to_file(0x01A901)
HANDLERS = lorom_to_file(0x00B490)


# Names below describe only behavior proven by the referenced 65816 code.
# Where the precise visual appearance is not yet known, the name remains
# structural instead of borrowing a label from the previous game.
HANDLER_FACTS = {
    0xAC02: ("text_newline", "text", "confirmed"),
    0xAC39: ("paragraph_effect_sync", "text", "confirmed"),
    0xAC51: ("effect_sync_variant", "scheduler", "structural"),
    0xAC63: ("text_cursor_x", "text", "confirmed"),
    0xAC70: ("text_cursor_y", "text", "confirmed"),
    0xAC7F: ("page_clear", "text", "confirmed"),
    0xACFC: ("visual_state_command", "visual", "structural"),
    0xAD2F: ("name_or_text_state_command", "text", "structural"),
    0xAEC6: ("text_speed_reset", "text", "confirmed"),
    0xAED0: ("text_speed_variant_0", "text", "structural"),
    0xAEE0: ("text_speed_variant_1", "text", "structural"),
    0xAEE7: ("text_speed_variant_2", "text", "structural"),
    0xAEEE: ("text_speed_variant_3", "text", "structural"),
    0xAEF5: ("text_speed_variant_4", "text", "structural"),
    0xAEFC: ("text_speed_variant_5", "text", "structural"),
    0xAF03: ("punctuation_effect_0", "text", "structural"),
    0xAF0A: ("punctuation_effect_1", "text", "structural"),
    0xAF11: ("punctuation_effect_2", "text", "structural"),
    0xAF18: ("punctuation_effect_3", "text", "structural"),
    0xAF1F: ("punctuation_effect_4", "text", "structural"),
    0xAF26: ("sound_command_04_tracked", "audio", "confirmed"),
    0xAF44: ("sound_command_09_untrack", "audio", "confirmed"),
    0xAF62: ("sound_fade_in", "audio", "confirmed"),
    0xAF85: ("sound_fade_out_and_stop", "audio", "confirmed"),
    0xAFA8: ("sound_play_with_volume_pan", "audio", "confirmed"),
    0xAFC0: ("sound_play_with_volume_pan_tracked", "audio", "confirmed"),
    0xAFDD: ("sound_apply_control_program", "audio", "confirmed"),
    0xB008: ("sound_play_with_explicit_control_program", "audio", "confirmed"),
    0xB02B: ("sound_command_04_force_bit15", "audio", "confirmed"),
    0xB049: ("sound_command_0D", "audio", "confirmed"),
    0xB062: ("sound_command_01", "audio", "confirmed"),
    0xB07B: ("sound_command_02", "audio", "confirmed"),
    0xB086: ("sound_command_03", "audio", "confirmed"),
    0xB092: ("gfx_load_id_plus_0200", "visual", "confirmed"),
    0xB095: ("gfx_load_id_plus_0100", "visual", "confirmed"),
    0xB098: ("gfx_load_id", "visual", "confirmed"),
    0xB0A0: ("gfx_release_id_plus_0200", "visual", "confirmed"),
    0xB0A3: ("gfx_release_id_plus_0100", "visual", "confirmed"),
    0xB0A6: ("gfx_release_id", "visual", "confirmed"),
    0xB0AB: ("gfx_pair_load_second_id_plus_0200", "visual", "confirmed"),
    0xB0AE: ("gfx_pair_load_second_id_plus_0100", "visual", "confirmed"),
    0xB0B1: ("gfx_pair_load", "visual", "confirmed"),
    0xB0B9: ("gfx_pair_release_second_id_plus_0200", "visual", "confirmed"),
    0xB0BC: ("gfx_pair_release_second_id_plus_0100", "visual", "confirmed"),
    0xB0BF: ("gfx_pair_release", "visual", "confirmed"),
    0xB0D9: ("background_transition_wait", "visual", "confirmed"),
    0xB133: ("background_transition_wait_variant", "visual", "confirmed"),
    0xB180: ("background_transition_force_7f", "visual", "confirmed"),
    0xB186: ("background_transition_parameterized", "visual", "confirmed"),
    0xB1D6: ("background_transition_set_bit8", "visual", "confirmed"),
    0xB20D: ("engine_state_1c84_and_async_sound", "mixed", "structural"),
    0xB23B: ("engine_service_8dbe", "engine", "structural"),
    0xB240: ("tilemap_or_sprite_overlay", "visual", "confirmed"),
    0xB405: ("palette_override_blue_from_current_argument", "visual", "confirmed"),
    0xB40D: ("palette_override_green", "visual", "confirmed"),
    0xB415: ("palette_override_red", "visual", "confirmed"),
    0xB41D: ("visual_flag_command_2", "visual", "structural"),
    0xB469: ("palette_interpolation_mode", "visual", "confirmed"),
    0xB48E: ("engine_subcommand_60", "engine", "structural"),
    0xB495: ("nop", "none", "confirmed"),
}


SOUND_COMMAND_HANDLERS = {
    0x00: 0xB51E, 0x01: 0xB565, 0x02: 0xB574, 0x03: 0xB583,
    0x04: 0xB590, 0x05: 0xB5D1, 0x06: 0xB63B, 0x07: 0xB604,
    0x08: 0xB64E, 0x09: 0xB65F, 0x0A: 0xB674, 0x0B: 0xB68B,
    0x0C: 0xB6A6, 0x0D: 0xB6D9, 0x0E: 0xB6EC, 0x0F: 0xB711,
    0x10: 0xB537, 0x11: 0xB54E, 0x12: 0xE9A6,
}

# Final mailbox command emitted by each CPU-side sound command handler.
CPU_TO_APU = {
    0x00: "$1A/$1B/$1C init sequence", 0x01: "$94", 0x02: "$95", 0x03: "$1A",
    0x04: "$0C", 0x05: "$03", 0x06: "$0D", 0x07: "$0E", 0x08: "$05",
    0x09: "$02", 0x0A: "$04", 0x0B: "$0C then $09", 0x0C: "$1C then $01",
    0x0D: "$09 and wait", 0x0E: "$0C variant", 0x0F: "$0C variant",
    0x10: "$08", 0x11: "$07", 0x12: "none",
}


def hx(value: int, width: int = 2) -> str:
    return f"${value:0{width}X}"


def analyze() -> dict:
    rom = load_rom()
    effects = []
    for effect_id in range(0x03, 0x46):
        handler = int.from_bytes(
            rom[HANDLERS + effect_id * 2: HANDLERS + effect_id * 2 + 2], "little"
        )
        name, kind, confidence = HANDLER_FACTS.get(
            handler, ("unclassified", "unknown", "unknown")
        )
        effects.append({
            "effect_id": hx(effect_id),
            "handler": f"$00:{handler:04X}",
            "name": name,
            "kind": kind,
            "confidence": confidence,
        })

    tokens = []
    for index in range(0x62):
        b0, b1, b2, b3 = rom[DESC + index * 4: DESC + index * 4 + 4]
        count = b1 & 3
        types = ["pointer" if b1 & (1 << (2 + i)) else "value" for i in range(count)]
        special = b0 in (0x00, 0x01, 0x63)
        handler = None
        fact = None
        if not special and 0x03 <= b0 <= 0x45:
            value = int.from_bytes(
                rom[HANDLERS + b0 * 2: HANDLERS + b0 * 2 + 2], "little"
            )
            handler = f"$00:{value:04X}"
            fact = HANDLER_FACTS.get(value)
        item = {
            "index": hx(index),
            "token": hx(0x1000 + index, 4),
            "descriptor": [hx(b0), hx(b1), hx(b2), hx(b3)],
            "effect_id": None if special else hx(b0),
            "argument_count": count,
            "argument_types": types,
            "display_sync_boundary": bool(b1 & 0x80),
            "handler": handler,
        }
        if fact:
            item.update(name=fact[0], kind=fact[1], confidence=fact[2])
        tokens.append(item)

    metadata_off = lorom_to_file(0x0183FE)
    sound_commands = []
    for command, handler in SOUND_COMMAND_HANDLERS.items():
        sound_commands.append({
            "command": hx(command),
            "metadata": hx(rom[metadata_off + command]),
            "handler": f"$00:{handler:04X}",
            "apu_mailbox_command": CPU_TO_APU[command],
        })
    return {
        "source": {
            "descriptor_table": "$01:A901 (4 bytes/token)",
            "effect_handler_table_logical_base": "$00:B490",
            "effect_handler_id_range": "$03-$45",
            "sound_dispatcher": "$00:E909",
        },
        "invariants": {
            "argument_count": "descriptor byte1 & 3",
            "argument_type": "descriptor byte1 bits 2..4: 0=value, 1=embedded pointer",
            "display_sync_boundary": "descriptor byte1 bit7",
            "warning": "semantic names are Kamaitachi-ROM-derived; no Otogirisou token-number transfer",
        },
        "tokens": tokens,
        "effects": effects,
        "sound_cpu_dispatch": {
            "metadata_table": "$01:83FE",
            "argument_preparers": ["$00:E9A6", "$00:E97D", "$00:E983", "$00:E992"],
            "commands": sound_commands,
            "queue": {
                "enqueue": "$00:B950",
                "capacity": 32,
                "command_bytes": "$7E:1E10-$7E:1E2F",
                "argument_0": "$7E:1E30-$7E:1E4F",
                "argument_1": "$7E:1E50-$7E:1E6F",
                "argument_2": "$7E:1E70-$7E:1E8F",
                "write_index": "$7E:1EA6",
                "read_index": "$7E:1EA8",
            },
        },
        "visual_lower_calls": {
            "$02:8C64": "release current resource, clear $1602 bit14, load $15D6 via $02:80A6",
            "$02:8C84": "find/release $15D6 resource via $02:83E7 and OR slot mask into $1615",
            "$02:8CA0": "set $1602 bit14 and load ($15D6,$15D8) via $02:80A6",
            "$02:8CCF": "release $15D8 resource, then apply $15D6 via $02:8986",
            "$02:8D47": "read nine-byte background record from $25:8000 + id*9",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = analyze()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(args.output)
    print(f"tokens={len(result['tokens'])} effects={len(result['effects'])}")


if __name__ == "__main__":
    main()
