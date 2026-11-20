"""Picture effect $30 ($03:D2D3): the flapping curtains of the guest room.

The handler loads an overlay for BG2 from the ROM and swaps the curtain tiles:

* tiles: resource 4 of the effect table at $03:A8DA, i.e. $04:C004, compressed
  with the routine the game copies to WRAM $7E:24F6 (literal runs and back
  references). The first $800 bytes are static tiles $00-$3F; $03:D55D lists
  the curtain cels: left tiles $40-$7D from $0800 and $0FC0, right tiles
  $7E-$D3 from $1780 and $2240. Cels 2 and 5 are blank.
* tilemap: $04:DD73, same compression, 32x28 BG2 entries. Curtain cells use
  palette 7 with the priority bit, so they cover the room picture on BG1.
* palette: 16 BGR15 colors at $04:DF07 (CGRAM row 7).
* timing: $03:D50C walks the (delay, cel) pairs at $03:D575 until a byte with
  bit 7; each entry waits delay + 1 frames, then shows the cel.
"""
from __future__ import annotations

import numpy as np

TILES = 0x04C004
TILEMAP = 0x04DD73
PALETTE = 0x04DF07
SCRIPT = 0x03D575
CELS = {0: 0x0800, 1: 0x0FC0, 3: 0x1780, 4: 0x2240}
SIDES = {'left': (range(0x40, 0x7E), 0x7C0), 'right': (range(0x7E, 0xD4), 0xAC0)}


def lorom(address: int) -> int:
    return ((address >> 16) & 0x7F) * 0x8000 + (address & 0x7FFF)


def decompress(rom: bytes, pointer: int, limit: int = 0x10000) -> bytes:
    """Decode the format of the WRAM routine at $7E:24F6.

    $01-$7F: copy that many literal bytes. $80-$FF: copy (next byte + 1) bytes
    from 256 - value bytes back. $00 then a word W: W = 0 ends; with bit 15,
    copy (next byte + 1) bytes from W (negative) back; otherwise copy
    (next word + 1) bytes from W back.
    """
    pos = lorom(pointer)
    out = bytearray()
    while len(out) < limit:
        value = rom[pos]; pos += 1
        if 1 <= value <= 0x7F:
            out += rom[pos:pos + value]; pos += value
            continue
        if value >= 0x80:
            start, count = len(out) - (0x100 - value), rom[pos] + 1; pos += 1
        else:
            word = rom[pos] | rom[pos + 1] << 8; pos += 2
            if word == 0:
                break
            if word & 0x8000:
                start, count = len(out) - (0x10000 - word), rom[pos] + 1; pos += 1
            else:
                start, count = len(out) - word, (rom[pos] | rom[pos + 1] << 8) + 1; pos += 2
        if start < 0:
            raise ValueError('Back reference before the start of the output')
        for i in range(count):
            out.append(out[start + i])
    return bytes(out)


def _rgb(value: int) -> tuple[int, int, int]:
    return tuple(((value >> shift) & 31) * 255 // 31 for shift in (0, 5, 10))


def _tile(data: bytes) -> np.ndarray:
    pixels = np.zeros((8, 8), np.uint8)
    for y in range(8):
        planes = (data[2 * y], data[2 * y + 1], data[16 + 2 * y], data[17 + 2 * y])
        for x in range(8):
            bit = 7 - x
            pixels[y, x] = sum(((plane >> bit) & 1) << n for n, plane in enumerate(planes))
    return pixels


def load(rom: bytes) -> dict:
    tiles = decompress(rom, TILES)
    tilemap = decompress(rom, TILEMAP)
    base = lorom(PALETTE)
    palette = [_rgb(rom[base + 2 * i] | rom[base + 2 * i + 1] << 8) for i in range(16)]
    entries = [tilemap[2 * i] | tilemap[2 * i + 1] << 8 for i in range(32 * 28)]
    script, at = [], lorom(SCRIPT)
    while not rom[at] & 0x80:
        script.append((rom[at], rom[at + 1])); at += 2
    return dict(tiles=tiles, entries=entries, palette=palette, script=script)


def cells(data: dict, side: str) -> list[int]:
    """Screen cells (row * 32 + column) whose tile changes with the given side's cels."""
    tiles = SIDES[side][0]
    return [i for i, e in enumerate(data['entries']) if (e >> 10) & 7 == 7 and (e & 0x3FF) in tiles]


def overlay(data: dict, left: int | None, right: int | None) -> np.ndarray:
    """RGBA 256x224 image of BG2 with the given cels (None shows the blank cel)."""
    vram = bytearray(data['tiles'][:0x800]) + bytearray(0xD4 * 32 - 0x800)
    for cel, (tiles, size) in ((left, SIDES['left']), (right, SIDES['right'])):
        if cel is not None:
            vram[tiles.start * 32:tiles.stop * 32] = data['tiles'][CELS[cel]:CELS[cel] + size]
    out = np.zeros((224, 256, 4), np.uint8)
    for i, entry in enumerate(data['entries']):
        tile = entry & 0x3FF
        if (entry >> 10) & 7 != 7 or tile >= 0xD4:
            continue
        pixels = _tile(vram[tile * 32:tile * 32 + 32])
        if entry & 0x4000: pixels = pixels[:, ::-1]
        if entry & 0x8000: pixels = pixels[::-1]
        y, x = divmod(i, 32)
        block = out[y * 8:y * 8 + 8, x * 8:x * 8 + 8]
        for color in range(1, 16):
            block[pixels == color] = (*data['palette'][color], 255)
    return out


def composite(picture: np.ndarray, data: dict, left: int | None, right: int | None) -> np.ndarray:
    """Room picture (BG1, RGB) with the overlay drawn on top."""
    layer = overlay(data, left, right)
    image = picture.copy()
    mask = layer[:, :, 3] > 0
    image[mask] = layer[mask][:, :3]
    return image
