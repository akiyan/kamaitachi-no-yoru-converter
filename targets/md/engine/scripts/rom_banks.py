#!/usr/bin/env python3
"""Pack the backgrounds and their silhouette masks into Sega mapper pages.

The cartridge keeps $000000-$37FFFF fixed. Only the last 512 KB window,
$380000-$3FFFFF, is switched through $A130FF. Music and PCM stay in the fixed
area because the Z80 reads them at any time. A background, its map and every
mask drawn on it share one page, so drawing never needs two pages at once.
See docs/rom-layout.md.
"""
import json

WINDOW = 0x380000
PAGE_BYTES = 0x80000
FIRST_BANK = WINDOW // PAGE_BYTES   # the page the cartridge maps into the window at reset
MAX_BANK = 63                       # the page registers have six bits
NO_BANK = 0xFF
TILE_BYTES = 32
MAP_BYTES = 32 * 28 * 2
CELL_BYTES = 10                     # SilCell {u16 cell; u8 rows[8]}
SIL_ID_MASK = 0x3FFF
# The silhouette burn copies a tile with long moves only when the source is
# long aligned (otherwise byte by byte, about 9% slower per cell), so every
# part starts on a long word.
ALIGN = 4


def aligned(size):
    return (size + ALIGN - 1) // ALIGN * ALIGN


def drawn_masks(program, ops, scenes=()):
    """Return {background: masks drawn on it} from the program and the resume scenes.

    The runtime draws a silhouette on the picture of the latest BG command, and
    resumes draw their saved silhouettes on their saved background.
    """
    if ops['GOTO'] in program[::2]:
        raise ValueError('Mapper pages assume a program without jumps')
    result, background = {}, 0
    for op, arg in zip(program[::2], program[1::2]):
        if op == ops['BG']:
            background = arg
        elif op in (ops['SILHOUETTE'], ops['UNSILHOUETTE']):
            result.setdefault(background, set()).add(arg & SIL_ID_MASK)
    for background, masks in scenes:
        if masks:
            result.setdefault(background, set()).update(masks)
    return result


def groups(backgrounds, drawn):
    """Backgrounds that share a mask must share a page: join them, keep the first-ID order."""
    owner = {}
    parent = list(range(backgrounds))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for background, masks in drawn.items():
        if not 0 <= background < backgrounds:
            raise ValueError(f'Silhouette on unknown background {background}')
        for mask in masks:
            if mask in owner:
                parent[root(background)] = root(owner[mask])
            else:
                owner[mask] = background
    members = {}
    for background in range(backgrounds):
        members.setdefault(root(background), []).append(background)
    result = []
    for picture_ids in sorted(members.values()):
        masks = sorted(m for m, b in owner.items() if root(b) == root(picture_ids[0]))
        result.append((picture_ids, masks))
    return result


def pack(tile_counts, tile_offsets, tiles, maps, mask_cells, masks, drawn):
    """Lay the groups out in pages (first fit). Return pages and window addresses."""
    if len(maps) != MAP_BYTES * len(tile_counts):
        raise ValueError('Background maps do not match the manifest')
    mask_offsets = [0]
    for cells in mask_cells:
        mask_offsets.append(mask_offsets[-1] + cells * CELL_BYTES)
    if mask_offsets[-1] != len(masks):
        raise ValueError('Silhouette masks do not match the manifest')
    for masks_used in drawn.values():
        if any(not 0 <= m < len(mask_cells) for m in masks_used):
            raise ValueError('Silhouette program uses an unknown mask')
    pages = []
    back = [None] * len(tile_counts)
    sil = [None] * len(mask_cells)
    for picture_ids, mask_ids in groups(len(tile_counts), drawn):
        parts = []
        for i in picture_ids:
            start = tile_offsets[i] * TILE_BYTES
            parts.append((('back', i), tiles[start:start + tile_counts[i] * TILE_BYTES] + maps[i * MAP_BYTES:(i + 1) * MAP_BYTES]))
        for m in mask_ids:
            parts.append((('sil', m), masks[mask_offsets[m]:mask_offsets[m + 1]]))
        size = sum(aligned(len(data)) for _, data in parts)
        if size > PAGE_BYTES:
            raise ValueError(f'Backgrounds {picture_ids} and their masks exceed one mapper page')
        number = next((n for n, p in enumerate(pages) if aligned(len(p)) + size <= PAGE_BYTES), len(pages))
        if number == len(pages):
            pages.append(bytearray())
        page, bank = pages[number], FIRST_BANK + number
        if bank > MAX_BANK:
            raise ValueError('Mapper pages exceed the six-bit page registers')
        for (kind, index), data in parts:
            page.extend(bytes(aligned(len(page)) - len(page)))
            address = WINDOW + len(page)
            page.extend(data)
            if kind == 'back':
                back[index] = (bank, address, address + tile_counts[index] * TILE_BYTES)
            else:
                sil[index] = (bank, address)
    if not pages:
        pages.append(bytearray())
    return pages, back, sil


