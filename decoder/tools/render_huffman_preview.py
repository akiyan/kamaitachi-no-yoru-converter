"""Render a Kamaitachi Huffman script preview using the original ROM font.

This intentionally avoids a Unicode table. It renders character token IDs with
the same packed font data the game uses, so early scenario extraction can be
verified visually before the character map is recovered.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from dump_huffman_tokens import CONTROL_NAMES, HuffmanReader, parse_lorom
from romlib import load_rom, lorom_to_file


COUNT_BASE = 0x00A736  # $01:A736
WH_BASE = 0x00A7A0     # $01:A7A0, low nibble=width, high nibble=height
PTR_BASE = 0x00A80A    # $01:A80A, 24-bit LoROM pointers
GROUPS = 53
MAX_DIMEN = 16


class Font:
    def __init__(self, rom: bytes) -> None:
        self.rom = rom
        self.counts = [
            rom[COUNT_BASE + i * 2] | (rom[COUNT_BASE + i * 2 + 1] << 8)
            for i in range(GROUPS)
        ]
        self.wh = [rom[WH_BASE + i * 2] for i in range(GROUPS)]
        self.ptrs = []
        for i in range(GROUPS):
            lo = rom[PTR_BASE + i * 3]
            hi = rom[PTR_BASE + i * 3 + 1]
            bank = rom[PTR_BASE + i * 3 + 2]
            self.ptrs.append((bank, lo | (hi << 8)))
        self.num_chars = sum(self.counts)

    def glyph(self, code: int) -> tuple[list[int], int]:
        if code == 0:
            return [0] * MAX_DIMEN, 8
        idx = code - 1
        for group, count in enumerate(self.counts):
            if idx < count:
                width = self.wh[group] & 0x0F
                height = self.wh[group] >> 4
                bank, addr = self.ptrs[group]
                start = lorom_to_file((bank << 16) | addr)
                bit_pos = idx * width * height
                rows = [0] * MAX_DIMEN
                top = MAX_DIMEN - height
                mask = (0xFFFF << (16 - width)) & 0xFFFF
                for row in range(height):
                    byte_pos = bit_pos >> 3
                    raw = (
                        self.rom[start + byte_pos]
                        | (self.rom[start + byte_pos + 1] << 8)
                        | (self.rom[start + byte_pos + 2] << 16)
                    )
                    align = (bit_pos & 7) + width - MAX_DIMEN
                    if align > 0:
                        raw >>= align
                    elif align < 0:
                        raw <<= -align
                    rows[top + row] = raw & mask
                    bit_pos += width
                return rows, width
            idx -= count
        return [0] * MAX_DIMEN, 8


def new_canvas(width: int, height: int) -> list[list[int]]:
    return [[0 for _ in range(width)] for _ in range(height)]


def draw_glyph(canvas: list[list[int]], x: int, y: int, rows: list[int], scale: int) -> None:
    for gy, bits in enumerate(rows):
        for gx in range(MAX_DIMEN):
            if bits & (0x8000 >> gx):
                for sy in range(scale):
                    for sx in range(scale):
                        yy = y + gy * scale + sy
                        xx = x + gx * scale + sx
                        if 0 <= yy < len(canvas) and 0 <= xx < len(canvas[0]):
                            canvas[yy][xx] = 1


def write_pbm(path: Path, canvas: list[list[int]]) -> None:
    with path.open("w") as f:
        f.write(f"P1\n{len(canvas[0])} {len(canvas)}\n")
        for row in canvas:
            f.write(" ".join(map(str, row)) + "\n")


def render(start: tuple[int, int], count: int, width: int, scale: int, out_path: Path) -> None:
    rom = load_rom()
    font = Font(rom)
    reader = HuffmanReader(rom, start[0], start[1])

    line_h = 18 * scale
    margin = 8 * scale
    canvas = new_canvas(width, max(240, count // 2) * scale)
    x = margin
    y = margin

    for _ in range(count):
        token, _bits = reader.read_token()
        if token == 0x1000:
            x = margin
            y += line_h
            continue
        if token == 0x1025:
            y += line_h
            x = margin
            continue
        if token >= 0x1000:
            continue
        rows, glyph_w = font.glyph(token)
        if x + MAX_DIMEN * scale + margin > width:
            x = margin
            y += line_h
        draw_glyph(canvas, x, y, rows, scale)
        x += (glyph_w + 1) * scale
        if y + line_h + margin >= len(canvas):
            canvas.extend(new_canvas(width, 120 * scale))

    bottom = min(len(canvas), y + line_h + margin)
    write_pbm(out_path, canvas[:bottom])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("start", type=parse_lorom)
    ap.add_argument("-n", "--count", type=int, default=300)
    ap.add_argument("-w", "--width", type=int, default=768)
    ap.add_argument("-s", "--scale", type=int, default=2)
    ap.add_argument("-o", "--output", type=Path, required=True)
    args = ap.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    render(args.start, args.count, args.width, args.scale, args.output)


if __name__ == "__main__":
    main()
