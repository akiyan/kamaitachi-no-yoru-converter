"""The dots that are drawn into the middle (picture effect $3B): the source's own numbers.

`$03:D8C3` fills the screen with 128 dots, each the colour of the picture under it, and moves them
every frame towards a point that wobbles around the middle of the screen. A dot that arrives is put
back near an edge of the screen for the first 120 frames, and retired after that, so the picture is
drawn into the point and the effect ends when the last dot has arrived.

The motion is the source's own, read from the handler: a dot's step is the sixteenth of its distance
from the point, as a signed four-bit number, and it moves by that step turned a quarter as well as
towards the point, which is what makes the dots spiral rather than fall in straight.

The dots themselves are one small round blob of the picture effect $30 compression ($5F:D7E7), one
tile per colour of the picture's palette: the handler writes the blob of the pixel's own colour
(`OAM` name = colour x 2) with the palette of the cell it stands on, so each dot is the picture's
own pixel, enlarged. The reader checks that, so the blob and its sixteen colours come from the ROM.

Nothing here is a measurement: every number is checked against the opcode that holds it, and the
reader stops if the handler is not the code it expects, so a swirl somewhere else in the story is
read from the same place (main.c, PORT_SWIRL).
"""
EFFECTS = {
    0x3B: dict(sheet_at=(0x03, 0xD926), banks_at=(0x03, 0xD92C), oam_at=(0x03, 0xD9A5),
               wobble_at=(0x03, 0xD9BF), centres_at=(0x03, 0xD9C3), spent_at=(0x03, 0xD9D1),
               shift_at=(0x03, 0xD9DE), sign_at=(0x03, 0xD9E5), seed_at=(0x03, 0xDA01),
               retire_at=(0x03, 0xDA0D), end_at=(0x03, 0xDA6D), random_at=(0x03, 0xDAB9),
               ceiling_at=(0x03, 0xDAC7 + 4), top_at=(0x03, 0xDAD3), bottom_at=(0x03, 0xDAD8),
               left_at=(0x03, 0xDAE0), right_at=(0x03, 0xDAE5), name_at=(0x03, 0xDB65)),
}
RANDOM = 0x03BAB1               # the source's random ($03:BAB1), which a dot's spot is drawn from
OAM_ENTRY = 4                   # bytes of an OAM entry: x, y, name, attribute
TILE_BYTES = 32                 # a 4bpp SNES tile
DOT_COLOURS = 16                # one blob per colour of a palette
CELL = 8                        # the blob is one cell of the screen


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def operand(rom, at, opcode, size):
    """The operand of the instruction at `at`, which must have this opcode."""
    offset = lorom(*at)
    if rom[offset] != opcode:
        raise ValueError(f'The swirl\'s code at ${at[0]:02X}:{at[1]:04X} is not ${opcode:02X}')
    return sum(rom[offset + 1 + i] << (8 * i) for i in range(size))


