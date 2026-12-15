#!/usr/bin/env python3
"""Compile the MSX2 player with empty tables. Neither ROM nor VGM is used here."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / 'out'
sys.path.insert(0, str(ROOT / 'converter/msx'))
import msx_rom  # noqa: E402


def main():
    # SDCC folds the number of songs into the navigation and scrollbar code.
    album = json.loads((HERE.parent / 'album.json').read_text())
    songs = json.loads((ROOT / 'data/audio/early-solution-music.json').read_text())['rom_songs']
    names = [row['display'] for group in album['groups'] for row in group['tracks']
             if 'msx_parts' in songs[str(row['song'])]]
    if not 1 <= len(names) <= 255:
        raise ValueError('Expected 1-255 songs (0xff is reserved for no song)')
    title_bytes = sum(len(name[:31].encode('ascii')) + 1 for name in names)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / 'songs.h').write_text(f'#define SONG_COUNT {len(names)}\n#define TITLE_BYTES {title_bytes}\n')
        subprocess.run(['sdasz80', '-plosgff', '-o', 'player.rel', str(HERE / 'player.s')], cwd=work, check=True)
        subprocess.run(['sdcc', '-mz80', '-c', '--opt-code-speed', '-I', '.', '-o', 'music_player.rel',
                        str(HERE / 'music_player.c')], cwd=work, check=True)
        subprocess.run(['sdcc', '-mz80', '--no-std-crt0', '--code-loc', hex(msx_rom.CODE_LOC),
                        '--data-loc', '0xC000', '-o', 'player.ihx', 'player.rel', 'music_player.rel'],
                       cwd=work, check=True)
        image = msx_rom.read_ihx(work / 'player.ihx')
        symbols = msx_rom.symbols(work / 'player.noi')
    code, used = msx_rom.code_bank(image)
    table = symbols['_songs'] - msx_rom.CODE_START
    titles = symbols['_titles'] - msx_rom.CODE_START
    header = msx_rom.CODE_LOC - msx_rom.CODE_START
    if not header <= table < table + 8 * len(names) <= titles < titles + title_bytes <= used:
        raise ValueError('Unexpected song table layout')
    if any(code[table:table + 8 * len(names)]) or any(code[titles:titles + title_bytes]):
        raise ValueError('Expected empty song and title tables')
    layout = dict(count=len(names), table=table, titles=titles, title_bytes=title_bytes,
                  init=int.from_bytes(code[2:4], 'little'))
    OUT.mkdir(exist_ok=True)
    (OUT / 'code.bin').write_bytes(code[header:used])  # omit cartridge header and padding
    (OUT / 'layout.json').write_text(json.dumps(layout) + '\n')


if __name__ == '__main__':
    main()
