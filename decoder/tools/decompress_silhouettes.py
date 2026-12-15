#!/usr/bin/env python3
"""Extract silhouette graphics and frame placement directly from the ROM."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from romlib import load_rom, lorom_to_file


CONTROL_COUNT = 0x2F6
FRAME_COUNT = 0x3AC
CONSTRUCTION_POINTERS = 0x258000
GRID_POINTERS = 0x259CFE
OAM_POINTERS = 0x25A802
FRAME_TO_CONTROL = 0x25B306
GRAPHICS_POINTERS = 0x25BA5E
GRAPHICS_SIZES = 0x25C340
DEFAULT_COLOR = 0x04E7
EMPTY_TILE = 0x03FF


def u16(data: bytes, offset: int) -> int:
    return data[offset] | data[offset + 1] << 8


def u24(data: bytes, offset: int) -> int:
    return u16(data, offset) | data[offset + 2] << 16


def table16(data: bytes, offset: int, count: int) -> list[int]:
    return [u16(data, offset + i * 2) for i in range(count)]


def table24(data: bytes, offset: int, count: int) -> list[int]:
    return [u24(data, offset + i * 3) for i in range(count)]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decompress_graphics(rom: bytes, pointer: int) -> tuple[bytes, dict]:
    start = lorom_to_file(pointer)
    pos = start
    output = bytearray()
    commands = 0
    bank_advances = 0
    while len(output) < 0x2000:
        command = rom[pos]
        pos += 1
        if command == 0:
            break
        commands += 1
        count = command & 0x3F
        if command == 0x40:
            pos = (pos + 0x7FFF) & ~0x7FFF
            bank_advances += 1
        elif command < 0x40:
            output.extend(bytes(count))
        elif command < 0x80:
            output.extend(bytes([0xFF]) * count)
        elif command < 0xC0:
            count += 1
            output.extend(rom[pos:pos + count])
            pos += count
        else:
            count += 1
            value = rom[pos]
            pos += 1
            output.extend(bytes([value]) * count)
    if len(output) > 0x2000:
        del output[0x2000:]
    if len(output) % 16:
        raise ValueError(f"graphics at ${pointer:06X} is not tile-aligned")
    # Source is NES-planar; runtime/renderer input is SNES row-interleaved.
    interleaved = bytearray(len(output))
    order = (0, 8, 1, 9, 2, 10, 3, 11, 4, 12, 5, 13, 6, 14, 7, 15)
    for tile in range(0, len(output), 16):
        for dest, source in enumerate(order):
            interleaved[tile + dest] = output[tile + source]
    return bytes(interleaved), {
        "source_offset": start,
        "source_bytes_consumed": pos - start,
        "decompressed_bytes": len(output),
        "command_count": commands,
        "bank_advance_count": bank_advances,
    }


def construction(rom: bytes, pointer: int, frame_to_control: list[int]) -> dict:
    pos = lorom_to_file(pointer)
    start = pos
    first = u16(rom, pos)
    pos += 2
    base_frame = first & 0x1FFF
    color = DEFAULT_COLOR
    graphics_frame = 0
    animation = []
    words = [first]
    color_events = []
    while True:
        word = u16(rom, pos)
        pos += 2
        words.append(word)
        if word & 0x8000:
            break
        if word <= 0x1FFF:
            animation.append({
                "frame_id": base_frame + (word >> 8),
                "duration_frames": word & 0xFF,
                "raw_word": word,
            })
        elif word <= 0x3FFF:
            graphics_frame = word & 0x1FFF
        elif word & 0x6000 == 0x6000:
            color = u16(rom, pos)
            pos += 2
            words.append(color)
            color_events.append({"word_index": len(words) - 2, "bgr15": color})
    return {
        "pointer": pointer,
        "source_offset": start,
        "source_bytes_consumed": pos - start,
        "raw_words": words,
        "base_frame_id": base_frame,
        "sprite_size": 32 if first & 0x2000 else 16,
        "first_word_bit14": bool(first & 0x4000),
        "silhouette_color_bgr15": color,
        "color_events": color_events,
        "graphics_source_frame_id": graphics_frame,
        "graphics_source_control_input": frame_to_control[graphics_frame],
        "animation": animation,
    }


def grid_positions(rom: bytes, pointer: int) -> tuple[list[tuple[int, int]], int]:
    pos = lorom_to_file(pointer)
    start = pos
    row_bits = u16(rom, pos)
    pos += 2
    positions = []
    for row in range(16):
        if row_bits & (0x8000 >> row):
            col_bits = u16(rom, pos)
            pos += 2
            for col in range(16):
                if col_bits & (0x8000 >> col):
                    positions.append((col * 16, row * 16))
    return positions, pos - start


def place_small(tilemap: list[int], entry: int, row: int, col: int) -> None:
    xflip, yflip = bool(entry & 0x4000), bool(entry & 0x8000)
    cells = ((0, 0, 0), (0, 1, 1), (1, 0, 0x10), (1, 1, 0x11))
    for dy, dx, add in cells:
        dest_y = row + (1 - dy if yflip else dy)
        dest_x = col + (1 - dx if xflip else dx)
        tilemap[dest_y * 32 + dest_x] = (entry + add) & 0xFFFF


def place_large(tilemap: list[int], entry: int, row: int, col: int) -> None:
    xflip, yflip = bool(entry & 0x4000), bool(entry & 0x8000)
    for dy in range(4):
        for dx in range(4):
            dest_y = row + (3 - dy if yflip else dy)
            dest_x = col + (3 - dx if xflip else dx)
            tilemap[dest_y * 32 + dest_x] = (entry + dy * 0x10 + dx) & 0xFFFF


def frame_tilemap(
    rom: bytes, grid_pointer: int, oam_pointer: int, sprite_size: int
) -> tuple[bytes, dict]:
    positions, grid_bytes = grid_positions(rom, grid_pointer)
    oam_offset = lorom_to_file(oam_pointer)
    tilemap = [EMPTY_TILE] * (32 * 32)
    oam_entries = []
    for index, (x, y) in enumerate(positions):
        raw = u16(rom, oam_offset + index * 2)
        oam_entries.append(raw)
        entry = raw & 0xC1FF | 0x2000
        if sprite_size == 16:
            place_small(tilemap, entry, y >> 3, x >> 3)
        else:
            place_large(tilemap, entry, y >> 3, x >> 3)
    output = bytearray(2048)
    for index, value in enumerate(tilemap):
        output[index * 2] = value & 0xFF
        output[index * 2 + 1] = value >> 8
    return bytes(output), {
        "grid_source_bytes": grid_bytes,
        "sprite_count": len(positions),
        "positions_xy": [list(position) for position in positions],
        "raw_oam_entries": oam_entries,
    }


def main(progress=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", type=Path, default=Path("original.smc"))
    ap.add_argument("--out", type=Path,
                    default=Path("out/silhouettes/rom_decompressed_v000"))
    ap.add_argument("--reference-root", type=Path)
    args = ap.parse_args()
    rom = load_rom(args.rom)

    construction_ptrs = table24(rom, CONSTRUCTION_POINTERS, CONTROL_COUNT)
    grid_ptrs = table24(rom, GRID_POINTERS, FRAME_COUNT)
    oam_ptrs = table24(rom, OAM_POINTERS, FRAME_COUNT)
    frame_to_control = table16(rom, FRAME_TO_CONTROL, FRAME_COUNT)
    graphics_ptrs = table24(rom, GRAPHICS_POINTERS, CONTROL_COUNT)
    graphics_sizes = table16(rom, GRAPHICS_SIZES, CONTROL_COUNT)
    frames_by_control: dict[int, list[int]] = defaultdict(list)
    for frame_id, control in enumerate(frame_to_control):
        frames_by_control[control].append(frame_id)

    graphics_dir = args.out / "graphics"
    tilemap_dir = args.out / "tilemaps"
    graphics_dir.mkdir(parents=True, exist_ok=True)
    tilemap_dir.mkdir(parents=True, exist_ok=True)
    mismatches = []
    sets = []
    if progress:
        progress(0, CONTROL_COUNT)
    for control in range(CONTROL_COUNT):
        gfx, gfx_meta = decompress_graphics(rom, graphics_ptrs[control])
        gfx_path = graphics_dir / f"{control:03X}_{graphics_ptrs[control]:06X}.2bpp"
        gfx_path.write_bytes(gfx)
        construct = construction(rom, construction_ptrs[control], frame_to_control)
        frame_rows = []
        for frame_id in frames_by_control[control]:
            tilemap, frame_meta = frame_tilemap(
                rom, grid_ptrs[frame_id], oam_ptrs[frame_id], construct["sprite_size"]
            )
            tilemap_path = tilemap_dir / f"{frame_id:03X}_{control:03X}.bin"
            tilemap_path.write_bytes(tilemap)
            frame_rows.append({
                "frame_id": frame_id,
                "grid_pointer": grid_ptrs[frame_id],
                "oam_pointer": oam_ptrs[frame_id],
                "tilemap": str(tilemap_path),
                "tilemap_sha256": sha256(tilemap),
                **frame_meta,
            })
            if args.reference_root:
                legacy = args.reference_root / f"0x{control:03X} silh code input"
                reference = legacy / f"silh frame 0x{frame_id:03X} converted tilemap.bin"
                if tilemap != reference.read_bytes():
                    mismatches.append({"output": str(tilemap_path), "reference": str(reference)})
        if args.reference_root:
            reference = (args.reference_root / f"0x{control:03X} silh code input" /
                         f"silh code input 0x{control:03X} gfx data.2bpp")
            if gfx != reference.read_bytes():
                mismatches.append({"output": str(gfx_path), "reference": str(reference)})
        sets.append({
            "control_input": control,
            "graphics_pointer": graphics_ptrs[control],
            "graphics": str(gfx_path),
            "graphics_sha256": sha256(gfx),
            "graphics_bytes": len(gfx),
            "size_table_value": graphics_sizes[control],
            "tile_count": len(gfx) // 16,
            "graphics_decode": gfx_meta,
            "construction": construct,
            "frames": frame_rows,
        })
        if control % 0x40 == 0:
            print(f"control ${control:03X}")
        if progress:
            progress(len(sets), CONTROL_COUNT)
    manifest = {
        "format": "kamaitachi-sfc-silhouette-rom-decompression",
        "version": 0,
        "rom": str(args.rom),
        "statistics": {
            "control_set_count": len(sets),
            "frame_count": sum(len(row["frames"]) for row in sets),
            "graphics_bytes": sum(row["graphics_bytes"] for row in sets),
        },
        "reference_validation": {
            "enabled": args.reference_root is not None,
            "files_checked": CONTROL_COUNT + FRAME_COUNT if args.reference_root else 0,
            "mismatches": mismatches,
            "valid": not mismatches if args.reference_root else None,
        },
        "sets": sets,
    }
    manifest_path = args.out / "silhouette_rom_manifest_v000.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {CONTROL_COUNT} sets, {FRAME_COUNT} frames, {manifest_path}")


if __name__ == "__main__":
    main()
