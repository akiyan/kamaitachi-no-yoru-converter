#!/usr/bin/env python3
"""Read the source profile screens: bookmarks, the name check and the name entry.

After the title the SFC game shows three bookmarks (gfx $66), then the
"welcome" screen with the names over the pension at night (gfx $02, darkened
by the 32-step morph $103F at step 20), its menus and the name entry
($04:8xxx-$04:9xxx). Everything here is read from the ROM: pictures, the text
strips of the menus (2bpp tiles in bank $04), the glyph tables in bank $01 and
the default names. Screen positions were measured on the source; see
docs/profile.md. The output keeps source glyph codes; the MD build maps them to
its own font slots.
"""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import luma_tone  # noqa: E402
import option_rows  # noqa: E402
import slit_band  # noqa: E402
from profile_source import (  # noqa: E402,F401
    DEFAULT_NAMES, DIGITS, CARD_GLYPHS, PLACEHOLDER, HIRAGANA, KATAKANA, KANJI, KANJI_END, ROW, NAME_MAX,
    STRIPS, CURSOR, UI_TILES, UI_TILE_BYTES, BOOKMARK_GFX, PENSION_GFX, GFX_POINTERS, BLEND_TABLE,
    PENSION_MORPH, STACK_OFFSET, PENSION_OFFSET, CARD_OFFSETS, BOOKMARK_BACKDROP, SHADOW_ROWS, SHADOW_FIRST,
    SHADOW_STEP, CULPRIT_CODE, CULPRIT_DROP, CULPRIT_SUFFIXES, CULPRIT_NAMES, CULPRIT_RESULTS,
    file_offset, words, word_lists, names, table, card_glyphs, strips, gfx_record, palette, culprit,
    blend, rgb, decoded, draw, bookmark_screens, pension_screen, bookmark_colours, choice_log, welcome_menus,
    LOOPED_MENU_FLAGS, CHOICE_ITEM_BITS, CHOICE_FILL, CHOICE_FIELDS, CHOICE_GOLD_LOOP, CHOICE_UNSEEN, UNSEEN_CODE,
    UNSEEN_OPERANDS, EFFECT_HANDLERS, WELCOME_MENUS)

CARD_ROWS = (1, 13)              # tilemap rows of the bright card in tilemap 0
CARD_COLUMNS = 30
CARD_COLORS = 14                 # PAL0 1..14 on the bookmark screen; 15 is the text
# Output of the MD color DAC per 3-bit level (as measured and used by BlastEM).
MD_DAC = (0, 49, 87, 119, 146, 174, 206, 255)


def md_rgb(word):
    return tuple(MD_DAC[(word >> shift) & 7] for shift in (1, 5, 9))


def lab(rgb_color):
    """CIE L*a*b* of an sRGB triple (D65)."""
    def linear(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(c) for c in rgb_color)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


MD_LAB = {word: lab(md_rgb(word)) for word in
          (b << 9 | g << 5 | r << 1 for r in range(8) for g in range(8) for b in range(8))}


def md_nearest(color):
    """The MD color perceptually nearest to a BGR15 color."""
    target = lab(rgb(color))
    return min(MD_LAB, key=lambda word: sum((a - b) ** 2 for a, b in zip(target, MD_LAB[word])))


# The bookmark pictures are drawn from the source tiles with one MD color per
# source color, chosen by appearance on the MD DAC. Dithering dark sepia on
# the 3-bit levels pairs red with green; plain colors keep the picture clean.
# Browns stay on warm colors (red >= green >= blue); the ribbon stays green.
WARM = [word for word in MD_LAB if (word >> 1 & 7) >= (word >> 5 & 7) >= (word >> 9 & 7)]
GREEN = [word for word in MD_LAB if not word >> 1 & 7 and word >> 5 & 7]


def md_bookmark(color):
    """MD color word for a source color of the bookmark pictures."""
    if not color:
        return 0
    green = not (color & 31) and color >> 5 & 31
    target = lab(rgb(color))
    return min(GREEN if green else WARM, key=lambda word: sum((u - v) ** 2 for u, v in zip(MD_LAB[word], target)))


def md_variant(color, variant):
    """MD color word for a color of a bookmark of that colour (0 plain, 1 pink, 2 gold). The pink
    bookmark's colors are outside the picture's warm colors: they take the nearest MD color."""
    return md_nearest(color) if variant == 1 and color else md_bookmark(color)


def md_tile(tileset, tile, remap=None):
    """A source 4bpp tile as an MD tile, color indices kept or remapped."""
    out = bytearray()
    for y in range(8):
        planes = [tileset[tile * 32 + 2 * y], tileset[tile * 32 + 2 * y + 1],
                  tileset[tile * 32 + 16 + 2 * y], tileset[tile * 32 + 17 + 2 * y]]
        values = [sum(((planes[p] >> (7 - x)) & 1) << p for p in range(4)) for x in range(8)]
        if remap:
            values = [remap[v] for v in values]
        out.extend(values[x] << 4 | values[x + 1] for x in range(0, 8, 2))
    return bytes(out)


