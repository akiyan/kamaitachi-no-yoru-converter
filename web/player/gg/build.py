#!/usr/bin/env python3
"""Assemble the song-independent Game Gear player and draw its own tiles (SDCC tools)."""
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = HERE / 'music_player.s'
OUT = HERE / 'out'
BANK = 0x4000
WINDOW = 6, 3                    # the Game Gear's 20 x 18 cells start at this column and row of the 32 x 24
CHARS = ' 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ:#-./()+!?\'=,>&'
# A 5 x 7 font, rows top to bottom, 5 bits each (bit 4 the left column).
FONT = {
    ' ': '00000 00000 00000 00000 00000 00000 00000',
    '0': '01110 10001 10011 10101 11001 10001 01110', '1': '00100 01100 00100 00100 00100 00100 01110',
    '2': '01110 10001 00001 00010 00100 01000 11111', '3': '11111 00010 00100 00010 00001 10001 01110',
    '4': '00010 00110 01010 10010 11111 00010 00010', '5': '11111 10000 11110 00001 00001 10001 01110',
    '6': '00110 01000 10000 11110 10001 10001 01110', '7': '11111 00001 00010 00100 01000 01000 01000',
    '8': '01110 10001 10001 01110 10001 10001 01110', '9': '01110 10001 10001 01111 00001 00010 01100',
    'A': '01110 10001 10001 11111 10001 10001 10001', 'B': '11110 10001 10001 11110 10001 10001 11110',
    'C': '01110 10001 10000 10000 10000 10001 01110', 'D': '11100 10010 10001 10001 10001 10010 11100',
    'E': '11111 10000 10000 11110 10000 10000 11111', 'F': '11111 10000 10000 11110 10000 10000 10000',
    'G': '01110 10001 10000 10111 10001 10001 01111', 'H': '10001 10001 10001 11111 10001 10001 10001',
    'I': '01110 00100 00100 00100 00100 00100 01110', 'J': '00111 00010 00010 00010 00010 10010 01100',
    'K': '10001 10010 10100 11000 10100 10010 10001', 'L': '10000 10000 10000 10000 10000 10000 11111',
    'M': '10001 11011 10101 10101 10001 10001 10001', 'N': '10001 10001 11001 10101 10011 10001 10001',
    'O': '01110 10001 10001 10001 10001 10001 01110', 'P': '11110 10001 10001 11110 10000 10000 10000',
    'Q': '01110 10001 10001 10001 10101 10010 01101', 'R': '11110 10001 10001 11110 10100 10010 10001',
    'S': '01111 10000 10000 01110 00001 00001 11110', 'T': '11111 00100 00100 00100 00100 00100 00100',
    'U': '10001 10001 10001 10001 10001 10001 01110', 'V': '10001 10001 10001 10001 10001 01010 00100',
    'W': '10001 10001 10001 10101 10101 10101 01010', 'X': '10001 10001 01010 00100 01010 10001 10001',
    'Y': '10001 10001 10001 01010 00100 00100 00100', 'Z': '11111 00001 00010 00100 01000 10000 11111',
    ':': '00000 01100 01100 00000 01100 01100 00000', '#': '01010 01010 11111 01010 11111 01010 01010',
    '-': '00000 00000 00000 11111 00000 00000 00000', '.': '00000 00000 00000 00000 00000 01100 01100',
    '/': '00000 00001 00010 00100 01000 10000 00000', '(': '00010 00100 01000 01000 01000 00100 00010',
    ')': '01000 00100 00010 00010 00010 00100 01000', '+': '00000 00100 00100 11111 00100 00100 00000',
    '!': '00100 00100 00100 00100 00100 00000 00100', '?': '01110 10001 00001 00010 00100 00000 00100',
    "'": '01100 00100 01000 00000 00000 00000 00000', '=': '00000 00000 11111 00000 11111 00000 00000',
    ',': '00000 00000 00000 00000 01100 00100 01000', '>': '01000 00100 00010 00001 00010 00100 01000',
    '&': '01100 10010 10100 01000 10101 10010 01101',
    '↑': '00100 01110 10101 00100 00100 00100 00100', '↓': '00100 00100 00100 00100 10101 01110 00100',
    '←': '00000 00100 01000 11111 01000 00100 00000', '→': '00000 00100 00010 11111 00010 00100 00000',
    '▶': '10000 11000 11100 11110 11100 11000 10000', '…': '00000 00000 00000 00000 00000 00000 10101',
}
# Both palettes share the four channel colours (3..6). Only the list's ink and paper
# change on selection. Keep paper nonzero: colour 0 is transparent in Mode 4.
PALETTE = [(0, 1, 2), (12, 14, 15), (2, 3, 5), (15, 5, 4), (2, 15, 10), (4, 10, 15), (15, 8, 14),
           (15, 12, 5), (13, 14, 14), (0, 0, 1), (1, 3, 5), (0, 1, 2), (15, 15, 15), (7, 9, 12),
           (15, 10, 3), (2, 5, 7)]
