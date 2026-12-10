"""The source's snow sprites (picture effects $08 and $09): the shapes, how often each is chosen and the
motion lists that make the bigger flakes wander, even back up and to the right (docs/runtime.md).

The source moves 128 sprites ($03:E0CD for $09, $03:E111 for $08). Each takes a random tile of the four
at $03:E1E1 (4bpp, OBJ colours $03:E1A1) by the table at $03:E161 (32 bytes, the low 2 bits), and a
motion list: words, ended by $8000, after which a random one of the 8 at $03:E72A follows ($03:BAB1 & 7).
Each frame the sprite's position word (y << 8 | x) gets the next word and the wind ($1CE8): a word is a
signed displacement, +256 one line down. $08 halves each byte of the word first (signed), so the pension's
flakes wander half as far.

The Mega Drive cannot show 128 sprites, so it draws a few flakes per 96x64 snow pattern (main.c,
PORT_FLAKES) and keeps the measured wind; extract gives each list's steps less the lists' mean step (in
sixteenths of a pixel), so the flakes keep the measured flow and add the source's wander around it.
"""
SHAPES = (0x03, 0xE1E1)            # four 8x8 4bpp tiles
COLORS = (0x03, 0xE1A1)            # OBJ palette (16 BGR15), $03:E058 copies it to $7E:2100
STORM_COLORS = (0x03, 0xE1C1)      # what the storm ($38) copies to $7E:5804 instead
CHOICE = (0x03, 0xE161)            # 32 bytes: tile = byte & 3
LISTS = (0x03, 0xE72A)             # 8 pointers (bank $03)
# Picture effect $38 ($03:DBB4) is the forest's snow ($09) on a black screen with brighter palettes of
# its own: it copies $03:E191 over the grains' $03:E181 and $03:E1C1 over the flakes' $03:E1A1, fades
# them up from black over $FFFF/$0600 = 43 frames ($03:C828 with $0600) and holds the page until $39
# ($03:DBAC) raises $5D40. The port takes the shades' brightness from those two palettes (the engine's
# snow_flake_tables.py storm_shades); the rise is the engine's PORT_SNOW_RISE.
STORM = 56
SNOW_EFFECTS = (8, 9, STORM)
END = 0x8000


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def word(rom, bank, address):
    at = lorom(bank, address)
    return rom[at] | rom[at + 1] << 8


def displacement(value):
    """A position word's change: (dx, dy) of a signed 16-bit displacement, +256 one line down."""
    signed = value - 0x10000 if value & 0x8000 else value
    dy = (signed + 128) >> 8
    return signed - 256 * dy, dy


def halved(value):
    """$03:E12D: each byte of the word halved, keeping its sign."""
    low = (value >> 1) & 0x7F7F
    return low | ((low << 1) & 0x8080)


def shapes(rom):
    """The four tiles as [(x, y, colour index)] of their set pixels."""
    at = lorom(*SHAPES)
    out = []
    for t in range(4):
        data = rom[at + 32 * t:at + 32 * t + 32]
        pixels = []
        for y in range(8):
            for x in range(8):
                bit = 7 - x
                value = sum(((data[(16 if p >= 2 else 0) + 2 * y + (p & 1)] >> bit) & 1) << p for p in range(4))
                if value: pixels.append((x, y, value))
        out.append(pixels)
    return out


def lists(rom):
    """The 8 motion lists, as raw words."""
    out = []
    for i in range(8):
        address = word(rom, LISTS[0], LISTS[1] + 2 * i)
        steps = []
        while True:
            value = word(rom, 0x03, address)
            if value == END: break
            steps.append(value)
            address += 2
            if len(steps) > 1000: raise ValueError('A snow motion list does not end')
        out.append(steps)
    return out


def wander(raw, pension):
    """Each list's steps as (dx, dy) in sixteenths of a pixel, less the long-run mean step (a list is
    chosen at random, each for its whole length)."""
    steps = [[displacement(halved(v) if pension else v) for v in steps] for steps in raw]
    total = sum(len(s) for s in steps)
    mean = (sum(dx for s in steps for dx, _ in s) / total, sum(dy for s in steps for _, dy in s) / total)
    return [[(round(16 * (dx - mean[0])), round(16 * (dy - mean[1]))) for dx, dy in s] for s in steps], mean


def extract(rom):
    """The ROM data of the flakes, for the manifest (unheadered ROM)."""
    raw = lists(rom)
    at = lorom(*CHOICE)
    forest, forest_mean = wander(raw, False)
    pension, pension_mean = wander(raw, True)
    return dict(shapes=shapes(rom), choice=[rom[at + i] & 3 for i in range(32)],
                colors=[word(rom, COLORS[0], COLORS[1] + 2 * i) for i in range(16)],
                storm_colors=[word(rom, STORM_COLORS[0], STORM_COLORS[1] + 2 * i) for i in range(16)],
                forest=forest, pension=pension, forest_mean=forest_mean, pension_mean=pension_mean)


def used(events):
    """Whether a route's events start the snow."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] in SNOW_EFFECTS
               for e in (item['event'] for item in events))
