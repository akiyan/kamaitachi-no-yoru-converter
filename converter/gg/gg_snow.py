#!/usr/bin/env python3
"""The Game Gear's snow ($08 the pension, $09 the forest): sprite patterns, sprite tables and the forest's wind.

The specks are made by a procedure, like the Mega Drive's; only the forest's wind
comes from the ROM. The Game Gear has one background layer and 8 sprites a line,
so (the user's choice of 2026-11-22) each of the 64 sprites is 8x16 and holds a
cluster of specks:

- The pension: their motion is baked into tables that the frame interrupt only
  copies to the VDP's sprite table ($3F00), one record a frame. All sprites fall
  by the same amount, in gusts, so the rows they start in (at most 8 sprites on a
  line) hold for the whole loop; sideways they share the wind too, and each
  wanders a few pixels. A loop of FRAMES frames moves by whole wraps.
- The forest (2026-11-25, the user: the snow turning with the wind): the source's
  wind from its table (common/snow_wind.py: $03:DEB2 reads it every 32 frames of
  the snow, $1CE8 for the big flakes and the word before it, $1CEA, for the fine
  snow, which so turns 32 frames later). Two layers of LAYER sprites, the near (big
  clusters) on the wind and the far (single specks) on the word before; each
  layer has at most LAYER_LIMIT sprites on a line, so they may slide past each
  other. The frame interrupt adds each layer's offset (draw.s snow_forest) to
  their places: Y from y0, X and pattern from a record of FOREST_FRAMES frames of
  each sprite's wander.

snow.bin: the pension's records (RECORD bytes each: 64 Y, then 64 pairs of X and
pattern; PER_BANK to a bank, BANKS banks); the forest's first bank (WIND_ENTRIES
pairs of the wind's steps on the rings (X mod WIDTH, Y mod HEIGHT), then y0 at
Y0_AT, 64 bytes) and FOREST_BANKS banks of its records (FOREST_RECORD bytes: 64
pairs of X on the ring and pattern; FOREST_PER_BANK to a bank); then in one bank
the pension's patterns and the forest's (TILES tiles each, for VRAM tiles TILE..,
sprite patterns from $2000, in slot 12 of palette 1).
"""
import json

import numpy as np

import gg_scene
import snow_wind

BANK = 0x4000
SPRITES, SPRITE_HEIGHT, LINE_LIMIT = 64, 16, 8
RECORD = 3 * SPRITES
PER_BANK, BANKS = 84, 8
FRAMES = PER_BANK * BANKS               # about 11 seconds
TILE, TILES = 406, 36                   # VRAM tiles 406-441: 18 pairs (8x16 sprites use even patterns)
KINDS = (0x08, 0x09)
FOREST_KIND = 0x09
WIDTH, HEIGHT = 168, 160                # the wraps: the window and a sprite past it
WINDOW_X, WINDOW_Y = 48, 24             # VDP coordinates of the window

# The forest: two layers of LAYER sprites (the near first), LAYER_LIMIT a line each; the wander's loop.
LAYER, LAYER_LIMIT = 32, 4
FOREST_FRAMES = 256
FOREST_RECORD = 2 * SPRITES
FOREST_PER_BANK = BANK // FOREST_RECORD
FOREST_BANKS = FOREST_FRAMES // FOREST_PER_BANK
WIND_ENTRIES = snow_wind.ENTRIES + 1    # snow_wind.table(): the wind before entry k is item k, the wind now k + 1
Y0_AT = 2 * WIND_ENTRIES
NEAR_CLUSTERS = TILES // 4              # of the forest's 18 clusters, the near layer's; the far's the rest

DOT = ((0, 0),)
CROSS = ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))
# The wind (pixels a frame; on the source, 256 pixels wide, about -1, 2 in the pension and -5, 1.3 in
# the forest), the specks of a cluster and the shapes they are drawn from.
SCENES = {0x08: dict(wind=(-1.4, 2.8), specks=4, shapes=(DOT,) * 5 + (((0, 0), (1, -1)),) * 2 + (CROSS,)),
          0x09: dict(wind=(-5.3, 1.7), specks=5,
                     shapes=(DOT,) * 5 + (((0, 0), (1, 0)),) * 2 + (((0, 0), (1, 0), (2, -1)),))}
