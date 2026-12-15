"""Link the GG player, per-track names, loop points and PSG streams locally in Pyodide."""
import json
from pathlib import Path
import struct

import gg_music

OUT = Path(__file__).with_name('out')
BANK = 0x4000
HEADER = 0x7FF0
TITLE_WIDTH, LIST_WIDTH = 20, 19


def wrap(title, width=TITLE_WIDTH, rows=2):
    """The title in `rows` rows of `width` characters, broken between words."""
    lines, line = [], ''
    for word in title.upper().split():
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f'{line} {word}' if line else word
    lines.append(line)
    if len(lines) > rows or any(len(row) > width for row in lines):
        raise ValueError(f'{title!r} does not fit {rows} rows of {width}')
    return [row.ljust(width) for row in lines + [''] * (rows - len(lines))]


def items(track):
    vgm = track['data']
    song, loop = gg_music.frames(vgm), gg_music.loop_frame(vgm)
    if track.get('intro_data') is not None:
        intro = gg_music.frames(track['intro_data'])
        count = round(track['intro_seconds'] * gg_music.FPS)
        if not 0 < count <= len(intro):
            raise ValueError(f"{track['song']}: switch at {count} outside the intro's {len(intro)} frames")
        song = intro[:count] + song
        if loop is not None:
            loop += count
    return gg_music.items(song, loop)


def build(tracks) -> bytes:
    """Autoplay in order; d-pad to browse, 1 to play a selection and 2 to stop."""
    if not 1 <= len(tracks) <= 99:
        raise ValueError('1 to 99 songs (two digits of track number)')
    loops = []
    stream, starts = gg_music.pack((items(track) for track in tracks), loops)
    if len(stream) > (0xff - 2) * BANK:  # loop bank $FF means stop
        raise ValueError('Too many PSG stream banks')
    glyphs = json.loads((OUT / 'glyphs.json').read_text())
    index, band = glyphs['index'], glyphs['band']
    art = bytearray((OUT / 'art.bin').read_bytes())
    table = bytearray()
    for number, (track, start, loop) in enumerate(zip(tracks, starts, loops, strict=True), 1):
        name = BANK + len(art)
        status = f'PLAY {number:02d}/{len(tracks):02d}  LOOP 00 '
        title = track['display'].upper()
        line = f'{number:02d} {title}'.ljust(LIST_WIDTH)
        if len(line) > LIST_WIDTH:
            line = line[:LIST_WIDTH - 1] + '…'
        art.extend(band.get(c, band['?']) for c in status + ''.join(wrap(title)))
        art.extend(index.get(c, index['?']) for c in line)
        table += struct.pack('<BHBHH', 2 + start[0], 0x8000 + start[1],
                             0xff if track['ends'] else 2 + loop[0], 0x8000 + loop[1], name)
    struct.pack_into('<H', art, 0x0C, BANK + len(art))
    art[0x14] = len(tracks)
    art += table
    if BANK + len(art) > HEADER:
        raise ValueError('The player data does not fit bank 1')

    code = (OUT / 'code.bin').read_bytes()
    rom = bytearray(code.ljust(BANK, b'\0') + art.ljust(BANK, b'\0'))
    rom += stream
    rom += bytes((1 << (len(rom) - 1).bit_length()) - len(rom))
    struct.pack_into('<8s2xH3xB', rom, HEADER, b'TMR SEGA', sum(rom[:HEADER]) & 0xffff, 0x7c)
    return bytes(rom)
