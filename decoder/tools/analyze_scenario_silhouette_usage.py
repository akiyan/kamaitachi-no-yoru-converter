#!/usr/bin/env python3
"""Extract paged graphics/silhouette resource IDs from canonical scenario IR."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


# token: (operation, page, resource argument index)
COMMANDS = {
    0x102B: ("pair_load", 0x000, 1),
    0x102C: ("pair_free", 0x000, 1),
    0x102D: ("pair_load", 0x100, 1),
    0x102E: ("pair_free", 0x100, 1),
    0x102F: ("pair_load", 0x200, 1),
    0x1030: ("pair_free", 0x200, 1),
    0x1031: ("load", 0x000, 0),
    0x1032: ("load", 0x100, 0),
    0x1033: ("load", 0x200, 0),
    0x1034: ("free", 0x000, 0),
    0x1035: ("free", 0x100, 0),
    0x1036: ("free", 0x200, 0),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ir", type=Path,
                    default=Path("docs/scenario/scenario_ir_v000.json"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/silhouettes/silhouette_manifest_v000.json"))
    ap.add_argument("--output", type=Path, default=Path(
        "docs/scenario/disasm/silhouette_scenario_usage_v000.json"))
    args = ap.parse_args()
    ir = json.loads(args.ir.read_text(encoding="utf-8"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    extracted = {row["control_input"] for row in manifest["sets"]}
    sites: dict[int, list[dict]] = defaultdict(list)
    operation_counts: Counter[str] = Counter()

    for node in ir["nodes"]:
        text = "".join(event.get("text", "") for event in node["events"]
                       if event.get("op") == "text")
        for index, event in enumerate(node["events"]):
            token = event.get("token")
            if token not in COMMANDS:
                continue
            operation, page, argument_index = COMMANDS[token]
            values = [arg["value"] for arg in event["arguments"]
                      if arg.get("type") == "value"]
            if argument_index >= len(values):
                raise ValueError(f"{node['id']} event {index}: missing resource argument")
            effective_id = values[argument_index] + page
            operation_counts[operation] += 1
            sites[effective_id].append({
                "node_id": node["id"],
                "event_index": index,
                "source_ready_cursor": event["source_ready_cursor"]["lorom"],
                "token": f"${token:04X}",
                "token_name": event.get("name"),
                "operation": operation,
                "raw_arguments": values,
                "page_addend": page,
                "node_text": text[:120] + ("…" if len(text) > 120 else ""),
            })

    rows = []
    for resource_id in sorted(set(extracted) | set(sites)):
        occurrences = sites.get(resource_id, [])
        rows.append({
            "control_input": resource_id,
            "control_input_hex": f"${resource_id:03X}",
            "scenario_reference_count": len(occurrences),
            "operation_counts": dict(sorted(Counter(
                site["operation"] for site in occurrences).items())),
            "extracted": resource_id in extracted,
            "sites": occurrences,
        })

    missing = sorted(set(sites) - extracted)
    result = {
        "format": "kamaitachi-sfc-scenario-silhouette-usage",
        "version": 0,
        "source": {
            "scenario_ir": str(args.ir),
            "silhouette_manifest": str(args.manifest),
            "abi": (
                "$102B-$1036 select resource pages $000/$100/$200; pair commands "
                "apply the page to argument 2, single commands to argument 1"
            ),
        },
        "statistics": {
            "command_site_count": sum(operation_counts.values()),
            "operation_counts": dict(sorted(operation_counts.items())),
            "referenced_control_input_count": len(sites),
            "extracted_control_set_count": len(extracted),
            "missing_extracted_ids": missing,
        },
        "resources": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(result["statistics"], ensure_ascii=False, indent=2))
    print(args.output)


if __name__ == "__main__":
    main()
