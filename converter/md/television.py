"""Picture effect $2F ($03:A46F): the television goes off (docs/runtime.md).

The source walks a table of steps ($03:A546, five bytes each, ended by $FFFF) one frame apart:

- `top` and `bottom`: the band the picture's lines are squeezed into, through the line table builder
  $03:A82B that the squeeze ($05) uses as well - the rows of the band show the whole picture spread
  over them, every other line the black row 224. Sent to BG1's vertical scroll by HDMA.
- `left` and `right`: window 1 ($2126/$2127), inverted over BG1 ($0379 masks it on the main screen),
  so the picture is hidden outside the two edges. They close by 8 dots a side a step, as $18's do.
- `white`: the fixed colour added to BG1 (COLDATA $2132 with CGADSUB $2131 = $01), all three planes
  and an intensity of 0 up to 28 of 31, so the shrinking band also brightens.

When the table ends the source puts the fixed colour back to black and turns BG1 off ($03:A5A7).

The Mega Drive needs the steps themselves from the ROM; main.c (PORT_TV_OFF) shows them.

Picture effect $0F ($03:A135) is the static the television shows between channels, not - as the
static disassembly read it - the picture coming back. The handler:

- clears the 16 tiles it is about to use, copies the seed tile `$03:A0E3` (one tile of colour 8)
  into WRAM $7E:2E0C and repeats it 16 times ($03:A17D);
- fills BG1's map ($7E:4E0C, 896 entries) with those tiles at random (`AND #$000F; INC A`), sends
  it and turns BG1 on;
- then loops until the effect is cancelled ($103A 0): every frame it flips 160 random bits of the
  tiles ($03:A21B, one bit of one pixel through the single-bit masks at `$5F:BC72`, never plane 3,
  so a pixel keeps colour 8-15), picks eight colours of the ramp `$03:A23D` for colours 8-15
  ($03:A1CE, v = (5v + $17) & $0E), and sends the tiles again.

The whole field therefore flickers every frame while the grain itself drifts. The Mega Drive needs
the ramp, the seed's colour and the two counts from the ROM; main.c (PORT_STATIC) runs the same
algorithm in VRAM, in colours 1-8 of PAL0 (the pictures the static runs on are quantized without
PAL0, build_route_backgrounds.static_backgrounds).
"""
EFFECT = 0x2F
STEPS = (0x03, 0xA546)
STRIDE = 5
LIMIT = 64                 # steps to read before the table is taken to be broken
PLANES = 0xE0              # COLDATA: the colour goes into all three planes (white)
LINES = 224

STATIC_EFFECT = 0x0F
STATIC_SEED = (0x03, 0xA0E3)      # one 4bpp tile: every pixel colour 8
STATIC_RAMP = (0x03, 0xA23D)      # eight BGR15 the flicker picks from
STATIC_RAMP_COLORS = 8            # $03:A1F0 CPY #$0010 (bytes), $03:A1E0 AND #$000E
STATIC_FLIPS = (0x03, 0xA1C3)     # LDA #$00A0: bit flips a frame
STATIC_SPAN = (0x03, 0xA1A4)      # LDA #$01DF: the MVN that repeats the seed tile
STATIC_CELLS = (0x03, 0xA1BD)     # CPX #$0700: bytes of the map it fills at random
TILE_BYTES = 32


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def extract(rom):
    """The effect's steps for the manifest (unheadered ROM), each with its band, window and white."""
    at = lorom(*STEPS)
    steps = []
    while True:
        if len(steps) == LIMIT:
            raise ValueError('The television\'s table does not end')
        top, bottom, left, right, color = rom[at:at + STRIDE]
        if top == 0xFF and bottom == 0xFF:
            break
        # A step the Mega Drive could not show as one: a band upside down, a window that closes past
        # itself, or a fixed colour that is not white.
        if not top <= bottom < LINES or not left <= right or color & PLANES != PLANES:
            raise ValueError(f'Invalid television step {len(steps)}')
        steps.append(dict(top=top, bottom=bottom, left=left, right=right, white=color & ~PLANES))
        at += STRIDE
    if not steps:
        raise ValueError('The television has no step')
    return dict(steps=steps, static=extract_static(rom))


def immediate(rom, at, opcode=0xA9):
    """The 16-bit operand of the instruction at `at` (LDA # unless another opcode is given)."""
    offset = lorom(*at)
    if rom[offset] != opcode:
        raise ValueError(f'The television\'s code at ${at[0]:02X}:{at[1]:04X} is not ${opcode:02X}')
    return rom[offset + 1] | rom[offset + 2] << 8


def seed_color(rom):
    """The colour of the seed tile `$03:A0E3`, which must be the one colour of every pixel.

    The flips never touch plane 3 ($03:A22A rejects it), so every pixel keeps the seed's plane 3
    and moves only in the three low bits: the static's colours are seed..seed+7."""
    offset = lorom(*STATIC_SEED)
    tile = rom[offset:offset + TILE_BYTES]
    colors = {sum((tile[2 * row + 16 * half + plane] >> (7 - x) & 1) << (2 * half + plane)
                  for half in range(2) for plane in range(2))
              for row in range(8) for x in range(8)}
    if len(colors) != 1:
        raise ValueError(f'The static\'s seed tile is not one colour: {sorted(colors)}')
    color = colors.pop()
    if color % 8:
        raise ValueError(f'The static\'s seed colour {color} does not start a run of eight')
    return color


def extract_static(rom):
    """The static's data for the manifest: the ramp, the seed's colour and the counts."""
    span = immediate(rom, STATIC_SPAN) + 1 + TILE_BYTES       # MVN length + the seed tile itself
    if span % TILE_BYTES:
        raise ValueError(f'The static repeats its seed tile over {span} bytes, not whole tiles')
    return dict(ramp=words(rom, STATIC_RAMP, STATIC_RAMP_COLORS), color=seed_color(rom),
                flips=immediate(rom, STATIC_FLIPS), tiles=span // TILE_BYTES,
                cells=immediate(rom, STATIC_CELLS, 0xE0) // 2)


def words(rom, at, count):
    offset = lorom(*at)
    return [int.from_bytes(rom[offset + 2 * i:offset + 2 * i + 2], 'little') for i in range(count)]


def used(events):
    """Whether a route's events run either effect (the television going off, or its static)."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] in (EFFECT, STATIC_EFFECT)
               for e in (item['event'] for item in events))


def static_used(events):
    """Whether a route's events run the static."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] == STATIC_EFFECT
               for e in (item['event'] for item in events))
