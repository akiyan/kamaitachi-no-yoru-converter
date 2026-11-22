#!/usr/bin/env python3
"""Read the source staff roll that every ending scrolls over its last pictures.

Engine service $01 ($00:8E84) starts the roll task ($01:D96D) with a parameter
that becomes the length of a blank entry. The task scrolls BG3 up by one pixel
every three frames, draws one character per pixel into a row buffer of 32x3
tiles (1bpp, $01:DB44) and sends the row to one of eight BG3 slots every 32
pixels ($01:DA81). The texts, the line program and the 24x24 glyphs are in bank
$5E. See docs/staff-roll.md. The output keeps 8x8 1bpp tiles so that every
target can draw them with its own colors.
"""
import argparse
import json
from pathlib import Path

PROGRAM = 0x5EC49C      # bytes: line number (<0x80), 0x80 blank entry, 0xFF end
OFFSETS = 0x5EC4E1      # word offsets of the line strings
STRINGS = 0x5EC547      # bytes: 0 = 8 pixel space, n = glyph n-1, 0xFF end of line
GLYPHS = 0x5EC82B       # 24-bit pointers to 72-byte glyphs (3 rows of 3 tiles)
# Immediate operands read from the code, checked against their instructions.
BLANK_ROWS = (0x008E8D, b'\xA9', b'\x85\x02')    # LDA #n / STA $02: service $01 parameter
TAIL_ROWS = (0x01DB07, b'\xA9', b'\x85\x40')     # LDA #n / STA $40 after the end marker
ROW_PIXELS = (0x01D993, b'\xA9', b'\x85\x42')    # LDA #n / STA $42: pixels per row
LINE_COLUMNS, LINE_ROWS, SLOTS = 32, 3, 8
GLYPH_COLUMNS, SPACE_COLUMNS = 3, 1
# Measured on the source (MesenCE trace of BG3VOFS): the first scroll write
# comes 11 frames after the service command, the first row reaches VRAM 30
# pixels later, and the scroll stops one pixel after the last row.
FRAMES_PER_PIXEL = 3
START_DELAY_FRAMES = 11
FIRST_ROW_PIXELS = 30
STOP_AFTER_ROW_PIXELS = 1


def file_offset(address):
    bank, offset = address >> 16, address & 0xFFFF
    if offset < 0x8000:
        raise ValueError(f'Not a ROM address: ${address:06X}')
    return bank * 0x8000 + offset - 0x8000


def immediate(rom, spec):
    address, opcode, store = spec
    offset = file_offset(address)
    if rom[offset:offset + 1] != opcode or rom[offset + 3:offset + 3 + len(store)] != store:
        raise ValueError(f'Unexpected staff roll code at ${address:06X}')
    return int.from_bytes(rom[offset + 1:offset + 3], 'little')


def program(rom):
    result, offset = [], file_offset(PROGRAM)
    while True:
        value = rom[offset + len(result)]
        result.append(value)
        if value == 0xFF:
            return result
        if len(result) > 512:
            raise ValueError('Staff roll program has no end marker')


def line_codes(rom, index):
    start = file_offset(OFFSETS) + 2 * index
    offset = file_offset(STRINGS) + int.from_bytes(rom[start:start + 2], 'little')
    codes = []
    while rom[offset + len(codes)] != 0xFF:
        codes.append(rom[offset + len(codes)])
        if len(codes) > LINE_COLUMNS:
            raise ValueError(f'Staff roll line {index} has no end marker')
    return codes


def glyph(rom, number):
    pointer = file_offset(GLYPHS) + 3 * number
    data = file_offset(int.from_bytes(rom[pointer:pointer + 3], 'little'))
    return bytes(rom[data:data + 72])


def line_cells(rom, index):
    """Return the line as LINE_ROWS x LINE_COLUMNS 8-byte 1bpp tiles (None when empty)."""
    cells = [[None] * LINE_COLUMNS for _ in range(LINE_ROWS)]
    column = 0
    for code in line_codes(rom, index):
        if code == 0:
            column += SPACE_COLUMNS
            continue
        if column + GLYPH_COLUMNS > LINE_COLUMNS:
            raise ValueError(f'Staff roll line {index} is wider than the screen')
        data = glyph(rom, code - 1)
        # $01:DB44 copies 24 bytes (3 tiles) to each of the three tile rows.
        for row in range(LINE_ROWS):
            for part in range(GLYPH_COLUMNS):
                tile = data[24 * row + 8 * part:24 * row + 8 * part + 8]
                cells[row][column + part] = tile if any(tile) else None
        column += GLYPH_COLUMNS
    return cells


def rows(entries, blank_rows, tail_rows):
    """Line number (or None) that each 32-pixel row sends to VRAM, in order."""
    result = []
    for value in entries:
        if value == 0xFF:
            return result + [None] * (1 + tail_rows)
        result += [value] if value < 0x80 else [None] * blank_rows
    raise ValueError('Staff roll program has no end marker')


def decode(rom):
    if len(rom) % 0x8000 == 512:
        rom = rom[512:]
    if immediate(rom, ROW_PIXELS) != 8 * (LINE_ROWS + 1):
        raise ValueError('Unexpected staff roll row height')
    entries = program(rom)
    count = max(v for v in entries if v < 0x80) + 1
    lines = []
    for index in range(count):
        cells = line_cells(rom, index)
        tiles = list(dict.fromkeys(t for row in cells for t in row if t))
        lines.append(dict(tiles=[t.hex() for t in tiles],
                          map=[[tiles.index(t) + 1 if t else 0 for t in row] for row in cells]))
    sequence = rows(entries, immediate(rom, BLANK_ROWS), immediate(rom, TAIL_ROWS))
    row_pixels = 8 * (LINE_ROWS + 1)
    return dict(format='kamaitachi-staff-roll', version=1, columns=LINE_COLUMNS, line_rows=LINE_ROWS,
                row_pixels=row_pixels, slots=SLOTS, frames_per_pixel=FRAMES_PER_PIXEL,
                start_delay_frames=START_DELAY_FRAMES, first_row_pixels=FIRST_ROW_PIXELS,
                stop_pixels=FIRST_ROW_PIXELS + row_pixels * (len(sequence) - 1) + STOP_AFTER_ROW_PIXELS,
                program=entries, rows=sequence, lines=lines)


# Frames the source takes for the pixels that are not FRAMES_PER_PIXEL, measured (background
# loads and the last scene's snow hold up its roll task). See docs/staff-roll.md.
TIMING = Path(__file__).resolve().parents[2] / 'data/config/staff-roll-timing.json'


def build(source, output):
    roll = decode((source / 'original.smc').read_bytes())
    roll['pixel_frames'] = {int(k): v for k, v in json.loads(TIMING.read_text())['pixel_frames'].items()}
    output.mkdir(parents=True, exist_ok=True)
    (output / 'staff-roll.json').write_text(json.dumps(roll, separators=(',', ':')) + '\n')
    return roll


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory with original.smc')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    roll = build(args.source, args.output)
    print(json.dumps(dict(lines=len(roll['lines']), rows=len(roll['rows']), stop_pixels=roll['stop_pixels'],
                          max_tiles=max(len(line['tiles']) for line in roll['lines']))))
