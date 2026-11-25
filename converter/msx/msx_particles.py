#!/usr/bin/env python3
"""The snow the guest room's curtains ($103A $30) blow in through the window: sprites (docs/msx.md).

The source moves 88 particles ($03:D5C4, $03:D84A; the Mega Drive's main.c and runtime.md): each starts
at a random spot of the window's 64 x 48 pixels that the spawn masks ($03:D64A, 48 rows of 4 words) leave
free, with a tile picked by the frame count ($03:D636), and every frame adds to its position (y << 8 | x)
the next word of a motion list ($03:E73A: 8 lists, each ending in $8000; at its end a random list) plus
$00FF, so it drifts down and to the left. Past the right edge, the bed's edge (x < $40 and y + x / 2 >=
$C0) or y >= $E0, and by chance from y >= $C0, it starts again.

The MSX moves PARTICLES of them by the same rules as 8 x 8 sprites (MSX2: 32 sprites, 8 a line) in the
picture's last entry, which the room's fit keeps for the snow's colour (msx_snow.SNOW_COLOR), so they fade
with the picture. The source adds its particles' grays to the screen and draws the right curtain again in
front of them: here they are one light colour, in front of everything.

particles.bin: the 8 tiles' patterns (8 bytes each: the tile's lit pixels, bit 7 the left), the 192 spawn
mask words, the 8 lists' starts (word offsets into the words that follow) and the lists' words.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/gg')]
import gg_scene  # noqa: E402

PARTICLES = 32
TILES = 8
MASKS = 192
LISTS = 8
END = 0x8000


def pattern(pixels, attribute):
    """An 8 x 8 tile's lit pixels as 8 bytes (bit 7 the left), flipped as its attribute says."""
    rows = [[bool(v) for v in row] for row in pixels]
    if attribute & 0x40:
        rows = [row[::-1] for row in rows]
    if attribute & 0x80:
        rows = rows[::-1]
    return bytes(sum(0x80 >> x for x, lit in enumerate(row) if lit) for row in rows)


def build(source, rom):
    """particles.bin."""
    effect = gg_scene.curtain_effect(source)
    data, info = effect.load(rom), effect.snow(rom)
    if len(info['tiles']) != TILES or len(info['masks']) != MASKS or len(info['motion']) != LISTS:
        raise ValueError('Unexpected curtain snow tables')
    out = bytearray()
    for entry in info['tiles']:
        out += pattern(effect.particle_tile(data, entry & 0xFF), entry >> 8)
    for word in info['masks']:
        out += word.to_bytes(2, 'little')
    starts, words = [], []
    for motion in info['motion']:
        starts.append(len(words))
        words += motion + [END]
    for start in starts:
        out += start.to_bytes(2, 'little')
    for word in words:
        out += word.to_bytes(2, 'little')
    return bytes(out)


def defines():
    return dict(PARTICLES=PARTICLES, PARTICLE_MASKS_AT=TILES * 8, PARTICLE_STARTS_AT=TILES * 8 + 2 * MASKS,
                PARTICLE_WORDS_AT=TILES * 8 + 2 * MASKS + 2 * LISTS)
