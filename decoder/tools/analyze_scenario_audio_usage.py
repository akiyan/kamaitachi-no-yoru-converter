"""Inventory every reachable scenario audio command and its sound mapping."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict, deque
from pathlib import Path

from analyze_presentation_commands import SCRIPT_ROOTS
from romlib import load_rom, lorom_to_file
from script_graph import decode_segment


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "disasm" / "audio_scenario_usage_v000.json"
SOUND_TABLE = lorom_to_file(0x01BBCB)
AUDIO_TOKENS = set(range(0x1040, 0x104B))
LOGICAL_SOUND_ARG = {
    0x1041: 0, 0x1042: 0, 0x1043: 1, 0x1044: 1, 0x1045: 0,
    0x1046: 0, 0x1047: 1, 0x1048: 1, 0x1049: 2, 0x104A: 2,
}
CONTROL_ARG = {0x1040: 0, 0x1047: 0, 0x1048: 0}


def hx(value: int, width: int = 2) -> str:
    return f"${value:0{width}X}"


def mapping(rom: bytes, logical_id: int) -> dict | None:
    if not 0 <= logical_id < 248:
        return None
    word = int.from_bytes(
        rom[SOUND_TABLE + logical_id * 2:SOUND_TABLE + logical_id * 2 + 2],
        "little",
    )
    return {
        "logical_sound_id": hx(logical_id),
        "mapping_word": hx(word, 4),
        "sequence_record_id": hx(word & 0xFF),
        "default_control_program_id": hx((word >> 8) & 0x7F),
        "scenario_sync": bool(word & 0x8000),
    }


def analyze(rom: bytes) -> dict:
    queue = deque(SCRIPT_ROOTS)
    seen: set[tuple[int, int]] = set()
    uses: Counter[tuple[int, tuple[int, ...]]] = Counter()
    callers: dict[tuple[int, tuple[int, ...]], list[str]] = defaultdict(list)
    errors = []
    while queue:
        bank, addr, bit, bitbuf, role = queue.popleft()
        key = (lorom_to_file((bank << 16) | addr), bit)
        if key in seen:
            continue
        seen.add(key)
        node = f"${bank:02X}:{addr:04X}.{bit}"
        try:
            events, branch = decode_segment(
                rom, bank, addr, bit, max_tokens=10000, bitbuf=bitbuf
            )
        except Exception as exc:
            errors.append({"node": node, "error": str(exc)})
            continue
        for event in events:
            if event[0] == "ctrl" and event[1] in AUDIO_TOKENS:
                values = tuple(int(value) for value in event[2])
                use_key = (event[1], values)
                uses[use_key] += 1
                if len(callers[use_key]) < 12:
                    callers[use_key].append(node)
            elif event[0] == "cjmp":
                pointer = event[3]
                queue.append((pointer.target_lorom >> 16,
                              pointer.target_lorom & 0xFFFF,
                              pointer.target_bit, pointer.target_bitbuf, role))
        if branch:
            for pointer in branch[1]:
                queue.append((pointer.target_lorom >> 16,
                              pointer.target_lorom & 0xFFFF,
                              pointer.target_bit, pointer.target_bitbuf, role))

    commands = []
    for (token, values), count in sorted(uses.items()):
        item = {
            "token": hx(token, 4),
            "arguments": [hx(value, 4) for value in values],
            "reachable_use_count": count,
            "sample_caller_nodes": callers[(token, values)],
        }
        sound_index = LOGICAL_SOUND_ARG.get(token)
        if sound_index is not None and sound_index < len(values):
            item["sound_mapping"] = mapping(rom, values[sound_index])
        control_index = CONTROL_ARG.get(token)
        if control_index is not None and control_index < len(values):
            item["explicit_control_program_id"] = hx(values[control_index])
            item["partial_range_selector"] = (
                hx(values[control_index]) if values[control_index] <= 0x14 else None
            )
        commands.append(item)
    return {
        "source": {
            "roots": [f"${b:02X}:{a:04X}.{bit} ({role})"
                      for b, a, bit, _bitbuf, role in SCRIPT_ROOTS],
            "logical_sound_table": "$01:BBCB",
            "traversal": "BFS over all JMP, conditional-JMP, and choice targets",
        },
        "reachable_node_count": len(seen),
        "decode_errors": errors,
        "distinct_command_argument_tuples": len(commands),
        "commands": commands,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = analyze(load_rom())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    selectors = sorted({
        item["partial_range_selector"] for item in result["commands"]
        if item.get("partial_range_selector") is not None
    })
    print(args.output)
    print(f"nodes={result['reachable_node_count']} tuples={len(result['commands'])}")
    print("reachable partial-range selectors:", ", ".join(selectors))


if __name__ == "__main__":
    main()
