#!/usr/bin/env python3
"""The staff roll for the Game Gear, page by page over the ending pictures (docs/gg.md).

The source scrolls its roll (common/staff_roll.py: 24-pixel glyph lines from
bank $5E) one pixel every 3 frames over the ending pictures on a layer of its
own. The Game Gear has one background layer and no vertical scroll of a part of
it; redrawing every cell under the roll at each pixel is far beyond a frame. So
(decided 2026-11-22) the roll shows a section at a time, the source's glyphs at
their size, as text over the pictures (the text's ink, color 15 with its shadow).

- Sections are the source's groups of lines between its blank rows (a role and
  its names). A page holds up to LINES_PER_PAGE lines, 32 pixels apart as in the
  source; longer sections take two pages. Pages are centered vertically.
- Lines keep half the source's indents from the section's left edge. A line
  wider than the window moves left, then has its gaps between glyphs narrowed
  and its emptiest columns dropped (up to a tenth), and is split at its widest
  gap when that is not enough ("株式会社 チュンソフト").
- A page shows when the first line of it would reach the middle of the source's
  screen (the scroll's frame: START + 3 x pixel, plus the source's slower pixels,
  staff_roll's pixel_frames: the picture loads and the last scene's snow hold its
  roll up). It goes when its last line would be half out at the top (2026-11-25,
  the user), unless the next page comes first (the pages of one section); the
  last ("制作・著作") stays, as the source's last two lines. shown() lists the pages
  with an empty one at each such clearing.
- gg_roll keeps the ending's picture changes off the pages' appearances.

transitions() gives, from each page to the next, the cells whose ink or shadow
changes, with the cell's 8 ink bytes (text.c writes them and rewrites the cell).
"""
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import staff_roll  # noqa: E402

WIDTH, HEIGHT, COLUMNS, ROWS = 160, 144, 20, 18
LINES_PER_PAGE = 4
LEFT, RIGHT = 2, 157            # ink columns (the shadow reaches RIGHT + 1)
SQUEEZE = 0.1                   # of a line's columns that may be dropped to fit (the emptiest ones)
INDENT = 0.5                    # of the source's indent from the section's left edge
GAP = 2                         # narrowest gap between glyphs when a line is narrowed
SCREEN_MIDDLE = 124             # scroll pixels from a row's transfer to its line's middle at the source's center
SCREEN_TOP = 236                # ... to its line's middle at the top edge of the source's screen (half gone)
BANK = 0x4000


def line_image(line):
    """A staff line as a (24, 256) bool image at the source's columns."""
    image = np.zeros((24, 256), dtype=bool)
    for r, row in enumerate(line['map']):
        for c, t in enumerate(row):
            if not t:
                continue
            data = bytes.fromhex(line['tiles'][t - 1])
            for y in range(8):
                for x in range(8):
                    image[r * 8 + y, c * 8 + x] = data[y] >> (7 - x) & 1
    return image


def gaps(image):
    """(start, end) of the empty column runs between inked columns."""
    used = image.any(axis=0)
    columns = np.flatnonzero(used)
    out, start = [], None
    for x in range(columns[0], columns[-1] + 1):
        if not used[x] and start is None:
            start = x
        elif used[x] and start is not None:
            out.append((start, x))
            start = None
    return out


def crop(image):
    columns = np.flatnonzero(image.any(axis=0))
    return image[:, columns[0]:columns[-1] + 1]


def narrow(ink, width):
    """The (cropped) line narrowed to `width` columns: its gaps closed down to GAP, then its emptiest
    columns dropped (at most SQUEEZE of them, never two side by side), or None if that is not enough."""
    keep = np.ones(ink.shape[1], dtype=bool)
    runs = gaps(ink)
    excess = ink.shape[1] - width
    while excess > 0 and runs:
        length, a, b = max((int(keep[a:b].sum()), a, b) for a, b in runs)
        if length <= GAP:
            break
        keep[max(x for x in range(a, b) if keep[x])] = False
        excess -= 1
    if excess > SQUEEZE * ink.shape[1]:
        return None
    weight = ink.sum(axis=0)
    for x in sorted(range(1, ink.shape[1] - 1), key=lambda x: (weight[x], x)):
        if excess <= 0:
            break
        if keep[x] and keep[x - 1] and keep[x + 1]:
            keep[x] = False
            excess -= 1
    return ink[:, keep] if excess <= 0 else None


def fitted(image, x):
    """[(ink, x)] of a source line at x: moved left, narrowed or split at its widest gap to end by RIGHT."""
    ink = crop(image)
    if ink.shape[1] <= RIGHT + 1 - x:
        return [(ink, x)]
    if ink.shape[1] <= RIGHT + 1 - LEFT:
        return [(ink, RIGHT + 1 - ink.shape[1])]
    narrowed = narrow(ink, RIGHT + 1 - LEFT)
    if narrowed is not None:
        return [(narrowed, LEFT)]
    a, b = max(gaps(ink), key=lambda g: g[1] - g[0])
    return fitted(ink[:, :a], x) + fitted(ink[:, b:], x)


def sections(roll):
    """[[(row index, line number)]] of the source's line groups."""
    out, group = [], []
    for row, line in enumerate(roll['rows']):
        if line is None:
            if group:
                out.append(group)
            group = []
        else:
            group.append((row, line))
    return out + ([group] if group else [])


