#!/usr/bin/env python3
"""The MSX's snow ($103A $08 the pension, $09 the forest; $00 stops it): sprites (docs/msx.md).

Nothing here comes from the ROM: like the Mega Drive's and the Game Gear's, the snow is made by a
procedure. The MSX2 shows 32 sprites, 8 on a line; magnified 16x16 sprites are 32x32 pixels and each
holds a cluster of flakes (2x2 pixels), so about 220 flakes cover the screen (the source moves 128,
  many of them 3x3 or larger).

- The sprites start 8 lines apart (at most 5 on a line) and all fall and drift with the scene's wind
  (a base the frame interrupt moves), so that stays; each sits at its own place from the base, swayed by
  a shared table of offsets (a few pixels) at its own phase.
- The wind (pixels a frame): the pension's the Mega Drive's and the Game Gear's measure of the source,
  (-1.5, +2); the forest's the source's own table (snow_wind: an entry every 32 frames, swinging from the
  right to the left and back), the near half of the sprites by the wind now (the source's big flakes) and
  the far half by the wind before (its fine grains, which turn 32 frames later; 2026-11-25, the user's wish
  for the snow to turn, "two kinds if it can"). Each half is 16 lines apart, at most 3 on a line, 6 together.
- The sprites are stored in a spread order: the near and the far one by one, each half in bit-reversed
  order, so the first n of them are spread over the screen (the staff roll takes sprites from the snow:
  dropping the last ones emptied a band, 2026-11-25).
- The flakes are drawn in picture entry SNOW_ENTRY, the snow's colour (5 bits 24, 24, 26), which a
  picture shown while it snows keeps for it, so the snow fades with the picture.

snow.bin (one bank): PATTERNS 16x16 patterns (32 bytes each), then per sprite (in the spread order) its x,
y, pattern | 0x80 for the far half, and phase, then SWAY signed pairs (x, y offsets in pixels), then per kind
its wind (x, y: signed 16-bit in 1/256 pixel a frame), then the forest's wind table (snow_wind.table: its
ENTRIES + 1 items as signed x, y pixels a frame).
"""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import snow_wind  # noqa: E402

SPRITES = 32
PATTERNS = 8
FLAKES = 7                              # a sprite's flakes
SWAY = 64                               # frames of the sway table
KINDS = (0x08, 0x09)
WIND = {0x08: (-1.5, 2.0), 0x09: (-5.3, 1.7)}
SNOW_ENTRY = 12
SNOW_COLOR = (24, 24, 26)               # 5-bit, the Game Gear's
SEED = 2026


def patterns(rng):
    """PATTERNS 16x16 patterns of FLAKES flakes (a pattern pixel, rarely two side by side)."""
    out = bytearray()
    for _ in range(PATTERNS):
        bits = np.zeros((16, 16), dtype=bool)
        for _ in range(FLAKES):
            x, y = rng.integers(0, 15, 2)
            bits[y, x] = True
            if rng.random() < 0.2:
                bits[y, x + 1] = True
        # MSX sprite pattern: the left 8 columns' 16 rows, then the right 8 columns' 16 rows
        left = np.packbits(bits[:, :8], axis=1).ravel()
        right = np.packbits(bits[:, 8:], axis=1).ravel()
        out += bytes(left) + bytes(right)
    return bytes(out)


def sway(rng):
    """SWAY steps of a slow wobble (an offset in pixels from the shared drift), each axis a sum of two
    sines; a sprite takes it from its own phase."""
    t = np.arange(SWAY) * 2 * np.pi / SWAY
    x = 4 * np.sin(t) + 1.5 * np.sin(3 * t + 1)
    y = 2 * np.sin(2 * t + 2) + 1 * np.sin(t + 0.5)
    return [(int(round(a)), int(round(b))) for a, b in zip(x, y)]


def order():
    """The sprites in the spread order: near and far by turns (even and odd sprites), each half in
    bit-reversed order of its 16."""
    flip = [int(f'{j:04b}'[::-1], 2) for j in range(SPRITES // 2)]
    return [2 * flip[j] + half for j in range(SPRITES // 2) for half in (0, 1)]


def build(rom=None):
    """snow.bin (rom: the source's, for the forest's wind table; without it the table is still)."""
    rng = np.random.default_rng(SEED)
    data = bytearray(patterns(rng))
    sprites = []
    for k in range(SPRITES):
        x = (k * 73 + int(rng.integers(0, 32))) % 256
        y = (k * 8) % 256
        sprites.append([x, y, 4 * (k % PATTERNS) | (k & 1) << 7, int(rng.integers(0, SWAY))])
    for k in order():
        data += bytes(sprites[k])
    for dx, dy in sway(rng):
        data += bytes([dx & 0xFF, dy & 0xFF])
    for kind in KINDS:
        wx, wy = (int(round(v * 256)) for v in WIND[kind])
        data += (wx & 0xFFFF).to_bytes(2, 'little') + (wy & 0xFFFF).to_bytes(2, 'little')
    winds = snow_wind.table(rom) if rom is not None else [(0, 0)] * (snow_wind.ENTRIES + 1)
    for dx, dy in winds:
        data += bytes([dx & 0xFF, dy & 0xFF])
    return bytes(data)


def defines():
    wind_at = PATTERNS * 32 + 4 * SPRITES + 2 * SWAY
    return dict(SNOW_SPRITES=SPRITES, SNOW_PATTERN_BYTES=PATTERNS * 32, SNOW_INIT=PATTERNS * 32,
                SNOW_SWAY_AT=PATTERNS * 32 + 4 * SPRITES, SNOW_SWAY=SWAY, SNOW_WIND_AT=wind_at,
                SNOW_TABLE_AT=wind_at + 4 * len(KINDS), SNOW_ENTRIES=snow_wind.ENTRIES, SNOW_STEP=snow_wind.STEP)
