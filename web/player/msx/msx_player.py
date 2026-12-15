"""Link the MSX2 player's code, title strings and local OPLL/PSG streams in Pyodide."""
import json
from pathlib import Path
import struct

import msx_music

OUT = Path(__file__).with_name('out')
BANK = 0x4000
SONG = struct.Struct('<BHHBH')  # struct song in music_player.c


def build(tracks) -> bytes:
    """Use the full album, including each intro in its VGM. Arrows browse, Return/Space plays, Esc stops."""
    layout = json.loads((OUT / 'layout.json').read_text())
    if len(tracks) != layout['count']:
        raise ValueError(f"MSX2 player expects {layout['count']} tracks; rebuild it if the album changed")
    songs, lengths = [], []
    for track in tracks:
        writes, end = msx_music.vgm_writes(track['data'])
        frames = msx_music.frame_of(end)
        if frames + 30 > 0xffff:  # music_frame() compares a 16-bit counter to frames + DELAY
            raise ValueError(f"{track['song']}: song too long for the MSX2 player")
        lengths.append(frames)
        songs.append(msx_music.groups(writes, end))
    data, starts = msx_music.pack(songs)
    if len(data) > 255 * BANK:
        raise ValueError('Too many MSX2 stream banks')
    code = bytearray(struct.pack('<2sH12x8s', b'AB', layout['init'], b'ASCII16X'))
    code += (OUT / 'code.bin').read_bytes()
    at = layout['titles']
    for k, (track, (bank, offset), frames) in enumerate(zip(tracks, starts, lengths, strict=True)):
        name = track['display'].upper()[:31]
        title = bytes(ord(c) if ' ' <= c <= '~' else ord('?') for c in name) + b'\0'
        if at + len(title) > layout['titles'] + layout['title_bytes']:
            raise ValueError('MSX2 titles exceed the table; rebuild the player if the album changed')
        code[at:at + len(title)] = title
        SONG.pack_into(code, layout['table'] + k * SONG.size, 1 + bank, offset, frames, track['ends'], BANK + at)
        at += len(title)
    return bytes(code).ljust(BANK, b'\0') + data + bytes(-len(data) % BANK)
