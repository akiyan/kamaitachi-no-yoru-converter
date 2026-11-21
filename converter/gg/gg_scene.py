#!/usr/bin/env python3
"""The backgrounds behind the Game Gear text (docs/gg.md).

Every background the route shows is reduced to the 160x144 screen and fitted to
two palettes (gg_picture.fit). Slots 13-15 of both palettes belong to the text
(the selected choice, the shadow, the text), so a picture has 13 colors a
palette. A picture record holds its CRAM, the 5-bit levels its fades start from
and its 360 cells (tile index | palette << 15); the tiles of all pictures share
one pool, tile 0 blank.

commands() gives every 'bg' and 'bg_out' token (route_text) what the runtime
needs: the picture, the largest 5-bit component of the source palette (the range
of the source's fades, as the Mega Drive's source_fade_max) and the frames the
source takes to load the picture (data/config/background-transition-timing.json).
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import gg_picture as picture  # noqa: E402
import gg_profile  # noqa: E402
import gg_video as video  # noqa: E402
import route_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SLOT_SELECTED, SLOT_SHADOW, SLOT_TEXT = 13, 14, 15
TEXT_COLORS = {SLOT_SELECTED: (27, 15, 19), SLOT_SHADOW: (0, 0, 0), SLOT_TEXT: (31, 31, 31)}   # 5-bit SFC
CELLS = 360
RECORD = 896                    # CRAM 64, fade levels 96, cells 720, padding
PER_BANK = 0x4000 // RECORD
TILES_PER_BANK = 0x4000 // 32


def text_cram():
    """4-bit RGB of the text's slots."""
    return {s: tuple(int(v) for v in video.quantize(np.array(c))) for s, c in TEXT_COLORS.items()}


def resources(source):
    manifest = json.loads((source / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    return {r['gfx_id']: r for r in manifest['resources']}


def source_image(source, resource):
    from PIL import Image
    primary = next(v for v in resource['variants'] if v['role'] == 'primary')
    return Image.open(source / primary['output'][0])


def fade_maximum(rom, resource):
    """The largest 5-bit component of the background's source palette."""
    offset = int(resource['palette_pointer']['file_offset'].replace('$', ''), 16)
    count = resource['palette']['color_count']
    colors = [int.from_bytes(rom[offset + 1 + 2 * i:offset + 3 + 2 * i], 'little') for i in range(count)]
    return max(c >> shift & 31 for c in colors for shift in (0, 5, 10))


def pictures(tokens):
    """Source background numbers in the order the route first shows them."""
    order = []
    for token in tokens:
        if token[0] == 'bg' and token[1] not in order:
            order.append(token[1])
    return order


def commands(tokens, source, rom):
    """Per 'bg' / 'bg_out' token in order: dict(picture, maximum, load) / dict(maximum)."""
    timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    found = resources(source)
    order = pictures(tokens)
    out, current = [], None
    for token in tokens:
        if token[0] == 'bg':
            current = token[1]
            load = timing['commands'].get(token[4], timing['backgrounds'].get(str(current), 14))
            out.append(dict(picture=order.index(current), maximum=fade_maximum(rom, found[current]), load=load))
        elif token[0] == 'bg_out':
            # After a fade-in the source's palette is one level below its largest component.
            maximum = fade_maximum(rom, found[current]) - 1 if current is not None else 0
            out.append(dict(maximum=max(maximum, 0)))
    return out


def fit(image, maximum):
    """One picture: (CRAM words (32), fade levels (32, 3), slots (144, 160), cell palettes (18, 20))."""
    words, ((slots, palette),) = picture.fit([picture.shrink(image)], reserved=text_cram(), smoothness=2.0)
    cram = words[0] + words[1]
    levels = np.array([[gg_profile.FIVE_BIT[w >> shift & 15] for shift in (0, 4, 8)] for w in cram])
    return cram, np.minimum(levels, maximum), slots, palette


def pack(fitted):
    """Records and the tile pool of fitted pictures [(cram, levels, slots, palette)]."""
    pool = {video.BLANK: 0}
    records = bytearray()
    for cram, levels, slots, palette in fitted:
        tiles = video.ring_tiles(slots)
        cells = []
        for row in range(video.HEIGHT // 8):
            for column in range(video.WIDTH // 8):
                index = pool.setdefault(tiles[row, column].tobytes(), len(pool))
                cells.append(index | int(palette[row, column]) << 15)
        record = b''.join(int(w).to_bytes(2, 'little') for w in cram)
        record += bytes(int(v) for v in levels.reshape(-1))
        record += b''.join(c.to_bytes(2, 'little') for c in cells)
        records += record + bytes(RECORD - len(record))
        if len(records) % 0x4000 == PER_BANK * RECORD:      # the next record starts a bank
            records += bytes(-len(records) % 0x4000)
    if len(pool) > 0x7FFF:
        raise ValueError('The picture tiles exceed the 15-bit cell index')
    return bytes(records), b''.join(pool), len(pool)


def expected(cram, slots, palette):
    """The picture as the Game Gear shows it with a CRAM (32 words): (144, 160, 3) 8-bit RGB."""
    return picture.render([list(cram[:16]), list(cram[16:])], slots, palette)


def build(source, output, rom, tokens=None):
    tokens = route_text.load(source, ROOT) if tokens is None else tokens
    found = resources(source)
    order = pictures(tokens)
    fitted = [fit(source_image(source, found[n]), fade_maximum(rom, found[n])) for n in order]
    records, tiles, count = pack(fitted)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'scene.bin').write_bytes(records)
    (output / 'tiles.bin').write_bytes(tiles)
    np.savez_compressed(output / 'pictures.npz', **{f'slots_{k}': f[2] for k, f in enumerate(fitted)},
                        **{f'palette_{k}': f[3] for k, f in enumerate(fitted)},
                        **{f'cram_{k}': np.array(f[0]) for k, f in enumerate(fitted)})
    report = dict(format='kamaitachi-gg-scene', version=1, pictures=order, tiles=count, tile_bytes=len(tiles),
                  scene_bytes=len(records), record=RECORD, per_bank=PER_BANK)
    (output / 'scene.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def defines(report):
    """layout.h values for text.c."""
    timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    colors = text_cram()
    words = [int(video.color_word(colors[s])) for s in (SLOT_SELECTED, SLOT_SHADOW, SLOT_TEXT)]
    text = ','.join(f'{w & 0xFF},{w >> 8}' for w in words)
    columns = video.WIDTH // 8
    rows = '{' + ','.join(str(cell // columns) for cell in range(CELLS)) + '}'
    # Name table entries of the window: 32 a row from $3800, the window at row 3, column 6.
    names = '{' + ','.join(str(0x3800 + ((3 + cell // columns) * 32 + 6 + cell % columns) * 2) for cell in range(CELLS)) + '}'
    return dict(SCENE_RECORD=report['record'], SCENE_PER_BANK=report['per_bank'], SCENE_CELL_ROWS=rows,
                SCENE_NT_ADDRESSES=names,
                SCENE_FADE_OUT_DELAY=timing['fade_out_frames'],
                SCENE_NEAREST='{' + ','.join(str(int(v)) for v in video.NEAREST) + '}', SCENE_TEXT_CRAM='{' + text + '}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, (args.source / 'original.smc').read_bytes()), indent=2))