def page_frame(roll, row, at=SCREEN_MIDDLE):
    """Frame from the roll's start at which the line sent in `row` reaches the source's center (with the
    source's slower pixels, roll['pixel_frames']: frames from the pixel before); at=SCREEN_TOP: at which it
    is half gone at the top."""
    pixel = roll['first_row_pixels'] + roll['row_pixels'] * row + at
    slow = sum(frames - roll['frames_per_pixel'] for at, frames in roll.get('pixel_frames', {}).items() if at <= pixel)
    return roll['start_delay_frames'] + roll['frames_per_pixel'] * pixel + slow


def pages(roll):
    """[(frame, ink (144, 160) bool, gone)] of every page: shown when its first line reaches the source's
    center, gone when its last line is half out at the top of the source's screen."""
    out = []
    for group in sections(roll):
        images = [(row, line_image(roll['lines'][line])) for row, line in group]
        left = min(int(np.flatnonzero(image.any(axis=0))[0]) for _, image in images)
        lines = []
        for row, image in images:
            start = int(np.flatnonzero(image.any(axis=0))[0])
            for ink, x in fitted(image, LEFT + round((start - left) * INDENT)):
                lines.append((row, ink, x))
        count = -(-len(lines) // LINES_PER_PAGE)
        size = -(-len(lines) // count)
        for k in range(0, len(lines), size):
            chunk = lines[k:k + size]
            page = np.zeros((HEIGHT, WIDTH), dtype=bool)
            top = (HEIGHT - (32 * len(chunk) - 8)) // 2
            for n, (_, ink, x) in enumerate(chunk):
                page[top + 32 * n:top + 32 * n + 24, x:x + ink.shape[1]] |= ink
            out.append((page_frame(roll, chunk[0][0]), page, page_frame(roll, chunk[-1][0], SCREEN_TOP)))
    return out


def shown(roll):
    """[(frame, ink)] as the Game Gear shows them: every page, and an empty one where a page's last line
    leaves the source's screen before the next page comes (not between the pages of one section; the
    last page stays, as the source's last lines)."""
    out = []
    listed = pages(roll)
    for k, (frame, ink, gone) in enumerate(listed):
        out.append((frame, ink))
        if k + 1 < len(listed) and gone < listed[k + 1][0]:
            out.append((gone, np.zeros_like(ink)))
    return out


def page_frames(rom):
    """The frame from the roll's start at which every page shows (gg_roll times the pictures by them)."""
    return [frame for frame, _, _ in pages(decode(rom))]


def shadowed(ink):
    """Ink or shadow (1 pixel right, down and down-right), as compose_cell draws."""
    out = ink.copy()
    out[:, 1:] |= ink[:, :-1]
    out[1:, :] |= ink[:-1, :]
    out[1:, 1:] |= ink[:-1, :-1]
    return out


def cell_bytes(ink, cell):
    """The 8 ink bytes of a cell (a byte a row, bit 7 the left pixel)."""
    r, c = divmod(cell, COLUMNS)
    block = ink[r * 8:r * 8 + 8, c * 8:c * 8 + 8]
    return bytes(int(''.join('1' if v else '0' for v in row), 2) for row in block)


def transitions(pages_ink):
    """For each page, from the one before (none before the first): [(cell, inked, 8 ink bytes)] of the
    cells whose ink or shadow changes."""
    out, before = [], np.zeros((HEIGHT, WIDTH), dtype=bool)
    for ink in pages_ink:
        old, new = shadowed(before), shadowed(ink)
        changes = []
        for cell in range(ROWS * COLUMNS):
            r, c = divmod(cell, COLUMNS)
            box = (slice(r * 8, r * 8 + 8), slice(c * 8, c * 8 + 8))
            if (old[box] != new[box]).any() or (before[box] != ink[box]).any():
                changes.append((cell, bool(new[box].any()), cell_bytes(ink, cell)))
        out.append(changes)
        before = ink
    return out


def pack(changes_list):
    """The transitions as bytes, none across a bank: (bank, offset, count) of each."""
    data, places = bytearray(), []
    for changes in changes_list:
        size = 10 * len(changes)
        if len(data) % BANK + size > BANK:
            data += bytes(-len(data) % BANK)
        places.append((*divmod(len(data), BANK), len(changes)))
        for cell, inked, ink in changes:
            data += (cell | (0x8000 if inked else 0)).to_bytes(2, 'little') + ink
    return bytes(data), places


def decode(rom):
    """staff_roll's roll with the source's slower pixels."""
    roll = staff_roll.decode(rom)
    roll['pixel_frames'] = {int(k): v for k, v in json.loads(staff_roll.TIMING.read_text())['pixel_frames'].items()}
    return roll


def build(source, output):
    roll = decode((source / 'original.smc').read_bytes())
    listed = shown(roll)
    data, places = pack(transitions([ink for _, ink in listed]))
    output.mkdir(parents=True, exist_ok=True)
    (output / 'credits.bin').write_bytes(data)
    np.savez_compressed(output / 'pages.npz', **{f'page_{k}': ink for k, (_, ink) in enumerate(listed)})
    report = dict(format='kamaitachi-gg-credits', version=1, pages=len(listed), bytes=len(data),
                  frames=[frame for frame, _ in listed],
                  places=[dict(bank=b, offset=o, count=n) for b, o, n in places])
    (output / 'credits.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def defines(report):
    """layout.h values for text.c: every page's frame from the roll's start, bank (from CREDITS_BANK),
    address in slot 2 and number of changed cells."""
    rows = ','.join(f'{{{f},{p["bank"]},{0x8000 + p["offset"]},{p["count"]}}}'
                    for f, p in zip(report['frames'], report['places']))
    return dict(CREDITS_PAGES=report['pages'], CREDITS_TABLE='{' + rows + '}')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))
