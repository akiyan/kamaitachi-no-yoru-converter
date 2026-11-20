#!/usr/bin/env python3
"""Validate all transparent silhouette frame renders."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/silhouettes/silhouette_manifest_oam_v000.json"))
    ap.add_argument("--usage", type=Path, default=Path(
        "docs/scenario/disasm/silhouette_scenario_usage_v000.json"))
    ap.add_argument("--animations", type=Path, default=Path(
        "out/silhouettes/silhouette_animation_manifest_oam_v000.json"))
    ap.add_argument("--report", type=Path, default=Path(
        "docs/scenario/disasm/silhouette_validation_v000.json"))
    args = ap.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    usage = json.loads(args.usage.read_text(encoding="utf-8"))
    animation_manifest = json.loads(args.animations.read_text(encoding="utf-8"))
    errors: list[str] = []
    warnings: list[str] = []
    sets = manifest["sets"]
    expected_ids = list(range(0x2F6))
    if [row["control_input"] for row in sets] != expected_ids:
        errors.append("control inputs are not the exact contiguous range $000-$2F5")

    frame_ids: set[int] = set()
    png_count = 0
    blank_frames = []
    for row in sets:
        if row["graphics_bytes"] % 16:
            errors.append(f"{row['control_input_hex']}: 2bpp size is not tile-aligned")
        for frame in row["frames"]:
            frame_id = frame["frame_id"]
            if frame_id in frame_ids:
                errors.append(f"duplicate frame ID ${frame_id:03X}")
            frame_ids.add(frame_id)
            if frame["used_tile_id_max"] is not None and \
                    frame["used_tile_id_max"] >= row["tile_count"]:
                errors.append(f"${frame_id:03X}: tile reference outside graphics")
            path = Path(frame["output"])
            png_count += 1
            if not path.is_file():
                errors.append(f"missing image: {path}")
                continue
            with Image.open(path) as image:
                if image.size != (256, 256) or image.mode != "RGBA":
                    errors.append(f"{path}: expected 256x256 RGBA")
                if image.getbbox() is None:
                    blank_frames.append(frame_id)

    if frame_ids != set(range(0x3AC)):
        errors.append("frame IDs are not the exact contiguous range $000-$3AB")
    if blank_frames:
        warnings.append("fully transparent frames: " + ", ".join(
            f"${frame_id:03X}" for frame_id in blank_frames))
    missing = usage["statistics"]["missing_extracted_ids"]
    if missing:
        errors.append(f"scenario references missing control inputs: {missing}")

    gif_count = 0
    for animation in animation_manifest["animations"]:
        path = Path(animation["output"])
        if not path.is_file():
            errors.append(f"missing animation: {path}")
            continue
        gif_count += 1
        with Image.open(path) as image:
            if image.size != (256, 256) or image.format != "GIF":
                errors.append(f"{path}: expected 256x256 GIF")
            if image.n_frames != animation["encoded_frame_count"]:
                errors.append(
                    f"{path}: {image.n_frames} encoded frames, expected "
                    f"{animation['encoded_frame_count']}")
            duration_ms = 0
            for index in range(image.n_frames):
                image.seek(index)
                duration_ms += image.info.get("duration", 0)
            if duration_ms != animation["encoded_duration_ms"] or \
                    duration_ms != sum(animation["duration_ms"]):
                errors.append(f"{path}: encoded duration mismatch ({duration_ms} ms)")

    report = {
        "format": "kamaitachi-sfc-silhouette-validation",
        "version": 0,
        "valid": not errors,
        "counts": {
            "control_sets": len(sets),
            "unique_frame_ids": len(frame_ids),
            "png_files_checked": png_count,
            "animation_gifs_checked": gif_count,
            "scenario_resource_command_sites": usage["statistics"]["command_site_count"],
            "scenario_referenced_control_inputs": usage["statistics"]["referenced_control_input_count"],
        },
        "errors": errors,
        "warnings": warnings,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
