#!/usr/bin/env python3
"""The source font (prepare_source's BDF) as glyph bitmaps, for any target.

Same reading as gg_text.bdf(), which predates this module.
"""


def bdf(path):
    """{code: (width, 16 rows of 16 bits)} from the source font."""
    glyphs, code, width, rows = {}, None, None, None
    for line in path.read_text().splitlines():
        if line.startswith('ENCODING '):
            code = int(line.split()[1])
        elif line.startswith('DWIDTH '):
            width = int(line.split()[1])
        elif line == 'BITMAP':
            rows = []
        elif line == 'ENDCHAR':
            glyphs[code] = (width, rows)
            rows = None
        elif rows is not None:
            rows.append(int(line, 16))
    glyphs.setdefault(0, (8, [0] * 16))     # code 0 is the space (8 pixels, as in the MD font)
    return glyphs
