"""Decode the 39 SPC per-sound control programs selected by scenario SNDCMD08."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ARAM = ROOT / "out" / "audio" / "rom_music" / "aram_driver_boot.bin"
OUT = ROOT / "docs" / "scenario" / "disasm" / "sound_control_programs_v000.json"
TABLE = 0x0931
COUNT = 0x27

SIMPLE_ARGS = {
    0x00: 1, 0x01: 2, 0x02: 1, 0x03: 0, 0x04: 1, 0x05: 1,
    0x10: 8, 0x11: 0, 0x12: 0, 0x13: 2, 0x14: 2, 0x15: 1,
    0x16: 1, 0x17: 1, 0x18: 1,
}
NAMES = {
    0x00: "set_voice_state_03a7", 0x01: "set_ramp_and_aux",
    0x02: "set_sequence_tempo", 0x03: "voice_service_25ce",
    0x04: "set_ramp", 0x05: "set_repetition_selector_03f7",
    0x10: "write_dsp_voice_register_column", 0x11: "echo_mode_0",
    0x12: "echo_mode_1", 0x13: "set_echo_left", 0x14: "set_echo_right",
    0x15: "set_flg_low5", 0x16: "set_echo_feedback",
    0x17: "set_echo_delay", 0x18: "set_ramp_current_voice",
}


def decode_program(aram: bytes, start: int) -> dict:
    ptr = start
    ops = []
    for _ in range(256):
        op_at = ptr
        op = aram[ptr]
        ptr += 1
        if op == 0xFF:
            return {"start": f"${start:04X}", "end": f"${ptr:04X}", "operations": ops}
        if op == 0xFE:
            argc, name = 2, "write_dsp_register"
        elif op in SIMPLE_ARGS:
            argc, name = SIMPLE_ARGS[op], NAMES[op]
        elif 0x20 <= op < 0xC0:
            transformed = (((op << 4) | (op >> 4)) - 2) & 0xFF
            subkind = transformed & 0xF0
            argc = 1 if subkind in (0x00, 0x10) else 0
            name = f"voice_group_command_{subkind:02x}"
        else:
            # $19-$1F and $C0-$FD are unhandled by $234E and consume no args.
            argc, name = 0, "unhandled_noop"
        args = list(aram[ptr:ptr + argc])
        ptr += argc
        ops.append({
            "offset": f"${op_at:04X}", "opcode": f"${op:02X}",
            "name": name, "arguments": [f"${v:02X}" for v in args],
        })
    raise RuntimeError(f"unterminated control program at {start:04X}")


def analyze() -> dict:
    aram = ARAM.read_bytes()
    programs = []
    for control_id in range(COUNT):
        ptr = aram[TABLE + control_id * 2] | aram[TABLE + control_id * 2 + 1] << 8
        item = decode_program(aram, ptr)
        item["control_id"] = f"${control_id:02X}"
        ops = item["operations"]
        item["repetition_selector"] = (
            ops[0]["arguments"][0]
            if len(ops) == 1 and ops[0]["opcode"] == "$05"
            else None
        )
        programs.append(item)
    return {
        "source": {
            "pointer_table": "$0931 (39 little-endian ARAM pointers)",
            "apu_mailbox_command": "$05",
            "dispatcher": "$234E",
            "stream_fetch": "$25E9",
            "terminator": "$FF",
            "scenario_paths": "$1040/$1047 -> CPU command $08 -> APU command $05",
        },
        "key_finding": (
            "control IDs $00-$14 are exactly [opcode $05, selector, $FF], "
            "therefore they select E0 sequence branches/partial ranges"
        ),
        "programs": programs,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = analyze()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(args.output)
    print("selector programs:", sum(p["repetition_selector"] is not None for p in result["programs"]))


if __name__ == "__main__":
    main()
