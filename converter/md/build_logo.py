#!/usr/bin/env python3
"""Convert the SFC power-on logo to Mega Drive data (src/logo_data.h).

converter/common/boot_logo.py runs the ROM's logo engine and gives the state of
every displayed frame. The Mega Drive cannot hold its 256-color palette tricks,
so the logo is split where the source rewrites its tile map:

- Before that frame only the mark is lit. Its cells are drawn per frame (BG1
  with the sprites of the yellow stroke) and the changed tiles are streamed;
  every color of these frames fits one 15-color palette.
- From that frame on the picture uses 19 colors. Its tiles are fixed, the
  colors are split over two palettes, and each frame only sets palettes, the
  per-line scroll of the sliding lettering and the sprites on the lower bar.

Brightness stays a per-frame value that the runtime applies to the palettes.
See docs/boot-sequence.md.
"""
import argparse
import itertools
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import boot_logo  # noqa: E402
from build_title import LEVELS, level_table  # noqa: E402

PLANE_W, PLANE_ROWS = 64, 29        # BG1 rows 0-231 cover screen rows 0-223 shown from BG row 1
PALETTE_SLOTS = 15


def md_words(rgb5, levels=LEVELS):
    """5-bit RGB rows to Mega Drive color words (levels: build_title.level_table)."""
    q = np.asarray(levels)[np.asarray(rgb5)]
    return (q[..., 2] << 9) | (q[..., 1] << 5) | (q[..., 0] << 1)


def tile_words(pixels):
    """An 8x8 array of 4-bit values as eight 32-bit rows (left pixel in the top nibble)."""
    rows = []
    for row in pixels:
        value = 0
        for v in row:
            value = value << 4 | int(v)
        rows.append(value)
    return tuple(rows)


def split_palettes(cells, slots=PALETTE_SLOTS):
    """Two color-index sets so that every cell's set fits one of them (pivot search)."""
    indices = sorted(set().union(*cells))
    for size in range(0, 6):
        for pivot in itertools.combinations(indices, size):
            chosen = set(pivot)
            first = set().union(*[c for c in cells if c & chosen])
            second = set().union(*[c for c in cells if not c & chosen])
            if len(first) <= slots and len(second) <= slots:
                return sorted(first), sorted(second), chosen
    raise ValueError('The logo colors do not fit two Mega Drive palettes')


def logo_levels(frames):
    """The 3-bit level of each 5-bit value over every picture of the logo (build_title.level_table)."""
    layers, images = {}, []
    for f in frames:
        key = id(f['vram'])
        if key not in layers:
            layers[key] = boot_logo.bg1_layers(f['vram'])
        picture, _ = boot_logo.compose(f, layers[key])
        colors = boot_logo.colors(f['cgram'])[picture]
        images += [colors[..., k] for k in range(3)]
    return level_table(images)


