"""Render a cleaner Kamaitachi script page with control arguments skipped.

This is still an extraction aid rather than a final dumper: character IDs are
rendered with the original ROM font, then OCR/manual reading can turn the image
into Unicode text. Control codes that the game identifies as having Huffman
arguments are skipped using the table at $01:A901.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from dump_huffman_tokens import HuffmanReader, parse_lorom
from render_huffman_preview import Font, draw_glyph, new_canvas, write_pbm
from romlib import load_rom


CTRL_TABLE = 0x00A901  # $01:A901, 4-byte entries indexed by code & 0x0FFF
NO_ARG_CONTROLS = {
    0x1001,
    0x1002,
    0x1015,
    0x1016,
    0x101C,
    0x1025,  # clear page
}

ARG_COUNT_OVERRIDES = {
    0x1000: 1,  # DELAY 00
    0x1029: 2,  # background-transition variant
    0x1041: 1,  # SFX parameter
    0x1046: 1,  # CPU sound command $0D
}


def ctrl_arg_count(rom: bytes, token: int) -> int:
    if token < 0x1000 or token in NO_ARG_CONTROLS:
        return 0
    if token in ARG_COUNT_OVERRIDES:
        return ARG_COUNT_OVERRIDES[token]
    off = CTRL_TABLE + (token & 0x0FFF) * 4
    entry = rom[off:off + 4]
    if len(entry) != 4:
        return 0
    # The text preview routines at $00:A7CB/$00:A866 check byte 3 == 0x0A and
    # then read ((byte 1 & 3) + 1) Huffman values as non-pointer arguments.
    if entry[3] == 0x0A:
        return (entry[1] & 0x03) + 1
    return 0


def init_bit_offset(reader: HuffmanReader, bit_offset: int) -> None:
    if bit_offset == 0:
        return
    word = reader.rd16_lorom(reader.bank, reader.addr)
    reader.inc_script_ptr_word()
    reader.bitbuf = (word >> bit_offset) | (1 << (16 - bit_offset))


def skip_text_chars(reader: HuffmanReader, rom: bytes, skip_chars: int, max_tokens: int) -> int:
    chars = 0
    tokens = 0
    while chars < skip_chars and tokens < max_tokens:
        token, _bits = reader.read_token()
        tokens += 1
        if token >= 0x1000:
            for _ in range(ctrl_arg_count(rom, token)):
                reader.read_token()
                tokens += 1
            continue
        chars += 1
    return tokens


def collect_text_tokens(
    start: tuple[int, int],
    bit_offset: int,
    max_chars: int,
    max_tokens: int,
    skip_chars: int = 0,
) -> list[int | str]:
    rom = load_rom()
    reader = HuffmanReader(rom, start[0], start[1])
    init_bit_offset(reader, bit_offset)
    skipped_tokens = skip_text_chars(reader, rom, skip_chars, max_tokens)
    out: list[int | str] = []
    chars = 0
    tokens = skipped_tokens
    while chars < max_chars and tokens < max_tokens:
        token, _bits = reader.read_token()
        tokens += 1
        if token == 0x1025:
            if out and out[-1] != "\n":
                out.append("\n")
            out.append("\n")
            continue
        if token >= 0x1000:
            for _ in range(ctrl_arg_count(rom, token)):
                reader.read_token()
                tokens += 1
            continue
        out.append(token)
        chars += 1
    return out


def render_tokens(tokens: list[int | str], output: Path, width: int, scale: int) -> None:
    rom = load_rom()
    font = Font(rom)
    line_h = 20 * scale
    margin = 10 * scale
    canvas = new_canvas(width, max(300, (len(tokens) // 20 + 4) * line_h))
    x = margin
    y = margin

    for token in tokens:
        if token == "\n":
            x = margin
            y += line_h
            continue
        assert isinstance(token, int)
        rows, glyph_w = font.glyph(token)
        if x + 18 * scale + margin > width:
            x = margin
            y += line_h
        draw_glyph(canvas, x, y, rows, scale)
        x += (glyph_w + 2) * scale
        if y + line_h + margin >= len(canvas):
            canvas.extend(new_canvas(width, 100 * scale))

    output.parent.mkdir(parents=True, exist_ok=True)
    write_pbm(output, canvas[: y + line_h + margin])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("start", type=parse_lorom)
    ap.add_argument("-b", "--bit-offset", type=int, choices=range(8), default=0)
    ap.add_argument("-c", "--chars", type=int, default=1000)
    ap.add_argument("--skip-chars", type=int, default=0)
    ap.add_argument("--max-tokens", type=int, default=4000)
    ap.add_argument("-w", "--width", type=int, default=1400)
    ap.add_argument("-s", "--scale", type=int, default=4)
    ap.add_argument("-o", "--output", type=Path, required=True)
    args = ap.parse_args()
    tokens = collect_text_tokens(
        args.start,
        args.bit_offset,
        args.chars,
        args.max_tokens,
        args.skip_chars,
    )
    render_tokens(tokens, args.output, args.width, args.scale)


if __name__ == "__main__":
    main()