FAR = dict(specks=6, shapes=(DOT,))     # the forest's fine snow: single specks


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
    """The scene's sprites' pixels (TILES / 2, 16, 8); the forest's near layer's NEAR_CLUSTERS first."""
    rng = np.random.default_rng(1000 + kind)
    if kind == 0x09:
        return np.stack([cluster(rng, SCENES[kind]) for _ in range(NEAR_CLUSTERS)]
                        + [cluster(rng, FAR) for _ in range(TILES // 2 - NEAR_CLUSTERS)])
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


def rows(rng, count=SPRITES, limit=LINE_LIMIT):
    """`count` sprites' first Y on the ring: at most `limit` on any line."""
    for _ in range(20000):
        y = (np.arange(count) * HEIGHT / count + rng.uniform(-2.2, 2.2, count)).round().astype(int) % HEIGHT
        lines = ((y[:, None] + np.arange(SPRITE_HEIGHT)) % HEIGHT).ravel()
        if np.bincount(lines, minlength=HEIGHT).max() <= limit:
            return y
    raise ValueError(f'The snow does not fit {limit} sprites a line')


def spread(rng, y0):
    """X on the ring for sprites at y0: each of 60 tries the farthest from the sprites placed before."""
    x0 = np.zeros(len(y0))
    for k in range(1, len(y0)):
        tries = rng.uniform(0, WIDTH, 60)
        near = apart(y0[:k] - y0[k], HEIGHT) ** 2
        x0[k] = max(tries, key=lambda x: (apart(x0[:k] - x, WIDTH) ** 2 + near).min())
    return x0


def motion(kind):
    """VDP X and Y (the line a sprite starts on) as (FRAMES, SPRITES), and each sprite's pattern."""
    rng = np.random.default_rng(2 + kind)
    across, down = (size * round(speed * FRAMES / size)
                    for speed, size in zip(SCENES[kind]['wind'], (WIDTH, HEIGHT)))
    progress = gusts(rng)[:, None]
    y0 = rows(rng)
    x0 = spread(rng, y0)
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


def forest():
    """The forest's layers: y0 (SPRITES; the near layer's LAYER first) and, per frame of FOREST_FRAMES, X on
    the ring with the sprite's wander (FOREST_FRAMES, SPRITES), and each sprite's pattern."""
    rng = np.random.default_rng(3009)
    y0, x0 = [], []
    for _ in range(SPRITES // LAYER):
        y = rows(rng, LAYER, LAYER_LIMIT)
        y0.append(y)
        x0.append(spread(rng, y))
    y0, x0 = np.concatenate(y0), np.concatenate(x0)
    t = np.arange(FOREST_FRAMES)[:, None] / FOREST_FRAMES
    amplitude = rng.uniform(2, 5, SPRITES)
    cycles = rng.integers(2, 6, SPRITES)
    phase = rng.random(SPRITES)
    x = (x0 + amplitude * np.sin(2 * np.pi * (cycles * t + phase))).round().astype(int) % WIDTH
    cluster = np.concatenate([rng.integers(0, NEAR_CLUSTERS, LAYER),
                              rng.integers(NEAR_CLUSTERS, TILES // 2, SPRITES - LAYER)])
    return y0, x, TILE - 256 + 2 * cluster


def forest_banks(wind):
    """The forest's first bank (the wind's steps on the rings and y0) and its FOREST_BANKS banks of records."""
    y0, x, tile = forest()
    head = bytearray()
    for dx, dy in wind:
        head += bytes((dx % WIDTH, dy % HEIGHT))
    head += y0.astype(np.uint8).tobytes()
    out = bytes(head) + bytes(BANK - len(head))
    for frame in range(FOREST_FRAMES):
        out += np.stack([x[frame], tile], axis=1).astype(np.uint8).tobytes()
    return out


def build(output, wind):
    """wind: snow_wind.table() of the ROM."""
    if len(wind) != WIND_ENTRIES:
        raise ValueError('The forest\'s wind needs WIND_ENTRIES steps')
    output.mkdir(parents=True, exist_ok=True)
    data = b''.join([records(0x08), forest_banks(wind)] + [patterns(kind) for kind in KINDS])
    (output / 'snow.bin').write_bytes(data)
    report = dict(format='kamaitachi-gg-snow', version=2, kinds=list(KINDS), sprites=SPRITES,
                  sprite_height=SPRITE_HEIGHT, record=RECORD, per_bank=PER_BANK, banks=BANKS, frames=FRAMES,
                  forest=dict(bank=BANKS, banks=FOREST_BANKS, frames=FOREST_FRAMES, record=FOREST_RECORD,
                              per_bank=FOREST_PER_BANK, layer=LAYER, y0_at=Y0_AT, step=snow_wind.STEP,
                              ring=[WIDTH, HEIGHT]),
                  patterns=BANKS + 1 + FOREST_BANKS, tile=TILE, tiles=TILES, slot=gg_scene.SLOT_SNOW, bytes=len(data))
    (output / 'snow.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def defines(report):
    """layout.h values for text.c."""
    return dict(SNOW_TILE=report['tile'], SNOW_TILES=report['tiles'], SNOW_PER_BANK=report['per_bank'],
                SNOW_BANKS=report['banks'], SNOW_FOREST=report['forest']['bank'],
                SNOW_FOREST_BANKS=report['forest']['banks'], SNOW_PATTERNS=report['patterns'])


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path, help="the prepared source (its original.smc)")
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.output, snow_wind.table((args.source / 'original.smc').read_bytes())), indent=2))
