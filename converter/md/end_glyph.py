"""Picture effect $4B ($03:84FA): the character 「終」 appears in the bottom right corner (docs/runtime.md).

The source keeps a 32x32 glyph in one colour as 16 tiles of 2 bits per pixel ($04:BF04, four rows of
four tiles) and lets more of it through every 2 frames (an 8x8 pattern that grows by one pixel,
applied to every tile). The Mega Drive needs from the ROM the glyph's tiles.
"""
EFFECT = 0x4B
GLYPH = (0x04, 0xBF04)
GLYPH_BYTES = 256


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def extract(rom):
    """The glyph's tiles, for the manifest (unheadered ROM): 2-bit planar SNES tiles as hex."""
    offset = lorom(*GLYPH)
    return dict(tiles=rom[offset:offset + GLYPH_BYTES].hex())


def used(events):
    """Whether a route's events run the effect."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] == EFFECT
               for e in (item['event'] for item in events))
