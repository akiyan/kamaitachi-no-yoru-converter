"""Picture effect $0E (converter/md/blood_fall.py): the tables of the runtime (main.c, PORT_BLOOD).

The MD keeps the blood's tiles in the picture's VRAM (TILE_USER_INDEX + tile) with palette 1. A pixel 0
(the source's backdrop, which turns red too) becomes colour 1, and the rest of plane B shows the solid
system tile of colour 1, so the black and the blood are one palette line.

The table (a mapper page, BANK_BLOOD; big-endian words):
  tile count, then the 14 tilemaps' offsets (words from the start), then the tiles (16 words each,
  4 bits per pixel, left pixel in the high nibble), then each tilemap: its rows, then PERIOD tile
  numbers per row.
The palettes of the 32 colour steps are in script.h (port_blood_colors, MD colours of palette 1).
"""
from noise_tables import md_level

PERIOD = 14
BACKDROP = 1                 # the MD colour of the source's pixel 0 and of the plane around the blood
FRAME_STEPS = (5, 3, 1, -1)  # the source's vertical offset in the four frames of each tilemap ($03:952D)
STRETCH_FIRST, STRETCH_LAST, STRETCH_FRAMES = 0x70, 0x20, 2      # $1C26 and the wait ($03:954B, $95A4)


def md_tile(snes):
    """32 bytes of an SNES 4bpp tile -> 16 big-endian words of MD pixels (pixel 0 as BACKDROP)."""
    out = []
    for r in range(8):
        planes = (snes[2 * r], snes[2 * r + 1], snes[16 + 2 * r], snes[17 + 2 * r])
        row = 0
        for x in range(8):
            bit = 7 - x
            pixel = sum((planes[p] >> bit & 1) << p for p in range(4))
            row = row << 4 | (pixel or BACKDROP)
        out += [row >> 16, row & 0xFFFF]
    return out


def table(blood):
    """The mapper page."""
    tiles = bytes.fromhex(blood['tiles'])
    count = len(tiles) // 32
    if any(t >= count for rows in blood['maps'] for row in rows for t in row):
        raise ValueError('A blood tilemap names a tile outside the resource')
    words = [count] + [0] * len(blood['maps'])
    for i in range(count):
        words += md_tile(tiles[32 * i:32 * i + 32])
    for k, rows in enumerate(blood['maps']):
        words[1 + k] = len(words)
        words.append(len(rows))
        for row in rows:
            if len(row) != PERIOD: raise ValueError('A blood tilemap row is not one period')
            words += row
    if len(words) >= 1 << 15:
        raise ValueError('The blood table exceeds 64 KB')
    return b''.join(w.to_bytes(2, 'big') for w in words)


def palettes(blood):
    """The 32 steps' colours of palette 1 (MD), from the ramp and black to the red ($03:C9A8)."""
    def md(color):
        return sum(md_level(color >> (5 * c) & 31) << (1 + 4 * c) for c in range(3))
    out = []
    for backdrop, *ramp in blood['steps']:
        colors = [0] * 16
        colors[BACKDROP] = md(backdrop)
        for i, color in enumerate(ramp):
            colors[8 + i] = md(color)
        out.append(colors)
    return out


def header_lines(blood):
    """script.h: the colour steps, the frames and the sizes."""
    steps = palettes(blood)
    return ['#define PORT_BLOOD 1', f'#define PORT_BLOOD_PERIOD {PERIOD}',
            f'#define PORT_BLOOD_MAPS {len(blood["maps"])}', f'#define PORT_BLOOD_BACKDROP {BACKDROP}',
            f'#define PORT_BLOOD_STRETCH_FIRST {STRETCH_FIRST}', f'#define PORT_BLOOD_STRETCH_LAST {STRETCH_LAST}',
            f'#define PORT_BLOOD_STRETCH_FRAMES {STRETCH_FRAMES}',
            'static const s16 port_blood_steps[4] = {' + ','.join(str(v + 1) for v in FRAME_STEPS) + '};',
            'static const u16 port_blood_colors[32][16] = {' +
            ','.join('{' + ','.join(str(c) for c in colors) + '}' for colors in steps) + '};']
