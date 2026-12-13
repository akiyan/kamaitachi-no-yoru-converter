#!/usr/bin/env python3
"""Picture effect $1D on the MSX2: the source's red and black texture with its colours turning (docs/msx.md).

The source ($03:98DA, converter/md/red_noise.py) lets eight walkers draw trails into a 128x128 bitmap that
its tilemap ($5F:C292) mirrors four ways around the middle of the screen. A trail takes the colours 2-15
in turn, one a step; colour 1 is the ground ($03:9E0F). Every 8 frames the 14 colours of its ramp
($03:9E11) move one place on through palette entries 2-15, which makes the texture shimmer. It runs 512
steps before anything shows, then brightens the screen over 44 frames, the loaded figures dark shapes on it.

The MSX2 draws the texture here, by the same walk (with a seeded random: the source's differs at every
run too), and keeps its colour numbers: the ground is entry GROUND, the trails go to entries
FIRST..FIRST+SLOTS-1 (the picture's 13 entries less entry 0 and the ground: 11 of the source's 14, each
trail colour to the entry of its place along the ramp) and the figures to the text's black (14). The
runtime (scene.c, NOISE_RECORD) knows the picture by its record, brightens it as the source does and
writes the ramp into those entries every 8 frames (NOISE_COLORS, NOISE_OFFSETS). Until 2026-12-13 it was
a still picture of a random noise in the screen's colours, faded in (the user: "赤黒パレットアニメをMSXでもやりたい").
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/md'), str(ROOT / 'converter/common')]
import msx_picture  # noqa: E402
import red_noise  # noqa: E402

SIZE = 128                              # the bitmap's side
WALKERS = 8
SHOWN_AFTER = 512                       # steps the source runs before it shows
STEPS = SHOWN_AFTER + 240               # the still texture: about 4 s of the walk on (the source's grows on)
GROUND, FIRST = 1, 2                    # the entries of the ground and of the first trail colour
SLOTS = msx_picture.PICTURE_COLORS - FIRST
TRAIL_COLOURS = 14                      # the source's 2-15
SHAPES = msx_picture.TEXT_SHADOW        # the figures: the text's black, which never fades
DX = (1, 1, 0, -1, -1, -1, 0, 1)
DY = (0, 1, 1, 1, 0, -1, -1, -1)
DELAY = 121                             # frames from the input to the first brightness step (the source's 119-140,
                                        # measured for the Mega Drive's port_route.NOISE_DELAY)
BRIGHTEN = 44                           # frames over which the source brightens the screen


def walk(steps=STEPS, seed=0x1D):
    """The bitmap (128, 128) of the source's colour numbers (1 the ground, 2-15 the trails) after `steps`
    steps: every step each walker moves on in its direction and, half the time, turns one eighth either
    way; it plots its place and the place mirrored on the diagonal; the colour goes 2..15 and round."""
    rng = np.random.default_rng(seed)
    bitmap = np.ones((SIZE, SIZE), dtype=np.uint8)
    x, y, d = [7] * WALKERS, [7] * WALKERS, [1] * WALKERS
    colour = 2
    for _ in range(steps):
        turns = rng.integers(0, 4, WALKERS)          # bit 1 clear: turn; bit 0: which way
        for w in range(WALKERS):
            k = d[w] & 7
            x[w], y[w] = (x[w] + DX[k]) & 0xFF, (y[w] + DY[k]) & 0xFF
            if not turns[w] & 2:
                d[w] += 1 if turns[w] & 1 else -1
            bitmap[y[w] % SIZE, x[w] % SIZE] = colour
            bitmap[x[w] % SIZE, y[w] % SIZE] = colour
        colour = 2 if colour == 15 else colour + 1
    return bitmap


def screen(rom, bitmap):
    """The source's colour numbers over the MSX rows (212, 256): the bitmap through the tilemap (tile,
    h-flip bit 14, v-flip bit 15), from the source's line CROP_TOP."""
    tilemap = red_noise.extract(rom)['tilemap']
    out = np.zeros((msx_picture.HEIGHT, msx_picture.WIDTH), dtype=np.uint8)
    for row in range(msx_picture.HEIGHT):
        sy = row + msx_picture.CROP_TOP
        for sx in range(msx_picture.WIDTH):
            word = tilemap[(sy >> 3) * 32 + (sx >> 3)]
            tile = word & 0x3FF
            px, py = sx & 7, sy & 7
            if word >> 14 & 1:
                px = 7 - px
            if word >> 15 & 1:
                py = 7 - py
            out[row, sx] = bitmap[(tile >> 4) * 8 + py, (tile & 15) * 8 + px]
    return out


def place(colour):
    """The entry of a source trail colour (2-15): its place along the ramp, over the SLOTS entries."""
    return FIRST + round((colour - 2) * (SLOTS - 1) / (TRAIL_COLOURS - 1))


def offsets():
    """Per trail entry (FIRST..), its place in the ramp at phase 0 (the source's entry k shows ramp
    colour (phase + k - 2) % 14)."""
    return [round(k * (TRAIL_COLOURS - 1) / (SLOTS - 1)) for k in range(SLOTS)]


def indices(rom, steps=STEPS):
    """The picture's entries (212, 256): GROUND and the trail entries."""
    numbers = screen(rom, walk(steps))
    table = np.array([0, GROUND] + [place(c) for c in range(2, 16)], dtype=np.uint8)
    return table[numbers]


def with_figures(base, covered):
    """The texture with the figures' pixels the text's black."""
    out = base.copy()
    out[covered] = SHAPES
    return out


def five(color):
    """A BGR15 colour as (r, g, b) 5-bit levels."""
    return (color & 31, color >> 5 & 31, color >> 10 & 31)


def colours(rom):
    """The ground, then the 14 colours of the ramp, as 5-bit levels."""
    data = red_noise.extract(rom)
    return [five(data['ground'])] + [five(c) for c in data['ramp']]


def entries(rom):
    """The picture's 13 entries at phase 0 as 3-bit levels (its record's, for the model and a resume)."""
    table = colours(rom)
    out = [(0, 0, 0), tuple(msx_picture.level(v * 255 // 31) for v in table[0])]
    out += [tuple(msx_picture.level(v * 255 // 31) for v in table[1 + o]) for o in offsets()]
    return out


def defines(rom, record):
    """layout.h: the noise's record, its colours, its entries' places in the ramp, its timing."""
    table = colours(rom)
    return dict(NOISE_RECORD=record, NOISE_RAMP=len(table) - 1, NOISE_DELAY=DELAY, NOISE_BRIGHTEN=BRIGHTEN,
                NOISE_FIRST=FIRST, NOISE_SLOTS=SLOTS, NOISE_GROUND=GROUND,
                NOISE_COLORS='{' + ','.join('{%d,%d,%d}' % c for c in table) + '}',
                NOISE_OFFSETS='{' + ','.join(map(str, offsets())) + '}')
