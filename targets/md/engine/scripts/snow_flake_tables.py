"""The source's snow sprites (converter/md/snow_flakes.py) as the runtime's tables (main.c, PORT_FLAKES;
snow_a.s draws them).

Each snow pattern (96x64, repeated over the screen) gets FLAKES flakes, about the source's 128 sprites
per screen. A flake has one of the source's four shapes, chosen by its table, and follows the motion
lists: each step its wander (the list's step less the mean, in sixteenths of a pixel) on top of the
pattern's flow. The shapes' colours map to the patterns' shades: the forest's 1, 3, 7 (OR'ed), the
pension's 1, 2, 3 (the brighter kept).

For snow_a.s, a shape is a block of BLOCK entries of 4 bytes: the first holds the pixel count, each next
a pixel: its x and y from the centre doubled (byte offsets into the u16 tables), the shade for the high
(even x) and for the low nibble. The tables give a pixel's byte in the pattern's tiles (gen_port_snow.py
pack_frame), doubled, with x's parity in bit 0; xtab[i] is for x = i - MARGIN and ytab[i] for
y = i - MARGIN, wrapped, so a centre inside the pattern needs no wrap for its pixels.
"""
from gen_port_snow import WIDTH, HEIGHT, SPRITE_SIZE, TILE_SIZE

FLAKES = 14
FOREST = {11: 1, 12: 1, 13: 3, 14: 3, 15: 7}
PENSION = {11: 1, 12: 1, 13: 2, 14: 2, 15: 3}
# What the port shows those shades in: three greys of its own, since it draws a handful of flakes
# where the source moves 128 sprites. The storm ($103A $38) keeps them and takes only how much
# brighter its palettes are than the snow's ($03:E1C1 against $03:E1A1, storm_shades below).
SHADES = (0x606060, 0x808080, 0xC0C0C0)
CENTRE = 2
MARGIN = 2                  # the farthest pixel from a shape's centre
BLOCK = 16                  # 4-byte entries per shape block (snow_a.s shifts the shape by 6)
TILE_BYTES = 32
BLOCK_BYTES = (SPRITE_SIZE // TILE_SIZE) ** 2 * TILE_BYTES       # a 32x32 sprite's tiles


def column_byte(x):
    """The byte of pixel column x in a tile row: sprites' tiles go in VDP column order (4 a column)."""
    return (x // TILE_SIZE) * (SPRITE_SIZE // TILE_SIZE) * TILE_BYTES + (x % TILE_SIZE) // 2


def row_byte(y):
    return (y % SPRITE_SIZE) * TILE_SIZE // 2 + (y // SPRITE_SIZE) * (WIDTH // SPRITE_SIZE) * BLOCK_BYTES


def xtab():
    return [column_byte(x % WIDTH) << 1 | (x % WIDTH) & 1 for x in range(-MARGIN, WIDTH + MARGIN)]


def ytab():
    return [row_byte(y % HEIGHT) << 1 for y in range(-MARGIN, HEIGHT + MARGIN)]


def shape_blocks(shapes, shades):
    """The four shape blocks, as bytes."""
    out = bytearray()
    for pixels in shapes:
        if not 1 <= len(pixels) < BLOCK:
            raise ValueError('A snow flake shape does not fit its block')
        entries = [(len(pixels), 0, 0, 0)]
        for x, y, colour in pixels:
            dx, dy = x - CENTRE, y - CENTRE
            if max(abs(dx), abs(dy)) > MARGIN:
                raise ValueError('A snow flake pixel is beyond the tables\' margin')
            entries.append((2 * dx & 0xFF, 2 * dy & 0xFF, shades[colour] << 4, shades[colour]))
        entries += [(0, 0, 0, 0)] * (BLOCK - len(entries))
        out += bytes(v for entry in entries for v in entry)
    return bytes(out)


def steps_lines(name, lists):
    flat = [step for steps in lists for step in steps]
    if any(not -128 <= v < 128 for step in flat for v in step):
        raise ValueError('A snow wander step exceeds a byte')
    at = [0]
    for steps in lists: at.append(at[-1] + len(steps))
    return [f'static const s8 port_flake_{name}[{len(flat)}][2] = {{' + ','.join(f'{{{x},{y}}}' for x, y in flat) + '};',
            f'static const u16 port_flake_{name}_at[{len(at)}] = {{' + ','.join(map(str, at)) + '};']


def grey(color):
    """A BGR15 grey's level, 0-255: the source's snow palettes hold greys."""
    return max((color >> shift & 31) * 8 for shift in (0, 5, 10))


def storm_shades(flakes):
    """The storm's three shades: the port's, brighter by as much as the source's own palettes are.

    Picture effect $38 ($03:DBB4) runs the forest's snow on a black screen and copies brighter
    palettes over the snow's first ($03:E1C1 over $03:E1A1 for the flakes), so each shade comes out
    as the port's grey times what those two palettes say for the entries that shade stands for
    (FOREST). The screen under it is black, so a shade can run past the port's brightest grey.
    """
    out = []
    for shade in sorted(set(FOREST.values())):
        entries = [entry for entry, s in FOREST.items() if s == shade]
        was = sum(grey(flakes['colors'][e]) for e in entries)
        now = sum(grey(flakes['storm_colors'][e]) for e in entries)
        if not was:
            raise ValueError('The snow palette has no colour for a shade')
        level = min(0xFF, round((SHADES[len(out)] & 0xFF) * now / was))
        out.append(level * 0x010101)
    return out


def array(kind, name, values):
    return f'static const {kind} {name}[{len(values)}] = {{' + ','.join(map(str, values)) + '};'


def header_lines(flakes):
    shapes = flakes['shapes']
    storm = storm_shades(flakes)
    return ([f'#define PORT_FLAKES {FLAKES}', f'#define PORT_FLAKE_LISTS {len(flakes["forest"])}',
             f'#define PORT_FLAKE_MARGIN {MARGIN}', f'#define PORT_FLAKE_BLOCK {BLOCK}']
            + [f'#define PORT_SNOW_SHADE{i} 0x{c:06X}' for i, c in enumerate(SHADES)]
            + [f'#define PORT_SNOW_STORM_SHADE{i} 0x{c:06X}' for i, c in enumerate(storm)]
            + [
             array('u8', 'port_flake_choice', flakes['choice']),
             array('u16', 'port_flake_xtab', xtab()), array('u16', 'port_flake_ytab', ytab()),
             array('u8', 'port_flake_forest_px', list(shape_blocks(shapes, FOREST))),
             array('u8', 'port_flake_pension_px', list(shape_blocks(shapes, PENSION)))]
            + steps_lines('forest', flakes['forest']) + steps_lines('pension', flakes['pension']))
