"""Export every reachable scenario node as a portable, lossless JSON IR.

The canonical cursor is the real ready-to-read VM state (bank, address,
16-bit bit buffer), not a byte address alone.  Traversal begins at the three
ROM initialization cursors and follows unconditional, conditional, and choice
edges.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict, deque
from pathlib import Path

from romlib import load_rom
import scenario_render as sr
import script_parser as sp
import script_graph as sg


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "scenario_ir_v000.json"
SCHEMA = ROOT / "docs" / "scenario" / "scenario_ir_v000.schema.json"

ROOTS = (
    {
        "role": "launcher_path_0", "packed_cursor": "$2F:E708",
        "ready": (0x05, 0xFCE2, 0x01C7), "writer": "$00:8B09",
    },
    {
        "role": "launcher_path_1", "packed_cursor": "$2F:E80D",
        "ready": (0x05, 0xFD02, 0x000A), "writer": "$00:8AA5/$00:8E5C",
    },
    {
        "role": "new_game_story", "packed_cursor": "$2F:F189",
        "ready": (0x05, 0xFE32, 0x0096), "writer": "$00:8F43",
    },
)

JMP = 0x100F
COND_JMP = set(range(0x1010, 0x1014))
CHOICE = set(range(0x1050, 0x1058))


def state(bank: int, address: int, bit_buffer: int) -> dict:
    return {
        "bank": bank,
        "address": address,
        "bit_buffer": bit_buffer,
        "lorom": f"${bank:02X}:{address:04X}",
    }


def state_key(bank: int, address: int, bit_buffer: int) -> tuple[int, int, int]:
    return bank, address, bit_buffer


def node_id(bank: int, address: int, bit_buffer: int) -> str:
    return f"n_{bank:02x}_{address:04x}_{bit_buffer:04x}"


def pointer_dict(pointer: sp.Pointer) -> dict:
    bank = pointer.target_lorom >> 16
    address = pointer.target_lorom & 0xFFFF
    return {
        "packed_raw_24": pointer.raw,
        "packed_byte_offset": pointer.ptr,
        "packed_bit": pointer.raw & 7,
        "target_node_id": node_id(bank, address, pointer.target_bitbuf),
        "target_ready_cursor": state(bank, address, pointer.target_bitbuf),
    }


def token_category(token: int) -> str:
    if token in (JMP, *COND_JMP) or token in CHOICE:
        return "flow"
    if 0x1040 <= token <= 0x104F:
        return "audio"
    if 0x1025 <= token <= 0x103F:
        return "visual"
    if token >= 0x1058 or token in (0x1000, 0x1002, 0x100D, 0x100E,
                                    0x1018, 0x1019, 0x101A, 0x1020, 0x1021):
        return "text"
    return "state"


def semantic_name(token: int, values: list[int]) -> str:
    if token == 0x103A and values:
        return "PRESENT_" + sr.PRESENTATION.get(values[0], "EFFECT")
    if token == 0x103B and values:
        return "ENGINE_" + sr.ENGINE_SERVICE.get(values[0], "SERVICE")
    return sr.ctrl_name(token)


def reader_state(reader: sp.ScriptReader) -> dict:
    return state(reader.bank, reader.addr, reader.bitbuf & 0xFFFF)


def decode_node(rom: bytes, bank: int, address: int, bit_buffer: int,
                max_tokens: int,
                boundaries: set[tuple[int, int, int]] | None = None
                ) -> tuple[dict, list[tuple[int, int, int, str, int | None]]]:
    reader = sp.ScriptReader(rom, bank, address, 0)
    reader.bitbuf = bit_buffer
    events: list[dict] = []
    targets: list[tuple[int, int, int, str, int | None]] = []
    text_codes: list[int] = []
    text_source: dict | None = None
    control_counts: Counter[int] = Counter()
    token_count = 0
    termination = "token_limit"

    def flush_text() -> None:
        nonlocal text_codes, text_source
        if not text_codes:
            return
        events.append({
            "op": "text",
            "source_ready_cursor": text_source,
            "glyph_codes": text_codes,
            "text": "".join(sr.gly(code) for code in text_codes),
        })
        text_codes = []
        text_source = None

    while token_count < max_tokens:
        current_key = state_key(reader.bank, reader.addr, reader.bitbuf & 0xFFFF)
        if (token_count > 0 and boundaries is not None and
                current_key in boundaries):
            flush_text()
            targets.append((*current_key, "fallthrough", None))
            termination = "fallthrough"
            break
        source = reader_state(reader)
        token, _bits = reader.read_token()
        token_count += 1
        if token < 0x1000:
            if text_source is None:
                text_source = source
            text_codes.append(token)
            continue
        flush_text()
        idx = token & 0x0FFF
        if idx > 0x61:
            raise ValueError(f"invalid control token ${token:04X}")
        b0, b1, b2, b3 = sp.arg_entry(rom, idx)
        control_counts[token] += 1

        if token == JMP:
            pointer = reader.read_pointer()
            events.append({
                "op": "jump", "token": token, "name": "JMP",
                "category": "flow", "source_ready_cursor": source,
                "target": pointer_dict(pointer),
            })
            targets.append((pointer.target_lorom >> 16,
                            pointer.target_lorom & 0xFFFF,
                            pointer.target_bitbuf, "jump", None))
            termination = "jump"
            break

        if token in COND_JMP:
            value, _ = reader.read_token()
            pointer = reader.read_pointer()
            events.append({
                "op": "conditional_jump", "token": token,
                "name": sr.ctrl_name(token), "category": "flow",
                "source_ready_cursor": source, "condition_value": value,
                "true_target": pointer_dict(pointer),
                "false_path": "next_event_in_node",
            })
            targets.append((pointer.target_lorom >> 16,
                            pointer.target_lorom & 0xFFFF,
                            pointer.target_bitbuf, "conditional_true", None))
            continue

        if token in CHOICE or b0 in (0, 1):
            option_count = (b1 & 3) + 2
            header_values = [reader.read_token()[0]
                             for _ in range(option_count + 1)]
            pointers = [reader.read_pointer() for _ in range(option_count)]
            options = []
            for option_index, pointer in enumerate(pointers):
                options.append({
                    "option_index": option_index,
                    "target": pointer_dict(pointer),
                })
                targets.append((pointer.target_lorom >> 16,
                                pointer.target_lorom & 0xFFFF,
                                pointer.target_bitbuf, "choice", option_index))
            events.append({
                "op": "choice", "token": token,
                "name": sr.ctrl_name(token), "category": "flow",
                "source_ready_cursor": source,
                "variant": b0, "header_values": header_values,
                "options": options,
            })
            termination = "choice"
            break

        args = []
        values = []
        count = b1 & 3
        for arg_index in range(count):
            if (b1 >> (2 + arg_index)) & 1:
                pointer = reader.read_pointer()
                args.append({"type": "pointer", "value": pointer_dict(pointer)})
            else:
                value, _ = reader.read_token()
                values.append(value)
                args.append({"type": "value", "value": value})
        events.append({
            "op": "control", "token": token,
            "name": semantic_name(token, values),
            "category": token_category(token),
            "source_ready_cursor": source,
            "argument_descriptor": {
                "effect_id": b0, "layout": b1,
                "metadata_2": b2, "flow_dispatch_index": b3,
            },
            "arguments": args,
        })

    flush_text()
    text_count = sum(len(event["glyph_codes"]) for event in events
                     if event["op"] == "text")
    unknown_glyphs = sum(
        1 for event in events if event["op"] == "text"
        for code in event["glyph_codes"] if sr.gly(code) == "□"
    )
    readable_chars = [char for event in events if event["op"] == "text"
                      for char in event["text"]][:70]
    readability_score = sg.bigram_lp(readable_chars)
    node = {
        "id": node_id(bank, address, bit_buffer),
        "ready_cursor": state(bank, address, bit_buffer),
        "events": events,
        "termination": termination,
        "qa": {
            "token_count": token_count,
            "text_glyph_count": text_count,
            "control_count": sum(control_counts.values()),
            "unknown_glyph_count": unknown_glyphs,
            "readability_score": round(readability_score, 6),
            "suspect_readability": (
                len(readable_chars) >= 8 and
                readability_score < sg.SUSPECT_THRESHOLD
            ),
        },
    }
    return node, targets


def export(rom: bytes, max_tokens_per_node: int, progress=None) -> dict:
    if progress:
        progress(0, 0)  # The number of branches isn't known until pass 1 ends.
    sg._train_bigram(rom)
    queue = deque()
    root_rows = []
    for root in ROOTS:
        bank, address, bit_buffer = root["ready"]
        root_id = node_id(bank, address, bit_buffer)
        root_rows.append({
            "role": root["role"], "packed_cursor": root["packed_cursor"],
            "writer": root["writer"], "node_id": root_id,
            "ready_cursor": state(bank, address, bit_buffer),
        })
        queue.append((bank, address, bit_buffer))

    # Pass 1: discover every explicit branch target.  Long decoded segments
    # may overlap after control-flow joins; their target states become the
    # complete basic-block boundary set for pass 2.
    boundaries = set(queue)
    discovered = set()
    while queue:
        bank, address, bit_buffer = queue.popleft()
        key = state_key(bank, address, bit_buffer)
        if key in discovered:
            continue
        discovered.add(key)
        _node, targets = decode_node(
            rom, bank, address, bit_buffer, max_tokens_per_node
        )
        for target_bank, target_address, target_bitbuf, _kind, _option in targets:
            target_key = state_key(target_bank, target_address, target_bitbuf)
            boundaries.add(target_key)
            queue.append(target_key)
        if progress:
            progress(len(discovered), 0)

    # Pass 2: emit non-overlapping basic blocks.  Reaching any other known
    # boundary creates an explicit fallthrough edge instead of duplicating the
    # shared suffix in both predecessor nodes.
    nodes: dict[str, dict] = {}
    edges = []
    queue = deque(sorted(boundaries))
    if progress:
        progress(0, len(boundaries))
    while queue:
        bank, address, bit_buffer = queue.popleft()
        current_id = node_id(bank, address, bit_buffer)
        if current_id in nodes:
            continue
        node, targets = decode_node(
            rom, bank, address, bit_buffer, max_tokens_per_node, boundaries
        )
        nodes[current_id] = node
        for (target_bank, target_address, target_bitbuf,
             edge_type, option_index) in targets:
            target_id = node_id(target_bank, target_address,
                                target_bitbuf)
            edge = {
                "from": current_id, "to": target_id, "type": edge_type,
            }
            if option_index is not None:
                edge["option_index"] = option_index
            edges.append(edge)
            queue.append((target_bank, target_address, target_bitbuf))
        if progress:
            progress(len(nodes), len(boundaries))

    adjacency = defaultdict(list)
    for edge in edges:
        adjacency[edge["from"]].append(edge["to"])
    reachable_from = defaultdict(list)
    for root in root_rows:
        pending = [root["node_id"]]
        visited = set()
        while pending:
            current = pending.pop()
            if current in visited:
                continue
            visited.add(current)
            reachable_from[current].append(root["role"])
            pending.extend(adjacency[current])
    for node in nodes.values():
        node["reachable_from"] = sorted(reachable_from[node["id"]])

    missing_targets = sorted({edge["to"] for edge in edges} - nodes.keys())
    terminations = Counter(node["termination"] for node in nodes.values())
    event_ops = Counter(event["op"] for node in nodes.values()
                        for event in node["events"])
    suspect_nodes = [node["id"] for node in nodes.values()
                     if node["qa"]["suspect_readability"]]
    return {
        "$schema": "./scenario_ir_v000.schema.json",
        "format": "kamaitachi-sfc-scenario-ir",
        "version": 0,
        "source": {
            "rom_sha1": "4c8f357bd86f9ed909d6a89afb0dbe74913fb333",
            "huffman_right": "$01:8B6E", "huffman_left": "$01:9952",
            "control_argument_table": "$01:A901",
            "pointer_resolver": "$00:9BBE/$00:9C18/$00:9A4A",
        },
        "cursor_model": {
            "canonical_identity": ["bank", "address", "bit_buffer"],
            "note": "address and 16-bit bit_buffer are the ready-to-read post-$9A4A VM state",
        },
        "roots": root_rows,
        "statistics": {
            "node_count": len(nodes), "edge_count": len(edges),
            "termination_counts": dict(terminations),
            "event_op_counts": dict(event_ops),
            "missing_target_count": len(missing_targets),
            "token_limit_node_count": terminations["token_limit"],
            "suspect_readability_node_count": len(suspect_nodes),
        },
        "validation": {
            "decode_error_count": 0,
            "missing_targets": missing_targets,
            "all_nodes_reachable_from_real_root": all(
                node["reachable_from"] for node in nodes.values()
            ),
            "suspect_readability_nodes": sorted(suspect_nodes),
        },
        "edges": edges,
        "nodes": sorted(nodes.values(), key=lambda item: item["id"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--schema", type=Path, default=SCHEMA)
    parser.add_argument("--max-tokens-per-node", type=int, default=100000)
    args = parser.parse_args()
    result = export(load_rom(), args.max_tokens_per_node)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(args.output)
    print(json.dumps(result["statistics"], ensure_ascii=False))
    if result["statistics"]["token_limit_node_count"]:
        raise SystemExit("one or more nodes reached --max-tokens-per-node")
    if result["validation"]["missing_targets"]:
        raise SystemExit("one or more branch targets were not emitted")


if __name__ == "__main__":
    main()
