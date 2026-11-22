#!/usr/bin/env python3
"""The Game Gear's snow ($08 the pension, $09 the forest): sprite patterns and baked sprite tables.

Nothing here comes from the ROM: like the Mega Drive's, the snow is made by a
procedure. The Game Gear has one background layer and 8 sprites a line, so (the
user's choice of 2026-11-22) each of the 64 sprites is 8x16 and holds a cluster
of specks, and their motion is baked into tables that the runtime only copies to
the VDP's sprite table ($3F00), one record a frame:

- All sprites of a scene fall by the same amount, in gusts, so the rows they
  start in (at most 8 sprites on a line) hold for the whole loop. Sideways they
  share the wind too, so they stay spread out; each sprite wanders a few pixels.
- A loop of FRAMES frames moves by whole wraps, so it repeats without a step.

snow.bin: the pension's records and the forest's (RECORD bytes each: 64 Y, then
64 pairs of X and pattern; PER_BANK to a bank, BANKS banks a scene), then in one
bank the pension's patterns and the forest's (TILES tiles each, for VRAM tiles
TILE.., sprite patterns from $2000, in slot 12 of palette 1).
"""
import json

import numpy as np

import gg_scene

BANK = 0x4000
SPRITES, SPRITE_HEIGHT, LINE_LIMIT = 64, 16, 8
RECORD = 3 * SPRITES
PER_BANK, BANKS = 84, 8
FRAMES = PER_BANK * BANKS               # about 11 seconds
TILE, TILES = 406, 36                   # VRAM tiles 406-441: 18 pairs (8x16 sprites use even patterns)
KINDS = (0x08, 0x09)
WIDTH, HEIGHT = 168, 160                # the wraps: the window and a sprite past it
WINDOW_X, WINDOW_Y = 48, 24             # VDP coordinates of the window

DOT = ((0, 0),)
CROSS = ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))
# The wind (pixels a frame; on the source, 256 pixels wide, about -1, 2 in the pension and -5, 1.3 in
# the forest), the specks of a cluster and the shapes they are drawn from.
SCENES = {0x08: dict(wind=(-1.4, 2.8), specks=4, shapes=(DOT,) * 5 + (((0, 0), (1, -1)),) * 2 + (CROSS,)),
          0x09: dict(wind=(-5.3, 1.7), specks=5,
                     shapes=(DOT,) * 5 + (((0, 0), (1, 0)),) * 2 + (((0, 0), (1, 0), (2, -1)),))}


def apart(a, size):
    """The distance between positions on a ring."""
    return np.minimum(abs(a) % size, size - abs(a) % size)


def cluster(rng, scene):
    """One sprite's pixels (16, 8): specks spread over it, each in one of the scene's shapes."""
    pixels, used = np.zeros((SPRITE_HEIGHT, 8), dtype=bool), []
    for _ in range(scene['specks']):
        tries = [(int(rng.integers(0, 8)), int(rng.integers(0, SPRITE_HEIGHT))) for _ in range(5)]
        x, y = max(tries, key=lambda p: min([(p[0] - u) ** 2 + (p[1] - v) ** 2 for u, v in used] or [0]))
        used.append((x, y))
        for dx, dy in scene['shapes'][int(rng.integers(0, len(scene['shapes'])))]:
            if 0 <= x + dx < 8 and 0 <= y + dy < SPRITE_HEIGHT:
                pixels[y + dy, x + dx] = True
    return pixels


