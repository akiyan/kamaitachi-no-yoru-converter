"""Picture effect $0B ($03:9646): the round vignette of the flashbacks.

The handler decompresses an overlay for BG2 and subtracts it from the picture:

* table: eight bytes per variant at $5F:C992 ($0B variant 0, $37 variant 1): tile
  pointer, tilemap pointer (three bytes each) and the tile byte count. Both blocks
  use the compression of picture effect $30 (the routine $03:A992 copies to WRAM).
* tilemap: 32x28 BG2 entries; the handler adds $180 to each (the tiles go $1800
  words above the BG2 character base), all palette 0.
* colors: nine BGR15 words at $03:9751, a gray ramp seen in CGRAM 4 and 8-15
  (MesenCE, 2026-11-22). Color 0 is transparent and subtracts nothing.
* color math: $037B = $8102 puts BG2 on the subscreen and subtracts it from BG1
  only, so the text and the people stay as they are. Outside the circle the
  overlay is white and the picture goes black.

The effect starts and ends while the screen is black, before the background
transition that shows the picture ($103A 11, then $1027).
"""
from __future__ import annotations

import numpy as np

from picture_effect_30 import decompress, lorom

TABLE = 0x5FC992
PALETTE = 0x039751
TILE_OFFSET = 0x180
COLOR_INDEX = (4, 8, 9, 10, 11, 12, 13, 14, 15)   # where the nine words are seen


def _pointer(rom: bytes, at: int) -> int:
    pos = lorom(at)
    return rom[pos] | rom[pos + 1] << 8 | rom[pos + 2] << 16


def overlay(rom: bytes, variant: int = 0) -> np.ndarray:
    """The subtracted color of each screen pixel: (224, 256, 3) BGR15 components as R, G, B."""
    entry = TABLE + 8 * variant
    tiles = decompress(rom, _pointer(rom, entry))
    tilemap = decompress(rom, _pointer(rom, entry + 3))
    size = int.from_bytes(rom[lorom(entry + 6):lorom(entry + 6) + 2], 'little')
    tiles = tiles[:size]
    pos = lorom(PALETTE)
    words = [int.from_bytes(rom[pos + 2 * i:pos + 2 * i + 2], 'little') for i in range(len(COLOR_INDEX))]
    colors = np.zeros((16, 3), np.int16)
    for index, word in zip(COLOR_INDEX, words):
        colors[index] = (word & 31, word >> 5 & 31, word >> 10 & 31)
    out = np.zeros((224, 256, 3), np.int16)
    for cell in range(32 * 28):
        word = int.from_bytes(tilemap[2 * cell:2 * cell + 2], 'little')
        tile = word & 0x3FF                       # before the handler's +$180: an index into the block
        if tile * 32 + 32 > len(tiles):
            raise ValueError(f'Overlay tile {tile} is outside the decompressed tiles')
        data = tiles[tile * 32:tile * 32 + 32]
        hflip, vflip = word >> 14 & 1, word >> 15 & 1
        cy, cx = divmod(cell, 32)
        for y in range(8):
            row = 7 - y if vflip else y
            planes = data[row * 2], data[row * 2 + 1], data[16 + row * 2], data[16 + row * 2 + 1]
            for x in range(8):
                bit = 7 - x
                index = sum((plane >> bit & 1) << k for k, plane in enumerate(planes))
                out[cy * 8 + y, cx * 8 + (7 - x if hflip else x)] = colors[index]
    return out


def apply(picture: np.ndarray, subtract: np.ndarray) -> np.ndarray:
    """Subtract the overlay from an RGB picture decoded as round(c * 255 / 31)."""
    levels = np.rint(picture.astype(np.float64) * 31 / 255).astype(np.int16)
    result = np.clip(levels - subtract, 0, 31)
    return np.rint(result * 255 / 31).astype(np.uint8)