def convert(rom):
    frames = boot_logo.display(boot_logo.run(rom))
    levels = logo_levels(frames)
    final = frames[-1]['vram']
    split = next(i for i, f in enumerate(frames) if f['vram'] is final)
    layers = {}

    def layer(f):
        key = id(f['vram'])
        if key not in layers:
            layers[key] = boot_logo.bg1_layers(f['vram'])
        return layers[key]

    # Mark phase: frames before the tile map switch.
    pictures = []
    for f in frames[:split]:
        picture, _ = boot_logo.compose(f, layer(f))
        pictures.append(md_words(boot_logo.colors(f['cgram'])[picture], levels))
    lit = np.zeros((boot_logo.LINES, 256), dtype=bool)
    for words in pictures:
        lit |= words != 0
    ys, xs = np.nonzero(lit)
    cx0, cy0 = xs.min() // 8, ys.min() // 8
    cw, ch = xs.max() // 8 - cx0 + 1, ys.max() // 8 - cy0 + 1
    mark_colors = sorted({int(w) for words in pictures for w in np.unique(words) if w})
    if len(mark_colors) > PALETTE_SLOTS:
        raise ValueError('The logo mark needs more than one Mega Drive palette')
    slot = {c: i + 1 for i, c in enumerate(mark_colors)}
    mark_tiles = {tile_words(np.zeros((8, 8), dtype=int)): 0}
    mark_cells = []
    for words in pictures:
        lookup = np.vectorize(lambda w: slot.get(int(w), 0))(words)
        ids = []
        for y in range(ch):
            for x in range(cw):
                cell = lookup[(cy0 + y) * 8:(cy0 + y) * 8 + 8, (cx0 + x) * 8:(cx0 + x) * 8 + 8]
                ids.append(mark_tiles.setdefault(tile_words(cell), len(mark_tiles)))
        mark_cells.append(ids)

    # Picture phase: fixed tiles after the switch.
    index, priority = layer(frames[split])
    if priority.any():
        raise ValueError('Unexpected BG1 tile priority in the logo picture')
    region = index[:PLANE_ROWS * 8, :PLANE_W * 8]
    cell_sets = []
    for cy in range(PLANE_ROWS):
        for cx in range(PLANE_W):
            used = frozenset(np.unique(region[cy * 8:cy * 8 + 8, cx * 8:cx * 8 + 8]).tolist()) - {0}
            if used:
                cell_sets.append(used)
    first, second, pivot = split_palettes(set(cell_sets))
    picture_tiles = {tile_words(np.zeros((8, 8), dtype=int)): 0}
    picture_map = []
    for cy in range(PLANE_ROWS):
        row = []
        for cx in range(PLANE_W):
            cell = region[cy * 8:cy * 8 + 8, cx * 8:cx * 8 + 8]
            used = set(np.unique(cell).tolist()) - {0}
            if not used:
                row.append(0)
                continue
            which, members = (2, first) if used & pivot else (3, second)
            lookup = {v: members.index(v) + 1 for v in members}
            pixels = np.vectorize(lambda v: lookup.get(int(v), 0))(cell)
            row.append(which << 13 | picture_tiles.setdefault(tile_words(pixels), len(picture_tiles)))
        picture_map.append(row)

    # Sprites shown over the picture: one tile, one palette.
    sprite_lists, sprite_kinds = [], set()
    for f in frames[split:]:
        shown = boot_logo.sprites(f['oam']) if f['main_layers'] & 0x10 else []
        sprite_kinds |= {(s['name'], s['palette'], s['size'], s['hflip'], s['vflip']) for s in shown}
        sprite_lists.append(tuple((s['x'], s['y']) for s in shown))
    if len(sprite_kinds) > 1 or any(k[2] != 8 for k in sprite_kinds):
        raise ValueError('Unexpected sprites over the logo picture')
    sprite_tile = sprite_palette = None
    if sprite_kinds:
        name, sprite_palette, _, hflip, vflip = next(iter(sprite_kinds))
        shown = next(s for f in frames[split:] for s in boot_logo.sprites(f['oam']))
        sprite_tile = tile_words(boot_logo.sprite_pixels(frames[-1]['vram'], shown))

    # Per-frame palettes: backdrop, PAL1, PAL2, PAL3 (16 words each, slot 0 unused).
    palettes, palette_of = {}, []
    for i, f in enumerate(frames):
        words = md_words(boot_logo.colors(f['cgram']), levels)
        sets = [0] * 64
        if i < split:
            for c, s in slot.items():
                sets[16 + s] = c
        else:
            if sprite_palette is not None:
                for v in range(1, 16):
                    sets[16 + v] = int(words[128 + sprite_palette * 16 + v])
            for base, members in ((32, first), (48, second)):
                for k, v in enumerate(members):
                    sets[base + 1 + k] = int(words[v])
        sets[0] = int(words[0])
        palette_of.append(palettes.setdefault(tuple(sets), len(palettes)))

    scrolls, scroll_of = {tuple([0] * boot_logo.LINES): 0}, []
    for f in frames:
        lines = tuple((-v) & 0x3FF for v in f['hofs']) if f['hofs'] else tuple([0] * boot_logo.LINES)
        scroll_of.append(scrolls.setdefault(lines, len(scrolls)))
    sprite_sets, sprite_of = {(): 0}, []
    for i in range(len(frames)):
        shown = sprite_lists[i - split] if i >= split else ()
        sprite_of.append(sprite_sets.setdefault(shown, len(sprite_sets)))

    fade = boot_logo.fade_out_start(frames)
    return dict(frames=len(frames), first_frame=frames[0]['frame'], split=split,
                hold=boot_logo.hold_frames(rom), fade_steps=boot_logo.fade_steps(rom), fade_start=fade,
                brightness=[f['brightness'] for f in frames],
                mark=dict(x=int(cx0), y=int(cy0), w=int(cw), h=int(ch), palette=mark_colors,
                          tiles=list(mark_tiles), cells=mark_cells),
                picture=dict(tiles=list(picture_tiles), map=picture_map, first=first, second=second),
                palettes=list(palettes), palette_of=palette_of,
                scrolls=list(scrolls), scroll_of=scroll_of,
                sprite_tile=sprite_tile, sprites=list(sprite_sets), sprite_of=sprite_of)


