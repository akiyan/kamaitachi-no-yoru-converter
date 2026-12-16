"""Picture effect $01 (`$103A 1`, handler `$03:C2F6`): the picture turns to the tones of an old
photograph, until the next picture is loaded (docs/runtime.md).

The handler walks the palette buffer from colour 8 to 255 - the first eight, the text's colours, it
leaves alone - and writes each colour's tone to the palette the screen takes next:

- `$03:C321` gives the colour's place in the tone table: `(5R + 10G + 2B) >> 3` on the 5-bit
  components, made even (it is a byte offset): offsets 0 to 64, entries 0 to 32.
- `$5F:E9DC` is the table: entry n is `(n, n - 1, about 0.77 n)`, a warm brown, not a grey. Entry 32
  (offset 64) lies past it and reads as black; only colours near white reach it.

Each port maps the source's colours to its own: the Mega Drive's runtime finds a colour's entry from
its own levels and takes the table's colour in its levels (converter/md/build_profile.py); the MSX2's and
the Game Gear's runtimes find it from their pictures' 5-bit levels in the table of `levels` (layout.h's
SEPIA_TONES, `define`).
"""
import numpy as np

TABLE = 0x5FE9DC                # the tone table, a 15-bit colour an entry ($03:C310)
ENTRIES = 33                    # offsets 0 to 64 ($03:C349 makes them even)
KEPT = 8                        # the colours before this one are the text's and keep their colour ($03:C305)


def entry(color):
    """The tone table's entry of a 15-bit BGR colour ($03:C321)."""
    r, g, b = color & 31, color >> 5 & 31, color >> 10 & 31
    return ((5 * r + 10 * g + 2 * b) >> 3) // 2


def extract(rom):
    """The tone table: the 15-bit colour of each entry, from a headerless LoROM image."""
    at = (TABLE >> 16) * 0x8000 + (TABLE & 0x7FFF)
    if len(rom) < at + 2 * ENTRIES:
        raise ValueError('The ROM ends before the tone table')
    return [rom[at + 2 * n] | rom[at + 2 * n + 1] << 8 for n in range(ENTRIES)]


def tone(rom, color):
    """The colour the effect shows for this 15-bit colour."""
    return extract(rom)[entry(color)]


def levels(rom):
    """(r, g, b) 5-bit levels of entries 0 to 31, for a port whose runtime finds the entry from its own
    5-bit levels (the MSX2's tones_sepia, the Game Gear's gray): entry 32, past the table, is taken as 31, as
    the Mega Drive takes it (only colours near white reach it, and the pictures turned are dark)."""
    return [(c & 31, c >> 5 & 31, c >> 10 & 31) for c in extract(rom)[:ENTRIES - 1]]


def define(rom):
    """layout.h's SEPIA_TONES: `levels` as a C initialiser of 32 {r, g, b}."""
    return '{' + ','.join('{%d,%d,%d}' % t for t in levels(rom)) + '}'


def image(rgb, rom):
    """An 8-bit RGB picture (H x W x 3, any number type) in the tones, as a runtime turns its 5-bit levels:
    each pixel's levels, its entry (entry 32 as 31), the entry's colour."""
    five = np.rint(np.asarray(rgb, float) * 31 / 255).astype(int)
    entries = np.minimum((5 * five[..., 0] + 10 * five[..., 1] + 2 * five[..., 2]) >> 4, ENTRIES - 2)
    return np.asarray(levels(rom), float)[entries] * 255 / 31
