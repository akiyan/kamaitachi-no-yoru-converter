#!/usr/bin/env python3
"""The staff roll for the MSX as magnified sprites that scroll as the source's (docs/msx.md).

The source scrolls its roll (common/staff_roll.py: 24-pixel glyph lines from bank $5E) one pixel every 3
frames (slower at the pixels of staff_roll.TIMING: its picture loads and the last scene's snow hold it up)
over the ending pictures, on a layer of its own. SCREEN5 has one layer, so the MSX draws the lines with
sprites (2026-11-25, the user's wish; rough and without the shadow): magnified 16x16 sprites (32x32 pixels)
of the lines at half the resolution (a dot is lit where at least 2 of its 4 pixels are: the source's glyphs
are a 12-dot font drawn doubled, so this keeps most of them), at most 8 a line and 25 on the screen at once
(the V9938's 32 sprites and 8 a line). The sprites move with the source's scroll at its frames, so the lines
are where the source's are; the lines are the text's ink (15) over the fading pictures.

credits.bin (one bank, at the data window):
  CREDITS_ROWS bytes   per row of the roll (staff_roll's rows) its line, 0xFF for a blank row
  2 x lines            per line its record's offset
  slow pixels          (pixels from the slow pixel before, frames from the pixel before), 0, 0 at the end
                       (CREDITS_SLOW_BYTES; the runtime copies them to RAM for the frame interrupt)
  records              per line: its sprites n, their x (n bytes), their patterns (32 bytes each)

The row sent k-th has its top at y CREDITS_OFFSET + 32 k - s on the MSX at scroll s (the source's y 99 at
its middle, gg_credits.SCREEN_MIDDLE pixels after the row's transfer, less msx_picture.CROP_TOP); the roll
stops at s = stop_pixels, where the source's does (its last lines at y 62 and 94).
"""
import json
from pathlib import Path
import sys

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'common'), str(Path(__file__).resolve().parents[1] / 'gg')]
import gg_credits  # noqa: E402
import msx_picture  # noqa: E402
import staff_roll  # noqa: E402

MIDDLE_TOP = 99         # the source's y of a line's top when its middle is at the screen's middle
LINE_ROWS = 24          # pixels of a line's glyphs
SPRITE = 32             # pixels of a magnified 16x16 sprite
PER_LINE = 8            # sprites on a line of the screen
SPRITES = 32
SNOW_PATTERNS = 8       # msx_snow.PATTERNS: the snow's 16x16 patterns come first
RING = 64 - SNOW_PATTERNS   # 16x16 patterns for the roll, used in turn
BANK = 0x4000


def offset(roll):
    """The MSX's y of the first row's top at scroll 0."""
    return MIDDLE_TOP + roll['first_row_pixels'] + gg_credits.SCREEN_MIDDLE - msx_picture.CROP_TOP


