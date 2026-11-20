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

from PIL import Image

DEFAULT_NAMES = 0x01AC6D        # protagonist, $FFFF, heroine, $FFFF ($01:DD3C copies them)
DIGITS = 0x01AC29               # 0-9 and a single "10" glyph
CARD_GLYPHS = 0x01AC5B          # "to", "kai" (times), "dai", "shou" (chapter)
PLACEHOLDER = 0x01B12D          # unused name position in the name box
HIRAGANA = 0x01B13B             # 9 rows of 10; 0 is an empty cell
KATAKANA = 0x01B1EF
KANJI = 0x01B2A3                # rows of 10; a row that starts with kana begins a reading
KANJI_END = 0x01BBB3            # the line-layout class table follows
ROW = 10
NAME_MAX = 6

# Menu text strips: 2bpp tiles, a top row then a bottom row of the same width.
# (address, tiles, column, row); a column of None follows the name drawn before it.
STRIPS = {
    'welcome': (0x04A824, 29, 2, 3),
    'guest': (0x04ABC4, 14, 2, 6),
    'guest_suffix': (0x04AD84, 3, None, 6),
    'companion': (0x04ADE4, 9, 2, 9),
    'companion_suffix': (0x04AF04, 8, None, 9),
    'start': (0x04B004, 12, 8, 14),
    'rename': (0x04B184, 10, 8, 17),
    'erase': (0x04B2C4, 10, 8, 20),
    'where': (0x04B404, 19, 6, 6),
    'continue': (0x04B664, 7, 10, 12),
    'restart': (0x04B744, 8, 10, 15),
    'erase_notice': (0x04BA04, 14, 8, 6),
    'erase_confirm': (0x04BBC4, 14, 8, 9),
    'yes': (0x04BDC4, 4, 12, 15),
    'no': (0x04BE44, 6, 12, 18),
}
CURSOR = 0x04BD84               # 2x2 tiles, left of the selected option
# Frames and labels of the name entry: 2bpp tiles that $04:872D expands into
# BG2 planes 2-3 (and the green cursor sprites use with another palette).
UI_TILES, UI_TILE_BYTES = 0x01BDDB, 0xF10

BOOKMARK_GFX, PENSION_GFX = 0x66, 0x02
GFX_POINTERS = 0x128000         # 9-byte records: palette, tilemap, tileset
BLEND_TABLE = 0x5FE19A          # signed component table of the 32-step morph
PENSION_MORPH = 20              # $103F argument before the name screens
# BG2 shows the stack 1 pixel down; BG1 shows the bright card of the selected
# bookmark at these offsets (source BG1HOFS/BG1VOFS per selection).
STACK_OFFSET = (0, 1)
PENSION_OFFSET = (0, 1)         # BG1VOFS -1 on the name screens, like BG3 text
CARD_OFFSETS = [(-8, 1), (0, 57), (8, 113)]
BOOKMARK_BACKDROP = 0x0800      # CGRAM color 0 on the bookmark screen
# Rows 5 and 6 are the edges of the first and second card next to the card
# above them. They show the darker colors only for these selections (CGRAM
# measured on the source); otherwise they repeat row 2.
SHADOW_ROWS = [(5, 6), (6,), (6,)]
SHADOW_FIRST, SHADOW_STEP = 6, 6  # colors 6-15 of row 2, darker by 6 per component


def file_offset(address):
    return (address >> 16 & 0x7F) * 0x8000 + (address & 0x7FFF)


def words(rom, address, count):
    offset = file_offset(address)
    return [int.from_bytes(rom[offset + 2 * i:offset + 2 * i + 2], 'little') for i in range(count)]


def word_lists(rom, address, count):
    """Read count lists terminated by $FFFF."""
    result, current = [], []
    while len(result) < count:
        value = words(rom, address, 1)[0]
        address += 2
        if value == 0xFFFF:
            result.append(current)
            current = []
        else:
            current.append(value)
    return result


def names(rom):
    result = word_lists(rom, DEFAULT_NAMES, 2)
    if not all(1 <= len(name) <= NAME_MAX for name in result):
        raise ValueError('Unexpected default names')
    return result


