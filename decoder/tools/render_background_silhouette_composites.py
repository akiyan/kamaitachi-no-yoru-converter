#!/usr/bin/env python3
"""Render numeric background/silhouette pairs with SNES 5-bit subtraction."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image


def components_bgr15(value: int) -> tuple[int, int, int]:
    return value & 31, value >> 5 & 31, value >> 10 & 31


def subtract_mask(background: Image.Image, mask: Image.Image, color: int) -> Image.Image:
    background = background.convert("RGB")
    mask = mask.convert("RGBA")
    if background.size != (256, 224) or mask.size != (256, 256):
        raise ValueError(f"unexpected sizes: background={background.size}, mask={mask.size}")
    red_sub, green_sub, blue_sub = components_bgr15(color)
    output = background.copy()
    bg_pixels = background.load()
    mask_pixels = mask.load()
    out_pixels = output.load()
    for y in range(224):
        for x in range(256):
            if mask_pixels[x, y][3] == 0:
                continue
            red, green, blue = bg_pixels[x, y]
            # Work in the PPU's native 5-bit domain, clamp each component, then
            # expand exactly as the background renderer does.
            r5 = max(0, round(red * 31 / 255) - red_sub)
            g5 = max(0, round(green * 31 / 255) - green_sub)
            b5 = max(0, round(blue * 31 / 255) - blue_sub)
            out_pixels[x, y] = (
                r5 << 3 | r5 >> 2,
                g5 << 3 | g5 >> 2,
                b5 << 3 | b5 >> 2,
            )
    return output


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=Path, default=Path(
        "docs/scenario/disasm/background_silhouette_pairs_v000.json"))
    ap.add_argument("--rom-manifest", type=Path, default=Path(
        "out/silhouettes/rom_decompressed_v000/silhouette_rom_manifest_v000.json"))
    ap.add_argument("--out", type=Path,
                    default=Path("out/silhouettes/composited_v000"))
    ap.add_argument("--manifest", type=Path, default=Path(
        "out/silhouettes/silhouette_composite_manifest_v000.json"))
    ap.add_argument("--all-frames", action="store_true")
    args = ap.parse_args()

    pairs = json.loads(args.pairs.read_text(encoding="utf-8"))
    rom_manifest = json.loads(args.rom_manifest.read_text(encoding="utf-8"))
    construction = {
        row["control_input"]: row["construction"] for row in rom_manifest["sets"]
    }
    args.out.mkdir(parents=True, exist_ok=True)
    records = []
    for pair in pairs["pairs"]:
        bg_paths = [Path(path) for path in pair["background_images"]
                    if Path(path).suffix.lower() == ".png"]
        mask_paths = [Path(path) for path in pair["silhouette_images"]
                      if Path(path).suffix.lower() == ".png"]
        if not bg_paths or not mask_paths:
            raise FileNotFoundError(
                f"missing images for BG ${pair['background_id']:02X}, "
                f"silhouette ${pair['silhouette_id']:03X}"
            )
        if not args.all_frames:
            bg_paths = bg_paths[:1]
            mask_paths = mask_paths[:1]
        color = construction[pair["silhouette_id"]]["silhouette_color_bgr15"]
        for bg_index, bg_path in enumerate(bg_paths):
            for mask_path in mask_paths:
                frame_id = int(mask_path.stem.rsplit("_", 1)[1], 16)
                output = args.out / (
                    f"bg_{pair['background_id']:02X}_{bg_index:02X}_"
                    f"silh_{pair['silhouette_id']:03X}_frame_{frame_id:03X}.png"
                )
                subtract_mask(Image.open(bg_path), Image.open(mask_path), color).save(
                    output, optimize=True
                )
                records.append({
                    "background_id": pair["background_id"],
                    "background_variant": bg_index,
                    "silhouette_id": pair["silhouette_id"],
                    "frame_id": frame_id,
                    "subtract_color_bgr15": color,
                    "background": str(bg_path),
                    "mask": str(mask_path),
                    "output": str(output),
                })
    manifest = {
        "format": "kamaitachi-sfc-background-silhouette-composites",
        "version": 0,
        "method": (
            "For each nonzero 2bpp silhouette pixel, subtract the construction BGR15 "
            "color component-wise from the ROM background in the SNES 5-bit domain. "
            "All nonzero indices use the same color, matching $02:890C/$02:8933."
        ),
        "all_frames": args.all_frames,
        "statistics": {
            "pair_count": len(pairs["pairs"]),
            "image_count": len(records),
        },
        "records": records,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(manifest["statistics"], indent=2))
    print(args.manifest)


if __name__ == "__main__":
    main()