def halve(image, phase):
    """(dots (12, columns) bool, phase): the line at half the resolution, dot c from pixels 2c - phase and
    2c - phase + 1, lit where at least 2 of its 4 pixels are."""
    padded = np.zeros((image.shape[0], image.shape[1] + 2), dtype=np.uint8)
    padded[:, phase:phase + image.shape[1]] = image
    width = padded.shape[1] // 2
    blocks = padded[:, :2 * width].reshape(image.shape[0] // 2, 2, width, 2).sum(axis=(1, 3))
    return blocks >= 2


def error(image, dots, phase):
    """Pixels where the dots drawn doubled at their phase differ from the line."""
    drawn = np.repeat(np.repeat(dots, 2, axis=0), 2, axis=1)[:, phase:phase + image.shape[1]]
    return int((drawn != image).sum())


def sprites(image):
    """[(x, pattern 32 bytes)] of a line (24, 256): its dots at the phase that keeps it best, covered from
    the left by 16-dot sprites (sprite dot rows 0-11; the pattern's quarters top left, bottom left, top
    right, bottom right)."""
    phase = min((0, 1), key=lambda p: error(image, halve(image, p), p))
    dots = halve(image, phase)
    columns = np.flatnonzero(dots.any(axis=0))
    out, c = [], 0
    for c0 in columns:
        if out and c0 < c:
            continue
        cell = np.zeros((16, 16), dtype=bool)
        part = dots[:, c0:c0 + 16]
        cell[:part.shape[0], :part.shape[1]] = part
        pattern = bytearray()
        for rows, cols in ((slice(0, 8), slice(0, 8)), (slice(8, 16), slice(0, 8)),
                           (slice(0, 8), slice(8, 16)), (slice(8, 16), slice(8, 16))):
            for row in cell[rows, cols]:
                pattern.append(int(''.join('1' if v else '0' for v in row), 2))
        x = 2 * int(c0) - phase
        if not 0 <= x <= 255:
            raise ValueError(f'A staff roll sprite at x {x}')
        out.append((x, bytes(pattern)))
        c = c0 + 16
    if len(out) > PER_LINE:
        raise ValueError(f'A staff roll line takes {len(out)} sprites')
    return out


def frames_to(roll, pixel):
    """Frames from the roll's start to its scroll `pixel` (staff_roll.TIMING's slower pixels)."""
    slow = sum(frames - roll['frames_per_pixel'] for at, frames in roll['pixel_frames'].items() if at <= pixel)
    return roll['start_delay_frames'] + roll['frames_per_pixel'] * pixel + slow


def on_screen(roll, counts, s):
    """Rows with sprites whose glyphs show at scroll s, and their sprites."""
    rows = [k for k, n in enumerate(counts)
            if n and -LINE_ROWS < offset(roll) + roll['row_pixels'] * k - s < msx_picture.HEIGHT]
    return rows, sum(counts[k] for k in rows)


def pack(roll, lines):
    """(credits.bin, layout.h defines, the most sprites on the screen at once) of a roll (staff_roll.decode
    with its pixel_frames) whose lines are `lines` (sprites())."""
    counts = [len(lines[line]) if line is not None else 0 for line in roll['rows']]
    most = max(on_screen(roll, counts, s)[1] for s in range(roll['stop_pixels'] + 1))
    if most + PER_LINE > RING or most >= SPRITES:
        raise ValueError(f'The staff roll shows {most} sprites at once')
    rows = bytes(0xFF if line is None else line for line in roll['rows'])
    slow, last = bytearray(), 0
    for at, frames in sorted(roll['pixel_frames'].items()):
        while at - last > 255:                  # a pixel of the usual frames between, to keep the steps a byte
            last += 255
            slow += bytes([255, roll['frames_per_pixel']])
        slow += bytes([at - last, frames])
        last = at
    slow += bytes(2)
    records = [bytes([len(line)]) + bytes(x for x, _ in line) + b''.join(p for _, p in line) for line in lines]
    at = len(rows) + 2 * len(records) + len(slow)
    offsets = []
    for record in records:
        offsets.append(at)
        at += len(record)
    data = rows + b''.join(o.to_bytes(2, 'little') for o in offsets) + bytes(slow) + b''.join(records)
    if len(data) > BANK:
        raise ValueError(f'credits.bin takes {len(data)} bytes')
    defines = dict(CREDITS_ROWS=len(rows), CREDITS_LINES_AT=len(rows), CREDITS_SLOW_AT=len(rows) + 2 * len(records),
                   CREDITS_SLOW_BYTES=len(slow),
                   CREDITS_DELAY=roll['start_delay_frames'], CREDITS_FRAMES_PER_PIXEL=roll['frames_per_pixel'],
                   CREDITS_STOP=roll['stop_pixels'], CREDITS_OFFSET=offset(roll), CREDITS_ROW_PIXELS=roll['row_pixels'],
                   CREDITS_RING=RING, CREDITS_RING_FIRST=SNOW_PATTERNS)
    return data, defines, most


def build(source):
    """(credits.bin, layout.h defines, report)."""
    roll = staff_roll.decode((source / 'original.smc').read_bytes())
    roll['pixel_frames'] = {int(k): v for k, v in json.loads(staff_roll.TIMING.read_text())['pixel_frames'].items()}
    if roll['row_pixels'] != SPRITE or roll['line_rows'] * 8 != LINE_ROWS:
        raise ValueError('Unexpected staff roll geometry')
    lines = [sprites(gg_credits.line_image(line)) for line in roll['lines']]
    data, defines, most = pack(roll, lines)
    return data, defines, dict(bytes=len(data), lines=len(lines), most_sprites=most,
                               widest=max(len(s) for s in lines), frames=frames_to(roll, roll['stop_pixels']))
