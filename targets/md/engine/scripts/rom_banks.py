#!/usr/bin/env python3
"""Pack the backgrounds and their silhouette masks into Sega mapper pages.

The cartridge keeps $000000-$27FFFF fixed. This 512 KB window,
$380000-$3FFFFF, is switched through $A130FF; the $280000 and $300000 ones hold the
one-shots of the sound effects (pcm_banks.py). Music and the ambiences stay in
the fixed area because the Z80 reads them at any time. A background, its map and every
mask drawn on it share one page, with the picture's flashback lenses, so drawing never
needs two pages at once.
Tables that only the CPU copies, outside drawing (the name entry's kanji), can
take the room that is left in the pages.
See docs/rom-layout.md.
"""
import json

WINDOW = 0x380000
PAGE_BYTES = 0x80000
FIRST_BANK = WINDOW // PAGE_BYTES   # the page the cartridge maps into the window at reset
# The pages of the PCM window come first in the ROM, so compile_port.py passes the bank
# the background pages really start at; the runtime sets the window before its first read.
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
    # Follow the program like the runtime: GOTO jumps, PORT_ON_CHOICE may skip the next command
    # (a branch), END stops.
    result, seen, work = {}, set(), [(0, 0)]
    while work:
        pc, background = work.pop()
        while 0 <= pc < len(program) and (pc, background) not in seen:
            seen.add((pc, background))
            op, arg = program[pc], program[pc + 1]
            if op == ops['BG']:
                background = arg
            elif op in (ops['SILHOUETTE'], ops['UNSILHOUETTE']):
                result.setdefault(background, set()).add(arg & SIL_ID_MASK)
            elif op == ops['GOTO']:
                pc = arg
                continue
            elif op == ops.get('PORT_ON_CHOICE'):
                work.append((pc + 4, background))
            elif op == ops.get('END'):
                break
            pc += 2
    for background, masks in scenes:
        if masks:
            result.setdefault(background, set()).update(masks)
    return result


def swapped_masks(program, ops, frames=30):
    """Masks the script shows right before or after a short wait (people swapped by the scenario,
    like the stabbing's poses): drawing them must be as quick as an animation's steps."""
    result, people, wait = set(), (ops['SILHOUETTE'], ops['UNSILHOUETTE']), ops.get('WAIT')
    for pc in range(0, len(program) - 1, 2):
        if program[pc] != ops['SILHOUETTE']: continue
        for step in (2, -2):
            at = pc + step
            while 0 <= at < len(program) - 1 and program[at] in people: at += step
            if 0 <= at < len(program) - 1 and program[at] == wait and program[at + 1] <= frames:
                result.add(program[pc + 1] & SIL_ID_MASK)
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


DAC = (0, 49, 87, 119, 146, 174, 206, 255)    # BlastEM's levels of the MD's 3-bit components
SIL_COLOR_BASE = 1255                         # BGR15 (7, 7, 1) that the source's people subtract