def clusters(kind):
    """The scene's sprites' pixels (TILES / 2, 16, 8)."""
    rng = np.random.default_rng(1000 + kind)
    return np.stack([cluster(rng, SCENES[kind]) for _ in range(TILES // 2)])


def patterns(kind):
    """TILES tiles of 4 planes in the snow's slot: two, upper and lower, for each cluster."""
    out = bytearray()
    for pixels in clusters(kind):
        for bits in np.packbits(pixels, axis=1)[:, 0]:
            out += bytes(int(bits) if gg_scene.SLOT_SNOW >> plane & 1 else 0 for plane in range(4))
    return bytes(out)


def gusts(rng):
    """How far the loop is at each frame, from 0 toward 1, faster and slower in gusts."""
    t = np.arange(FRAMES) / FRAMES
    speed = (1 + .28 * np.sin(2 * np.pi * (2 * t + rng.random()))
             + .15 * np.sin(2 * np.pi * (5 * t + rng.random())))
    far = np.cumsum(speed)
    return (far - far[0]) / (far[-1] - far[0] + np.diff(far).mean())


def rows(rng):
    """The sprites' first Y on the ring: at most LINE_LIMIT on any line."""
    for _ in range(20000):
        y = (np.arange(SPRITES) * HEIGHT / SPRITES + rng.uniform(-2.2, 2.2, SPRITES)).round().astype(int) % HEIGHT
        lines = ((y[:, None] + np.arange(SPRITE_HEIGHT)) % HEIGHT).ravel()
        if np.bincount(lines, minlength=HEIGHT).max() <= LINE_LIMIT:
            return y
    raise ValueError('The snow does not fit 8 sprites a line')


def motion(kind):
    """VDP X and Y (the line a sprite starts on) as (FRAMES, SPRITES), and each sprite's pattern."""
    rng = np.random.default_rng(2 + kind)
    across, down = (size * round(speed * FRAMES / size)
                    for speed, size in zip(SCENES[kind]['wind'], (WIDTH, HEIGHT)))
    progress = gusts(rng)[:, None]
    y0 = rows(rng)
    x0 = np.zeros(SPRITES)
    for k in range(1, SPRITES):
        # Of 60 tries the one farthest from the sprites placed before.
        tries = rng.uniform(0, WIDTH, 60)
        near = apart(y0[:k] - y0[k], HEIGHT) ** 2
        x0[k] = max(tries, key=lambda x: (apart(x0[:k] - x, WIDTH) ** 2 + near).min())
    t = np.arange(FRAMES) / FRAMES
    wander = np.stack([rng.uniform(2, 6) * np.sin(2 * np.pi * (int(rng.integers(3, 9)) * t + rng.random()))
                       for _ in range(SPRITES)], axis=1)
    x = (x0 + across * progress + wander).round().astype(int) % WIDTH + WINDOW_X - 8
    y = (y0 + down * progress).round().astype(int) % HEIGHT + WINDOW_Y - SPRITE_HEIGHT
    tile = TILE - 256 + 2 * rng.integers(0, TILES // 2, SPRITES)
    return x, y, tile


def records(kind):
    """The scene's BANKS banks of sprite tables."""
    x, y, tile = motion(kind)
    out = bytearray()
    for frame in range(FRAMES):
        pairs = np.stack([x[frame], tile], axis=1)
        out += (y[frame] - 1).astype(np.uint8).tobytes() + pairs.astype(np.uint8).tobytes()
        if frame % PER_BANK == PER_BANK - 1:
            out += bytes(-len(out) % BANK)
    return bytes(out)


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    data = b''.join([records(kind) for kind in KINDS] + [patterns(kind) for kind in KINDS])
    (output / 'snow.bin').write_bytes(data)
    report = dict(format='kamaitachi-gg-snow', version=1, kinds=list(KINDS), sprites=SPRITES,
                  sprite_height=SPRITE_HEIGHT, record=RECORD, per_bank=PER_BANK, banks=BANKS, frames=FRAMES,
                  tile=TILE, tiles=TILES, slot=gg_scene.SLOT_SNOW, bytes=len(data))
    (output / 'snow.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def defines(report):
    """layout.h values for text.c."""
    return dict(SNOW_TILE=report['tile'], SNOW_TILES=report['tiles'], SNOW_PER_BANK=report['per_bank'],
                SNOW_BANKS=report['banks'])


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.output), indent=2))
