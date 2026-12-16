#!/usr/bin/env python3
"""The MSX's blades ($103A $1E closes the picture, $14 opens the next one; docs/msx.md).

As the Game Gear's (gg_scene.blades, measured on the source: two opposite blades turn counterclockwise
from the line up and right of the middle at a steady speed, half a turn in BLADE_FRAMES frames), taken back
to the source's 256x224 screen (the MSX shows its lines CROP_TOP on). SCREEN5 is a bitmap, so the shape goes
by the screen's own units, not cells: a byte (2 pixels) across and a band of BAND lines down, each going at
the frame the blades pass its middle. The VDP draws them as rectangles (HMMV black to close, HMMM from the
picture's page to open), so the cost is the rectangles: the frames are taken STEP at a time, and a step's
bytes of a band that go together are one rectangle. With BAND 4 and STEP 2 the blades take about as many
rectangles (1,629, at most 52 a step) as the 8x8 cells took commands before, the shape 4 times finer across
and twice down, so the effect keeps the source's speed.

The round iris ($0C closes the picture, $0D opens the next one) goes the same way: the source's circle
around (128, 112), its radius from 255 down by 4 a frame or from 0 up (converter/md/iris.py runs the
source's routine for each radius's lines), a byte going when the circle passes its middle, in IRIS_FRAMES
frames (the bytes it never passes on the last).

blades.bin: three tables (the blades', the iris's closing, its opening; BLADE_TABLES their offsets), each a run
of steps in the order of their frames: the frame (1 byte), the count of rectangles (1 byte), then each
rectangle as its band, its first byte and its width in bytes (1 byte each); 0xFF ends the table. All three
are in one bank (the runtime reads them through the data window).
"""
from pathlib import Path
import sys

import numpy as np

import msx_picture

BLADE_FRAMES = 85
BLADE_RAY = 45                          # degrees
LEADS = (6, 30)                         # frames from $1E to the closing, from the next picture to the opening
IRIS_FRAMES = 64
IRIS_LEADS = (4, 1)                     # from $0C to the closing (gg_scene.IRIS_LEAD), from the picture to the opening
BAND, STEP = 4, 2                       # lines of a band (a power of 2: the runtime shifts); frames of a step
BYTES, BANDS = msx_picture.WIDTH // 2, (msx_picture.HEIGHT + BAND - 1) // BAND
END = 0xFF
BANK = 0x4000


def middles(band):
    """(the bytes' middle x, the band's middle line on the source's screen)."""
    line = min(band * BAND + BAND // 2, msx_picture.HEIGHT - 1)
    return np.arange(BYTES) * 2 + 1, line + msx_picture.CROP_TOP


def blade_frames():
    """[band][byte] the frame the blades pass the middle."""
    out = []
    for band in range(BANDS):
        x, y = middles(band)
        turn = (np.degrees(np.arctan2(-(y - 112), x - 128)) - BLADE_RAY) % 180
        out.append(np.minimum((turn / 180 * BLADE_FRAMES).astype(int), BLADE_FRAMES - 1))
    return out


def iris_frames(windows, opening):
    """[band][byte] the frame the iris passes the middle (shown for an opening, hidden for a closing), IRIS_FRAMES
    where it never does. windows: per frame the source's 224 (left, right) pairs of the circle shown."""
    out = []
    for band in range(BANDS):
        x, y = middles(band)
        frame = np.full(BYTES, IRIS_FRAMES)
        for f in reversed(range(len(windows))):
            left, right = windows[f][y]
            frame[((left <= x) & (x <= right)) == opening] = f
        out.append(frame)
    return out


def steps(frames):
    """{step's first frame: [(band, first byte, bytes)]}: each band's runs of bytes going in the same step."""
    out = {}
    for band, row in enumerate(frames):
        step = np.asarray(row) // STEP * STEP
        start = 0
        for i in range(1, BYTES + 1):
            if i == BYTES or step[i] != step[start]:
                out.setdefault(int(step[start]), []).append((band, start, i - start))
                start = i
    return dict(sorted(out.items()))


def table(frames):
    data = bytearray()
    for frame, rects in steps(frames).items():
        if len(rects) > 255 or frame >= END:
            raise ValueError(f'A step of {len(rects)} rectangles at frame {frame}')
        data += bytes([frame, len(rects)]) + b''.join(bytes(r) for r in rects)
    return bytes(data + bytes([END]))


def iris_windows(rom, opening):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'md'))
    import iris as source_iris
    return [source_iris.windows(rom, radius)
            for radius in (source_iris.OPEN_RADII if opening else source_iris.CLOSE_RADII)]


def tables(rom=None):
    """The three tables; without the ROM the iris's go as the blades' (no way has one then)."""
    out = [table(blade_frames())]
    for opening in (False, True):
        out.append(table(iris_frames(iris_windows(rom, opening), opening)) if rom is not None else out[0])
    return out


def build(rom=None):
    """blades.bin (the tables one after another, in one bank)."""
    data = b''.join(tables(rom))
    if len(data) > BANK:
        raise ValueError(f'The blades\' tables take {len(data)} bytes, more than a bank')
    return data


def defines(rom=None):
    sizes = [len(t) for t in tables(rom)]
    offsets = [sum(sizes[:k]) for k in range(3)]
    return dict(BLADE_TABLES='{' + ','.join(map(str, offsets)) + '}', BLADE_BAND=BAND,
                BLADE_BAND_SHIFT=BAND.bit_length() - 1, BLADE_FRAMES=BLADE_FRAMES,
                BLADE_CLOSE_LEAD=LEADS[0], BLADE_OPEN_LEAD=LEADS[1], IRIS_FRAMES=IRIS_FRAMES,
                IRIS_OPEN_LEAD=IRIS_LEADS[1])
