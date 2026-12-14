"""The flashback lens on the one conversion of each background (picture effects $0B and $37).

The source subtracts a round gray overlay from the picture (decoder/tools/picture_effect_0b.py).
The MD darkens the converted picture's pixels as it loads them (main.c lensRow), only with colors
that the picture already has. Each converted block holds the following parts; rom_banks.py
keeps only the colours with the picture and shares equal shapes in the fixed area:

* per palette, the color that replaces a color in a state, once for a byte's left pixel (indexed
  color << 4 | state, the color in the high nibble) and once for its right one (state << 4 |
  color): 2 x 4 x 256 bytes. The two places of the checkerboard may take two colors, so their
  mix comes close to the step;
* per cell, CELL_NONE, CELL_BLACK or 1 + the number of its mask: 896 words;
* the masks, eight long words each: a nibble per pixel, 0 leaves it, BLACK clears it, the others
  are a darkening step and the pixel's place in a checkerboard. The nibbles of each byte are
  swapped: then both indexes come from the pixels and the mask without a shift, and the 68000
  darkens a picture within the frames the source takes to load it.
"""
import struct

import numpy as np

CLEAR, BLACK = 0, 15
STEPS = 7                       # (16 states - CLEAR - BLACK) / the two places of the checkerboard
INVISIBLE = 1                   # 1/31 is below the MD's 3 bits per component
FULL = 31
SOURCE_STEPS = 4                # from this step out the rim is as dark as on the source's screen
CELLS = 32 * 28
CELL_NONE, CELL_BLACK = 0, 0xFFFF
MD_DAC = np.array([0, 49, 87, 119, 146, 174, 206, 255], float)
WEIGHT = np.sqrt([0.30, 0.59, 0.11])
CHECKER_PENALTY = 0.06          # prefer colors near each other to a coarse checkerboard


def states(subtract):
    """(subtraction of each step, 224x256 states) of an overlay (224, 256, 3)."""
    if (subtract[..., :1] != subtract).any():
        raise ValueError('The lens overlay is not gray')
    amount = subtract[..., 0]
    steps = [int(v) for v in np.unique(amount) if INVISIBLE < v < FULL]
    if len(steps) > STEPS:
        raise ValueError('The lens has too many steps for a nibble per pixel')
    y, x = np.indices(amount.shape)
    result = np.full(amount.shape, CLEAR, np.uint8)
    for k, value in enumerate(steps):
        at = amount == value
        result[at] = 1 + 2 * k + ((x + y) & 1)[at]
    result[amount == FULL] = BLACK
    return steps, result


def mask_cells(state):
    """Per cell CELL_NONE, CELL_BLACK or 1 + its mask's number, and those masks (eight
    32-bit rows with the left pixel in the high nibble, as tiles are stored)."""
    cells, masks = [], []
    for cell in range(CELLS):
        y, x = cell // 32 * 8, cell % 32 * 8
        block = state[y:y + 8, x:x + 8]
        if (block == CLEAR).all():
            cells.append(CELL_NONE)
        elif (block == BLACK).all():
            cells.append(CELL_BLACK)
        else:
            masks.append([int(''.join(format(int(v), 'x') for v in row), 16) for row in block])
            cells.append(len(masks))
    return cells, masks


def picture_colors(tiles, tilemap, levels):
    """Per palette {color: the mean of the source's levels (0..31 RGB) where a converted picture
    has that color}. levels: the source picture (224, 256, 3)."""
    total, count = np.zeros((4, 16, 3)), np.zeros((4, 16))
    for cell, word in enumerate(tilemap):
        # The masks are in screen coordinates, so a lens picture's patterns are never flipped.
        if word & 0x1800:
            raise ValueError('A background under the lens has flipped tiles')
        at, row = (word & 0x07FF) * 32, word >> 13 & 3
        data = np.frombuffer(bytes(tiles[at:at + 32]), np.uint8)
        colors = np.stack([data >> 4, data & 15], 1).ravel()
        y, x = cell // 32 * 8, cell % 32 * 8
        np.add.at(total[row], colors, levels[y:y + 8, x:x + 8].reshape(64, 3))
        np.add.at(count[row], colors, 1)
    return [{int(color): total[row, color] / count[row, color] for color in np.nonzero(count[row])[0]}
            for row in range(4)]


def remap(palette, colors, steps):
    """Four tables of 256: (state << 4 | color) -> color, from the colors the picture uses and
    color 0, which shows the black backdrop. The colors reserved for people and text are never
    used by a picture, so the lens never takes them.

    colors: picture_colors. The innermost step darkens the MD's color by the share the source
    loses, so the circle has no edge; toward the outside the target becomes the source's screen,
    which is darker than the MD's DAC shows the same levels."""
    words = np.array(palette)
    shown = MD_DAC[np.stack([words >> shift & 7 for shift in (1, 5, 9)], -1)]
    tables = []
    for row in range(4):
        table = list(range(16)) * 16                # what is not in the picture stays
        table[BLACK << 4:] = [0] * 16
        choices = np.array([0] + sorted(set(colors[row]) - {0}))
        candidates = shown[row, choices].copy()
        candidates[0] = 0
        mixed = (candidates[:, None] + candidates[None]) / 2
        coarse = CHECKER_PENALTY * (((candidates[:, None] - candidates[None]) * WEIGHT) ** 2).sum(2)
        for color in sorted(set(colors[row]) - {0}):
            level = np.asarray(colors[row][color], float)
            for k, value in enumerate(steps):
                left = np.maximum(level - value, 0)
                share = shown[row, color] * left / np.maximum(level, 1e-6)
                outer = min(1.0, (k + 1) / SOURCE_STEPS)
                wanted = share * (1 - outer) + left * 255 / 31 * outer
                cost = (((mixed - wanted) * WEIGHT) ** 2).sum(2) + coarse
                first, second = np.unravel_index(int(cost.argmin()), cost.shape)
                table[(1 + 2 * k) << 4 | color] = int(choices[first])
                table[(2 + 2 * k) << 4 | color] = int(choices[second])
        tables.append(table)
    return tables


def block(state, tables):
    """A lens for rom_banks.lens_blocks: the tables, the cells, then the masks."""
    cells, masks = mask_cells(state)
    rows = b''.join(struct.pack('>8I', *mask) for mask in masks)
    left = bytes(table[(i & 15) << 4 | i >> 4] << 4 for table in tables for i in range(256))
    right = bytes(value for table in tables for value in table)
    return left + right + struct.pack(f'>{CELLS}H', *cells) + bytes((b >> 4 | b << 4) & 0xFF for b in rows)


def sources(pictures):
    """Lines for back_img.h and back_img.c. pictures: the background of each lens, lens n is
    pictures[n - 1]. The blocks' addresses come with the pages (back_lens_data, bank_img.h)."""
    if not pictures:
        return ['#define BACK_LENSES 0'], []
    return ([f'#define BACK_LENSES {len(pictures)}', f'#define LENS_CELL_BLACK 0x{CELL_BLACK:04X}',
             'extern const u16 back_lens_bg[BACK_LENSES];'],
            ['const u16 back_lens_bg[BACK_LENSES] = {' + ','.join(str(v) for v in pictures) + '};'])
