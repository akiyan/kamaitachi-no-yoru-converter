#!/usr/bin/env python3
"""Convert the source title's snow, blood and lettering into MD palette steps.

The SFC title changes only palettes (see docs/sfc-title-sequence.md). This keeps
the original color indices of background gfx $00 and $67 and precomputes every
palette the source writes: the hidden snow, two sprays and 31 blend steps.
"""
import argparse
import json
from pathlib import Path

from PIL import Image

WIDTH, HEIGHT = 256, 224
COLUMNS, ROWS = 32, 28
SNOW_GFX, LOGO_GFX = 0x00, 0x67
SNOW_ROW, LOGO_ROW = 1, 2          # SFC tilemap palette rows of the two images
SNOW_HIDDEN = 0x0094A9             # palette 1 with three equal gray ramps
BLOOD = 0x0094E9                   # five reds copied by $00:9431
SPRAY_STARTS = 0x0183AA            # first palette index of each spray
SPRAY_COLORS = 5
LOGO_START = 0x0094F3              # lettering, all red
LOGO_END = 0x009513                # red fill and gray outline
BLEND_TABLE = 0x5FE19A             # signed component table used by $03:C97D
BLEND_STEPS = 31
TITLE_MUSIC = 48                   # logical sound the title fades out when it leaves

# Nearest 3-bit level except the 5-bit value 16. The darkest snow step would
# otherwise join the dominant snow level and hide the outer outline of the
# lettering; this choice keeps the average snow brightness within 3/255.
MD_LEVELS = [round(value * 7 / 31) for value in range(32)]
MD_LEVELS[16] = 3


def file_offset(address):
    return (address >> 16 & 0x7F) * 0x8000 + (address & 0x7FFF)


def words(rom, address, count):
    offset = file_offset(address)
    return [int.from_bytes(rom[offset + 2 * i:offset + 2 * i + 2], 'little') & 0x7FFF for i in range(count)]


def blend(start, end, step, table):
    """Return the $03:C97D color at step/31 between two BGR15 colors."""
    if start == end:
        return start
    color = 0
    for shift in (0, 5, 10):
        a, b = start >> shift & 31, end >> shift & 31
        delta = table[step << 6 | (b - a + 32)]
        color |= (a + (delta - 256 if delta > 127 else delta)) << shift
    return color


def md_color(color):
    red, green, blue = (MD_LEVELS[color >> shift & 31] for shift in (0, 5, 10))
    return blue << 9 | green << 5 | red << 1


def preview_rgb(color):
    return [value * 255 // 7 for value in (color >> 1 & 7, color >> 5 & 7, color >> 9 & 7)]


def source_steps(rom):
    table = rom[file_offset(BLEND_TABLE):file_offset(BLEND_TABLE) + 32 * 64]
    hidden = words(rom, SNOW_HIDDEN, 16)
    blood = words(rom, BLOOD, SPRAY_COLORS)
    starts = rom[file_offset(SPRAY_STARTS):file_offset(SPRAY_STARTS) + 2]
    snow = [hidden]
    for start in starts:
        palette = list(snow[-1])
        palette[start:start + SPRAY_COLORS] = blood
        snow.append(palette)
    sprayed = snow[-1]
    snow += [[blend(a, b, t, table) for a, b in zip(sprayed, hidden)] for t in range(1, BLEND_STEPS + 1)]
    first, last = words(rom, LOGO_START, 16), words(rom, LOGO_END, 16)
    logo = [[blend(a, b, t, table) for a, b in zip(first, last)] for t in range(BLEND_STEPS + 1)]
    return snow, logo


def decoded(source, gfx):
    root = source / 'out/backgrounds/rom_decompressed_v000'
    tilesets = sorted((root / 'tilesets').glob(f'{gfx:02X}_*.bin'))
    tilemaps = sorted((root / 'tilemaps').glob(f'{gfx:02X}_00_*.bin'))
    if len(tilesets) != 1 or len(tilemaps) != 1:
        raise ValueError(f'Missing decompressed title background {gfx:02X}')
    return tilesets[0].read_bytes(), tilemaps[0].read_bytes()


def indices(tileset, tilemap, row):
    """Decode SNES 4bpp cells. Cells outside the palette row must be empty."""
    if len(tilemap) != COLUMNS * ROWS * 2:
        raise ValueError('Unexpected title tilemap size')
    image = [[0] * WIDTH for _ in range(HEIGHT)]
    for cell in range(COLUMNS * ROWS):
        entry = int.from_bytes(tilemap[2 * cell:2 * cell + 2], 'little')
        tile, palette = entry & 0x3FF, entry >> 10 & 7
        base = tile * 32
        if base + 32 > len(tileset):
            raise ValueError(f'Title tile {tile} is outside the tileset')
        for y in range(8):
            source_y = 7 - y if entry & 0x8000 else y
            for x in range(8):
                bit = x if entry & 0x4000 else 7 - x
                value = sum((tileset[base + offset + source_y * 2 + plane] >> bit & 1) << (offset // 8 + plane)
                            for offset in (0, 16) for plane in (0, 1))
                if palette != row and value:
                    raise ValueError(f'Unexpected visible pixels in palette row {palette}')
                image[cell // COLUMNS * 8 + y][cell % COLUMNS * 8 + x] = value if palette == row else 0
    return image


def save_indexed(path, pixels, colors):
    image = Image.new('P', (WIDTH, HEIGHT))
    image.putdata([value for row in pixels for value in row])
    image.putpalette([channel for color in colors for channel in preview_rgb(color)] + [0] * 3 * 240)
    image.save(path)
    with Image.open(path) as saved:
        if saved.mode != 'P' or saved.tobytes() != image.tobytes():
            raise RuntimeError(f'Indexed PNG changed color indices: {path}')


def build(source, output):
    rom = (source / 'original.smc').read_bytes()
    snow_source, logo_source = source_steps(rom)
    snow_steps = [[md_color(color) for color in palette] for palette in snow_source]
    logo_steps = [[md_color(color) for color in palette] for palette in logo_source]
    snow = indices(*decoded(source, SNOW_GFX), SNOW_ROW)
    logo = indices(*decoded(source, LOGO_GFX), LOGO_ROW)
    if any(value == 0 for row in snow for value in row):
        raise ValueError('The title snow must not use the backdrop color')
    output.mkdir(parents=True, exist_ok=True)
    save_indexed(output / 'snow.png', snow, snow_steps[0])
    save_indexed(output / 'logo.png', logo, logo_steps[-1])
    for name, step in (('sprayed', 2), ('final', -1)):
        snow_colors = [preview_rgb(color) for color in snow_steps[step]]
        logo_colors = [preview_rgb(color) for color in logo_steps[0 if step == 2 else -1]]
        preview = Image.new('RGB', (WIDTH, HEIGHT))
        preview.putdata([tuple(logo_colors[l] if l else snow_colors[s]) for srow, lrow in zip(snow, logo)
                         for s, l in zip(srow, lrow)])
        preview.save(output / f'preview-{name}.png')
    manifest = dict(format='kamaitachi-md-title', version=1, snow='snow.png', logo='logo.png',
                    music=TITLE_MUSIC, blend_steps=BLEND_STEPS, snow_steps=snow_steps, logo_steps=logo_steps,
                    source_snow_steps=snow_source, source_logo_steps=logo_source)
    (output / 'title.json').write_text(json.dumps(manifest) + '\n')
    print(f'Title: {sum(v != 0 for row in logo for v in row)} lettering pixels, '
          f'{len(snow_steps)} snow and {len(logo_steps)} lettering palettes', flush=True)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepare_source output directory')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.source, args.output)
