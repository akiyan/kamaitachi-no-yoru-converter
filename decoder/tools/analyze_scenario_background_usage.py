#!/usr/bin/env python3
"""Join scenario background-transition commands to extracted GFX resources."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


BG_TOKENS = {0x1027: "BGTRANS", 0x1029: "BGTRANS_NEXT"}


def values(event: dict) -> list[int]:
    return [arg["value"] for arg in event.get("arguments", [])
            if arg.get("type") == "value"]


def node_text(node: dict, limit: int = 120) -> str:
    text = "".join(event.get("text", "") for event in node["events"]
                   if event.get("op") == "text")
    return text[:limit] + ("…" if len(text) > limit else "")


def analyze(ir: dict, manifest: dict) -> dict:
    resources = {row["gfx_id"]: row for row in manifest["resources"]}
    sites: dict[int, list[dict]] = defaultdict(list)
    token_counts: Counter[str] = Counter()
    step_counts: Counter[int] = Counter()

    for node in ir["nodes"]:
        context = node_text(node)
        for event_index, event in enumerate(node["events"]):
            token = event.get("token")
            if token not in BG_TOKENS:
                continue
            args = values(event)
            if len(args) != 2:
                raise ValueError(f"{node['id']} event {event_index}: expected 2 values")
            step, gfx_id = args
            token_name = BG_TOKENS[token]
            token_counts[token_name] += 1
            step_counts[step] += 1
            sites[gfx_id].append({
                "node_id": node["id"],
                "event_index": event_index,
                "source_ready_cursor": event["source_ready_cursor"]["lorom"],
                "token": f"${token:04X}",
                "token_name": token_name,
                "step": step,
                "step_hex": f"${step:04X}",
                "node_text": context,
            })

    all_ids = sorted(set(resources) | set(sites))
    rows = []
    for gfx_id in all_ids:
        resource = resources.get(gfx_id)
        occurrences = sites.get(gfx_id, [])
        rows.append({
            "gfx_id": gfx_id,
            "gfx_id_hex": f"${gfx_id:02X}",
            "scenario_reference_count": len(occurrences),
            "scenario_token_counts": dict(sorted(Counter(
                site["token_name"] for site in occurrences
            ).items())),
            "scenario_step_values": sorted({site["step"] for site in occurrences}),
            "extracted": resource is not None,
            "image_outputs": ([] if resource is None else [
                output
                for variant in resource["variants"]
                for output in variant["output"]
            ]),
            "sites": occurrences,
        })

    missing = sorted(set(sites) - set(resources))
    return {
        "format": "kamaitachi-sfc-scenario-background-usage",
        "version": 0,
        "source": {
            "scenario_ir": "docs/scenario/scenario_ir_v000.json",
            "background_manifest": "out/backgrounds/background_manifest_v000.json",
            "abi": {
                "$1027": "arguments are (palette step, background GFX ID)",
                "$1029": "arguments are (palette step, background GFX ID); step is incremented by handler",
                "$1028/$102A": "fade-out step only; no background GFX ID",
            },
        },
        "statistics": {
            "transition_site_count": sum(token_counts.values()),
            "transition_token_counts": dict(sorted(token_counts.items())),
            "referenced_gfx_id_count": len(sites),
            "extracted_resource_count": len(resources),
            "unreferenced_extracted_id_count": len(set(resources) - set(sites)),
            "missing_extracted_ids": missing,
            "step_value_counts": {f"${key:04X}": value
                                  for key, value in sorted(step_counts.items())},
        },
        "resources": rows,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ir", type=Path,
                    default=Path("docs/scenario/scenario_ir_v000.json"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/backgrounds/background_manifest_v000.json"))
    ap.add_argument("--output", type=Path, default=Path(
        "docs/scenario/disasm/background_scenario_usage_v000.json"))
    args = ap.parse_args()

    result = analyze(
        json.loads(args.ir.read_text(encoding="utf-8")),
        json.loads(args.manifest.read_text(encoding="utf-8")),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(result["statistics"], ensure_ascii=False, indent=2))
    print(args.output)


if __name__ == "__main__":
    main()
