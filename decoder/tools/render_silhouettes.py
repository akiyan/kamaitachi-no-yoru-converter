#!/usr/bin/env python3
"""Render every ROM-direct decompressed silhouette frame as a PNG mask."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

from PIL import Image


SIZE_TILES = 32
SIZE_PIXELS = SIZE_TILES * 8
EMPTY_TILE = 0x3FF


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tile_pixel(gfx: bytes, tile_id: int, x: int, y: int) -> int:
    offset = tile_id * 16 + y * 2
    bit = 7 - x
    return ((gfx[offset] >> bit) & 1) | (((gfx[offset + 1] >> bit) & 1) << 1)


def parse_info(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    size_match = re.search(r"Sprites are (SMALL|LARGE) \((16|32)x\2\)", text)
    color_match = re.search(r"Color value is 0x([0-9A-Fa-f]{4})", text)
    source_match = re.search(
        r"Gfx data sourced from frame 0x([0-9A-Fa-f]{3}) "
        r"\(code input 0x([0-9A-Fa-f]{3})\)", text)
    animation = [
        {"frame_id": int(frame, 16), "duration_frames": int(duration)}
        for frame, duration in re.findall(
            r"^ID ([0-9A-Fa-f]{3}) for (\d+) frames$", text, re.MULTILINE)
    ]
    if not (size_match and color_match and source_match):
        raise ValueError(f"could not parse {path}")
    return {
        "sprite_size": int(size_match.group(2)),
        "silhouette_color_bgr15": int(color_match.group(1), 16),
        "graphics_source_frame_id": int(source_match.group(1), 16),
        "graphics_source_control_input": int(source_match.group(2), 16),
        "animation": animation,
    }


def render_frame(gfx: bytes, tilemap: bytes) -> tuple[Image.Image, dict]:
    if len(tilemap) != SIZE_TILES * SIZE_TILES * 2:
        raise ValueError(f"tilemap size is {len(tilemap)}, expected 2048")
    tile_count = len(gfx) // 16
    image = Image.new("RGBA", (SIZE_PIXELS, SIZE_PIXELS), (0, 0, 0, 0))
    pixels = image.load()
    used_tiles: set[int] = set()
    color_counts = [0, 0, 0, 0]
    for ty in range(SIZE_TILES):
        for tx in range(SIZE_TILES):
            offset = (ty * SIZE_TILES + tx) * 2
            entry = tilemap[offset] | (tilemap[offset + 1] << 8)
            tile_id = entry & 0x3FF
            if tile_id == EMPTY_TILE:
                continue
            if tile_id >= tile_count:
                raise ValueError(f"tile ${tile_id:03X} outside {tile_count} tiles")
            used_tiles.add(tile_id)
            xflip = bool(entry & 0x4000)
            yflip = bool(entry & 0x8000)
            for py in range(8):
                sy = 7 - py if yflip else py
                for px in range(8):
                    sx = 7 - px if xflip else px
                    color = tile_pixel(gfx, tile_id, sx, sy)
                    color_counts[color] += 1
                    if color:
                        level = color * 85
                        pixels[tx * 8 + px, ty * 8 + py] = (
                            level, level, level, 255)
    bbox = image.getbbox()
    return image, {
        "used_tile_id_min": min(used_tiles, default=None),
        "used_tile_id_max": max(used_tiles, default=None),
        "used_tile_count": len(used_tiles),
        "color_index_pixel_counts": color_counts,
        "nontransparent_bbox": None if bbox is None else list(bbox),
    }


def render_oam_frame(gfx: bytes, frame: dict, sprite_size: int) -> tuple[Image.Image, dict]:
    """Render overlapping OBJ entries directly, preserving transparent overlap."""
    image = Image.new("RGBA", (SIZE_PIXELS, SIZE_PIXELS), (0, 0, 0, 0))
    pixels = image.load()
    used_tiles: set[int] = set()
    color_counts = [0, 0, 0, 0]
    entries = list(zip(frame["positions_xy"], frame["raw_oam_entries"]))
    palette_counts: dict[str, int] = {}
    for _position, entry in entries:
        key = str((entry >> 9) & 7)
        palette_counts[key] = palette_counts.get(key, 0) + 1
    # Lower OAM indices win priority on the SNES, so paint higher indices first.
    for (x, y), entry in reversed(entries):
        base_tile = entry & 0x1FF
        # Raw OAM palette bit selects one packed 1bpp silhouette. The other
        # plane belongs to a different sprite, not another opaque shade.
        plane = (entry >> 9) & 7
        if plane > 1:
            raise ValueError(f"unsupported raw silhouette palette {plane}")
        xflip = bool(entry & 0x4000)
        yflip = bool(entry & 0x8000)
        for py in range(sprite_size):
            dest_y = y + py
            if not 0 <= dest_y < SIZE_PIXELS:
                continue
            sy = sprite_size - 1 - py if yflip else py
            for px in range(sprite_size):
                dest_x = x + px
                if not 0 <= dest_x < SIZE_PIXELS:
                    continue
                sx = sprite_size - 1 - px if xflip else px
                tile_id = base_tile + (sy >> 3) * 0x10 + (sx >> 3)
                if tile_id * 16 + 15 >= len(gfx):
                    raise ValueError(f"tile ${tile_id:03X} outside {len(gfx) // 16} tiles")
                color = tile_pixel(gfx, tile_id, sx & 7, sy & 7)
                color_counts[color] += 1
                if color & (1 << plane):
                    used_tiles.add(tile_id)
                    pixels[dest_x, dest_y] = (255, 255, 255, 255)
    bbox = image.getbbox()
    return image, {
        "used_tile_id_min": min(used_tiles, default=None),
        "used_tile_id_max": max(used_tiles, default=None),
        "used_tile_count": len(used_tiles),
        "color_index_pixel_counts": color_counts,
        "nontransparent_bbox": None if bbox is None else list(bbox),
        "render_path": "direct_oam_selected_bitplane",
        "sprite_count": len(entries),
        "oam_palette_counts": palette_counts,
    }


def main(progress=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-root", type=Path, default=Path(
        "out/silhouettes/rom_decompressed_v000"))
    ap.add_argument("--out-dir", type=Path,
                    default=Path("out/silhouettes/png_oam_v000"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/silhouettes/silhouette_manifest_oam_v000.json"))
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    sets = []
    direct_manifest = args.input_root / "silhouette_rom_manifest_v000.json"
    if direct_manifest.is_file():
        source_rows = json.loads(direct_manifest.read_text(encoding="utf-8"))["sets"]
    else:
        source_rows = None
    directories = sorted(args.input_root.glob("0x* silh code input"),
                         key=lambda path: int(path.name[2:5], 16)) if source_rows is None else []
    iterable = source_rows if source_rows is not None else directories
    if progress:
        progress(0, len(iterable))
    for source in iterable:
        if source_rows is not None:
            control_input = source["control_input"]
            info = {
                "sprite_size": source["construction"]["sprite_size"],
                "silhouette_color_bgr15": source["construction"]["silhouette_color_bgr15"],
                "graphics_source_frame_id": source["construction"]["graphics_source_frame_id"],
                "graphics_source_control_input": source["construction"]["graphics_source_control_input"],
                "animation": source["construction"]["animation"],
            }
            gfx_path = Path(source["graphics"])
            frame_sources = [(row["frame_id"], Path(row["tilemap"]), row)
                             for row in source["frames"]]
            info_path = direct_manifest
        else:
            set_dir = source
            control_input = int(set_dir.name[2:5], 16)
            info_path = next(set_dir.glob("! * info.txt"))
            gfx_path = next(set_dir.glob("* gfx data.2bpp"))
            info = parse_info(info_path)
            frame_sources = [
                (int(re.search(r"0x([0-9A-Fa-f]{3})", path.name).group(1), 16), path, None)
                for path in sorted(
                    set_dir.glob("silh frame * converted tilemap.bin"),
                    key=lambda path: int(re.search(r"0x([0-9A-Fa-f]{3})", path.name).group(1), 16),
                )
            ]
        gfx = gfx_path.read_bytes()
        frames = []
        for frame_id, tilemap_path, direct_frame in frame_sources:
            if direct_frame is None:
                image, stats = render_frame(gfx, tilemap_path.read_bytes())
            else:
                image, stats = render_oam_frame(gfx, direct_frame, info["sprite_size"])
            output = args.out_dir / (
                f"silhouette_{control_input:03X}_frame_{frame_id:03X}.png")
            image.save(output, optimize=True)
            frames.append({
                "frame_id": frame_id,
                "frame_id_hex": f"${frame_id:03X}",
                "tilemap_source": str(tilemap_path),
                "tilemap_sha256": sha256(tilemap_path),
                "output": str(output),
                **stats,
            })
        sets.append({
            "control_input": control_input,
            "control_input_hex": f"${control_input:03X}",
            **info,
            "info_source": str(info_path),
            "graphics_source": str(gfx_path),
            "graphics_sha256": sha256(gfx_path),
            "graphics_bytes": len(gfx),
            "tile_count": len(gfx) // 16,
            "frames": frames,
        })
        print(f"silhouette ${control_input:03X}: {len(frames)} frame(s)")
        if progress:
            progress(len(sets), len(iterable))

    manifest = {
        "format": "kamaitachi-sfc-silhouette-manifest",
        "version": 0,
        "render": {
            "width": SIZE_PIXELS,
            "height": SIZE_PIXELS,
            "mode": "RGBA",
            "interpretation": (
                "2bpp color 0 is transparent; indices 1-3 are inspection grayscale. "
                "ROM-direct inputs use raw OAM order so overlapping sprites remain intact. "
                "Runtime BGR15 subtraction is produced by render_background_silhouette_composites.py."
            ),
        },
        "statistics": {
            "control_set_count": len(sets),
            "frame_image_count": sum(len(row["frames"]) for row in sets),
        },
        "sets": sets,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    print(args.manifest)


if __name__ == "__main__":
    main()
