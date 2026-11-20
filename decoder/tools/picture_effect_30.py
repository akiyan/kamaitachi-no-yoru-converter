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

The same handler blows snow in through the window ($03:D403, $03:D5C4, $03:D84A):

* eleven fixed 16x16 sprites from $03:D470 (OBJ palette 1 at $04:DF47) put snow
  on the window sill and the bed;
* 88 particles (8x8 sprites, OBJ palette 4 at $04:DF67, added to the picture)
  appear at random free spots of a 64x48 area at (128, 112) masked by the 192
  words at $03:D64A, and take their tile from $03:D636 by the frame counter;
* every frame a particle adds the next word of one of eight motion lists
  ($03:E73A, each ending with $8000) plus $00FF to its (y << 8 | x) position,
  i.e. it drifts one pixel down-left. It respawns past x $F0, past the bed
  edge y + x / 2 >= $C0 (when x < $40), at y >= $E0, or by chance at y >= $C0;
* 28 sprites at $03:D49C repeat the right curtain cells over the particles.
OBJ tiles share the BG2 overlay tiles (OBJ base = BG2 character base).
"""
from __future__ import annotations

import numpy as np

TILES = 0x04C004
TILEMAP = 0x04DD73
PALETTE = 0x04DF07
SCRIPT = 0x03D575
CELS = {0: 0x0800, 1: 0x0FC0, 3: 0x1780, 4: 0x2240}
SIDES = {'left': (range(0x40, 0x7E), 0x7C0), 'right': (range(0x7E, 0xD4), 0xAC0)}
FIXED_SPRITES = 0x03D470          # 11 entries: x, y, tile, attribute (all 16x16)
OBJ_PALETTES = {1: 0x04DF47, 4: 0x04DF67}
SPAWN_MASKS = 0x03D64A            # 192 words: 48 rows x 4 blocks of 16 pixels
PARTICLE_TILES = 0x03D636         # 8 words of tile | attribute << 8
MOTION_LISTS = 0x03E73A           # 8 pointers into bank $03
PARTICLES = 88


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


def _word(rom: bytes, address: int) -> int:
    at = lorom(address)
    return rom[at] | rom[at + 1] << 8


def _palette(rom: bytes, address: int) -> list[tuple[int, int, int]]:
    return [_rgb(_word(rom, address + 2 * i)) for i in range(16)]


def snow(rom: bytes) -> dict:
    """Fixed snow sprites and the particle rules of the effect."""
    table = rom[lorom(FIXED_SPRITES):lorom(FIXED_SPRITES) + 44]
    motion = []
    for i in range(8):
        address, words = 0x030000 | _word(rom, MOTION_LISTS + 2 * i), []
        while (value := _word(rom, address)) != 0x8000:
            words.append(value); address += 2
        motion.append(words)
    return dict(fixed=[tuple(table[i:i + 4]) for i in range(0, 44, 4)],
                palettes={n: _palette(rom, a) for n, a in OBJ_PALETTES.items()},
                masks=[_word(rom, SPAWN_MASKS + 2 * i) for i in range(192)],
                tiles=[_word(rom, PARTICLE_TILES + 2 * i) for i in range(8)],
                motion=motion)


def fixed_sprites(data: dict, rom: bytes) -> np.ndarray:
    """RGBA 256x224 of the snow sprites that never move (SNES sprites show one line lower)."""
    info = snow(rom)
    out = np.zeros((224, 256, 4), np.uint8)
    for x, y, tile, attribute in info['fixed']:
        palette = info['palettes'][(attribute >> 1) & 7]
        for ty in range(2):
            for tx in range(2):
                n = tile + tx + ty * 16
                pixels = _tile(data['tiles'][n * 32:n * 32 + 32])
                top, left = y + 1 + ty * 8, x + tx * 8
                for yy in range(8):
                    for xx in range(8):
                        color = pixels[yy, xx]
                        if color and 0 <= top + yy < 224 and 0 <= left + xx < 256:
                            out[top + yy, left + xx] = (*palette[color], 255)
    return out


def particle_tile(data: dict, tile: int) -> np.ndarray:
    """8x8 color indices of a particle tile (0 = transparent)."""
    return _tile(data['tiles'][tile * 32:tile * 32 + 32])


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


def composite(picture: np.ndarray, data: dict, left: int | None, right: int | None,
              sprites: np.ndarray | None = None) -> np.ndarray:
    """Room picture (BG1, RGB) with the overlay and the fixed snow sprites drawn on top."""
    image = picture.copy()
    for layer in (overlay(data, left, right), sprites):
        if layer is not None:
            mask = layer[:, :, 3] > 0
            image[mask] = layer[mask][:, :3]
    return image
