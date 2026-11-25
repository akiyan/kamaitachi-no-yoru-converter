#!/usr/bin/env python3
"""The MSX's sway of the picture ($103A $2A, until $00; docs/msx.md).

The source ($03:913D) moves every line of the picture sideways by floor(S[(c + 3y) & 127] x A / 65536): S the
sine at $5F:BE92 (128 words), A = min(2 + c/16, 23), c the frame; its text stays. The V9938 has no scroll a
line, so the runtime moves the whole display, text too, with the display adjust (R#18, 8 pixels either way at
most) at a line interrupt every BAND lines, by at most MAX pixels where the source's go to 11 (the Game
Gear's way and reason: the text stays readable).

wave.bin: per amplitude 2..23 a page of 128 values for R#18 (the shift at each phase: 1-7 to the left, 15-9 to
the right). The runtime keeps the page of the frame's amplitude in RAM and reads it at (c + 3 x the band's
middle source line) & 127: 3 x BAND further every band.
"""
SINE = 0x5FBE92
AMPLITUDES = list(range(2, 24))
MAX = 3
BAND = 8
PAGE = 128


def sine(rom):
    at = (SINE >> 16) * 0x8000 + (SINE & 0x7FFF)
    return [int.from_bytes(rom[at + 2 * i:at + 2 * i + 2], 'little', signed=True) for i in range(PAGE)]


def shift(value, amplitude):
    """The pixels to the left (negative: to the right) at a sine value and an amplitude: the source's shift
    brought to MAX at the largest amplitude."""
    return value * amplitude * 2 * MAX // (AMPLITUDES[-1] * 65536)


def build(rom):
    table = sine(rom)
    return bytes(shift(v, a) & 0x0F for a in AMPLITUDES for v in table)


def defines():
    import msx_picture
    first = 3 * (msx_picture.CROP_TOP + BAND // 2) & (PAGE - 1)
    return dict(WAVE_AMPLITUDES=len(AMPLITUDES), WAVE_BAND=BAND, WAVE_FIRST=first, WAVE_STEP=3 * BAND)
