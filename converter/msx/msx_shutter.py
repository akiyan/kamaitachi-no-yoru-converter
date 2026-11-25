#!/usr/bin/env python3
"""The camera flash's shutter ($103A $11) on the MSX: rings of a circle about the picture's middle as VDP
rectangles (docs/msx.md).

The source's flash (the photo scene, measured frame by frame on 2026-11-25 from its first circle, 18
frames after the press): the picture in a circle closing to its middle, black outside (radius 104, 80, 56,
2 frames each), white (2 frames), gray (2 frames), then a circle opening from the middle (radius 32 for 3
frames, then 48, 64, 80, 96, 112, 2 frames each) with the picture inside, washed towards white and
clearing, and the gray outside darkening to black (5-bit 24, 12, 8, 4, 2, 0), then the whole picture. Its
centre is the picture's (128, 112).

The MSX (scene.c, shutter.c) keeps the screen as it was in one of its two shown pages and draws the circle in
the other: a ring of the closing circle is filled with an outside colour (entry 13, the selected text's, free
meanwhile) and the text put back over it from page 2, a ring of the opening circle is copied back from the
page kept. The first ring is drawn before it shows and the pages change (at a frame's start), and so does
the whole picture at the end: no ring 112 to the edges.

The circle goes by pairs of rows (its distance from the pair's middle): a ring takes about half the VDP's
commands. A rectangle's command is ready in the ROM but for its pages' bytes (shutter.c sends it as it is):
setting a command up from (x, y, width, height) took the Z80 about 1,000 cycles a rectangle, more than the
VDP's own time (2026-11-25; a ring of 126 rectangles took 3 frames).

shutter.bin: per ring (RINGS' order) the offset of its commands, then per closing ring (the first CLOSING)
the offset of its rectangles; then per ring its count (1 byte) and its commands: a closing ring's HMMV from
R#36 (DX, DY low, NX, NY, CLR, ARG, CMD: 10 bytes, DY's high byte the page), an opening ring's HMMM from
R#32 (SX, SY low, DX, DY low, NX, NY, CLR, ARG, CMD: 13 bytes); a closing ring's rectangles (x / 2, y,
width / 2, height: the MSX's rows, even columns) for its text.
"""
import msx_picture

CENTRE = (128, 112 - msx_picture.CROP_TOP)
# (inner, outer) radii of the rings the flash draws, None: to the screen's edges
RINGS = ((104, None), (80, 104), (56, 80), (32, 56), (32, 48), (48, 64), (64, 80), (80, 96), (96, 112))
ROWS = 2                                # the rows of a step of the circle
CLOSING = 4                             # RINGS' closing circle's (filled), then the opening's (copied back)
OUTSIDE = 0xDD                          # entry 13 in both pixels of a byte
HMMV, HMMM = 0xC0, 0xD0


def spans(inner, outer, y):
    """[(x0, x1)] (even, x1 excluded) of the ROWS rows from y whose pixels' distance from CENTRE (from the rows'
    middle) is in [inner, outer)."""
    cx, cy = CENTRE
    dy = y + ROWS / 2 - cy
    out, start = [], None
    for x in range(0, msx_picture.WIDTH, 2):
        # a pair of pixels is in the ring if either is (filled outwards: no gap between two rings)
        d = min(((x + k + 0.5 - cx) ** 2 + dy * dy) ** 0.5 for k in (0, 1))
        inside = d >= inner and (outer is None or d < outer)
        if inside and start is None:
            start = x
        if not inside and start is not None:
            out.append((start, x))
            start = None
    if start is not None:
        out.append((start, msx_picture.WIDTH))
    return out


def rects(inner, outer):
    """[(x, y, width, height)] covering the ring, rows of the same spans merged."""
    out, open_ = [], {}
    for y in range(0, msx_picture.HEIGHT + ROWS, ROWS):
        row = set(spans(inner, outer, y)) if y < msx_picture.HEIGHT else set()
        for span in list(open_):
            if span not in row:
                first = open_.pop(span)
                out.append((span[0], first, span[1] - span[0], y - first))
        for span in row:
            open_.setdefault(span, y)
    return sorted(out, key=lambda r: (r[1], r[0]))


def command(ring, rect):
    """A rectangle's command bytes (but its pages')."""
    x, y, w, h = rect
    size = bytes([w & 0xFF, w >> 8, h, 0])
    if ring < CLOSING:
        return bytes([x, 0, y]) + size + bytes([OUTSIDE, 0, HMMV])
    return bytes([x, 0, y, x, 0, y]) + size + bytes([0, 0, HMMM])


def build():
    """shutter.bin."""
    parts = []
    for k, (inner, outer) in enumerate(RINGS):
        rs = rects(inner, outer)
        if len(rs) > 255:
            raise ValueError(f'A shutter ring of {len(rs)} rectangles')
        parts.append(bytes([len(rs)]) + b''.join(command(k, r) for r in rs))
    for inner, outer in RINGS[:CLOSING]:
        rs = rects(inner, outer)
        parts.append(bytes([len(rs)]) + b''.join(bytes([x // 2, y, w // 2, h]) for x, y, w, h in rs))
    at, offsets = 2 * len(parts), []
    for part in parts:
        offsets.append(at)
        at += len(part)
    data = b''.join(o.to_bytes(2, 'little') for o in offsets) + b''.join(parts)
    if len(data) > 0x4000:
        raise ValueError('shutter.bin takes more than a bank')
    return data


def defines():
    return dict(SHUTTER_RINGS=len(RINGS), SHUTTER_CLOSING=CLOSING)
