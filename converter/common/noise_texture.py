"""$1D: draw the source's mirrored trails and keep their colour numbers for palette cycling."""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'md'))
import red_noise  # noqa: E402

SIZE = 128                              # the bitmap's side
WALKERS = 8
SHOWN_AFTER = 512                       # steps the source runs before it shows
STEPS = SHOWN_AFTER + 240               # the still texture: about 4 s of the walk on (the source's grows on)
TRAIL_COLOURS = red_noise.RAMP_COLORS   # the source's 2-15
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


def screen(rom, bitmap, top=0, height=224):
    """The source's colour numbers over the visible rows (height, 256): the bitmap through the tilemap (tile,
    h-flip bit 14, v-flip bit 15), from the source's line top."""
    tilemap = red_noise.extract(rom)['tilemap']
    out = np.zeros((height, 256), dtype=np.uint8)
    for row in range(height):
        sy = row + top
        for sx in range(256):
            word = tilemap[(sy >> 3) * 32 + (sx >> 3)]
            tile = word & 0x3FF
            px, py = sx & 7, sy & 7
            if word >> 14 & 1:
                px = 7 - px
            if word >> 15 & 1:
                py = 7 - py
            out[row, sx] = bitmap[(tile >> 4) * 8 + py, (tile & 15) * 8 + px]
    return out


def five(color):
    """A BGR15 colour as (r, g, b) 5-bit levels."""
    return (color & 31, color >> 5 & 31, color >> 10 & 31)


def colours(rom):
    """The ground, then the 14 colours of the ramp, as 5-bit levels."""
    data = red_noise.extract(rom)
    return [five(data['ground'])] + [five(c) for c in data['ramp']]