def tile_colors(tileset, tile):
    """The color indices a source tile uses."""
    return {value for byte in md_tile(tileset, tile) for value in (byte >> 4, byte & 15)} - {0}


def stack_layer(rom, source):
    """The dim bookmark stack as an MD plane: the source tiles and tilemap.

    The source gives each bookmark a palette row of its own (2-4), with the bookmark's colour in
    colors 6-15, and rows 5 and 6 to the edges of the first and second card beside the card above
    (the runtime gives them the darker colors for the selections in SHADOW_ROWS). The MD has PAL1
    for the three cards: each has a band of lines of its own, and the runtime changes PAL1's colors
    6-15 between the bands (`bands`: the first line of the second and of the third card's). The few
    cells of a card beside the next card's band go to its edge's palette (PAL2, PAL3).
    variants: for plain, pink and gold, the 16 colors of a card and of its darker edge."""
    rows = palette(rom, BOOKMARK_GFX)
    base = rows[2]
    if rows[3] != base or rows[4] != base:
        raise ValueError('Bookmark stack rows 2-4 differ')
    _, dim, dark = bookmark_colours(rom)
    variants = [[[md_bookmark(c) for c in base[:SHADOW_FIRST]] + [md_variant(c, n) for c in body]
                 for body in (dim[n], dark[n])] for n in range(3)]
    tileset, stack = decoded(source, BOOKMARK_GFX, 1)
    entries = [int.from_bytes(stack[2 * cell:2 * cell + 2], 'little') for cell in range(len(stack) // 2)]

    def body(entry):
        return any(color >= SHADOW_FIRST for color in tile_colors(tileset, entry & 0x3FF))
    # The first tile row with the body of the second and of the third card.
    starts = {row: min(cell // 32 for cell, entry in enumerate(entries)
                       if entry & 0x3FF and entry >> 10 & 7 == row and body(entry)) for row in (3, 4)}
    used, tiles, words_ = {}, bytearray(32), []      # tile 0 stays blank for the empty cells
    for cell, entry in enumerate(entries):
        tile, row, line = entry & 0x3FF, entry >> 10 & 7, cell // 32
        if not tile:
            words_.append(0)
            continue
        if row in (5, 6):
            md_row = row - 3
        elif not body(entry):
            md_row = 1                                # the ribbon's colors are the same in every row
        elif row == 2:
            md_row = 1 if line < starts[3] else 2
        elif row == 3:
            if line < starts[3]: raise ValueError('The second bookmark reaches into the first one\'s lines')
            md_row = 1 if line < starts[4] else 3
        elif row == 4:
            if line < starts[4]: raise ValueError('The third bookmark reaches into the second one\'s lines')
            md_row = 1
        else:
            raise ValueError(f'Unexpected palette row {row} in the bookmark stack')
        if tile not in used:
            used[tile] = len(tiles) // 32
            tiles.extend(md_tile(tileset, tile))
        words_.append(md_row << 13 | (entry & 0xC000) >> 3 | used[tile])
    return dict(tiles=tiles.hex(), tilemap=words_, variants=variants,
                bands=[starts[row] * 8 + STACK_OFFSET[1] for row in (3, 4)])


def card_sprites(rom, source):
    """The bright card as MD sprites: 4bpp tiles in sprite order, a palette for each of the
    bookmark's colours (plain, pink, gold), sprite list.

    The MD moves these sprites over the bookmark stack instead of reloading a
    background, so the selection changes within a frame like the source BG1.
    Source colors share an MD color index where they are the same MD color in all three."""
    rows = palette(rom, BOOKMARK_GFX)
    bright, _, _ = bookmark_colours(rom)
    triples = [(md_bookmark(c),) * 3 for c in rows[1][1:SHADOW_FIRST]] + \
        [tuple(md_variant(colors[i], n) for n, colors in enumerate(bright)) for i in range(10)]
    colors = sorted(set(triples))
    if len(colors) > CARD_COLORS:
        raise ValueError(f'Bookmark card needs {len(colors)} MD colors')
    remap = [0] + [1 + colors.index(t) for t in triples]
    tileset, card = decoded(source, BOOKMARK_GFX, 0)
    top, bottom = CARD_ROWS
    width, height = CARD_COLUMNS * 8, (bottom - top) * 8
    index = [[0] * width for _ in range(height)]       # MD color index per pixel
    for cell in range(len(card) // 2):
        entry = int.from_bytes(card[2 * cell:2 * cell + 2], 'little')
        tile, column, row = entry & 0x3FF, cell % 32, cell // 32
        if not tile or not top <= row < bottom or column >= CARD_COLUMNS:
            continue
        data = md_tile(tileset, tile, remap)
        for y in range(8):
            for x in range(8):
                value = data[y * 4 + x // 2] >> (0 if x & 1 else 4) & 15
                index[(row - top) * 8 + (7 - y if entry & 0x8000 else y)][column * 8 + (7 - x if entry & 0x4000 else x)] = value
    tiles, sprites = bytearray(), []
    for sy in range(0, height // 8, 4):
        for sx in range(0, CARD_COLUMNS, 4):
            w, h = min(4, CARD_COLUMNS - sx), min(4, height // 8 - sy)
            sprites.append((sx * 8, sy * 8, w, h, len(tiles) // 32))
            for tx in range(sx, sx + w):          # MD sprite tiles run down each column
                for ty in range(sy, sy + h):
                    for y in range(8):
                        for x in range(0, 8, 2):
                            tiles.append(index[ty * 8 + y][tx * 8 + x] << 4 | index[ty * 8 + y][tx * 8 + x + 1])
    return dict(tiles=tiles.hex(), palettes=[[t[n] for t in colors] for n in range(3)], sprites=sprites, top=top * 8)


def bookmark_images(rom, source, output):
    for index, image in enumerate(bookmark_screens(rom, source)):
        image.save(output / f'reference-bookmark-{index}.png')   # the whole source screen, for checks
    return []


def pension_image(rom, source, output):
    path = output / 'pension.png'
    pension_screen(rom, source).save(path)
    return path


def luma(rom):
    """Picture effect $01 on the MD (converter/common/luma_tone.py): `levels`, the 5-bit value of each
    3-bit level as the console puts it out, for the runtime to find a colour's entry as $03:C321 does;
    `colors`, the table's colours in MD words (tone_word)."""
    return dict(levels=[round(v * 31 / 255) for v in MD_DAC], colors=[tone_word(c) for c in luma_tone.extract(rom)])


def tone_word(color):
    """MD word for a colour of the tone table. Components the table holds within one source step of each
    other stay on one MD level (a level spans four to eight steps): the table is one hue with red a step
    over green, and a level between them is a tint it lacks - entry 13's dark beige went pink, (3, 2, 2).
    Among those, the nearest by the people's inks' measure (build_route_backgrounds.ycc: the chroma
    weighed three times). By Lab every entry under 14 went grey, and the flashback with them: the
    effect turns the whole picture at once, so a tint stays flat and does not scatter as one does in
    a dithered picture (which is why the pictures lean faint tints to grey)."""
    from build_route_backgrounds import ycc
    parts = [color >> shift & 31 for shift in (0, 5, 10)]
    same = [(i, j) for i in range(3) for j in range(i + 1, 3) if abs(parts[i] - parts[j]) <= 1]
    fits = [word for word in MD_LAB if all(word >> 1 + 4 * i & 7 == word >> 1 + 4 * j & 7 for i, j in same)]
    target = ycc([v * 255 / 31 for v in parts])
    return min(fits, key=lambda word: float(((ycc(md_rgb(word)) - target) ** 2).sum()))


def build(source, output):
    rom = (source / 'original.smc').read_bytes()
    if len(rom) % 0x8000 == 512:
        rom = rom[512:]
    output.mkdir(parents=True, exist_ok=True)
    bookmark_images(rom, source, output)       # source screens for checks only
    backgrounds = [dict(name='PROFILE_PENSION', file=pension_image(rom, source, output).name)]
    profile = dict(default_names=names(rom), name_table=table(rom), card_glyphs=card_glyphs(rom),
                   strips=strips(rom), cursor=rom[file_offset(CURSOR):file_offset(CURSOR) + 64].hex(),
                   ui_tiles=rom[file_offset(UI_TILES):file_offset(UI_TILES) + UI_TILE_BYTES].hex(),
                   card_offsets=CARD_OFFSETS, card=card_sprites(rom, source), stack=stack_layer(rom, source),
                   shadow_rows=SHADOW_ROWS, backgrounds=backgrounds, culprit=culprit(rom),
                   option_rows=option_rows.extract(rom), slit_band=slit_band.extract(rom), luma=luma(rom),
                   choice_log=choice_log(rom), welcome_menus=welcome_menus(rom), looped_menu_flags=LOOPED_MENU_FLAGS)
    (output / 'profile.json').write_text(json.dumps(profile, separators=(',', ':')) + '\n')
    return profile


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory with original.smc')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    profile = build(args.source, args.output)
    table_ = profile['name_table']
    print(json.dumps(dict(default_names=profile['default_names'], kanji_rows=len(table_['kanji']) // ROW,
                          readings=len(table_['kanji_readings']), strips=len(profile['strips']))))
