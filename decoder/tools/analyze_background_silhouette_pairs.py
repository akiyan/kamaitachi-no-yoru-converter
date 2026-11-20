#!/usr/bin/env python3
"""Dataflow join of active background and silhouette IDs over scenario IR."""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
import json
from pathlib import Path


BG_TOKENS = {0x1027, 0x1029}
SILHOUETTE_COMMANDS = {
    0x102B: ("load", 0x000, 1),
    0x102C: ("free", 0x000, 1),
    0x102D: ("load", 0x100, 1),
    0x102E: ("free", 0x100, 1),
    0x102F: ("load", 0x200, 1),
    0x1030: ("free", 0x200, 1),
    0x1031: ("load", 0x000, 0),
    0x1032: ("load", 0x100, 0),
    0x1033: ("load", 0x200, 0),
    0x1034: ("free", 0x000, 0),
    0x1035: ("free", 0x100, 0),
    0x1036: ("free", 0x200, 0),
}


def values(event: dict) -> list[int]:
    return [arg["value"] for arg in event.get("arguments", [])
            if arg.get("type") == "value"]


def node_text(node: dict, limit: int = 120) -> str:
    text = "".join(event.get("text", "") for event in node["events"]
                   if event.get("op") == "text")
    return text[:limit] + ("…" if len(text) > limit else "")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ir", type=Path,
                    default=Path("docs/scenario/scenario_ir_v000.json"))
    ap.add_argument("--background-manifest", type=Path,
                    default=Path("out/backgrounds/background_manifest_rom_v000.json"))
    ap.add_argument("--silhouette-manifest", type=Path,
                    default=Path("out/silhouettes/silhouette_manifest_oam_v000.json"))
    ap.add_argument("--json", type=Path, default=Path(
        "docs/scenario/disasm/background_silhouette_pairs_v000.json"))
    ap.add_argument("--markdown", type=Path, default=Path(
        "docs/scenario/background_silhouette_pairs_v000.md"))
    args = ap.parse_args()

    ir = json.loads(args.ir.read_text(encoding="utf-8"))
    backgrounds = json.loads(args.background_manifest.read_text(encoding="utf-8"))
    silhouettes = json.loads(args.silhouette_manifest.read_text(encoding="utf-8"))
    nodes = {node["id"]: node for node in ir["nodes"]}
    outgoing: dict[str, list[str]] = defaultdict(list)
    for edge in ir["edges"]:
        outgoing[edge["from"]].append(edge["to"])

    observations: dict[tuple, dict] = {}
    load_count = 0
    local_next_count = 0
    local_current_count = 0
    successor_count = 0
    unresolved_loads = []

    def bg_at(node_id: str, event_index: int) -> tuple[int, dict]:
        event = nodes[node_id]["events"][event_index]
        event_values = values(event)
        if len(event_values) != 2:
            raise ValueError(f"{node_id}:{event_index}: invalid BG arguments")
        return event_values[1], event

    def first_successor_backgrounds(start_node: str) -> list[tuple[str, int]]:
        found: list[tuple[str, int]] = []
        queue = deque(outgoing.get(start_node, []))
        seen = set()
        while queue:
            node_id = queue.popleft()
            if node_id in seen:
                continue
            seen.add(node_id)
            first = next((i for i, event in enumerate(nodes[node_id]["events"])
                          if event.get("token") in BG_TOKENS), None)
            if first is not None:
                found.append((node_id, first))
            else:
                queue.extend(outgoing.get(node_id, []))
        return found

    for node_id, node in nodes.items():
        events = node["events"]
        for event_index, event in enumerate(events):
            token = event.get("token")
            if token not in SILHOUETTE_COMMANDS:
                continue
            operation, page, argument_index = SILHOUETTE_COMMANDS[token]
            if operation != "load":
                continue
            event_values = values(event)
            silhouette = event_values[argument_index] + page
            load_count += 1
            next_local = next((i for i in range(event_index + 1, len(events))
                               if events[i].get("token") in BG_TOKENS), None)
            previous_local = next((i for i in range(event_index - 1, -1, -1)
                                   if events[i].get("token") in BG_TOKENS), None)
            targets: list[tuple[str, int]]
            reason: str
            if next_local is not None:
                targets = [(node_id, next_local)]
                reason = "next_background_in_node"
                local_next_count += 1
            elif previous_local is not None:
                targets = [(node_id, previous_local)]
                reason = "current_background_in_node"
                local_current_count += 1
            else:
                targets = first_successor_backgrounds(node_id)
                reason = "first_background_on_successor_paths"
                successor_count += 1
            if not targets:
                unresolved_loads.append({"node_id": node_id, "event_index": event_index,
                                         "silhouette_id": silhouette})
            for bg_node_id, bg_event_index in targets:
                background, bg_event = bg_at(bg_node_id, bg_event_index)
                key = (background, silhouette, reason, node_id, event_index,
                       bg_node_id, bg_event_index)
                observations[key] = {
                    "background_id": background,
                    "silhouette_id": silhouette,
                    "reason": reason,
                    "load_site": {
                        "node_id": node_id,
                        "event_index": event_index,
                        "source_ready_cursor": event["source_ready_cursor"]["lorom"],
                        "token": f"${token:04X}",
                        "token_name": event.get("name"),
                    },
                    "background_site": {
                        "node_id": bg_node_id,
                        "event_index": bg_event_index,
                        "source_ready_cursor": bg_event["source_ready_cursor"]["lorom"],
                        "token": f"${bg_event['token']:04X}",
                        "token_name": bg_event.get("name"),
                    },
                    "node_text": node_text(node),
                }

    pair_sites: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for observation in observations.values():
        pair_sites[(observation["background_id"], observation["silhouette_id"])].append(observation)
    background_images = {
        row["gfx_id"]: [path for variant in row["variants"] for path in variant["output"]]
        for row in backgrounds["resources"]
    }
    silhouette_images = {
        row["control_input"]: [frame["output"] for frame in row["frames"]]
        for row in silhouettes["sets"]
    }
    pairs = []
    by_background: dict[int, set[int]] = defaultdict(set)
    by_silhouette: dict[int, set[int]] = defaultdict(set)
    for (background, silhouette), sites in sorted(pair_sites.items()):
        by_background[background].add(silhouette)
        by_silhouette[silhouette].add(background)
        pairs.append({
            "background_id": background,
            "background_id_hex": f"${background:02X}",
            "silhouette_id": silhouette,
            "silhouette_id_hex": f"${silhouette:03X}",
            "observation_count": len(sites),
            "reasons": sorted({site["reason"] for site in sites}),
            "background_images": background_images.get(background, []),
            "silhouette_images": silhouette_images.get(silhouette, []),
            "sites": sorted(sites, key=lambda site: (
                site["load_site"]["node_id"], site["load_site"]["event_index"],
                site["background_site"]["node_id"], site["background_site"]["event_index"],
            )),
        })
    result = {
        "format": "kamaitachi-sfc-background-silhouette-pairs",
        "version": 0,
        "method": (
            "For each graphics-load site, prefer the next background transition in the same "
            "basic block; if the load follows a transition with no later local transition, use "
            "that current background; otherwise follow every CFG branch to its first transition. "
            "This models the engine's queued load-then-transition presentation pattern without "
            "assuming indefinite graphics lifetime. IDs are deliberately unnamed."
        ),
        "source": {
            "scenario_ir": str(args.ir),
            "background_manifest": str(args.background_manifest),
            "silhouette_manifest": str(args.silhouette_manifest),
        },
        "statistics": {
            "pair_count": len(pairs),
            "background_count": len(by_background),
            "silhouette_count": len(by_silhouette),
            "observation_site_count": len(observations),
            "load_site_count": load_count,
            "local_next_transition_loads": local_next_count,
            "local_current_background_loads": local_current_count,
            "successor_path_transition_loads": successor_count,
            "unresolved_loads": unresolved_loads,
        },
        "by_background": [
            {
                "background_id": bg,
                "background_id_hex": f"${bg:02X}",
                "silhouette_ids": sorted(ids),
                "silhouette_ids_hex": [f"${value:03X}" for value in sorted(ids)],
            }
            for bg, ids in sorted(by_background.items())
        ],
        "by_silhouette": [
            {
                "silhouette_id": sil,
                "silhouette_id_hex": f"${sil:03X}",
                "background_ids": sorted(ids),
                "background_ids_hex": [f"${value:02X}" for value in sorted(ids)],
            }
            for sil, ids in sorted(by_silhouette.items())
        ],
        "pairs": pairs,
    }
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")

    lines = [
        "# 背景IDとシルエットIDの対応表 v000",
        "",
        "正規シナリオIRのgraphics loadと直近の背景遷移を結合した数値ID表。名称は未付与。",
        "同一blockではload後のBG切替を優先し、それがなければ直前BG、どちらもなければ各後続経路の最初のBGへ結ぶ。",
        "",
        f"- 組合せ: {len(pairs)}",
        f"- 背景ID: {len(by_background)}",
        f"- シルエットID: {len(by_silhouette)}",
        f"- 根拠site: {len(observations)}",
        "",
        "| 背景ID | 対応シルエットID | 件数 |",
        "|---:|---|---:|",
    ]
    for bg, ids in sorted(by_background.items()):
        hex_ids = " ".join(f"`${value:03X}`" for value in sorted(ids))
        lines.append(f"| `${bg:02X}` | {hex_ids} | {len(ids)} |")
    lines.extend(["", "完全な出現箇所・逆引き・画像パスはJSON正本を参照。", ""])
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(result["statistics"], ensure_ascii=False, indent=2))
    print(args.json)
    print(args.markdown)


if __name__ == "__main__":
    main()
