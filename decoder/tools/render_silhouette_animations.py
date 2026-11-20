#!/usr/bin/env python3
"""Build inspection GIFs from silhouette construction animation sequences."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

FRAME_MS = 1000 / 60.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/silhouettes/silhouette_manifest_oam_v000.json"))
    ap.add_argument("--out-dir", type=Path,
                    default=Path("out/silhouettes/animations_oam_v000"))
    ap.add_argument("--output-manifest", type=Path, default=Path(
        "out/silhouettes/silhouette_animation_manifest_oam_v000.json"))
    args = ap.parse_args()
    source = json.loads(args.manifest.read_text(encoding="utf-8"))
    frame_images = {
        frame["frame_id"]: Path(frame["output"])
        for row in source["sets"] for frame in row["frames"]
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    animations = []

    for row in source["sets"]:
        sequence = row["animation"]
        if len(sequence) <= 1:
            continue
        images = []
        durations_ms = []
        for item in sequence:
            frame_id = item["frame_id"]
            images.append(Image.open(frame_images[frame_id]).convert("RGBA"))
            # GIF delay resolution is 10 ms. Quantize explicitly so the
            # manifest records the encoded timing, not an unavailable value.
            durations_ms.append(max(10, round(item["duration_frames"] * FRAME_MS / 10) * 10))
        output = args.out_dir / f"silhouette_{row['control_input']:03X}.gif"
        images[0].save(
            output,
            save_all=True,
            append_images=images[1:],
            duration=durations_ms,
            loop=0,
            disposal=2,
            transparency=0,
            optimize=False,
        )
        with Image.open(output) as encoded:
            encoded_frame_count = encoded.n_frames
            encoded_duration_ms = 0
            for encoded_index in range(encoded.n_frames):
                encoded.seek(encoded_index)
                encoded_duration_ms += encoded.info.get("duration", 0)
        animations.append({
            "control_input": row["control_input"],
            "control_input_hex": row["control_input_hex"],
            "sequence": sequence,
            "duration_ms": durations_ms,
            "encoded_frame_count": encoded_frame_count,
            "encoded_duration_ms": encoded_duration_ms,
            "total_snes_frames": sum(item["duration_frames"] for item in sequence),
            "output": str(output),
        })
        print(f"animation {row['control_input_hex']}: {len(sequence)} steps -> {output}")

    manifest = {
        "format": "kamaitachi-sfc-silhouette-animation-manifest",
        "version": 0,
        "timing": {
            "source_unit": "SNES frames",
            "gif_conversion": "round(source_frames * 1000 / 60 / 10) * 10 milliseconds",
            "identical_frames": "the GIF encoder may coalesce consecutive identical images while preserving duration",
            "gif_loop": "infinite for inspection; runtime repetition semantics are not asserted",
        },
        "statistics": {"animation_count": len(animations)},
        "animations": animations,
    }
    args.output_manifest.parent.mkdir(parents=True, exist_ok=True)
    args.output_manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.output_manifest)


if __name__ == "__main__":
    main()