def sources(header, back, sil):
    """C tables for the window addresses; sil entries are None for masks never drawn."""
    h = ['#ifndef _BANK_IMG_H_', '#define _BANK_IMG_H_', '#include <genesis.h>', '#include "back_img.h"',
         '#include "silhouette_img.h"',
         f'#define BANK_WINDOW 0x{WINDOW:06X}UL', '#define BANK_REGISTER 0xA130FF',
         f'#define BANK_FIRST {FIRST_BANK}', f'#define BANK_NONE 0x{NO_BANK:02X}',
         'extern const u8 back_bank[BACK_IMAGES];',
         'extern const u8 *const back_tile_data[BACK_IMAGES];',
         'extern const u16 *const back_map[BACK_IMAGES];',
         '#if SIL_COUNT > 0',
         'extern const u8 sil_bank[SIL_COUNT];',
         'extern const SilCell *const sil_cells[SIL_COUNT];',
         '#endif', '#endif']
    c = [f'#include "{header}"',
         'const u8 back_bank[BACK_IMAGES] = {' + ','.join(str(b) for b, _, _ in back) + '};',
         'const u8 *const back_tile_data[BACK_IMAGES] = {' + ','.join(f'(const u8 *)0x{a:06X}UL' for _, a, _ in back) + '};',
         'const u16 *const back_map[BACK_IMAGES] = {' + ','.join(f'(const u16 *)0x{m:06X}UL' for _, _, m in back) + '};']
    if sil:
        c += ['const u8 sil_bank[SIL_COUNT] = {' + ','.join(str(e[0]) if e else str(NO_BANK) for e in sil) + '};',
              'const SilCell *const sil_cells[SIL_COUNT] = {' + ','.join(f'(const SilCell *)0x{e[1]:06X}UL' if e else '0' for e in sil) + '};']
    return '\n'.join(h) + '\n', '\n'.join(c) + '\n'


def build(manifest_path, silhouettes_path, program, ops, scenes, src, out):
    """Write src/bank_img.[ch], out/banks.bin and out/banks.json from the converted assets."""
    assets = manifest_path.parent
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('version', 0) < 4:
        raise ValueError('Stale background assets: rebuild them for the mapper pages')
    entries = sorted(manifest['resources'], key=lambda e: e['md_id'])
    if [e['md_id'] for e in entries] != list(range(len(entries))):
        raise ValueError('Background IDs are not contiguous')
    silhouettes = json.loads(silhouettes_path.read_text())
    if silhouettes.get('version', 0) < 4:
        raise ValueError('Stale silhouette assets: rebuild them for the checkerboard masks')
    pages, back, sil = pack([e['tiles'] for e in entries], [e['tile_offset'] for e in entries],
                            (assets / 'back_tiles.bin').read_bytes(), (assets / 'back_maps.bin').read_bytes(),
                            silhouettes['mask_cells'], (assets / 'silhouette_masks.bin').read_bytes(),
                            drawn_masks(program, ops, scenes))
    header, source = sources('bank_img.h', back, sil)
    (src / 'bank_img.h').write_text(header)
    (src / 'bank_img.c').write_text(source)
    (out / 'banks.bin').write_bytes(b''.join(bytes(p) + b'\xff' * (PAGE_BYTES - len(p)) for p in pages))
    report = dict(window=WINDOW, page_bytes=PAGE_BYTES, first_bank=FIRST_BANK,
                  pages=[dict(bank=FIRST_BANK + i, bytes=len(p)) for i, p in enumerate(pages)],
                  undrawn_masks=[i for i, e in enumerate(sil) if e is None])
    (out / 'banks.json').write_text(json.dumps(report, indent=2) + '\n')
    return report
