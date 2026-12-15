"""Render all decompressed Kamaitachi background graphics to PNG/PPM.

This composes the ROM-direct Python output from ``decompress_backgrounds.py``.
The older Java output tree remains accepted for byte-comparison work.

The renderer understands standard SNES 4bpp tile data and 32x28 tilemaps. It
can use the ROM palette pointer table, or a stable grayscale palette for
structure checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

from romlib import load_rom, lorom_to_file


WIDTH_TILES = 32
HEIGHT_TILES = 28
TILE_SIZE = 32
TILEMAP_BYTES = WIDTH_TILES * HEIGHT_TILES * 2
GFX_PTR_LIST = 0x128000
GFX_PTR_ENTRY_SIZE = 9
GFX_PTR_COUNT = 0x82


def bgr15_to_rgb(value: int) -> tuple[int, int, int]:
    red5 = value & 0x1F
    green5 = (value >> 5) & 0x1F
    blue5 = (value >> 10) & 0x1F
    return (
        (red5 << 3) | (red5 >> 2),
        (green5 << 3) | (green5 >> 2),
        (blue5 << 3) | (blue5 >> 2),
    )


def read_gfx_ptrs(rom: bytes, gfx_id: int) -> tuple[int, int, int]:
    off = GFX_PTR_LIST + gfx_id * GFX_PTR_ENTRY_SIZE
    values = []
    for i in range(3):
        p = rom[off + i * 3] | (rom[off + i * 3 + 1] << 8) | (rom[off + i * 3 + 2] << 16)
        values.append(p)
    return values[0], values[1], values[2]


def grayscale_cgram() -> list[tuple[int, int, int]]:
    cgram = [(0, 0, 0)] * 256
    for pal in range(8):
        for color in range(16):
            v = color * 17
            cgram[pal * 16 + color] = (v, v, v)
    return cgram


def palette_cgram(rom: bytes, gfx_id: int) -> list[tuple[int, int, int]]:
    """Build CGRAM colors from Kamaitachi's background palette list.

    The background pointer table gives palette / tilemap / tileset pointers.
    The palette payload extends from the palette pointer to the tileset pointer.
    Byte 0 is a palette-row mask: bit 7 selects SNES palette 0, bit 6 palette 1,
    ... bit 0 palette 7.  One set bit corresponds to one following group of 15
    BGR15 colors. Color 0 in each row is implicit/transparent.
    """
    cgram = [(0, 0, 0)] * 256
    pal_ptr, _map_ptr, tile_ptr = read_gfx_ptrs(rom, gfx_id)
    off = lorom_to_file(pal_ptr)
    end = lorom_to_file(tile_ptr)
    if end <= off:
        return cgram

    mask = rom[off]
    palette_rows = [row for row in range(8) if mask & (0x80 >> row)]
    color_bytes = rom[off + 1:end]
    expected = len(palette_rows) * 15 * 2
    if len(color_bytes) != expected:
        raise ValueError(
            f"gfx {gfx_id:02X}: palette mask ${mask:02X} needs {expected} "
            f"bytes, got {len(color_bytes)}"
        )
    cursor = 0
    for palette_row in palette_rows:
        for color_in_row in range(1, 16):
            word = color_bytes[cursor] | (color_bytes[cursor + 1] << 8)
            cursor += 2
            cgram[palette_row * 16 + color_in_row] = bgr15_to_rgb(word & 0x7FFF)
    return cgram


def palette_metadata(rom: bytes, gfx_id: int) -> dict:
    pal_ptr, _map_ptr, tile_ptr = read_gfx_ptrs(rom, gfx_id)
    off = lorom_to_file(pal_ptr)
    end = lorom_to_file(tile_ptr)
    mask = rom[off]
    rows = [row for row in range(8) if mask & (0x80 >> row)]
    return {
        "mask": mask,
        "rows": rows,
        "color_count": (end - off - 1) // 2,
        "payload_bytes": end - off,
    }


def decode_tile_pixel(tileset: bytes, tile_id: int, x: int, y: int) -> int:
    off = tile_id * TILE_SIZE
    if off + TILE_SIZE > len(tileset):
        return 0
    bit = 7 - x
    p0 = (tileset[off + y * 2] >> bit) & 1
    p1 = (tileset[off + y * 2 + 1] >> bit) & 1
    p2 = (tileset[off + 16 + y * 2] >> bit) & 1
    p3 = (tileset[off + 16 + y * 2 + 1] >> bit) & 1
    return p0 | (p1 << 1) | (p2 << 2) | (p3 << 3)


def render(tileset: bytes, tilemap: bytes, cgram: list[tuple[int, int, int]]) -> list[list[tuple[int, int, int]]]:
    if len(tilemap) != TILEMAP_BYTES:
        raise ValueError(f"tilemap must be {TILEMAP_BYTES} bytes, got {len(tilemap)}")
    width = WIDTH_TILES * 8
    height = HEIGHT_TILES * 8
    image = [[(0, 0, 0) for _ in range(width)] for _ in range(height)]

    for ty in range(HEIGHT_TILES):
        for tx in range(WIDTH_TILES):
            ent_off = (ty * WIDTH_TILES + tx) * 2
            entry = tilemap[ent_off] | (tilemap[ent_off + 1] << 8)
            tile_id = entry & 0x03FF
            pal = (entry >> 10) & 0x07
            xflip = bool(entry & 0x4000)
            yflip = bool(entry & 0x8000)
            for py in range(8):
                sy = 7 - py if yflip else py
                for px in range(8):
                    sx = 7 - px if xflip else px
                    color = decode_tile_pixel(tileset, tile_id, sx, sy)
                    image[ty * 8 + py][tx * 8 + px] = cgram[pal * 16 + color]
    return image


def write_ppm(path: Path, image: list[list[tuple[int, int, int]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(f"P6\n{len(image[0])} {len(image)}\n255\n".encode("ascii"))
        for row in image:
            for r, g, b in row:
                f.write(bytes((r, g, b)))


def write_png(path: Path, image: list[list[tuple[int, int, int]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    height = len(image)
    width = len(image[0])
    flat = [pixel for row in image for pixel in row]
    output = Image.new("RGB", (width, height))
    output.putdata(flat)
    output.save(path, format="PNG", optimize=True)


def find_tilemap(root: Path, gfx_id: int) -> Path:
    matches = sorted((root / "decompressed tilemaps").glob(f"{gfx_id:02X} *combined tilemap.bin"))
    if not matches:
        raise FileNotFoundError(f"decompressed tilemap for gfx id {gfx_id:02X} not found")
    return matches[0]


def find_tilemaps(root: Path, gfx_id: int) -> list[Path]:
    direct = root / "tilemaps"
    if direct.is_dir():
        matches = sorted(direct.glob(f"{gfx_id:02X}_??_??????.bin"))
    else:
        matches = sorted((root / "decompressed tilemaps").glob(
            f"{gfx_id:02X} *combined tilemap.bin"
        ))
    if not matches:
        raise FileNotFoundError(f"decompressed tilemap for gfx id {gfx_id:02X} not found")
    return matches


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ptr_dict(pointer: int, normalize_low_word: bool = False) -> dict:
    normalized = pointer | 0x8000 if normalize_low_word else pointer
    return {
        "raw_lorom": f"${pointer >> 16:02X}:{pointer & 0xFFFF:04X}",
        "normalized_lorom": f"${normalized >> 16:02X}:{normalized & 0xFFFF:04X}",
        "file_offset": f"$%06X" % lorom_to_file(normalized),
    }


def render_ids(rom: bytes, gfx_ids: list[int], refs_root: Path,
               out_dir: Path, image_format: str, grayscale: bool, progress=None) -> dict:
    rows = []
    if progress:
        progress(0, len(gfx_ids))
    for gfx_id in gfx_ids:
        pal_ptr, map_ptr, tile_ptr = read_gfx_ptrs(rom, gfx_id)
        normalized_map_ptr = map_ptr | 0x8000
        direct_tilesets = refs_root / "tilesets"
        if direct_tilesets.is_dir():
            matches = sorted(direct_tilesets.glob(f"{gfx_id:02X}_??????.bin"))
            if len(matches) != 1:
                raise FileNotFoundError(f"expected one direct tileset for gfx ID {gfx_id:02X}")
            tileset_path = matches[0]
        else:
            tileset_path = (refs_root / "decompressed tilesets from JP game" /
                            f"decompressed tileset {gfx_id:02X}.bin")
        tileset = tileset_path.read_bytes()
        tile_count = len(tileset) // TILE_SIZE
        cgram = grayscale_cgram() if grayscale else palette_cgram(rom, gfx_id)
        pal_meta = palette_metadata(rom, gfx_id)
        variants = []
        tilemap_paths = find_tilemaps(refs_root, gfx_id)
        for tilemap_path in tilemap_paths:
            tilemap = tilemap_path.read_bytes()
            if len(tilemap) != TILEMAP_BYTES:
                raise ValueError(f"{tilemap_path}: expected {TILEMAP_BYTES} bytes")
            entries = [tilemap[i] | (tilemap[i + 1] << 8)
                       for i in range(0, len(tilemap), 2)]
            tile_ids = [entry & 0x03FF for entry in entries]
            used_palettes = sorted({(entry >> 10) & 7 for entry in entries})
            if max(tile_ids) >= tile_count:
                raise ValueError(
                    f"gfx {gfx_id:02X}: tilemap uses {max(tile_ids):03X}, "
                    f"tileset has {tile_count} tiles"
                )
            if "$" in tilemap_path.name:
                encoded_ptr = int(tilemap_path.name.split("$")[1].split()[0], 16)
            else:
                encoded_ptr = int(tilemap_path.stem.rsplit("_", 1)[1], 16)
            role = "primary" if encoded_ptr == normalized_map_ptr else "secondary"
            if len(tilemap_paths) == 1:
                stem = f"background_{gfx_id:02X}"
            else:
                stem = f"background_{gfx_id:02X}_{role}_{encoded_ptr:06X}"
            image = render(tileset, tilemap, cgram)
            output_paths = []
            if image_format in ("png", "both"):
                path = out_dir / f"{stem}.png"
                write_png(path, image)
                output_paths.append(path)
            if image_format in ("ppm", "both"):
                path = out_dir / f"{stem}.ppm"
                write_ppm(path, image)
                output_paths.append(path)
            unique_rgb = len({pixel for image_row in image for pixel in image_row})
            variants.append({
                "role": role,
                "tilemap_pointer": f"${encoded_ptr >> 16:02X}:{encoded_ptr & 0xFFFF:04X}",
                "tilemap_source": str(tilemap_path),
                "tilemap_sha256": sha256(tilemap_path),
                "used_tile_id_min": min(tile_ids),
                "used_tile_id_max": max(tile_ids),
                "used_palette_rows": used_palettes,
                "palette_rows_not_loaded_by_record": sorted(
                    set(used_palettes) - set(pal_meta["rows"])
                ),
                "output": [str(path) for path in output_paths],
                "unique_rgb_colors": unique_rgb,
            })
        row = {
            "gfx_id": gfx_id,
            "gfx_id_hex": f"${gfx_id:02X}",
            "palette_pointer": ptr_dict(pal_ptr),
            "tilemap_pointer": ptr_dict(map_ptr, normalize_low_word=True),
            "tileset_pointer": ptr_dict(tile_ptr),
            "palette": pal_meta,
            "tileset_source": str(tileset_path),
            "tileset_sha256": sha256(tileset_path),
            "tileset_bytes": len(tileset),
            "tile_count": tile_count,
            "variants": variants,
        }
        rows.append(row)
        if progress:
            progress(len(rows), len(gfx_ids))
        print(f"gfx ${gfx_id:02X}: {len(variants)} image(s), "
              f"tiles={tile_count}, palettes={pal_meta['rows']}")
    return {
        "format": "kamaitachi-sfc-background-manifest",
        "version": 0,
        "source": {
            "pointer_table": "$25:8000 / file $128000",
            "entry_count": GFX_PTR_COUNT,
            "entry_size": 9,
            "decompressed_inputs": str(refs_root),
        },
        "render": {
            "width": WIDTH_TILES * 8,
            "height": HEIGHT_TILES * 8,
            "snes_format": "4bpp 8x8 tiles, 32x28 tilemap",
            "palette_mode": "grayscale" if grayscale else "ROM BGR15 palette mask",
        },
        "resources": rows,
    }


def main(progress=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("gfx_ids", nargs="*", type=lambda s: int(s, 16), help="graphics IDs, e.g. 00 01 08")
    ap.add_argument("--all", action="store_true", help="render all 0x82 graphics IDs")
    ap.add_argument("--refs-root", type=Path,
                    default=Path("out/backgrounds/rom_decompressed_v000"),
                    help="decompressed input root (ROM-direct output by default)")
    ap.add_argument("--out-dir", type=Path, default=Path("out/backgrounds/png_rom_v000"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/backgrounds/background_manifest_rom_v000.json"))
    ap.add_argument("--format", choices=("png", "ppm", "both"), default="png")
    ap.add_argument("--grayscale", action="store_true")
    args = ap.parse_args()

    if args.all and args.gfx_ids:
        ap.error("use either --all or explicit gfx_ids")
    gfx_ids = list(range(GFX_PTR_COUNT)) if args.all else args.gfx_ids
    if not gfx_ids:
        ap.error("provide --all or one or more gfx IDs")
    if any(not 0 <= gfx_id < GFX_PTR_COUNT for gfx_id in gfx_ids):
        ap.error("gfx IDs must be 00..81")
    rom = load_rom()
    manifest = render_ids(rom, gfx_ids, args.refs_root, args.out_dir,
                          args.format, args.grayscale, progress)
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(args.manifest)


if __name__ == "__main__":
    main()
