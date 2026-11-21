#!/usr/bin/env python3
"""Convert the source title's snow, blood and lettering into MD palette steps.

The SFC title changes only palettes (see docs/sfc-title-sequence.md). This keeps
the original color indices of background gfx $00 and $67 and precomputes every
palette the source writes: the hidden snow, two sprays and 31 blend steps.
"""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from title_source import (  # noqa: E402,F401
    WIDTH, HEIGHT, COLUMNS, ROWS, SNOW_GFX, LOGO_GFX, SNOW_ROW, LOGO_ROW, SNOW_HIDDEN, BLOOD, SPRAY_STARTS,
    SPRAY_COLORS, LOGO_START, LOGO_END, BLEND_TABLE, BLEND_STEPS, TITLE_MUSIC, file_offset, words, blend,
    source_steps, decoded, indices)

# Nearest 3-bit level except the 5-bit value 16. The darkest snow step would
# otherwise join the dominant snow level and hide the outer outline of the
# lettering; this choice keeps the average snow brightness within 3/255.
MD_LEVELS = [round(value * 7 / 31) for value in range(32)]
MD_LEVELS[16] = 3


def md_color(color):
    red, green, blue = (MD_LEVELS[color >> shift & 31] for shift in (0, 5, 10))
    return blue << 9 | green << 5 | red << 1


def preview_rgb(color):
    return [value * 255 // 7 for value in (color >> 1 & 7, color >> 5 & 7, color >> 9 & 7)]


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
