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
One page can be kept in the fixed area instead, where the link leaves room for it
(converter/md/build_rom.py, keep_fixed): its pictures, masks and tables are read there, their bank
is FIXED_PAGE, which the runtime does not select (main.c bankSelect), and the ROM is a page shorter.
See docs/rom-layout.md.
"""
import json

import lz4w

WINDOW = 0x380000
PAGE_BYTES = 0x80000
FIRST_BANK = WINDOW // PAGE_BYTES   # the page the cartridge maps into the window at reset
# The pages of the PCM window come first in the ROM, so compile_port.py passes the bank
# the background pages really start at; the runtime sets the window before its first read.
MAX_BANK = 63                       # the page registers have six bits
NO_BANK = 0xFF
FIXED_PAGE = 0x40                   # the page kept in the fixed area: nothing to select (main.c)
FIXED_END = 0x200000                # the fixed area ends where the story's window begins
TILE_BYTES = 32
MAP_BYTES = 32 * 28 * 2
CELL_BYTES = 10                     # SilCell {u16 cell; u8 rows[8]}, as the assets hold a mask
# In the pages a cell the mask fills (half of all of them) is its number alone, with this bit set:
# the runtime walks a mask with main.c silSkip and silRowsOf. Others keep the number and the eight rows.
SIL_CELL_FULL = 0x8000
SIL_ID_MASK = 0x3FFF
# The silhouette burn copies a tile with long moves only when the source is
# long aligned (otherwise byte by byte, about 9% slower per cell), so every
# part starts on a long word.
ALIGN = 4


def aligned(size):
    return (size + ALIGN - 1) // ALIGN * ALIGN


# Compressed pictures: a picture that the runtime only ever loads keeps its patterns as LZ4W blocks of
# CHUNK_TILES tiles (lz4w.py), each unpacked into the load's row buffer on the stack (main.c
# loadBackgroundTilesHidden; the heap has no room for more) and written to VRAM. Everything else
# that reads a picture's patterns from its page does so by tile number while the picture shows:
# the people's burn, the lens, the curtain, the blades and the iris (main.c applySilSet,
# silBlindPhase, lensLoad, curtainPicture, bladeApply, irisRows). Their pictures stay plain.
CHUNK_TILES = 32
# The ops after which the runtime reads the picture on screen by tile number (main.c, 2026-12-09):
# the burn (burnSilhouette, unburnSilhouette, silBlindTick), the lens (gLensNext), the blades and
# the iris (armed for the next load, or closing the picture shown) and the curtain. A picture that
# needs its own pattern in every cell (people, a lens, the curtain, an overlay: the manifest's
# own_tiles) is plain whatever runs on it.
READS_PICTURE = frozenset({'SILHOUETTE', 'UNSILHOUETTE', 'PORT_SIL_BLIND', 'PORT_LENS', 'PORT_BLADES',
                           'PORT_IRIS', 'PORT_CURTAIN'})
# The ops checked not to: their handlers reach those readers only through the frame loop, where the
# burn, the blades and the iris read only after the ops above (the collapse, the noise and the red
# wipe draw their own tiles and read the people's masks; the slit and the band read the map).
# An op in neither set stops the build: say which it is before a picture can be compressed under it.
LEAVES_PICTURE = frozenset({
    'BG', 'FADEIN', 'CUT', 'FADEOUT', 'BGM', 'BGMSTOP', 'BGMFADE', 'WAIT', 'TEXT', 'RESTART', 'LABEL',
    'CLEAR', 'ONTYPED', 'SNOWSTART', 'SNOWSTOP', 'SFX', 'GOTO', 'TEXTCONT', 'SFX_SYNC', 'KEYWAIT', 'END',
    'BGMFADEIN_FRAMES', 'BGMFADEOUT_FRAMES', 'PORT_SFX_PLAY', 'PORT_SFX_STOP', 'PORT_CURY',
    'PORT_FLASH', 'PORT_LUMA', 'PORT_SFX_WAIT', 'PORT_CHOICE', 'PORT_BGM_LEVEL', 'PORT_BGM_TARGET',
    'PORT_BGM_RAMP', 'PORT_BLANK', 'PORT_STRETCH', 'PORT_CREDITS', 'PORT_BG_LATENCY', 'PORT_CULPRIT',
    'PORT_INPUT_DELAY', 'PORT_ON_CHOICE', 'PORT_RED', 'PORT_SIL_COLOR', 'PORT_MORPH', 'PORT_SHUTTER',
    'PORT_WAVE', 'PORT_NOISE', 'PORT_END_GLYPH', 'PORT_BGM_WAIT', 'PORT_COUNT_ENDING',
    'PORT_BGM_SECTION', 'PORT_IF_FLAG', 'PORT_SET_FLAG', 'PORT_CLEAR_FLAG', 'PORT_SLIT', 'PORT_BAND',
    'PORT_TEXT_DISSOLVE', 'PORT_WHITEOUT', 'PORT_BGM_FADE_WAIT', 'PORT_CHAPTER', 'PORT_SQUEEZE',
    'PORT_BLINK', 'PORT_OVERLAY', 'PORT_TV_OFF', 'PORT_STATIC', 'PORT_SHAKE', 'PORT_FLASHES',
    'PORT_SWIRL', 'PORT_OPTION_ROWS', 'PORT_SIL_WAIT', 'PORT_NOISE_SIL', 'PORT_COLLAPSE',
    'PORT_COLLAPSE_SIL', 'PORT_RED_WIPE', 'PORT_BAND'})


def walk(program, ops):
    """Every (pc, background) the runtime can reach: GOTO jumps, PORT_ON_CHOICE and PORT_IF_FLAG may
    skip the next command, END stops. background is the picture of the latest BG (None before one)."""
    seen, work = set(), [(0, None)]
    skips = {ops.get('PORT_ON_CHOICE'), ops.get('PORT_IF_FLAG')} - {None}
    while work:
        pc, background = work.pop()
        while 0 <= pc < len(program) and (pc, background) not in seen:
            seen.add((pc, background))
            yield pc, background
            op, arg = program[pc], program[pc + 1]
            if op == ops['BG']:
                background = arg
            elif op == ops['GOTO']:
                pc = arg
                continue
            elif op in skips:
                work.append((pc + 4, background))
            elif op == ops.get('END'):
                break
            pc += 2


def compressed_pictures(program, ops, entries, drawn):
    """The pictures whose tiles can be compressed: no own pattern per cell, no mask drawn on them, and no
    op that reads the picture by tile number runs while they show (READS_PICTURE)."""
    unknown = sorted(set(ops) - READS_PICTURE - LEAVES_PICTURE)
    if unknown:
        raise ValueError(f'Ops {unknown} are not sorted into rom_banks.READS_PICTURE or LEAVES_PICTURE')
    reading = {ops[name] for name in READS_PICTURE if name in ops}
    read = {background for pc, background in walk(program, ops) if program[pc] in reading}
    if None in read:
        raise ValueError('An op reads the picture before any picture is loaded')
    if any('own_tiles' not in e for e in entries):
        raise ValueError('Stale background assets: rebuild them for own_tiles')
    return {e['md_id'] for e in entries
            if not e['own_tiles'] and e['md_id'] not in read and not drawn.get(e['md_id'])}


def compress_tiles(data):
    """A picture's patterns as LZ4W blocks: a big-endian u16 offset of each block from the start,
    then the blocks (word aligned; lz4w_unpack reads words)."""
    blocks = [lz4w.pack(data[k:k + CHUNK_TILES * TILE_BYTES])
              for k in range(0, len(data), CHUNK_TILES * TILE_BYTES)]
    for k, block in enumerate(blocks):
        if lz4w.unpack(block) != data[k * CHUNK_TILES * TILE_BYTES:(k + 1) * CHUNK_TILES * TILE_BYTES]:
            raise ValueError('An LZ4W block does not unpack to its tiles')
    out = bytearray(2 * len(blocks))
    for k, block in enumerate(blocks):
        out[2 * k:2 * k + 2] = len(out).to_bytes(2, 'big')
        out += block
    if len(out) > 0xFFFF:
        raise ValueError('Compressed tiles exceed the u16 offsets')
    return bytes(out)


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


def pack_mask(mask):
    """The page's form of a mask (SilCell after SilCell): each cell's number as a big-endian word;
    a cell whose eight rows are all set is that word alone with SIL_CELL_FULL, any other is
    followed by its rows. 1,392,610 bytes of masks became 846,594 on 2026-12-09."""
    if len(mask) % CELL_BYTES:
        raise ValueError('A silhouette mask is not whole cells')
    out = bytearray()
    for i in range(0, len(mask), CELL_BYTES):
        cell = int.from_bytes(mask[i:i + 2], 'big')
        if cell & SIL_CELL_FULL:
            raise ValueError(f'Silhouette cell {cell} collides with the full-cell bit')
        rows = mask[i + 2:i + CELL_BYTES]
        if rows == b'\xff' * 8:
            out += (cell | SIL_CELL_FULL).to_bytes(2, 'big')
        else:
            out += mask[i:i + CELL_BYTES]
    return bytes(out)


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
         first_bank=FIRST_BANK, compressed=None):
    """Lay the groups out in pages (first fit). Return pages and window addresses.

    Masks go in their page's form (pack_mask).
    burned: {mask: tiles} of masks drawn on one picture, stored right before the mask in the
    order of its cells, so the runtime finds a cell's tile back from the mask's address.
    attached: {picture: bytes} that are read while drawing the picture (its lenses), stored
    right after its map.
    compressed: {picture: its compressed tiles (compress_tiles)}, stored in place of its tiles; the map
    follows on a long word."""
    burned, attached, compressed = burned or {}, attached or {}, compressed or {}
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
        parts, map_at = [], {}
        for i in picture_ids:
            start = tile_offsets[i] * TILE_BYTES
            if i in compressed:
                if attached.get(i): raise ValueError(f'Compressed picture {i} has a lens')
                pattern = compressed[i] + bytes(aligned(len(compressed[i])) - len(compressed[i]))
            else:
                pattern = tiles[start:start + tile_counts[i] * TILE_BYTES]
            map_at[i] = len(pattern)
            parts.append((('back', i), pattern + maps[i * MAP_BYTES:(i + 1) * MAP_BYTES] + attached.get(i, b'')))
        for m in mask_ids:
            data = pack_mask(masks[mask_offsets[m]:mask_offsets[m + 1]])
            parts.append((('sil', m), burned.get(m, b'') + data))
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
                back[index] = (bank, address, address + map_at[index])
            else:
                sil[index] = (bank, address + len(burned.get(index, b'')))   # the mask, after its tiles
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


def keep_fixed(pages, back, sil, placed, first_bank, fixed):
    """Keep page ``fixed[0]`` in the fixed area at address ``fixed[1]`` and number the rest again.

    Nothing in a page points into it (the addresses are in the C tables), so the page moves whole:
    what was on it is read at the fixed address with bank FIXED_PAGE, and the pages after it take the
    numbers one lower. Returns the window's pages, back, sil and placed, and the kept page's bytes."""
    if fixed is None:
        return pages, back, sil, placed, b''
    index, address = fixed
    if not 0 <= index < len(pages):
        raise ValueError(f'There is no background page {index} to keep in the fixed area')
    kept = bytes(pages[index])
    if address % ALIGN or address + len(kept) > FIXED_END:
        raise ValueError(f'Background page {index} does not fit the fixed area at ${address:06X}')

    def move(bank, at):
        number = bank - first_bank
        if number == index:
            return FIXED_PAGE, at - WINDOW + address
        return bank - (number > index), at

    def moved(entry):
        if entry is None:
            return None
        bank, at = move(entry[0], entry[1])
        return (bank, at, *(other - entry[1] + at for other in entry[2:]))

    return (pages[:index] + pages[index + 1:], [moved(e) for e in back], [moved(e) for e in sil],
            {name: moved(e) for name, e in placed.items()}, kept)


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
            first_bank=FIRST_BANK, chunks=None):
    """C tables for the window addresses; sil entries are None for masks never drawn.
    burned_on: {mask: picture} of masks stored with their burned tiles.
    lenses: (picture, offset after its map) of each lens (lens_blocks)."""
    burned_on = burned_on or {}
    h = ['#ifndef _BANK_IMG_H_', '#define _BANK_IMG_H_', '#include <genesis.h>', '#include "back_img.h"',
         '#include "silhouette_img.h"',
         f'#define BANK_WINDOW 0x{WINDOW:06X}UL', '#define BANK_REGISTER 0xA130FF',
         f'#define BANK_FIRST {first_bank}', f'#define BANK_NONE 0x{NO_BANK:02X}',
         f'#define BANK_FIXED 0x{FIXED_PAGE:02X}',
         'extern const u8 back_bank[BACK_IMAGES];',
         'extern const u8 *const back_tile_data[BACK_IMAGES];',
         'extern const u16 *const back_map[BACK_IMAGES];',
         '// Compressed pictures (rom_banks.compress_tiles): the number of LZ4W blocks of BACK_CHUNK_TILES',
         '// tiles their patterns are kept in, 0 for plain patterns (not BACK_PACKED_TILES: those share tiles).',
         f'#define BACK_CHUNK_TILES {CHUNK_TILES}',
         'extern const u8 back_tile_chunks[BACK_IMAGES];',
         '#if SIL_COUNT > 0',
         'extern const u8 sil_bank[SIL_COUNT];',
         '// Each mask in its page (rom_banks.pack_mask; main.c silSkip walks it).',
         f'#define SIL_CELL_FULL 0x{SIL_CELL_FULL:04X}',
         'extern const u16 *const sil_cells[SIL_COUNT];',
         '// The picture whose burned tiles come right before the mask, a tile a cell, BANK_NONE if none.',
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
         'const u16 *const back_map[BACK_IMAGES] = {' + ','.join(f'(const u16 *)0x{m:06X}UL' for _, _, m in back) + '};',
         'const u8 back_tile_chunks[BACK_IMAGES] = {' + ','.join(str((chunks or {}).get(i, 0)) for i in range(len(back))) + '};']
    if lenses:
        c.append(f'const u8 *const back_lens_data[{len(lenses)}] = ' + '{' + ','.join(
            f'(const u8 *)0x{back[picture][2] + offset:06X}UL' for picture, offset in lenses) + '};')
    if sil:
        c += ['const u8 sil_bank[SIL_COUNT] = {' + ','.join(str(e[0]) if e else str(NO_BANK) for e in sil) + '};',
              'const u16 *const sil_cells[SIL_COUNT] = {' + ','.join(f'(const u16 *)0x{e[1]:06X}UL' if e else '0' for e in sil) + '};',
              'const u8 sil_burned_on[SIL_COUNT] = {' + ','.join(str(burned_on.get(i, NO_BANK)) for i in range(len(sil))) + '};',
              'const u16 sil_color[SIL_COUNT] = {' + ','.join(str((colors or {}).get(i, SIL_COLOR_BASE)) for i in range(len(sil))) + '};',
              'const u8 sil_burned_step[SIL_COUNT] = {' + ','.join(str((steps or {}).get(i, 0)) for i in range(len(sil))) + '};']
    return '\n'.join(h) + '\n', '\n'.join(c) + '\n'


def build(manifest_path, silhouettes_path, program, ops, scenes, src, out, tables=None,
          first_bank=FIRST_BANK, fixed=None):
    """Write src/bank_img.[ch], out/banks.bin and out/banks.json from the converted assets.
    fixed: (page, address) of the page to keep in the fixed area (keep_fixed), written to
    out/banks_fixed.bin."""
    assets = manifest_path.parent
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('version', 0) < 5:
        raise ValueError('Stale background assets: rebuild them for the mapper pages and own_tiles')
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
    packable = compressed_pictures(program, ops, entries, drawn)
    if any(lens['md_id'] in packable for lens in listed):
        raise ValueError('A picture with a lens is not one the runtime only loads')
    compressed = {i: compress_tiles(tiles[entries[i]['tile_offset'] * TILE_BYTES:
                                  (entries[i]['tile_offset'] + entries[i]['tiles']) * TILE_BYTES]) for i in sorted(packable)}
    chunks = {i: -(-entries[i]['tiles'] // CHUNK_TILES) for i in compressed}
    pages, back, sil = pack([e['tiles'] for e in entries], [e['tile_offset'] for e in entries],
                            tiles, maps, silhouettes['mask_cells'], masks, drawn, burned, attached, first_bank, compressed)
    placed = place_tables(pages, tables or {}, first_bank)
    pages, back, sil, placed, kept = keep_fixed(pages, back, sil, placed, first_bank, fixed)
    header, source = sources('bank_img.h', back, sil, burned_on, placed, lenses, colors, burned_steps, first_bank,
                             chunks)
    (src / 'bank_img.h').write_text(header)
    (src / 'bank_img.c').write_text(source)
    (out / 'banks.bin').write_bytes(b''.join(bytes(p) + b'\xff' * (PAGE_BYTES - len(p)) for p in pages))
    if fixed is not None:
        (out / 'banks_fixed.bin').write_bytes(kept)
    report = dict(window=WINDOW, page_bytes=PAGE_BYTES, first_bank=first_bank,
                  pages=[dict(bank=first_bank + i, bytes=len(p)) for i, p in enumerate(pages)],
                  undrawn_masks=[i for i, e in enumerate(sil) if e is None],
                  burned_masks={str(m): p for m, p in burned_on.items()},
                  compressed_pictures=sorted(compressed),
                  compressed_bytes=dict(plain=sum(entries[i]['tiles'] * TILE_BYTES for i in compressed),
                                    compressed=sum(len(data) for data in compressed.values())))
    if fixed is not None:
        report['fixed'] = dict(address=fixed[1], bytes=len(kept))
    if placed:
        report['tables'] = {name: dict(bank=bank, bytes=len(tables[name])) for name, (bank, _) in placed.items()}
    (out / 'banks.json').write_text(json.dumps(report, indent=2) + '\n')
    return report