def unpack(tile):
    return np.array([[(row >> (28 - 4 * x)) & 15 for x in range(8)] for row in tile])


def md_frame(logo, i):
    """The Mega Drive picture of frame i at full brightness, as color words (for the self-check)."""
    palette = logo['palettes'][logo['palette_of'][i]]
    screen = np.full((224, 256), palette[0], dtype=np.int64)
    if i < logo['split']:
        mark = logo['mark']
        for k, tile in enumerate(mark['cells'][i]):
            x, y = mark['x'] + k % mark['w'], mark['y'] + k // mark['w']
            pixels = unpack(mark['tiles'][tile])
            area = screen[y * 8:y * 8 + 8, x * 8:x * 8 + 8]
            area[pixels != 0] = np.array(palette[16:32])[pixels[pixels != 0]]
        return screen
    plane = np.zeros((PLANE_ROWS * 8, PLANE_W * 8), dtype=np.int64)
    for cy, row in enumerate(logo['picture']['map']):
        for cx, entry in enumerate(row):
            pixels = unpack(logo['picture']['tiles'][entry & 0x7FF])
            colors = np.array(palette[(entry >> 13) * 16:(entry >> 13) * 16 + 16])
            plane[cy * 8:cy * 8 + 8, cx * 8:cx * 8 + 8] = np.where(pixels != 0, colors[pixels], -1)
    scroll = logo['scrolls'][logo['scroll_of'][i]]
    for y in range(224):
        cols = (np.arange(256) - scroll[y]) & (PLANE_W * 8 - 1)
        line = plane[y + 1, cols]
        screen[y] = np.where(line >= 0, line, palette[0])
    if logo['sprite_tile'] is not None:
        pixels = unpack(logo['sprite_tile'])
        for x, y in logo['sprites'][logo['sprite_of'][i]]:
            for yy in range(8):
                for xx in range(8):
                    if pixels[yy, xx] and 0 <= x + xx < 256 and 0 <= y + yy < 224:
                        screen[y + yy, x + xx] = palette[16 + pixels[yy, xx]]
    return screen


def check(rom, logo):
    """Every frame of the Mega Drive data equals the source picture in Mega Drive colors."""
    frames = boot_logo.display(boot_logo.run(rom))
    levels = logo_levels(frames)
    layers = {}
    for i, f in enumerate(frames):
        key = id(f['vram'])
        if key not in layers:
            layers[key] = boot_logo.bg1_layers(f['vram'])
        picture, _ = boot_logo.compose(f, layers[key])
        expected = md_words(boot_logo.colors(f['cgram'])[picture], levels)
        if not np.array_equal(md_frame(logo, i), expected):
            raise ValueError(f'Logo frame {i} differs from the source')
    return len(frames)


def numbers(values):
    return '{' + ','.join(str(v) for v in values) + '}'


SCROLL_VALUES = 4       # a scroll table's values (a run's top two bits)
SCROLL_RUN = 64         # the lines of a run (its low six bits, less one)


