#!/usr/bin/env python3
"""The MSX's blades ($103A $1E closes the picture, $14 opens the next one; docs/msx.md).

As the Game Gear's (gg_scene.blades, measured on the source: two opposite blades turn counterclockwise
from the line up and right of the middle at a steady speed, half a turn in BLADE_FRAMES frames), the
screen is cut into 8x8 cells and a cell goes when the blades pass its middle, taken back to the source's
256x224 screen (the MSX shows its lines CROP_TOP on).

The round iris ($0C closes the picture, $0D opens the next one) goes the same way: the source's circle
around (128, 112), its radius from 255 down by 4 a frame or from 0 up (converter/md/iris.py runs the
source's routine for each radius's lines), a cell going when the circle passes its middle, in IRIS_FRAMES
frames (the cells it never passes on the last).

blades.bin: three tables (the blades', the iris's closing, its opening), each per cell in the order it goes
the cell (2 bytes, little-endian: row * 32 + column; 27 rows, the last 4 lines tall) and the frame (1 byte).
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
COLUMNS, ROWS = msx_picture.WIDTH // 8, (msx_picture.HEIGHT + 7) // 8


def order():
    """[(frame, cell)] in the order the blades pass the cells."""
    out = []
    for row in range(ROWS):
        for column in range(COLUMNS):
            middle_y = min(row * 8 + 4, msx_picture.HEIGHT - 1)
            x = column * 8 + 4 - 128
            y = middle_y + msx_picture.CROP_TOP - 112
            turn = (np.degrees(np.arctan2(-y, x)) - BLADE_RAY) % 180
            out.append((min(int(turn / 180 * BLADE_FRAMES), BLADE_FRAMES - 1), row * COLUMNS + column))
    return sorted(out)


def iris(windows, opening):
    """[(frame, cell)] in the order the iris passes the cells' middles. windows: per frame the source's 224
    (left, right) pairs of the circle shown (md iris.windows of the frame's radius)."""
    out = []
    for row in range(ROWS):
        for column in range(COLUMNS):
            x = column * 8 + 4
            y = min(row * 8 + 4, msx_picture.HEIGHT - 1) + msx_picture.CROP_TOP
            frame = next((f for f, lines in enumerate(windows) if (lines[y][0] <= x <= lines[y][1]) == opening),
                         IRIS_FRAMES)
            out.append((frame, row * COLUMNS + column))
    return sorted(out)


def iris_windows(rom, opening):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'md'))
    import iris as source_iris
    return [source_iris.windows(rom, radius)
            for radius in (source_iris.OPEN_RADII if opening else source_iris.CLOSE_RADII)]


def build(rom=None):
    """blades.bin; without the ROM the iris's tables go as the blades' (no way has one then)."""
    tables = [order()]
    for opening in (False, True):
        tables.append(iris(iris_windows(rom, opening), opening) if rom is not None else order())
    return b''.join(cell.to_bytes(2, 'little') + bytes([min(frame, 255)]) for table in tables for frame, cell in table)


def defines():
    return dict(BLADE_CELLS=COLUMNS * ROWS, BLADE_FRAMES=BLADE_FRAMES, BLADE_CLOSE_LEAD=LEADS[0],
                BLADE_OPEN_LEAD=LEADS[1], IRIS_FRAMES=IRIS_FRAMES, IRIS_OPEN_LEAD=IRIS_LEADS[1])
