"""Validate structural and lossless-field invariants of scenario IR v000."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import scenario_render as sr


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IR = ROOT / "docs" / "scenario" / "scenario_ir_v000.json"


def cursor_key(cursor: dict) -> tuple[int, int, int]:
    return cursor["bank"], cursor["address"], cursor["bit_buffer"]


def expected_node_id(cursor: dict) -> str:
    bank, address, bit_buffer = cursor_key(cursor)
    return f"n_{bank:02x}_{address:04x}_{bit_buffer:04x}"


def validate(data: dict) -> dict:
    errors = []
    nodes = data.get("nodes", [])
    edges = data.get("edges", [])
    roots = data.get("roots", [])
    ids = [node.get("id") for node in nodes]
    id_set = set(ids)
    if data.get("format") != "kamaitachi-sfc-scenario-ir" or data.get("version") != 0:
        errors.append("unexpected format/version")
    if len(ids) != len(id_set):
        errors.append("duplicate node id")
    if len(roots) != 3:
        errors.append(f"expected 3 real roots, got {len(roots)}")
    for root in roots:
        if root.get("node_id") not in id_set:
            errors.append(f"missing root node {root.get('node_id')}")

    edge_counter = Counter()
    outgoing = Counter()
    for edge in edges:
        key = (edge.get("from"), edge.get("to"), edge.get("type"),
               edge.get("option_index"))
        edge_counter[key] += 1
        outgoing[(edge.get("from"), edge.get("type"))] += 1
        if edge.get("from") not in id_set or edge.get("to") not in id_set:
            errors.append(f"dangling edge {key}")

    expected_edges = Counter()
    event_states = set()
    total_glyphs = 0
    for node in nodes:
        node_id = node["id"]
        if expected_node_id(node["ready_cursor"]) != node_id:
            errors.append(f"node id/cursor mismatch: {node_id}")
        if not node.get("reachable_from"):
            errors.append(f"unreachable node: {node_id}")
        events = node.get("events", [])
        for event in events:
            source = cursor_key(event["source_ready_cursor"])
            if source in event_states:
                errors.append(f"duplicate event source VM state: {source}")
            event_states.add(source)
            op = event["op"]
            if op == "text":
                codes = event["glyph_codes"]
                total_glyphs += len(codes)
                if any(not 0 <= code < 0x1000 for code in codes):
                    errors.append(f"non-glyph code in text event at {source}")
                rendered = "".join(sr.gly(code) for code in codes)
                if rendered != event["text"]:
                    errors.append(f"text/glyph mismatch at {source}")
            elif op == "jump":
                target = event["target"]["target_node_id"]
                expected_edges[(node_id, target, "jump", None)] += 1
            elif op == "conditional_jump":
                target = event["true_target"]["target_node_id"]
                expected_edges[(node_id, target, "conditional_true", None)] += 1
            elif op == "choice":
                for option in event["options"]:
                    target = option["target"]["target_node_id"]
                    index = option["option_index"]
                    expected_edges[(node_id, target, "choice", index)] += 1
        termination = node["termination"]
        if termination == "fallthrough":
            candidates = [key for key in edge_counter
                          if key[0] == node_id and key[2] == "fallthrough"]
            if len(candidates) != 1:
                errors.append(f"fallthrough node requires exactly one edge: {node_id}")
            else:
                expected_edges[candidates[0]] += 1
        elif termination in ("jump", "choice"):
            if not events or events[-1]["op"] != termination:
                errors.append(f"terminator/event mismatch: {node_id}")
        else:
            errors.append(f"non-final termination {termination}: {node_id}")

    if edge_counter != expected_edges:
        missing = expected_edges - edge_counter
        extra = edge_counter - expected_edges
        errors.append(f"edge/event mismatch missing={sum(missing.values())} extra={sum(extra.values())}")
    stats = data.get("statistics", {})
    if stats.get("node_count") != len(nodes) or stats.get("edge_count") != len(edges):
        errors.append("statistics count mismatch")
    if data.get("validation", {}).get("missing_targets"):
        errors.append("exporter reports missing targets")
    return {
        "valid": not errors,
        "error_count": len(errors),
        "errors": errors[:100],
        "node_count": len(nodes), "edge_count": len(edges),
        "unique_event_state_count": len(event_states),
        "text_glyph_count": total_glyphs,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("ir", nargs="?", type=Path, default=DEFAULT_IR)
    args = parser.parse_args()
    result = validate(json.loads(args.ir.read_text(encoding="utf-8")))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