def scroll_runs(scrolls):
    """(logo_scroll_values, logo_scroll_runs, logo_scroll_at): each table's few values, and its lines as
    runs of one value, a byte each (the value's index << 6 | the lines - 1). main.c logoScrollLines
    unpacks a table. 2026-12-10: the 65 tables took 29,120 bytes whole."""
    values, runs, at = [], bytearray(), []
    for table in scrolls:
        own = sorted(set(table))
        if len(own) > SCROLL_VALUES:
            raise ValueError(f'A logo scroll table has {len(own)} values; a run holds {SCROLL_VALUES}')
        values.append(own + [0] * (SCROLL_VALUES - len(own)))
        at.append(len(runs))
        y = 0
        while y < len(table):
            n = 1
            while y + n < len(table) and n < SCROLL_RUN and table[y + n] == table[y]:
                n += 1
            runs.append(own.index(table[y]) << 6 | (n - 1))
            y += n
    if len(runs) > 0xFFFF:
        raise ValueError('The logo\'s scroll runs exceed their 16-bit offsets')
    return values, bytes(runs), at


def unpack_scroll(values, runs, at, lines):
    """A table from scroll_runs, as main.c logoScrollLines makes it."""
    table, k = [], at
    while len(table) < lines:
        table += [values[runs[k] >> 6]] * ((runs[k] & 63) + 1)
        k += 1
    return table


def mark_changes(cells):
    """logo_mark_changes: per frame of the mark, u8 the cells that change from the frame before (all of the
    first), then each change: u8 the cell, with 0x80 when its tile has been shown before and follows
    (u16, big end first); a tile not shown before is the next one (the tiles are kept in the order they
    first show). main.c logoPlay reads them. 2026-12-10: the cells of every frame took 17,136 bytes."""
    out, shown, new = bytearray(), [None] * len(cells[0]), 0
    for frame in cells:
        changed = [(k, tile) for k, tile in enumerate(frame) if tile != shown[k]]
        out.append(len(changed))
        for k, tile in changed:
            if k > 0x7F:
                raise ValueError('The logo mark has more than 128 cells')
            if tile == new:
                out.append(k)
                new += 1
            elif tile < new:
                out += bytes([k | 0x80, tile >> 8, tile & 0xFF])
            else:
                raise ValueError('The logo mark\'s tiles are not in the order they first show')
            shown[k] = tile
    return bytes(out)


def unpack_marks(changes, frames, size):
    """Every frame's cells from mark_changes, as main.c logoPlay reads them."""
    cells, shown, new, k = [], [None] * size, 0, 0
    for _ in range(frames):
        n = changes[k]
        k += 1
        for _ in range(n):
            cell = changes[k]
            if cell & 0x80:
                shown[cell & 0x7F] = changes[k + 1] << 8 | changes[k + 2]
                k += 3
            else:
                shown[cell] = new
                new += 1
                k += 1
        cells.append(list(shown))
    return cells


