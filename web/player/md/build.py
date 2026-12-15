"""Build just the music player, with no cartridge, track list or samples.

Use the converter's setup-sgdk-linux.sh and m68k-elf toolchain (MARSDEV).
The browser needs md_player.py and the two files in out/, not a compiler.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[2] / 'targets/md/engine'
SGDK = ENGINE / 'vendor/sgdk'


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
        (work / 'src').mkdir()
        shutil.copyfile(HERE / 'main.c', work / 'src/main.c')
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
