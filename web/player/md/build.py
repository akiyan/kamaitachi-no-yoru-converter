"""Build SGDK XGM Player V3 without the example music or PCM effects.

Use the converter's setup-sgdk-linux.sh and m68k-elf toolchain (MARSDEV).
The browser needs md_player.py and the two files in out/, not a compiler.
"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[2] / 'targets/md/engine'
SGDK = ENGINE / 'vendor/sgdk'


def prepare_player(work):
    sample = SGDK / 'sample/snd/xgm-player'
    for folder in ('src', 'inc'):
        shutil.copytree(sample / folder, work / folder)
    res = work / 'res'
    res.mkdir()
    gfx = sample / 'res/gfx.res'
    shutil.copy(gfx, res)
    for name in re.findall(r'^(?:IMAGE|SPRITE) \w+ "(\w+\.png)"', gfx.read_text(), re.M):
        shutil.copy(gfx.parent / name, res)
    shutil.copyfile(HERE / 'tracklist.c', work / 'src/tracklist.c')
    header = work / 'inc/tracklist.h'
    header.write_text(header.read_text().replace('extern const ', 'extern '))

    main = work / 'src/main.c'
    text = main.read_text()
    # Remove the six-button demo sample triggers, not the music's PCM channels.
    buttons = text.index('if (changed & BUTTON_START)')
    start = text.index('    if (Z80_getLoadedDriver() == Z80_DRIVER_XGM2)', buttons)
    text = text[:start] + text[text.index('\n}', start):]
    # Album layout: use the full row for the title, as on the recorded player.
    start = text.index('    // Draw the playlist position')
    end = text.index('    // The tilemap line', start)
    text = text[:start] + '    src = info->trackName;\n    dst = str;\n\n' + text[end:]
    for before, after in [
        ('#include "music.h"', 'void loadAlbum(XD3 *infos);'),
        ('memset(trackInfos, 0, sizeof(trackInfos));', 'loadAlbum(trackInfos);'),
        ('    loop = 2;', '    loop = 0;'),
        ('    PAL_fadeAll(palette_black, palette, 30, FALSE);',
         '    PAL_fadeAll(palette_black, palette, 30, FALSE);\n'
         '    trackPlayedRawIndex = trackPlayed = 0;\n    startPlay();'),
    ]:
        if text.count(before) != 1:
            raise ValueError(f'Unexpected SGDK XGM Player source: {before}')
        text = text.replace(before, after)
    main.write_text(text)


def main():
    pin = json.loads((ENGINE / 'sgdk.json').read_text())
    revision = subprocess.check_output(['git', '-C', SGDK, 'rev-parse', 'HEAD'], text=True).strip()
    if revision != pin['revision']:
        raise SystemExit('Run setup-sgdk-linux.sh to install the pinned SGDK revision')
    mars = Path(os.environ.get('MARSDEV', Path.home() / 'toolchains/mars')).resolve()
    env = dict(os.environ, PATH=f"{mars}/m68k-elf/bin:{SGDK}/bin:{os.environ['PATH']}")
    prefix = os.environ.get('PREFIX', 'm68k-elf-')
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp).resolve()
        prepare_player(work)
        # Do not pad: the catalog is appended exactly at the linker's ROM_END.
        subprocess.run(['make', '-j1', '-f', SGDK / 'makefile.gen', f'GDK={SGDK}',
                        f'PREFIX={prefix}', f'LIBGCC={SGDK}/lib/libgcc.a -lgcc',
                        'SIZEBND=true', 'release'], cwd=work, env=env, check=True)
        code = (work / 'out/rom.bin').read_bytes()
        symbols = {fields[-1]: int(fields[0], 16)
                   for line in (work / 'out/symbol.txt').read_text().splitlines()
                   if (fields := line.split()) and fields[-1] in ('_stext', '_sdata')}
        if len(code) != symbols['_stext'] + symbols['_sdata'] or len(code) % 2:
            raise ValueError('Unexpected SGDK ROM_END')

    notice = (HERE / 'SGDK-LICENSE.txt').read_text()
    if (SGDK / 'license.txt').read_text().strip() not in notice:
        raise ValueError('SGDK license changed; update the source notice')
    notice += f"\n{pin['repository']} @ {revision}\n"
    out = HERE / 'out'
    out.mkdir(exist_ok=True)
    (out / 'SGDK-LICENSE.txt').write_text(notice, encoding='utf-8')
    # The vector table and code only. md_player.py supplies the cartridge header.
    (out / 'player.dat').write_bytes(code[:0x100] + code[0x200:])


if __name__ == '__main__':
    main()
