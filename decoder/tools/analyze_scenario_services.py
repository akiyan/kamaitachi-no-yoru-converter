"""Extract scenario launcher and BRK service ABI facts from the ROM.

This complements ``disasm_scenario.py``.  The latter inventories the bank-$00
scenario core; this tool records the external scheduler, the BRK #$1C service
table, and the three statically selected initial script cursors.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from cpu65816 import CPU
from romlib import load_rom, lorom_to_file


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "disasm" / "scenario_services_v001.json"

SUB_TABLE = lorom_to_file(0x018AB5)
SUB_TABLE_END = lorom_to_file(0x018B11)
CORE_ASM = ROOT / "docs" / "scenario" / "disasm" / "scenario_engine_v000.asm"

# These are immediate cursors installed by the three scenario-launch paths.
STARTS = (
    (0x2F, 0xE708, 0x008B09, "launcher_path_0"),
    (0x2F, 0xE80D, 0x008AA5, "launcher_path_1"),
    (0x2F, 0xF189, 0x008F43, "new_game_story"),
)

SEMANTICS = {
    0x0D: "initialize_new_game_state",
    0x13: "store_name_record",
    0x14: "load_name_record",
    0x15: "load_name_record_variant",
    0x16: "set_profile_selector",
    0x17: "read_profile_selector",
    0x18: "increment_profile_counter",
    0x19: "read_profile_counter_capped_999",
    0x1A: "set_state_byte_bits",
    0x1B: "clear_state_byte_bits",
    0x1C: "read_state_byte",
    0x1D: "enter_profile_mode_0",
    0x1E: "enter_profile_mode_1",
    0x1F: "write_three_bit_progress_field",
    0x20: "read_three_bit_progress_field",
    0x21: "read_three_bit_progress_field_variant",
    0x22: "clear_three_bit_progress_field",
    0x23: "set_persistent_progress_flag",
    0x24: "clear_persistent_progress_flag",
    0x25: "test_persistent_progress_flag",
    0x26: "set_working_progress_flag",
    0x27: "clear_working_progress_flag",
    0x28: "test_working_progress_flag",
    0x29: "swap_state_snapshot",
    0x2A: "set_state_byte_bit_3",
    0x2B: "clear_state_byte_bit_3_and_mark_pending",
    0x2C: "commit_route_state",
    0x2D: "test_route_state",
}


def cpu_addr(v: int) -> str:
    return f"${v >> 16:02X}:{v & 0xFFFF:04X}"


def init_cursor(rom: bytes, bank: int, addr: int) -> dict:
    cpu = CPU(rom)
    cpu.ram[0x08] = addr & 0xFF
    cpu.ram[0x09] = addr >> 8
    cpu.ram[0x0A] = bank
    cpu.w16(0, 0x0B, 0)
    cpu.run(0x9A4A, 0x00)
    target_bank = cpu.ram[0x0A]
    target_addr = cpu.r16(0, 0x08)
    bitbuf = cpu.r16(0, 0x0B)
    tokens = []
    for _ in range(20):
        cpu.run(0x9B06, 0x00)
        tokens.append(cpu.r16(0, 0x0D))
    return {
        "input": cpu_addr((bank << 16) | addr),
        "input_low_bit": addr & 7,
        "post_init_cpu_address": cpu_addr((target_bank << 16) | target_addr),
        "post_init_bitbuf": f"${bitbuf:04X}",
        "first_20_tokens": [f"${v:04X}" for v in tokens],
    }


def used_core_subcommands() -> dict[int, list[str]]:
    if not CORE_ASM.exists():
        return {}
    found: dict[int, list[str]] = {}
    pattern = re.compile(r"BRKCALL\s+#\$1C,\s+#\$([0-9A-F]{2}).*;\s+(\$[0-9A-F:]+)")
    for line in CORE_ASM.read_text().splitlines():
        match = pattern.search(line)
        if match:
            raw = int(match.group(1), 16)
            found.setdefault(raw, []).append(match.group(2))
    return found


def analyze() -> dict:
    rom = load_rom()
    assert SUB_TABLE_END - SUB_TABLE == 0x5C
    used = used_core_subcommands()
    entries = []
    for index in range(0x2E):
        off = SUB_TABLE + index * 2
        stored = int.from_bytes(rom[off : off + 2], "little")
        actual = (stored + 1) & 0xFFFF
        aliases = sorted(raw for raw in used if (raw & 0x7F) == index)
        entries.append(
            {
                "index": f"${index:02X}",
                "stored_handler_minus_1": f"$04:{stored:04X}",
                "handler": f"$04:{actual:04X}",
                "semantic_name": SEMANTICS.get(index),
                "core_raw_aliases": [f"${raw:02X}" for raw in aliases],
                "core_call_sites": [site for raw in aliases for site in used[raw]],
            }
        )
    starts = []
    for bank, addr, writer, role in STARTS:
        item = init_cursor(rom, bank, addr)
        item["writer"] = cpu_addr(writer)
        item["role"] = role
        starts.append(item)
    return {
        "brk_1c": {
            "dispatcher": "$04:9828",
            "table": "$01:8AB5-$01:8B10",
            "database_register": "$01",
            "entry_count": len(entries),
            "raw_high_bit_rule": "raw bit 7 is a conditional-call flag; dispatch index is raw & $7F",
            "entries": entries,
        },
        "scheduler": {
            "handler": "$00:81B5",
            "signatures": ["$00", "$01", "$02"],
            "records": [
                {"size": 2, "layout": ["op_nonzero", "signal"], "meaning": "set if op=1, otherwise clear; signal=(bit<<3)|slot"},
                {"size": 3, "layout": ["$00", "wait_mask_lo", "wait_mask_hi"], "meaning": "store dependency mask for current coroutine and yield"},
            ],
        },
        "initial_script_cursors": starts,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = analyze()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(args.output)
    print(f"BRK #$1C entries: {result['brk_1c']['entry_count']}")
    for start in result["initial_script_cursors"]:
        print(f"{start['role']}: {start['input']} -> {start['post_init_cpu_address']}")


if __name__ == "__main__":
    main()