SELECTED = PALETTE.copy()
SELECTED[1], SELECTED[11] = PALETTE[9], PALETTE[14]
NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')
PSG_CLOCK = 3579545
WHITE = (0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6)
REPRISE, GAP = 90, 60            # album frames, before the fade and after it
FADE = 15 * 8                    # one step of PSG attenuation every eight frames


def tile(rows):
    """A mode 4 tile: 8 rows of 4 bitplanes, from rows of 8 palette indices."""
    out = bytearray()
    for row in rows:
        for plane in range(4):
            out.append(sum(1 << (7 - x) for x, c in enumerate(row) if c >> plane & 1))
    return bytes(out)


def key_xy(key):
    """Top left of a 3 x 7 marker on the two manuals, C1..B4 and C5..B8."""
    octave, note = divmod(key - 24, 12)
    sharp = '#' in NAMES[note]
    return 4 * (7 * (octave % 4) + WHITE[note]) + 2 * sharp, 16 * (octave // 4) + (1 if sharp else 8)


def graphics():
    data = bytearray(32)
    screen = bytearray(32 * 24 * 2)

    def add(rows):
        data.extend(tile(rows))
        return len(data) // 32 - 1

    def glyph(char, ink, paper):
        return add([[paper] * 8] + [[paper] + [ink if b == '1' else paper for b in row] + [paper] * 2
                                    for row in FONT[char].split()])

    def place(x, y, pattern):
        screen[2 * ((WINDOW[1] + y) * 32 + WINDOW[0] + x)] = pattern

    index = {char: glyph(char, 1, 11) for char in CHARS + '▶…'}
    band = {char: glyph(char, 12, 10) for char in CHARS}
    for x, char in enumerate('GG PSG PLAYER'):
        place(x, 0, glyph(char, 7, 11))
    for x, char in enumerate('↑↓ ←→:PG 1:GO 2:STOP'):
        place(x, 17, glyph(char, 7 if char in '↑↓←→12' else 1, 10))
    for c, char in enumerate('123N'):
        place(c * 5, 5, glyph(char, 3 + c, 11))

    # The two keyboards share patterns. Sharps occupy the upper half; white
    # markers sit below them. A tinted C marks each octave boundary.
    keys = [[9] * 120 for _ in range(16)]
    for sharp in (False, True):
        for key in range(24, 72):
            if ('#' in NAMES[key % 12]) != sharp:
                continue
            x, y = key_xy(key)
            colour = 9 if sharp else 1 if key % 12 == 0 else 12
            for row in keys[1:y + 7]:
                row[x + 4:x + 7] = [colour] * 3
    for x in range(15):
        for y in range(2):
            pattern = add([row[x * 8:x * 8 + 8] for row in keys[y * 8:y * 8 + 8]])
            place(x, y + 1, pattern)
            place(x, y + 3, pattern)
    # One sprite per sounding channel. In unison the first sprite displays
    # all the channels on that key as stripes (the VDP gives it priority).
    markers = len(data) // 32
    for mask in range(1, 16):
        colours = [3 + c for c in range(4) if mask & (1 << c)]
        add([[colours[y * len(colours) // 7]] * 3 + [0] * 5 for y in range(7)] + [[0] * 8])
    meters = bytearray()
    for c in range(4):
        segments = [add([[0] * 8 if y % 2 == 0 else [0] + [3 + c if y >= 8 - 2 * n else 2] * 6 + [0]
                         for y in range(8)]) for n in range(5)]
        for attenuation in range(16):
            meters.extend(segments[min(4, max(0, 15 - attenuation - base))] for base in (12, 8, 4, 0))
    if len(data) > 256 * 32:
        raise ValueError('The player uses one byte per pattern')
    return data, screen, index, band, meters, markers


def note_data(index):
    """Period -> record number. A record holds three glyphs and a sprite position.
    Record zero hides the sprite, as do white noise and out-of-range notes."""
    records = bytearray()

    def record(name, key=None):
        x, y = 0, 0                         # above the GG window
        if key is not None and 24 <= key < 120:
            x, y = key_xy(key)
            x += WINDOW[0] * 8 + 4
            y += (WINDOW[1] + 1) * 8 - 1
        records.extend(index[c] for c in name.ljust(3)[:3])
        records.extend((x, y, 0, 0, 0))
        return len(records) // 8 - 1

    record('---')
    high = record('HI')
    notes = [record(NAMES[key % 12] + str(key // 12 - 1), key) for key in range(128)]

    def pitch(period):
        if not period:
            return high
        key = round(12 * math.log2(PSG_CLOCK / (32 * period * 440)) + 69)
        return notes[key] if 0 <= key < 128 else high if key >= 128 else 0

    # The 16-bit periodic noise repeats at 1/16 of the tone frequency.
    periods = bytes(pitch(p * d) for d in (1, 16) for p in range(1024))
    noise = bytes(record(('W' if n & 4 else 'P') + 'HML3'[n & 3]) for n in range(8))
    return periods, noise, records


def cell(column, row):
    """The VDP write command (2 bytes, little-endian) of a window cell."""
    address = 0x3800 + ((row + WINDOW[1]) * 32 + column + WINDOW[0]) * 2
    return (address | 0x4000).to_bytes(2, 'little')


def assemble():
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        shutil.copy(SOURCE, work / 'player.s')
        subprocess.run(['sdasz80', '-o', 'player.rel', 'player.s'], cwd=work, check=True)
        subprocess.run(['sdldz80', '-i', 'player.ihx', 'player.rel'], cwd=work, check=True,
                       stdout=subprocess.DEVNULL)
        image = bytearray()
        for line in (work / 'player.ihx').read_text().splitlines():
            data = bytes.fromhex(line[1:])
            if len(data) != data[0] + 5 or sum(data) % 256 or data[3] not in (0, 1):
                raise ValueError(f'Unexpected Intel HEX record: {line}')
            if data[3] == 1:
                break
            address = data[1] << 8 | data[2]
            if len(image) < address + data[0]:
                image.extend(bytes(address + data[0] - len(image)))
            image[address:address + data[0]] = data[4:4 + data[0]]
    if len(image) > BANK:
        raise ValueError('The player\'s code does not fit bank 0')
    return image


def main():
    code = assemble()
    font, screen, index, band, meters, markers = graphics()
    periods, noise, records = note_data(index)
    if len(code) + len(font) > BANK:
        raise ValueError('The player and its tiles do not fit bank 0')

    # The descriptor in music_player.s starts bank 1. The client appends names
    # and the song table, then sets D_SONGS at $400C and D_COUNT at $4014.
    art = bytearray(0x80)

    def put(blob):
        address = BANK + len(art)
        art.extend(blob)
        return address

    screen_at = put(screen)
    periods_at = put(periods)
    noise_at = put(noise)
    records_at = put(records)
    meters_at = put(meters)
    palette_at = put(b''.join(bytes((g << 4 | r, b)) for r, g, b in PALETTE + SELECTED))
    stop_at = put(bytes(band[c] for c in 'STOP'))
    head = b''.join(n.to_bytes(2, 'little') for n in (
        len(font), len(code), screen_at, periods_at, noise_at, palette_at, 0, records_at, meters_at, stop_at))
    head += bytes((0, 90, 1, REPRISE + FADE, GAP, markers - 1, index['▶'], index[' '],
                   index['0'], index[':'], band['0']))
    head += cell(15, 0) + cell(17, 6) + cell(0, 6) + cell(15, 1) + cell(1, 5)
    if len(head) != 0x29:
        raise ValueError('The descriptor does not match music_player.s')
    art[:len(head)] = head
    OUT.mkdir(exist_ok=True)
    (OUT / 'code.bin').write_bytes(code + font)
    (OUT / 'art.bin').write_bytes(art)
    (OUT / 'glyphs.json').write_text(json.dumps({'index': index, 'band': band}))


if __name__ == '__main__':
    main()