def header(logo):
    max_sprites = max(len(s) for s in logo['sprites'])
    lines = ['#ifndef _LOGO_DATA_H_', '#define _LOGO_DATA_H_',
             '// Generated by converter/md/build_logo.py from the SFC ROM. Do not commit.',
             f"#define LOGO_FRAMES {logo['frames']}", f"#define LOGO_FIRST_FRAME {logo['first_frame']}",
             f"#define LOGO_SPLIT {logo['split']}", f"#define LOGO_HOLD_FRAMES {logo['hold']}",
             f"#define LOGO_FADE_START {logo['fade_start']}",
             f"#define LOGO_MARK_X {logo['mark']['x']}", f"#define LOGO_MARK_Y {logo['mark']['y']}",
             f"#define LOGO_MARK_W {logo['mark']['w']}", f"#define LOGO_MARK_H {logo['mark']['h']}",
             f"#define LOGO_MARK_TILES {len(logo['mark']['tiles'])}",
             f"#define LOGO_PICTURE_TILES {len(logo['picture']['tiles'])}",
             f"#define LOGO_PICTURE_W {PLANE_W}", f"#define LOGO_PICTURE_H {PLANE_ROWS}",
             f"#define LOGO_SPRITES_MAX {max_sprites}", f"#define LOGO_HAS_SPRITE {int(logo['sprite_tile'] is not None)}",
             f"#define BOOT_LAUNCHER_FRAME {boot_logo.LAUNCHER_FRAME}", f"#define BOOT_TITLE_FRAME {boot_logo.TITLE_FRAME}",
             f"#define BOOT_LOGO_SKIP_FADE {boot_logo.LOGO_SKIP_FADE}",
             f"#define BOOT_LOGO_SKIP_SCREEN {boot_logo.LOGO_SKIP_SCREEN}",
             f"#define BOOT_LAUNCHER_SKIP_CUT {boot_logo.LAUNCHER_SKIP_CUT}",
             f"#define BOOT_LAUNCHER_SKIP_SCREEN {boot_logo.LAUNCHER_SKIP_SCREEN}"]
    def tiles(name, rows):
        return f'static const u32 {name}[][8] = {{' + ','.join(numbers(f'0x{v:08X}' for v in t) for t in rows) + '};'
    lines.append(tiles('logo_mark_tiles', logo['mark']['tiles']))
    changes = mark_changes(logo['mark']['cells'])
    if unpack_marks(changes, len(logo['mark']['cells']), len(logo['mark']['cells'][0])) != logo['mark']['cells']:
        raise ValueError('The logo mark\'s changes do not make its frames')
    lines.append(f'static const u8 logo_mark_changes[{len(changes)}] = {numbers(changes)};')
    lines.append(tiles('logo_picture_tiles', logo['picture']['tiles']))
    lines.append('static const u16 logo_picture_map[LOGO_PICTURE_H][LOGO_PICTURE_W] = {'
                 + ','.join(numbers(r) for r in logo['picture']['map']) + '};')
    if logo['sprite_tile'] is not None:
        lines.append(f"static const u32 logo_sprite_tile[8] = {numbers(f'0x{v:08X}' for v in logo['sprite_tile'])};")
    lines.append('static const u16 logo_palettes[][64] = {' + ','.join(numbers(p) for p in logo['palettes']) + '};')
    lines.append(f"static const u8 logo_palette_of[LOGO_FRAMES] = {numbers(logo['palette_of'])};")
    values, runs, at = scroll_runs(logo['scrolls'])
    if any(unpack_scroll(v, runs, a, len(t)) != list(t) for v, a, t in zip(values, at, logo['scrolls'])):
        raise ValueError('The logo\'s scroll runs do not make its tables')
    lines.append(f'static const u16 logo_scroll_values[][{SCROLL_VALUES}] = {{' + ','.join(numbers(v) for v in values) + '};')
    lines.append(f'static const u8 logo_scroll_runs[{len(runs)}] = {numbers(runs)};')
    lines.append(f'static const u16 logo_scroll_at[] = {numbers(at)};')
    lines.append(f"static const u8 logo_scroll_of[LOGO_FRAMES] = {numbers(logo['scroll_of'])};")
    lines.append(f"static const u8 logo_brightness[LOGO_FRAMES] = {numbers(logo['brightness'])};")
    lines.append(f"static const u8 logo_sprite_count[] = {numbers(len(s) for s in logo['sprites'])};")
    padded = [list(s) + [(0, 0)] * (max_sprites - len(s)) for s in logo['sprites']]
    lines.append('static const s16 logo_sprites[][LOGO_SPRITES_MAX][2] = {'
                 + ','.join('{' + ','.join(numbers(p) for p in s) + '}' for s in padded) + '};')
    lines.append(f"static const u8 logo_sprite_of[LOGO_FRAMES] = {numbers(logo['sprite_of'])};")
    lines.append('#endif')
    return '\n'.join(lines) + '\n'


def build(source, output):
    rom = (source / 'original.smc').read_bytes()
    logo = convert(rom)
    check(rom, logo)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'logo_data.h').write_text(header(logo))
    report = dict(format='kamaitachi-md-logo', version=1, frames=logo['frames'], first_frame=logo['first_frame'],
                  split=logo['split'], hold=logo['hold'], fade_start=logo['fade_start'],
                  mark_tiles=len(logo['mark']['tiles']), picture_tiles=len(logo['picture']['tiles']),
                  palettes=len(logo['palettes']), scrolls=len(logo['scrolls']), sprite_sets=len(logo['sprites']),
                  mark_palette=len(logo['mark']['palette']), picture_palettes=[logo['picture']['first'], logo['picture']['second']])
    (output / 'logo.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory with original.smc')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))
