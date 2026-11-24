#!/usr/bin/env python3
"""The MSX's blades ($103A $1E closes the picture, $14 opens the next one; docs/msx.md).

As the Game Gear's (gg_scene.blades, measured on the source: two opposite blades turn counterclockwise
from the line up and right of the middle at a steady speed, half a turn in BLADE_FRAMES frames), the
screen is cut into 8x8 cells and a cell goes when the blades pass its middle, taken back to the source's
256x224 screen (the MSX shows its lines CROP_TOP on).

blades.bin: per cell in the order the blades pass them, the cell (2 bytes, little-endian: row * 32 + column;
27 rows, the last 4 lines tall) and the frame (1 byte).
"""
import numpy as np

import msx_picture

BLADE_FRAMES = 85
BLADE_RAY = 45                          # degrees
LEADS = (6, 30)                         # frames from $1E to the closing, from the next picture to the opening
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


def build():
    return b''.join(cell.to_bytes(2, 'little') + bytes([frame]) for frame, cell in order())


def defines():
    return dict(BLADE_CELLS=COLUMNS * ROWS, BLADE_FRAMES=BLADE_FRAMES, BLADE_CLOSE_LEAD=LEADS[0],
                BLADE_OPEN_LEAD=LEADS[1])
