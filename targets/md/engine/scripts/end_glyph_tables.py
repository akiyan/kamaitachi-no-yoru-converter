"""Picture effect $4B (converter/md/end_glyph.py): the glyph as one 32x32 sprite (main.c, PORT_END_GLYPH).

The source's pattern: position s = 13 s + 5 (mod 64), starting from 0, lets through pixel 7 - (s & 7)
of row s >> 3 in every tile; 64 steps, 2 frames apart ($03:857C, $85B0).
"""
DISSOLVE_STEP, DISSOLVE_STEPS = 6, 32     # picture effect $50, measured on the source (see dissolve_lines)
X, Y = 208, 176        # the glyph's corner on the screen (text tiles 26-29 of rows 22-25)
COLOR = 15             # PAL0 15, the text's white (the source's glyph is (222, 222, 214))
STEP_FRAMES, END_FRAMES = 2, 8


def pixels(tiles):
    """32 rows of 32 booleans from the 2-bit tiles (four rows of four tiles)."""
    data = bytes.fromhex(tiles)
    out = [[False] * 32 for _ in range(32)]
    for ty in range(4):
        for tx in range(4):
            tile = data[64 * ty + 16 * tx:64 * ty + 16 * tx + 16]
            for r in range(8):
                for x in range(8):
                    if (tile[2 * r] | tile[2 * r + 1]) >> (7 - x) & 1:
                        out[8 * ty + r][8 * tx + x] = True
    return out


def order():
    """The pattern's pixels in the order the source lets them through: (row, column)."""
    s, result = 0, []
    for _ in range(64):
        s = (13 * s + 5) & 63
        result.append((s >> 3, 7 - (s & 7)))
    if len(set(result)) != 64: raise ValueError('The pattern does not cover the tile')
    return result


def header_lines(glyph):
    """script.h: the sprite's 16 tiles (column-major, as the MD reads a 4x4 sprite) and the order."""
    image = pixels(glyph['tiles'])
    rows = []
    for tx in range(4):
        for ty in range(4):
            for r in range(8):
                rows.append(sum(COLOR << (28 - 4 * p) for p in range(8) if image[8 * ty + r][8 * tx + p]))
    steps = ','.join(str(r << 3 | c) for r, c in order())
    return ['#define PORT_END_GLYPHS 1', f'#define PORT_END_GLYPH_X {X}', f'#define PORT_END_GLYPH_Y {Y}',
            f'#define PORT_END_GLYPH_STEP {STEP_FRAMES}', f'#define PORT_END_GLYPH_END {END_FRAMES}',
            'static const unsigned long port_end_glyph_tiles[128] = {' + ','.join(f'0x{v:08X}' for v in rows) + '};',
            'static const unsigned char port_end_glyph_order[64] = {' + steps + '};']


def dissolve_lines():
    """script.h: picture effect $50 (progressively_mask_wram_buffer_2c00, $03:85FD), which takes the text
    away pixel by pixel.

    Measured on the source at ending 12 (ops .local recording of $06:A3C0 B, $08:BEA8 A): the text's ink
    falls in 32 steps six frames apart, each step taking two of the 64 pixel positions of every 8x8 tile,
    and the 64 positions come in this same sequence with the row one less. The source uploads each step
    over two frames, which is why the ink changes twice a step.
    """
    steps = ','.join(str(((r - 1) & 7) << 3 | c) for r, c in order())
    return [f'#define PORT_TEXT_DISSOLVE_STEP {DISSOLVE_STEP}',
            f'#define PORT_TEXT_DISSOLVE_STEPS {DISSOLVE_STEPS}',
            'static const unsigned char port_text_dissolve_order[64] = {' + steps + '};']
