#!/usr/bin/env python3
"""Build one canonical catalog joining ROM audio, runtime, and scenario data."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def hexint(value: str) -> int:
    return int(value.removeprefix("$"), 16)


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav-manifest", type=Path,
                    default=Path("out/audio/wav_trimmed_manifest.json"))
    ap.add_argument("--lifetime", type=Path, default=Path(
        "docs/scenario/disasm/audio_lifetime_manifest_v000.json"))
    ap.add_argument("--flow", type=Path, default=Path(
        "docs/scenario/disasm/audio_sequence_flow_v000.json"))
    ap.add_argument("--usage", type=Path, default=Path(
        "docs/scenario/disasm/audio_scenario_usage_v000.json"))
    ap.add_argument("--controls", type=Path, default=Path(
        "docs/scenario/disasm/sound_control_programs_v000.json"))
    ap.add_argument("--sustained-wavs", type=Path,
                    default=Path("out/audio/sustained_wav_manifest_v000.json"))
    ap.add_argument("--brr-samples", type=Path,
                    default=Path("out/audio/brr_sample_manifest_v000.json"))
    ap.add_argument("--output", type=Path, default=Path(
        "docs/scenario/disasm/audio_catalog_v000.json"))
    args = ap.parse_args()

    wav_rows = {row["id"]: row for row in load(args.wav_manifest)}
    lifetime = load(args.lifetime)
    runtime_rows = {
        hexint(row["sequence_record_id"]): row
        for row in lifetime["sequence_records"]
    }
    flow_rows = {hexint(row["sequence_id"]): row for row in load(args.flow)["records"]}
    aliases: dict[int, list[dict]] = defaultdict(list)
    for row in lifetime["logical_sound_profiles"]:
        aliases[hexint(row["sound_record_id"])].append(row)

    scenario_by_logical: dict[int, Counter[str]] = defaultdict(Counter)
    scenario_tuple_count: dict[int, int] = defaultdict(int)
    scenario_examples: dict[int, list[dict]] = defaultdict(list)
    usage = load(args.usage)
    sustained_wavs = ({row["sequence_record_id"]: row
                       for row in load(args.sustained_wavs)}
                      if args.sustained_wavs.exists() else {})
    brr_manifest = load(args.brr_samples) if args.brr_samples.exists() else None
    brr_by_record: dict[int, set[int]] = defaultdict(set)
    if brr_manifest:
        for sample in brr_manifest["samples"]:
            for sequence_id in sample["sequence_record_ids"]:
                brr_by_record[sequence_id].add(sample["sample_id"])
    for command in usage["commands"]:
        mapping = command.get("sound_mapping")
        if not mapping:
            continue
        logical_id = hexint(mapping["logical_sound_id"])
        scenario_by_logical[logical_id][command["token"]] += command["reachable_use_count"]
        scenario_tuple_count[logical_id] += 1
        scenario_examples[logical_id].append({
            "token": command["token"],
            "arguments": command["arguments"],
            "reachable_use_count": command["reachable_use_count"],
        })

    records = []
    for sequence_id in range(195):
        wav = wav_rows[sequence_id]
        runtime = runtime_rows[sequence_id]
        flow = flow_rows[sequence_id]
        flow_commands = [cmd for channel in flow["channels"]
                         for cmd in channel["flow_commands"]]
        selectors = sorted({cmd["selector"] for cmd in flow_commands
                            if cmd["kind"] == "repetition_selector_branch"})
        raw_sequence = Path(f"out/audio/sfx_sequences/sfx_seq_{sequence_id:03d}.bin")
        vgm = Path(f"out/audio/rom_music/all/song_{sequence_id:02X}_full.vgm")
        mp3 = Path(f"out/audio/rom_music/all/song_{sequence_id:02X}_full.mp3")

        logical_aliases = []
        for alias in aliases[sequence_id]:
            logical_id = hexint(alias["logical_id"])
            logical_aliases.append({
                **alias,
                "scenario_tuple_count": scenario_tuple_count[logical_id],
                "scenario_command_use_counts": dict(sorted(
                    scenario_by_logical[logical_id].items())),
                "scenario_command_examples": scenario_examples[logical_id],
            })

        wav_entry = {
            "path": wav["wav"],
            "exists": Path("out/audio", wav["wav"]).is_file(),
            "sample_rate": wav["sample_rate"],
            "channels": wav["channels"],
            "duration_seconds": wav["duration_seconds"],
            "peak": wav["peak"],
            "silent": wav["trim"]["silent"],
            "alternate_rate_path": wav.get("modes", {}).get("13k3", {}).get("wav"),
        }
        records.append({
            "sequence_record_id": sequence_id,
            "sequence_record_id_hex": f"${sequence_id:02X}",
            "sequence_lorom": wav["sequence_lorom"],
            "sequence_bytes": wav["sequence_bytes"],
            "raw_sequence_path": str(raw_sequence),
            "raw_sequence_exists": raw_sequence.is_file(),
            "tempo": flow["tempo"],
            "channel_count": flow["channel_count"],
            "flow": {
                "has_backward_EA": runtime["static_sequence_flow"]["has_backward_EA"],
                "has_selector_E0": runtime["static_sequence_flow"]["has_selector_E0"],
                "selector_values": selectors,
                "all_channels_have_end_path": runtime["static_sequence_flow"][
                    "all_channels_have_end_path"],
            },
            "runtime_lifetime": runtime,
            "playback_class": (
                "sustained" if runtime["classification"] == "sustained_at_observation_limit"
                else "quick_one_shot" if runtime["quick_natural_end"]
                else "finite_one_shot"
            ),
            "recorded_wav": wav_entry,
            "sustained_original_wav": sustained_wavs.get(sequence_id),
            "brr_sample_ids": sorted(brr_by_record.get(sequence_id, set())),
            "musical_render": {
                "available": vgm.is_file() and mp3.is_file(),
                "vgm": str(vgm) if vgm.is_file() else None,
                "mp3": str(mp3) if mp3.is_file() else None,
            },
            "logical_sound_aliases": logical_aliases,
        })

    controls = load(args.controls)
    classifications = Counter(row["playback_class"] for row in records)
    result = {
        "format": "kamaitachi-sfc-audio-catalog",
        "version": 0,
        "source": {
            "sequence_table": "$23:82EC / file $1182EC",
            "sequence_record_count": 195,
            "logical_sound_table": "$01:BBCB",
            "runtime_observation_limit_seconds": 29.951,
            "notes": [
                "sustained means still active at the 30-second observation limit; it does not by itself mean BGM",
                "EA sequence repetition and BRR sample LOOP flags are different layers",
                "E0 branches select numbered partial ranges through control programs",
            ],
        },
        "statistics": {
            "sequence_record_count": len(records),
            "logical_sound_profile_count": sum(len(row["logical_sound_aliases"])
                                               for row in records),
            "scenario_referenced_logical_sound_count": len(scenario_by_logical),
            "playback_class_counts": dict(sorted(classifications.items())),
            "raw_sequence_file_count": sum(row["raw_sequence_exists"] for row in records),
            "recorded_wav_count": sum(row["recorded_wav"]["exists"] for row in records),
            "sustained_original_wav_count": sum(
                row["sustained_original_wav"] is not None for row in records),
            "musical_render_count": sum(row["musical_render"]["available"] for row in records),
            "selector_capable_record_count": sum(row["flow"]["has_selector_E0"] for row in records),
            "unique_brr_sample_count": (0 if brr_manifest is None else
                                        brr_manifest["statistics"]["unique_sample_count"]),
            "records_with_captured_brr_count": sum(bool(row["brr_sample_ids"])
                                                   for row in records),
        },
        "control_programs": controls["programs"],
        "brr_sample_manifest": None if brr_manifest is None else str(args.brr_samples),
        "records": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(result["statistics"], ensure_ascii=False, indent=2))
    print(args.output)


if __name__ == "__main__":
    main()
