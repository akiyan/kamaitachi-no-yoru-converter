"""Inventory reachable sequence branches, calls, and range loops in all records."""
from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path

from decode_seq import ARG, parse_header, read_record, s16
from romlib import load_rom


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "disasm" / "audio_sequence_flow_v000.json"
RECORD_COUNT = 195


def walk_channel(rec: bytes, start: int) -> dict:
    queue = deque([(start, ())])
    seen = set()
    events = {}
    terminals = set()
    while queue and len(seen) < 200000:
        ptr, stack = queue.popleft()
        state = (ptr, stack)
        if state in seen:
            continue
        seen.add(state)
        if not 0 <= ptr < len(rec):
            terminals.add("pointer_out_of_record")
            continue
        at = ptr
        cmd = rec[ptr]
        ptr += 1
        if cmd < 0x50:
            queue.append((ptr, stack))
        elif cmd < 0xA0:
            queue.append((ptr + 1, stack))
        elif cmd < 0xB6:
            queue.append((ptr, stack))
        elif cmd < 0xDB:
            queue.append((ptr, stack))
        elif cmd == 0xFF:
            if stack:
                queue.append((stack[-1], stack[:-1]))
            else:
                terminals.add("end")
        elif cmd == 0xEA and ptr + 2 <= len(rec):
            rel = s16(rec[ptr] | rec[ptr + 1] << 8)
            after = ptr + 2
            target = after + rel
            events[(at, cmd)] = {
                "offset": f"$%04X" % at,
                "command": "$EA",
                "kind": "relative_jump",
                "target": f"$%04X" % target,
                "backward": target < at,
                "range_length": at - target if target < at else None,
            }
            queue.append((target, stack))
        elif cmd == 0xE0 and ptr + 3 <= len(rec):
            rel = s16(rec[ptr] | rec[ptr + 1] << 8)
            selector = rec[ptr + 2]
            after = ptr + 3
            target = after + rel
            events[(at, cmd)] = {
                "offset": f"$%04X" % at,
                "command": "$E0",
                "kind": "repetition_selector_branch",
                "selector": f"$%02X" % selector,
                "target": f"$%04X" % target,
                "backward": target < at,
                "range_length": at - target if target < at else None,
            }
            # Conservatively preserve both selector outcomes.
            queue.append((target, stack))
            queue.append((after, stack))
        elif cmd == 0xF8 and ptr + 2 <= len(rec):
            rel = s16(rec[ptr] | rec[ptr + 1] << 8)
            after = ptr + 2
            target = after + rel
            events[(at, cmd)] = {
                "offset": f"$%04X" % at,
                "command": "$F8",
                "kind": "relative_call",
                "target": f"$%04X" % target,
                "backward": target < at,
            }
            if len(stack) < 6:  # real driver limit at $1C01
                queue.append((target, stack + (after,)))
            else:
                terminals.add("call_stack_limit")
        elif cmd == 0xF9:
            events[(at, cmd)] = {
                "offset": f"$%04X" % at,
                "command": "$F9",
                "kind": "return",
            }
            if stack:
                queue.append((stack[-1], stack[:-1]))
            else:
                # The real handler is a no-op with an empty stack.
                queue.append((ptr, stack))
        else:
            argc = ARG.get(cmd, 0)
            queue.append((ptr + argc, stack))
    return {
        "reachable_states": len(seen),
        "terminals": sorted(terminals),
        "flow_commands": sorted(events.values(), key=lambda x: int(x["offset"][1:], 16)),
    }


def analyze() -> dict:
    rom = load_rom()
    records = []
    totals = {
        "EA": 0, "EA_backward": 0,
        "E0": 0, "E0_backward": 0,
        "F8": 0, "F8_backward": 0,
        "F9": 0,
    }
    for sequence_id in range(RECORD_COUNT):
        rec, file_offset = read_record(rom, sequence_id)
        tempo, count, offsets = parse_header(rec)
        channels = []
        for channel_index, start in enumerate(offsets):
            result = walk_channel(rec, start)
            result.update(channel=channel_index, start=f"$%04X" % start)
            channels.append(result)
            for event in result["flow_commands"]:
                command = event["command"][1:]
                totals[command] += 1
                if event.get("backward") and command + "_backward" in totals:
                    totals[command + "_backward"] += 1
        records.append({
            "sequence_id": f"$%02X" % sequence_id,
            "file_offset": f"$%06X" % file_offset,
            "tempo": tempo,
            "channel_count": count,
            "channels": channels,
        })
    return {
        "driver_evidence": {
            "dispatch_table": "$08C5",
            "E0_handler": "$195F",
            "E0_semantics": "group=$02A3[channel]; branch by rel16 iff arg2 == ($03F7[group] & $7F); then latch bit7",
            "selector_writer": "$2400-$240A (inner opcode $05 of an APU mailbox-$05 control program)",
            "selector_tick_cleanup": "$1769-$1775",
            "EA_handler": "$1A48 (unconditional rel16 jump)",
            "F8_handler": "$1BF4 (relative call, maximum stack depth 6)",
            "F9_handler": "$1C36 (return)",
        },
        "distinction": {
            "sequence_range_loop": "backward EA jump or selector-controlled E0 branch over sequence byte ranges",
            "sample_waveform_loop": "BRR END/LOOP flags plus sample-directory loop address; independent of sequence control flow",
        },
        "totals": totals,
        "records": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = analyze()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(args.output)
    print(json.dumps(result["totals"], ensure_ascii=False))


if __name__ == "__main__":
    main()