def table(rom):
    hiragana, katakana = words(rom, HIRAGANA, 9 * ROW), words(rom, KATAKANA, 9 * ROW)
    kanji = words(rom, KANJI, (KANJI_END - KANJI) // 2)
    if len(kanji) % ROW:
        raise ValueError('Kanji table is not made of whole rows')
    glyphs = hiragana + katakana + kanji
    if any(code > 0x74E for code in glyphs):
        raise ValueError('Name-entry table contains a non-glyph value')
    kana = {code for code in hiragana if code}
    readings = [row for row in range(len(kanji) // ROW) if kanji[row * ROW] in kana]
    if not readings or readings[0] != 0:
        raise ValueError('Kanji table must start with a reading')
    return dict(placeholder=words(rom, PLACEHOLDER, 1)[0], hiragana=hiragana, katakana=katakana,
                kanji=kanji, kanji_readings=readings)


def card_glyphs(rom):
    digits = word_lists(rom, DIGITS, 1)[0]
    to, times, ordinal, chapter = word_lists(rom, CARD_GLYPHS, 1)[0][:4]
    if len(digits) != 11:
        raise ValueError('Unexpected digit glyphs')
    return dict(digits=digits, to=to, times=times, ordinal=ordinal, chapter=chapter)


def strips(rom):
    """Validate the contiguous strip area and return the raw 2bpp tiles."""
    result, end = {}, None
    for name, (address, tiles, column, row) in sorted(STRIPS.items(), key=lambda item: item[1][0]):
        if end is not None and address < end:
            raise ValueError(f'Overlapping strip {name}')
        data = rom[file_offset(address):file_offset(address) + 32 * tiles]
        if not any(data):
            raise ValueError(f'Empty strip {name}')
        result[name] = dict(tiles=tiles, column=column, row=row, data=data.hex())
        end = address + 32 * tiles
    return result


def gfx_record(rom, gfx):
    offset = GFX_POINTERS + gfx * 9
    return [int.from_bytes(rom[offset + 3 * i:offset + 3 * i + 3], 'little') for i in range(3)]


def palette(rom, gfx):
    """CGRAM rows of a background record: {row: 16 BGR15 colors}."""
    pointer = file_offset(gfx_record(rom, gfx)[0])
    mask, rows = rom[pointer], {}
    position = pointer + 1
    for row in range(8):
        if mask & (0x80 >> row):
            rows[row] = [0] + [int.from_bytes(rom[position + 2 * i:position + 2 * i + 2], 'little') for i in range(15)]
            position += 30
    return rows


def blend(start, end, step, blend_table):
    """The $03:C97D morph of one color at step/31 (see build_title.py)."""
    if start == end:
        return start
    color = 0
    for shift in (0, 5, 10):
        a, b = start >> shift & 31, end >> shift & 31
        delta = blend_table[step << 6 | (b - a + 32)]
        color |= (a + (delta - 256 if delta > 127 else delta)) << shift
    return color


def rgb(color):
    return tuple(((color >> shift) & 31) * 255 // 31 for shift in (0, 5, 10))


def decoded(source, gfx, index=0):
    root = source / 'out/backgrounds/rom_decompressed_v000'
    tileset = sorted((root / 'tilesets').glob(f'{gfx:02X}_*.bin'))
    tilemap = sorted((root / 'tilemaps').glob(f'{gfx:02X}_{index:02d}_*.bin'))
    if not tileset or not tilemap:
        raise ValueError(f'Missing decompressed background {gfx:02X}/{index}')
    return tileset[0].read_bytes(), tilemap[0].read_bytes()


def draw(image, tileset, tilemap, colors, offset):
    """Draw one 32x28 SNES 4bpp layer over image (color 0 is transparent)."""
    pixels = image.load()
    for cell in range(len(tilemap) // 2):
        entry = int.from_bytes(tilemap[2 * cell:2 * cell + 2], 'little')
        tile, row = entry & 0x3FF, entry >> 10 & 7
        if not tile:
            continue
        base = tile * 32
        for y in range(8):
            planes = [tileset[base + 2 * y], tileset[base + 2 * y + 1], tileset[base + 16 + 2 * y], tileset[base + 17 + 2 * y]]
            for x in range(8):
                bit = 7 - x
                value = sum(((planes[p] >> bit) & 1) << p for p in range(4))
                if not value:
                    continue
                sx = (7 - x if entry & 0x4000 else x) + (cell % 32) * 8 + offset[0]
                sy = (7 - y if entry & 0x8000 else y) + (cell // 32) * 8 + offset[1]
                if 0 <= sx < 256 and 0 <= sy < 224:
                    pixels[sx, sy] = rgb(colors[row][value])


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


def stack_layer(rom, source):
    """The dim bookmark stack as an MD plane: the source tiles and tilemap.

    Rows 2-4 hold the same colors (PAL1). Rows 5 and 6 are the edges of the
    first and second card next to the card above (PAL2, PAL3); the runtime
    gives them the darker colors for the selections in SHADOW_ROWS."""
    rows = palette(rom, BOOKMARK_GFX)
    base = rows[2]
    shadow = base[:SHADOW_FIRST] + [
        sum(max(0, (color >> shift & 31) - SHADOW_STEP) << shift for shift in (0, 5, 10))
        for color in base[SHADOW_FIRST:]]
    if rows[3] != base or rows[4] != base:
        raise ValueError('Bookmark stack rows 2-4 differ')
    tileset, stack = decoded(source, BOOKMARK_GFX, 1)
    md_row = {2: 1, 3: 1, 4: 1, 5: 2, 6: 3}
    used, tiles, words_ = {}, bytearray(32), []      # tile 0 stays blank for the empty cells
    for cell in range(len(stack) // 2):
        entry = int.from_bytes(stack[2 * cell:2 * cell + 2], 'little')
        tile = entry & 0x3FF
        if not tile:
            words_.append(0)
            continue
        if tile not in used:
            used[tile] = len(tiles) // 32
            tiles.extend(md_tile(tileset, tile))
        words_.append(md_row[entry >> 10 & 7] << 13 | (entry & 0xC000) >> 3 | used[tile])
    return dict(tiles=tiles.hex(), tilemap=words_, normal=[md_bookmark(c) for c in base],
                shadow=[md_bookmark(c) for c in shadow])


def card_sprites(rom, source):
    """The bright card as MD sprites: 4bpp tiles in sprite order, one palette, sprite list.

    The MD moves these sprites over the bookmark stack instead of reloading a
    background, so the selection changes within a frame like the source BG1."""
    rows = palette(rom, BOOKMARK_GFX)
    colors = sorted({md_bookmark(c) for c in rows[1][1:]})
    if len(colors) > CARD_COLORS:
        raise ValueError(f'Bookmark card needs {len(colors)} MD colors')
    remap = [0] + [1 + colors.index(md_bookmark(c)) for c in rows[1][1:]]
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
    return dict(tiles=tiles.hex(), palette=colors, sprites=sprites, top=top * 8)


def bookmark_images(rom, source, output):
    source_rows = palette(rom, BOOKMARK_GFX)
    base = source_rows[2]
    shadow = base[:SHADOW_FIRST] + [
        sum(max(0, (color >> shift & 31) - SHADOW_STEP) << shift for shift in (0, 5, 10))
        for color in base[SHADOW_FIRST:]]
    tileset, card = decoded(source, BOOKMARK_GFX, 0)
    _, stack = decoded(source, BOOKMARK_GFX, 1)
    paths = []
    for index, offset in enumerate(CARD_OFFSETS):
        rows = dict(source_rows)
        for row in (5, 6):
            rows[row] = shadow if row in SHADOW_ROWS[index] else base
        image = Image.new('RGB', (256, 224), rgb(BOOKMARK_BACKDROP))
        draw(image, tileset, stack, rows, STACK_OFFSET)
        draw(image, tileset, card, rows, offset)
        image.save(output / f'reference-bookmark-{index}.png')   # the whole source screen, for checks
    return paths


def pension_image(rom, source, output):
    table_ = rom[file_offset(BLEND_TABLE):file_offset(BLEND_TABLE) + 32 * 64]
    rows = {row: [blend(0, color, PENSION_MORPH, table_) for color in colors]
            for row, colors in palette(rom, PENSION_GFX).items()}
    tileset, tilemap = decoded(source, PENSION_GFX)
    image = Image.new('RGB', (256, 224), (0, 0, 0))
    draw(image, tileset, tilemap, rows, PENSION_OFFSET)
    path = output / 'pension.png'
    image.save(path)
    return path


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
                   shadow_rows=SHADOW_ROWS, backgrounds=backgrounds)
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