def burn_nibbles(row, g, color):
    """Each palette index of line g -> the index whose colour is nearest the picture colour less the
    figure's subtracted colour (main.c burnNibbles): one of the reserved inks (PAL0 10-12, else 13-15)
    or 0, the black backdrop, by the squared distance of the components (equal weights: with more
    weight on red, dark purple results went to dark red)."""
    sub = [(color >> 5 * c & 31) * 255 // 31 for c in range(3)]
    def rgb(index): return (0, 0, 0) if index == 0 else tuple(DAC[row[index] >> 1 + 4 * c & 7] for c in range(3))
    choices = [0] + list(range(10, 13) if g == 0 else range(13, 16))
    candidates = [rgb(j) for j in choices]
    out = []
    for i in range(16):
        want = [max(0, v - s) for v, s in zip(rgb(i), sub)]
        errors = [(r - want[0]) ** 2 + (gg - want[1]) ** 2 + (b - want[2]) ** 2 for r, gg, b in candidates]
        out.append(choices[errors.index(min(errors))])
    return out


def burned_step(made, color):
    """The $103F step of the picture's table for the colour that the ROM's burned tiles use: the
    first (the full colours if the picture is shown so). None without one."""
    steps = sorted(int(key.split('/')[1]) for key in (made or {}) if int(key.split('/')[0]) == color)
    return steps[0] if steps else None


def burn_tiles(tile_data, tile_map, palette, nsil, mask, color=SIL_COLOR_BASE, made=None):
    """The tiles of the mask's cells with the figure burned in, as main.c applySilSetInPage draws one
    figure: each picture byte (two pixels) maps through the palette line's table for the pixels the
    mask sets. made: the picture's tables (build_route_backgrounds.burn_tables, {'colour/step': 4
    lines}; burned_step's), else burn_nibbles from the MD colours."""
    step = burned_step(made, color)
    tables = []
    for g, row in enumerate(palette):
        nibble = made[f'{color}/{step}'][g] if step is not None else burn_nibbles(row, g, color)
        tables.append(bytes(nibble[v >> 4] << 4 | nibble[v & 15] for v in range(256)))
    out = bytearray()
    for i in range(0, len(mask), CELL_BYTES):
        cell = int.from_bytes(mask[i:i + 2], 'big')
        word = int.from_bytes(tile_map[2 * cell:2 * cell + 2], 'big')
        tile = bytearray(tile_data[(word & 0x07FF) * TILE_BYTES:(word & 0x07FF) * TILE_BYTES + TILE_BYTES])
        table = tables[word >> 13]
        for r in range(8):
            bits = mask[i + 2 + r]
            for k in range(4):
                pair = (bits << (2 * k)) & 0xC0
                if not pair:
                    continue
                v = tile[4 * r + k]
                burned = table[v]
                tile[4 * r + k] = burned if pair == 0xC0 else (burned & 0xF0) | (v & 0x0F) if pair == 0x80 else (v & 0xF0) | (burned & 0x0F)
        out += tile
    return bytes(out)


def pack(tile_counts, tile_offsets, tiles, maps, mask_cells, masks, drawn, burned=None, attached=None,
         first_bank=FIRST_BANK):
    """Lay the groups out in pages (first fit). Return pages and window addresses.

    burned: {mask: tiles} of masks drawn on one picture, stored after the mask (long aligned)
    in the same order as its cells.
    attached: {picture: bytes} that are read while drawing the picture (its lenses), stored
    right after its map."""
    burned, attached = burned or {}, attached or {}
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
            parts.append((('back', i), tiles[start:start + tile_counts[i] * TILE_BYTES] +
                          maps[i * MAP_BYTES:(i + 1) * MAP_BYTES] + attached.get(i, b'')))
        for m in mask_ids:
            data = masks[mask_offsets[m]:mask_offsets[m + 1]]
            if m in burned:
                data = data + bytes(aligned(len(data)) - len(data)) + burned[m]
            parts.append((('sil', m), data))
        size = sum(aligned(len(data)) for _, data in parts)
        if size > PAGE_BYTES:
            raise ValueError(f'Backgrounds {picture_ids} and their masks exceed one mapper page')
        number = next((n for n, p in enumerate(pages) if aligned(len(p)) + size <= PAGE_BYTES), len(pages))
        if number == len(pages):
            pages.append(bytearray())
        page, bank = pages[number], first_bank + number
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


def place_tables(pages, tables, first_bank=FIRST_BANK):
    """Put {name: bytes} where the pages have room. Return {name: (bank, window address)}."""
    placed = {}
    for name, data in tables.items():
        if len(data) > PAGE_BYTES:
            raise ValueError(f'Table {name} exceeds one mapper page')
        number = next((n for n, p in enumerate(pages) if aligned(len(p)) + len(data) <= PAGE_BYTES), len(pages))
        if number == len(pages):
            pages.append(bytearray())
        if first_bank + number > MAX_BANK:
            raise ValueError('Mapper pages exceed the six-bit page registers')
        page = pages[number]
        page.extend(bytes(aligned(len(page)) - len(page)))
        placed[name] = (first_bank + number, WINDOW + len(page))
        page.extend(data)
    return placed


def lens_blocks(lenses, data):
    """{picture: its lens blocks} and (picture, offset after its map) of each lens."""
    attached, places = {}, []
    for lens in lenses:
        block = data[lens['offset']:lens['offset'] + lens['bytes']]
        if len(block) != lens['bytes'] or len(block) % ALIGN:
            raise ValueError('Lens blocks do not match the manifest')
        picture = lens['md_id']
        places.append((picture, MAP_BYTES + len(attached.get(picture, b''))))
        attached[picture] = attached.get(picture, b'') + block
    return attached, places


def sources(header, back, sil, burned_on=None, tables=None, lenses=(), colors=None, steps=None,
            first_bank=FIRST_BANK):
    """C tables for the window addresses; sil entries are None for masks never drawn.
    burned_on: {mask: picture} of masks stored with their burned tiles.
    lenses: (picture, offset after its map) of each lens (lens_blocks)."""
    burned_on = burned_on or {}
    h = ['#ifndef _BANK_IMG_H_', '#define _BANK_IMG_H_', '#include <genesis.h>', '#include "back_img.h"',
         '#include "silhouette_img.h"',
         f'#define BANK_WINDOW 0x{WINDOW:06X}UL', '#define BANK_REGISTER 0xA130FF',
         f'#define BANK_FIRST {first_bank}', f'#define BANK_NONE 0x{NO_BANK:02X}',
         'extern const u8 back_bank[BACK_IMAGES];',
         'extern const u8 *const back_tile_data[BACK_IMAGES];',
         'extern const u16 *const back_map[BACK_IMAGES];',
         '#if SIL_COUNT > 0',
         'extern const u8 sil_bank[SIL_COUNT];',
         'extern const SilCell *const sil_cells[SIL_COUNT];',
         '// The picture whose burned tiles follow the mask (long aligned), BANK_NONE if none.',
         'extern const u8 sil_burned_on[SIL_COUNT];',
         '// The BGR15 colour each figure subtracts (main.c burnNibbles).',
         f'#define SIL_COLOR_BASE {SIL_COLOR_BASE}',
         'extern const u16 sil_color[SIL_COUNT];',
         '// The $103F step of the burned tiles\' table (main.c gMorph; 0 the full colours).',
         'extern const u8 sil_burned_step[SIL_COUNT];',
         '#endif']
    if lenses:
        h.append(f'extern const u8 *const back_lens_data[{len(lenses)}];')
    for name, (bank, address) in (tables or {}).items():
        h += [f'#define BANK_{name} {bank}', f'#define BANK_{name}_DATA 0x{address:06X}UL']
    h.append('#endif')
    c = [f'#include "{header}"',
         'const u8 back_bank[BACK_IMAGES] = {' + ','.join(str(b) for b, _, _ in back) + '};',
         'const u8 *const back_tile_data[BACK_IMAGES] = {' + ','.join(f'(const u8 *)0x{a:06X}UL' for _, a, _ in back) + '};',
         'const u16 *const back_map[BACK_IMAGES] = {' + ','.join(f'(const u16 *)0x{m:06X}UL' for _, _, m in back) + '};']
    if lenses:
        c.append(f'const u8 *const back_lens_data[{len(lenses)}] = ' + '{' + ','.join(
            f'(const u8 *)0x{back[picture][2] + offset:06X}UL' for picture, offset in lenses) + '};')
    if sil:
        c += ['const u8 sil_bank[SIL_COUNT] = {' + ','.join(str(e[0]) if e else str(NO_BANK) for e in sil) + '};',
              'const SilCell *const sil_cells[SIL_COUNT] = {' + ','.join(f'(const SilCell *)0x{e[1]:06X}UL' if e else '0' for e in sil) + '};',
              'const u8 sil_burned_on[SIL_COUNT] = {' + ','.join(str(burned_on.get(i, NO_BANK)) for i in range(len(sil))) + '};',
              'const u16 sil_color[SIL_COUNT] = {' + ','.join(str((colors or {}).get(i, SIL_COLOR_BASE)) for i in range(len(sil))) + '};',
              'const u8 sil_burned_step[SIL_COUNT] = {' + ','.join(str((steps or {}).get(i, 0)) for i in range(len(sil))) + '};']
    return '\n'.join(h) + '\n', '\n'.join(c) + '\n'


def build(manifest_path, silhouettes_path, program, ops, scenes, src, out, tables=None,
          first_bank=FIRST_BANK):
    """Write src/bank_img.[ch], out/banks.bin and out/banks.json from the converted assets."""
    assets = manifest_path.parent
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('version', 0) < 4:
        raise ValueError('Stale background assets: rebuild them for the mapper pages')
    entries = sorted(manifest['resources'], key=lambda e: e['md_id'])
    if [e['md_id'] for e in entries] != list(range(len(entries))):
        raise ValueError('Background IDs are not contiguous')
    silhouettes = json.loads(silhouettes_path.read_text())
    if silhouettes.get('version', 0) < 5:
        raise ValueError('Stale silhouette assets: rebuild them for the whole masks')
    tiles, maps = (assets / 'back_tiles.bin').read_bytes(), (assets / 'back_maps.bin').read_bytes()
    masks = (assets / 'silhouette_masks.bin').read_bytes()
    drawn = drawn_masks(program, ops, scenes)
    # The steps of a silhouette animation are drawn every few frames; burning a large step
    # takes the MD several frames, so the steps drawn on one picture keep it burned in ROM.
    # So do people the script swaps around short waits.
    steps = {s['md_id'] for r in silhouettes.get('resources', []) if len(r.get('steps', [])) > 1 for s in r['steps']}
    steps |= swapped_masks(program, ops)
    pictures = {}
    for picture, used in drawn.items():
        for m in used: pictures.setdefault(m, set()).add(picture)
    offsets = [0]
    for cells in silhouettes['mask_cells']: offsets.append(offsets[-1] + cells * CELL_BYTES)
    colors = {}
    for r in silhouettes.get('resources', []):
        for s in r['steps']: colors.setdefault(s['md_id'], r.get('color_bgr15', SIL_COLOR_BASE))
    burned_on, burned, burned_steps = {}, {}, {}
    for m in sorted(steps):
        if len(pictures.get(m, ())) != 1 or 'palettes' not in manifest:
            continue
        picture = next(iter(pictures[m]))
        nsil = entries[picture]['settings'].get('silhouette_colors', 0)
        if not nsil:
            continue
        start = entries[picture]['tile_offset'] * TILE_BYTES
        made = (manifest.get('burn_tables') or [None] * len(entries))[picture]
        burned_steps[m] = burned_step(made, colors.get(m, SIL_COLOR_BASE)) or 0
        burned[m] = burn_tiles(tiles[start:start + entries[picture]['tiles'] * TILE_BYTES],
                               maps[picture * MAP_BYTES:(picture + 1) * MAP_BYTES],
                               manifest['palettes'][picture], nsil, masks[offsets[m]:offsets[m + 1]],
                               colors.get(m, SIL_COLOR_BASE), made)
        burned_on[m] = picture
    listed = manifest.get('lenses', [])
    attached, lenses = lens_blocks(listed, (assets / 'back_lens.bin').read_bytes() if listed else b'')
    pages, back, sil = pack([e['tiles'] for e in entries], [e['tile_offset'] for e in entries],
                            tiles, maps, silhouettes['mask_cells'], masks, drawn, burned, attached, first_bank)
    placed = place_tables(pages, tables or {}, first_bank)
    header, source = sources('bank_img.h', back, sil, burned_on, placed, lenses, colors, burned_steps, first_bank)
    (src / 'bank_img.h').write_text(header)
    (src / 'bank_img.c').write_text(source)
    (out / 'banks.bin').write_bytes(b''.join(bytes(p) + b'\xff' * (PAGE_BYTES - len(p)) for p in pages))
    report = dict(window=WINDOW, page_bytes=PAGE_BYTES, first_bank=first_bank,
                  pages=[dict(bank=first_bank + i, bytes=len(p)) for i, p in enumerate(pages)],
                  undrawn_masks=[i for i, e in enumerate(sil) if e is None],
                  burned_masks={str(m): p for m, p in burned_on.items()})
    if placed:
        report['tables'] = {name: dict(bank=bank, bytes=len(tables[name])) for name, (bank, _) in placed.items()}
    (out / 'banks.json').write_text(json.dumps(report, indent=2) + '\n')
    return report
