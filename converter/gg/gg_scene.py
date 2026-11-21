#!/usr/bin/env python3
"""The pictures behind the Game Gear text: backgrounds and figures (docs/gg.md).

scenes() replays the route's background and figure (silhouette) commands as the
source does and lists every state the screen goes through: a background and the
figures (and animation frames) shown over it. Each state is drawn at the
source's size, the figures subtracting their color from every 5-bit component of
the background (as the source's color math), reduced to the 160x144 screen and
fitted to two palettes (gg_picture.fit), all states of one background together so
that they share their palettes. Slots 13-15 of both palettes belong to the text
(the selected choice, the shadow, the text), so a picture has 13 colors a palette.

A state's record holds its CRAM, the 5-bit levels its fades start from and its
360 cells (tile index | palette << 15); the tiles of all states share one pool,
tile 0 blank. commands() gives every 'bg', 'bg_out' and 'figure' token
(route_text) what the runtime needs: the states it shows (and the frames each
animation frame stays), the largest 5-bit component of the source palette (the
range of the source's fades, as the Mega Drive's source_fade_max) and the frames
the source takes to load a background (data/config/background-transition-timing.json).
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


def figure_sets(source):
    manifest = json.loads((source / 'out/silhouettes/silhouette_manifest_oam_v000.json').read_text())
    return {s['control_input']: s for s in manifest['sets']}


def allocation_blocks(rom, number):
    """Graphics blocks (1-4) a figure needs: $02:82FA finds its base frame, $4B:B306 its allocation,
    rounded to 128-unit blocks ($02:8310, $01:8448), as the Mega Drive's build_route_silhouettes."""
    pointer = int.from_bytes(rom[0x258000 + number * 3:0x258003 + number * 3], 'little')
    offset = (pointer >> 16) * 0x8000 + (pointer & 0xFFFF) - 0x8000
    frame = int.from_bytes(rom[offset:offset + 2], 'little') & 0x1FFF
    owner = int.from_bytes(rom[0x25B306 + frame * 2:0x25B308 + frame * 2], 'little')
    size = int.from_bytes(rom[0x25C340 + owner * 2:0x25C342 + owner * 2], 'little')
    if not 1 <= size <= 1024:
        raise ValueError(f'Unexpected figure allocation: {number}: {size}')
    return min(4, (size + 127) // 128)


def scenes(tokens, animations, blocks):
    """Replay the background and figure commands as the source does (and the Mega Drive's port_route):
    a load needs a free run of the 4 graphics blocks and does nothing when the figure is loaded already;
    a figure loaded while the screen is black shows with the next background; an animated figure steps
    through its frames once. animations: {figure: [(frame, frames shown)]}; blocks: {figure: blocks}.

    Returns the states [(background, ((figure, frame), ...))] in order of first use and, per 'bg' and
    'figure' token, the states it shows: [(state, frames to stay before the next command)]."""
    states, out = [], []
    slots, active, pending, black, background = [None] * 4, {}, [], False, None

    def state():
        key = (background, tuple(sorted(active.items())))
        if key not in states:
            states.append(key)
        return states.index(key)

    def animate(figure):
        steps = []
        for frame, frames in animations[figure]:
            active[figure] = frame
            steps.append((state(), frames if len(animations[figure]) > 1 else 0))
        return steps

    for token in tokens:
        kind = token[0]
        if kind == 'bg':
            background, active = token[1], {}
            if not pending:
                slots = [None] * 4
            for figure in pending:
                active[figure] = animations[figure][0][0]
            steps = [(state(), 0)]
            for figure in pending:
                if len(animations[figure]) > 1:
                    steps += animate(figure)
            pending, black = [], False
            out.append(steps)
        elif kind == 'bg_out':
            black, slots = True, [None] * 4
        elif kind == 'figure':
            figure, load, steps = token[1], token[2], []
            if background is None:
                pass
            elif load and figure not in slots:
                count = blocks[figure]
                start = next((s for s in range(5 - count) if all(v is None for v in slots[s:s + count])), None)
                if start is not None:
                    slots[start:start + count] = [figure] * count
                    if black:
                        if figure not in pending:
                            pending.append(figure)
                    else:
                        steps = animate(figure)
            elif not load:
                slots = [None if v == figure else v for v in slots]
                if figure in pending:
                    pending.remove(figure)
                if figure in active:
                    del active[figure]
                    steps = [(state(), 0)]
            out.append(steps)
    return states, out


def plan(tokens, source, rom):
    """(states, per 'bg' / 'bg_out' / 'figure' token: dict(steps, maximum, load) / dict(maximum) / dict(steps))."""
    timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    found = resources(source)
    sets = figure_sets(source)
    figures = {t[1] for t in tokens if t[0] == 'figure'}
    animations = {f: [(a['frame_id'], a['duration_frames']) for a in sets[f]['animation']] for f in figures}
    states, steps = scenes(tokens, animations, {f: allocation_blocks(rom, f) for f in figures})
    steps = iter(steps)
    out, current = [], None
    for token in tokens:
        if token[0] == 'bg':
            current = token[1]
            load = timing['commands'].get(token[4], timing['backgrounds'].get(str(current), 14))
            out.append(dict(steps=next(steps), maximum=fade_maximum(rom, found[current]), load=load))
        elif token[0] == 'bg_out':
            # After a fade-in the source's palette is one level below its largest component.
            maximum = fade_maximum(rom, found[current]) - 1 if current is not None else 0
            out.append(dict(maximum=max(maximum, 0)))
        elif token[0] == 'figure':
            out.append(dict(steps=next(steps)))
    return states, out


def commands(tokens, source, rom):
    return plan(tokens, source, rom)[1]


FIVE_OF_8BIT = np.zeros(256, dtype=np.int64)
FIVE_OF_8BIT[video.sfc_8bit(np.arange(32))] = np.arange(32)


def render(source, found, sets, state):
    """A state at the source's size: the background with its figures subtracted, 8-bit RGB (224, 256, 3)."""
    from PIL import Image
    background, figures = state
    five = FIVE_OF_8BIT[np.asarray(source_image(source, found[background]).convert('RGB'))[:224]]
    covered = np.zeros(five.shape[:2], dtype=bool)
    for figure, frame in figures:
        entry = next(f for f in sets[figure]['frames'] if f['frame_id'] == frame)
        mask = np.asarray(Image.open(source / entry['output']).convert('RGBA'))[:224, :, 3] > 0
        color = sets[figure]['silhouette_color_bgr15']
        new = mask & ~covered               # overlapping figures: the first one's color
        five[new] = np.maximum(five[new] - [color & 31, color >> 5 & 31, color >> 10 & 31], 0)
        covered |= mask
    return Image.fromarray(video.sfc_8bit(five).astype(np.uint8))


def fit(images, maximum, reference=0):
    """The states of one background, reduced (144, 160, 3): (CRAM words (32), fade levels (32, 3),
    [(slots (144, 160), cell palettes (18, 20))]). Cells a state shows as images[reference] does keep
    its tiles, so that they are shared."""
    words, fitted = picture.fit(images, reserved=text_cram(), smoothness=2.0)
    cram = words[0] + words[1]
    levels = np.array([[gg_profile.FIVE_BIT[w >> shift & 15] for shift in (0, 4, 8)] for w in cram])
    base_slots, base_palette = fitted[reference]
    base = picture.cells(images[reference])
    shared = []
    for image, (slots, palette) in zip(images, fitted):
        same = (picture.cells(image) == base).all(axis=(1, 2)).reshape(palette.shape)
        pixels = np.repeat(np.repeat(same, 8, 0), 8, 1)
        shared.append((np.where(pixels, base_slots, slots), np.where(same, base_palette, palette)))
    return cram, np.minimum(levels, maximum), shared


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
    sets = figure_sets(source)
    states, _ = plan(tokens, source, rom)
    fitted = [None] * len(states)
    for background in dict.fromkeys(b for b, _ in states):
        members = [k for k, (b, _) in enumerate(states) if b == background]
        # The cells the figures leave alone keep the tiles of the background alone (or of its first state).
        reference = next((i for i, k in enumerate(members) if not states[k][1]), 0)
        cram, levels, shown = fit([picture.shrink(render(source, found, sets, states[k])) for k in members],
                                  fade_maximum(rom, found[background]), reference)
        for k, (slots, palette) in zip(members, shown):
            fitted[k] = (cram, levels, slots, palette)
    records, tiles, count = pack(fitted)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'scene.bin').write_bytes(records)
    (output / 'tiles.bin').write_bytes(tiles)
    np.savez_compressed(output / 'pictures.npz', **{f'slots_{k}': f[2] for k, f in enumerate(fitted)},
                        **{f'palette_{k}': f[3] for k, f in enumerate(fitted)},
                        **{f'cram_{k}': np.array(f[0]) for k, f in enumerate(fitted)})
    report = dict(format='kamaitachi-gg-scene', version=2, states=[[b, [list(f) for f in figs]] for b, figs in states],
                  backgrounds=len({b for b, _ in states}), tiles=count, tile_bytes=len(tiles),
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
                SCENE_NEAREST='{' + ','.join(str(int(v)) for v in video.NEAREST) + '}', SCENE_TEXT_CRAM='{' + text + '}',
                SCENE_TEXT_LEVELS='{' + ','.join(str(v) for s in (SLOT_SELECTED, SLOT_SHADOW, SLOT_TEXT)
                                                 for v in TEXT_COLORS[s]) + '}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, (args.source / 'original.smc').read_bytes()), indent=2))
