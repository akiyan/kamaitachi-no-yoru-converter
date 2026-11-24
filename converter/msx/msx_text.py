#!/usr/bin/env python3
"""SFC glyphs for the MSX runtime.

Stage M0 (docs/msx.md): the first glyphs of the route's text as cells of one byte per
pixel, for the runtime's LMMC with TIMP (0 leaves the picture visible). A cell is the
glyph's 14 rows below its 2 empty ones, 16 pixels wide, with a shadow one pixel right
and down in the text's shadow colour. The text system itself (wrapping, waits,
choices) comes in M3 and keeps the source's 256-pixel layout.
"""
from msx_picture import TEXT_INK, TEXT_SHADOW

GLYPH_W, GLYPH_H = 16, 15
RECORD_HEADER = 4                   # x (2 bytes), y, 0
RECORD = RECORD_HEADER + GLYPH_W * GLYPH_H


def cell(rows):
    """16 rows of 16-bit glyph bits as GLYPH_W x GLYPH_H pixel bytes."""
    rows = rows[2:]
    ink = [[bool(r >> (15 - x) & 1) for x in range(16)] for r in rows]
    out = bytearray(GLYPH_W * GLYPH_H)
    for y in range(GLYPH_H):
        for x in range(GLYPH_W):
            if y < len(ink) and ink[y][x]:
                out[y * GLYPH_W + x] = TEXT_INK
            elif y >= 1 and x >= 1 and y - 1 < len(ink) and ink[y - 1][x - 1]:
                out[y * GLYPH_W + x] = TEXT_SHADOW
    return bytes(out)


def sample(tokens, glyphs, x0=16, y0=16, right=240, pitch=18, limit=24):
    """The first glyphs of the text up to its first wait, placed left to right from (x0, y0).
    Returns the records and their count."""
    out, x, y = bytearray(), x0, y0
    count = 0
    for token in tokens:
        if token[0] in ('wait', 'para', 'clear', 'choice') and count:
            break
        if token[0] == 'lf' and count:
            x, y = x0, y + pitch
        if token[0] != 'glyph':
            continue
        width, rows = glyphs[token[1]]
        if x + width > right:
            x, y = x0, y + pitch
        out += x.to_bytes(2, 'little') + bytes([y, 0]) + cell(rows)
        x += width
        count += 1
        if count == limit:
            break
    return bytes(out), count
