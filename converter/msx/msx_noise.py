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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import msx_picture  # noqa: E402
from noise_texture import BRIGHTEN, DELAY, STEPS, TRAIL_COLOURS, colours, screen, walk  # noqa: E402

GROUND, FIRST = 1, 2                    # the entries of the ground and of the first trail colour
SLOTS = msx_picture.PICTURE_COLORS - FIRST
SHAPES = msx_picture.TEXT_SHADOW        # the figures: the text's black, which never fades


def place(colour):
    """The entry of a source trail colour (2-15): its place along the ramp, over the SLOTS entries."""
    return FIRST + round((colour - 2) * (SLOTS - 1) / (TRAIL_COLOURS - 1))


def offsets():
    """Per trail entry (FIRST..), its place in the ramp at phase 0 (the source's entry k shows ramp
    colour (phase + k - 2) % 14)."""
    return [round(k * (TRAIL_COLOURS - 1) / (SLOTS - 1)) for k in range(SLOTS)]


def indices(rom, steps=STEPS):
    """The picture's entries (212, 256): GROUND and the trail entries."""
    numbers = screen(rom, walk(steps), msx_picture.CROP_TOP, msx_picture.HEIGHT)
    table = np.array([0, GROUND] + [place(c) for c in range(2, 16)], dtype=np.uint8)
    return table[numbers]


def with_figures(base, covered):
    """The texture with the figures' pixels the text's black."""
    out = base.copy()
    out[covered] = SHAPES
    return out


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