def numbers(rom, effect):
    """How one swirling effect moves its dots, and where it takes them from."""
    spec = EFFECTS[effect]
    if operand(rom, spec['random_at'], 0x22, 3) != RANDOM:          # JSL the source's random
        raise ValueError(f'Picture effect ${effect:02X} does not draw its spots from $03:BAB1')
    shift = 0
    while rom[lorom(*spec['shift_at']) + shift] == 0x4A:             # LSR A, once per halving
        shift += 1
    sign = operand(rom, spec['sign_at'], 0x89, 1)                   # BIT #$08, the step's sign bit
    if shift == 0 or sign != 1 << (CELL - shift - 1):
        raise ValueError(f'Picture effect ${effect:02X} steps by {shift} shifts and sign ${sign:02X}')
    wobble = operand(rom, spec['wobble_at'], 0x29, 2)               # AND #$003E, the centre's turn
    if wobble & 1 or not wobble:
        raise ValueError(f'Picture effect ${effect:02X} turns its centre by ${wobble:04X}')
    centres = lorom(0x03, operand(rom, spec['centres_at'], 0xBF, 3) & 0xFFFF)
    retire = operand(rom, spec['retire_at'], 0xA9, 2)               # LDA #$F0FF, a dot that is done
    spent = operand(rom, spec['spent_at'], 0xC9, 1)                 # CMP #$F0, the test for it
    if retire >> 8 != spent:
        raise ValueError(f'Picture effect ${effect:02X} retires a dot to ${retire:04X}, not ${spent:02X}')
    particles = operand(rom, spec['oam_at'], 0xE0, 2) // OAM_ENTRY  # CPX #$0200, the OAM it walks
    end = operand(rom, spec['end_at'], 0xC9, 2)                     # CMP #$0080, the dots it waits for
    if end != particles:
        raise ValueError(f'Picture effect ${effect:02X} ends at {end} of {particles} dots')
    if operand(rom, spec['name_at'], 0x0A, 0) != 0:                 # ASL A: the name is the colour x 2
        raise ValueError(f'Picture effect ${effect:02X} does not name its tile by the colour')
    return dict(
        particles=particles,
        seed_frames=operand(rom, spec['seed_at'], 0xC9, 2),         # CMP #$0078, dots are put back
        shift=shift,
        centres=[tuple(rom[centres + 2 * i + k] for k in range(2))
                 for i in range((wobble >> 1) + 1)],                # x, y of each turn of the wobble
        spent=spent,
        ceiling=operand(rom, spec['ceiling_at'], 0xC9, 2) >> 8,     # CMP #$E000: a spot on the screen
        top=operand(rom, spec['top_at'], 0xC9, 2) >> 8,             # CMP #$2000, rows near the top
        bottom=operand(rom, spec['bottom_at'], 0xC9, 2) >> 8,       # CMP #$C000, rows near the bottom
        left=operand(rom, spec['left_at'], 0xC9, 2),                # CMP #$0020, columns at the left
        right=operand(rom, spec['right_at'], 0xC9, 2),              # CMP #$00E0, columns at the right
        dot=dot(rom, effect),
    )


def sheet(rom, effect, decode):
    """The effect's tiles, decompressed from the ROM."""
    import sys
    spec = EFFECTS[effect]
    if str(decode / 'tools') not in sys.path: sys.path.insert(0, str(decode / 'tools'))
    from picture_effect_30 import decompress
    bank = operand(rom, spec['banks_at'], 0xA9, 2) & 0xFF           # LDA #$7E5F: the source's bank
    address = operand(rom, spec['sheet_at'], 0xA2, 2)               # LDX #$D7E7
    return decompress(rom, bank << 16 | address)


def dot(rom, effect, decode=None):
    """The blob every dot is drawn with, as CELL rows of CELL bits.

    The sheet holds one blob per colour, the colour's own index in every pixel of it (the handler
    names the tile by the colour), so the blob is the same shape sixteen times over and the reader
    checks that before it takes the shape.
    """
    from pathlib import Path
    tiles = sheet(rom, effect, decode or Path(__file__).resolve().parents[2] / 'decoder')
    shape = None
    for colour in range(DOT_COLOURS):
        at = 2 * colour * TILE_BYTES                                # the name is the colour x 2
        rows = []
        for row in range(CELL):
            planes = (tiles[at + 2 * row], tiles[at + 2 * row + 1],
                      tiles[at + 16 + 2 * row], tiles[at + 16 + 2 * row + 1])
            pixels = [sum(((planes[p] >> (CELL - 1 - x)) & 1) << p for p in range(4))
                      for x in range(CELL)]
            if any(pixel not in (0, colour) for pixel in pixels):
                raise ValueError(f'Picture effect ${effect:02X}\'s dot {colour} is not of one colour')
            rows.append(sum((1 if pixel else 0) << (CELL - 1 - x) for x, pixel in enumerate(pixels)))
        if colour and any(rows) and shape and rows != shape:
            raise ValueError(f'Picture effect ${effect:02X}\'s dots are not all the same shape')
        if any(rows): shape = rows
    if not shape:
        raise ValueError(f'Picture effect ${effect:02X} has no dot')
    return shape


def used(events):
    """The swirling effects a route's events run, in the order they first appear."""
    out = []
    for event in (item['event'] for item in events):
        if (event.get('token') == 0x103A and event.get('arguments')
                and event['arguments'][0]['value'] in EFFECTS
                and event['arguments'][0]['value'] not in out):
            out.append(event['arguments'][0]['value'])
    return out


def extract(rom, effects):
    """The numbers of these swirling effects, by effect id."""
    return {str(effect): numbers(rom, effect) for effect in sorted(effects)}
