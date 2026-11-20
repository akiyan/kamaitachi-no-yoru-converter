#!/usr/bin/env python3
"""Build background-composited GIFs for every paired silhouette animation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

from render_background_silhouette_composites import subtract_mask


FRAME_MS = 1000 / 60.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=Path, default=Path(
        "docs/scenario/disasm/background_silhouette_pairs_v000.json"))
    ap.add_argument("--silhouettes", type=Path, default=Path(
        "out/silhouettes/silhouette_manifest_oam_v000.json"))
    ap.add_argument("--rom-manifest", type=Path, default=Path(
        "out/silhouettes/rom_decompressed_v000/silhouette_rom_manifest_v000.json"))
    ap.add_argument("--out", type=Path, default=Path(
        "out/silhouettes/composited_animations_v000"))
    ap.add_argument("--manifest", type=Path, default=Path(
        "out/silhouettes/silhouette_composite_animation_manifest_v000.json"))
    args = ap.parse_args()

    pairs = json.loads(args.pairs.read_text(encoding="utf-8"))["pairs"]
    rendered = json.loads(args.silhouettes.read_text(encoding="utf-8"))["sets"]
    rom_sets = json.loads(args.rom_manifest.read_text(encoding="utf-8"))["sets"]
    rendered_by_id = {row["control_input"]: row for row in rendered}
    construction_by_id = {row["control_input"]: row["construction"] for row in rom_sets}
    args.out.mkdir(parents=True, exist_ok=True)
    records = []
    animated_controls = {
        control for control, construction in construction_by_id.items()
        if len(construction["animation"]) > 1
    }
    for pair in pairs:
        control = pair["silhouette_id"]
        if control not in animated_controls:
            continue
        background_path = next(
            Path(path) for path in pair["background_images"]
            if Path(path).suffix.lower() == ".png"
        )
        background = Image.open(background_path).convert("RGB")
        row = rendered_by_id[control]
        frame_paths = {frame["frame_id"]: Path(frame["output"])
                       for frame in row["frames"]}
        construction = construction_by_id[control]
        color = construction["silhouette_color_bgr15"]
        images = []
        durations = []
        sequence = []
        for item in construction["animation"]:
            frame_id = item["frame_id"]
            mask = Image.open(frame_paths[frame_id]).convert("RGBA")
            images.append(subtract_mask(background, mask, color))
            duration = max(10, round(item["duration_frames"] * FRAME_MS / 10) * 10)
            durations.append(duration)
            sequence.append({
                "frame_id": frame_id,
                "duration_frames": item["duration_frames"],
                "encoded_duration_ms": duration,
                "mask": str(frame_paths[frame_id]),
            })
        output = args.out / f"bg_{pair['background_id']:02X}_silh_{control:03X}.gif"
        images[0].save(
            output,
            save_all=True,
            append_images=images[1:],
            duration=durations,
            loop=0,
            disposal=2,
            optimize=False,
        )
        with Image.open(output) as encoded:
            encoded_frames = encoded.n_frames
            encoded_duration = 0
            for index in range(encoded.n_frames):
                encoded.seek(index)
                encoded_duration += encoded.info.get("duration", 0)
        records.append({
            "background_id": pair["background_id"],
            "silhouette_id": control,
            "subtract_color_bgr15": color,
            "source_step_count": len(sequence),
            "source_duration_frames": sum(item["duration_frames"] for item in sequence),
            "encoded_frame_count": encoded_frames,
            "encoded_duration_ms": encoded_duration,
            "background": str(background_path),
            "sequence": sequence,
            "output": str(output),
        })
    paired_animated_controls = {row["silhouette_id"] for row in records}
    manifest = {
        "format": "kamaitachi-sfc-background-silhouette-animations",
        "version": 0,
        "timing": {
            "source_unit": "SNES frames",
            "gif_conversion": "round(source_frames * 1000 / 60 / 10) * 10 milliseconds",
            "gif_loop": "infinite for inspection; runtime repetition is not asserted",
        },
        "statistics": {
            "rom_animation_control_count": len(animated_controls),
            "scenario_paired_animation_control_count": len(paired_animated_controls),
            "background_animation_pair_count": len(records),
            "unpaired_animation_controls": sorted(animated_controls - paired_animated_controls),
        },
        "animations": records,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(manifest["statistics"], ensure_ascii=False, indent=2))
    print(args.manifest)


if __name__ == "__main__":
    main()
