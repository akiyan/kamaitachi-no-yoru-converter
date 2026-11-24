#!/usr/bin/env python3
"""The staff roll for the MSX, page by page over the ending pictures (docs/msx.md).

The source scrolls its roll (common/staff_roll.py: 24-pixel glyph lines from bank $5E) one pixel every 3
frames over the ending pictures, on a layer of its own. SCREEN5 has one layer, and putting the roll back
over the picture at every pixel is far beyond a frame, so as on the Game Gear (gg_credits) the roll shows
a group of lines at a time: the source's groups between its blank rows (a role and its names), at most
LINES_PER_PAGE lines a page 32 pixels apart, centred, at the source's columns (the MSX is as wide). A page
shows when its first line would reach the middle of the source's screen and stays until the next; the
last stays where the source's roll stops it (last_top; the user's wish, 2026-11-25). The lines are the text's colours: ink 15, its shadow (right, down and down-right) 14.

credits.bin (msx_figures.stream): per page the change of the text layer (page 2) from the page before,
as msx_figures.explicit_record entries (the rows' bytes, or fills); the runtime writes them into page 2 at
once, lays the page's rows (CREDITS_BOX: per page its first row and the row after its last) over the
picture in the back page and shows it (credits.c, scene.c).
"""
from pathlib import Path
import sys

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'common'), str(Path(__file__).resolve().parents[1] / 'gg')]
import gg_credits  # noqa: E402
import msx_figures  # noqa: E402
import msx_picture  # noqa: E402
import staff_roll  # noqa: E402

LINES_PER_PAGE = 6
# The source's y of a line's 24 rows when its middle is at the screen's middle (gg_credits.SCREEN_MIDDLE
# pixels after its row's transfer): measured on the source's last frame, where the roll stops 37 pixels
# later with the last lines' ink from y 62 and 94.
MIDDLE_TOP = 99
INK, SHADOW = msx_picture.TEXT_INK, msx_picture.TEXT_SHADOW


def layer(ink):
    """A page's ink (212, 256) as text layer indices: ink, its shadow where there is no ink, 0."""
    out = np.zeros(ink.shape, dtype=np.uint8)
    shadow = gg_credits.shadowed(ink) & ~ink
    out[shadow] = SHADOW
    out[ink] = INK
    return out


def rows(layer_):
    """(the first row with text, the row after the last) of a page's layer; (0, 0) for none."""
    found = np.where(layer_.any(axis=1))[0]
    return (int(found[0]), int(found[-1]) + 1) if len(found) else (0, 0)


def last_top(roll, row):
    """The MSX's y of the line sent in `row` where the source's roll stops."""
    middle = roll['first_row_pixels'] + roll['row_pixels'] * row + gg_credits.SCREEN_MIDDLE
    return MIDDLE_TOP - (roll['stop_pixels'] - middle) - msx_picture.CROP_TOP


def pages(roll):
    """[(frame from the roll's start, ink (212, 256) bool)] of every page."""
    out = []
    groups = gg_credits.sections(roll)
    for number, group in enumerate(groups):
        lines = [(row, gg_credits.line_image(roll['lines'][line])) for row, line in group]
        count = -(-len(lines) // LINES_PER_PAGE)
        size = -(-len(lines) // count)
        for k in range(0, len(lines), size):
            chunk = lines[k:k + size]
            ink = np.zeros((msx_picture.HEIGHT, msx_picture.WIDTH), dtype=bool)
            top = (msx_picture.HEIGHT - (32 * len(chunk) - 8)) // 2
            if number == len(groups) - 1 and k + size >= len(lines):
                top = last_top(roll, chunk[0][0])           # the last page: where the source's roll stops
            for n, (_, image) in enumerate(chunk):
                ink[top + 32 * n:top + 32 * n + 24, :] |= image[:, :msx_picture.WIDTH]
            out.append((gg_credits.page_frame(roll, chunk[0][0]), ink))
    return out


def build(source):
    """(credits.bin, layout.h defines, report)."""
    roll = staff_roll.decode((source / 'original.smc').read_bytes())
    shown = pages(roll)
    records, boxes, before = [], [], np.zeros((msx_picture.HEIGHT, msx_picture.WIDTH), dtype=np.uint8)
    for _, ink in shown:
        after = layer(ink)
        records.append(msx_figures.explicit_record(before, after) or bytes(2))
        boxes += rows(after)
        before = after
    data = msx_figures.stream(records)
    defines = dict(CREDITS_PAGES=len(shown),
                   CREDITS_FRAMES='{' + ','.join(str(frame) for frame, _ in shown) + '}',
                   CREDITS_BOX='{' + ','.join(map(str, boxes)) + '}')
    return data, defines, dict(pages=len(shown), bytes=len(data), frames=[frame for frame, _ in shown])
