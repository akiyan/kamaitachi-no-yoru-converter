#!/usr/bin/env python3
"""Build the Mega Drive ROM from a resolved route and converted assets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'targets/md/engine'
sys.path[:0] = [str(ROOT / 'converter/common')]
from rom_size import mbit  # noqa: E402
# Sega mapper: $000000-$1FFFFF stay fixed and four 512 KB windows switch: $200000 holds the story's
# text (targets/md/engine/scripts/story_banks.py), $280000 the PCM of the scene ambiences and $300000
# the one-shots (targets/md/engine/scripts/pcm_banks.py), $380000 the background pages
# (targets/md/engine/scripts/rom_banks.py). See docs/rom-layout.md.
FIXED_BYTES = 0x200000
PAGE_BYTES = 0x80000
MD_MAPPERS = ('sega', 'everdrive-ssf')
# SGDK's MEMORY_HIGH (memory_base.h): the top of RAM less its 0xA00-byte stack.
MEMORY_HIGH = 0x1000000 - 0x0A00
# Generated or machine-local engine paths are never copied into a build workspace.
EXCLUDES = ['.git', '/vendor', '/out/', '/build/', '/assets/', '/res/*.bin', '/res/port_bgm/',
            '/res/sfx.res', '/src/port_title/', '/src/back_img.*', '/src/effect_img.*', '/src/silhouette_img.*',
            '/src/script.h', '/src/profile_data.h', '/src/credits_data.h', '/src/title_img.*', '/src/bank_img.*', '/src/logo_data.h']


def source_state():
    """Record the converter revision used for a build."""
    def git(*args):
        return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True).stdout.strip()
    return dict(head=git('rev-parse', 'HEAD') or None, status=git('status', '--porcelain=v1'))


def pad_bytes(linked):
    """The filler at the end of the linked image, which says nothing about how full the ROM is.

    SGDK rounds out/rom.bin up to a multiple of 128 KB, and this build pads the fixed area to
    $200000 anyway, so that filler is not content. `fixed_free_bytes` counts it as used, which is
    the safe way round for the limit below; this is what to add to it to see the room really left.
    A resource that itself ends in zeros is counted as filler too, so this is a lower bound on the
    usage and the rounding bounds the error: the padding is always less than 128 KB.
    """
    end = len(linked)
    while end and linked[end - 1] in (0x00, 0xFF):
        end -= 1
    return min(len(linked) - end, PAGE_BYTES // 4 - 1)


def content_end(symbols):
    """Where the linked image's content ends: the text section, then the data loaded after it
    (SGDK md.ld: _stext is SIZEOF(.text), _sdata SIZEOF(.data)). The rest up to FIXED_BYTES is free."""
    return symbols['_stext'] + symbols['_sdata']


def read_symbols(path):
    symbols = {}
    for line in path.read_text().splitlines():
        fields = line.split()
        if len(fields) >= 3:
            symbols[fields[2]] = int(fields[0], 16)
    return symbols


def heap_bytes(symbols):
    """SGDK's heap (memory.c MEM_init): from _bend, rounded up to a word, to MEMORY_HIGH less the end mark."""
    start = (symbols['_bend'] & 0xFFFFFF) + 1 & ~1
    return MEMORY_HIGH - (start + 2)


def build(run, route, assets, jobs=2, title_art=None, title=True, mapper='sega'):
    """Compile the SGDK engine in a fresh workspace below ``run``."""
    if mapper not in MD_MAPPERS:
        raise ValueError(f'Unsupported Mega Drive mapper: {mapper!r}')
    sgdk = ENGINE / 'vendor/sgdk'
    if not (sgdk / 'makefile.gen').is_file():
        raise ValueError('SGDK is missing; run targets/md/engine/scripts/setup-sgdk-linux.sh first')
    # The sound effects kept as codes need the fork's packed PCM (akiyan/SGDK 50e2db3, pcm_vq.py).
    if 'XGM2_playPackedPCMEx' not in (sgdk / 'inc/snd/xgm2.h').read_text(errors='replace'):
        raise ValueError('SGDK predates the packed PCM of the sound effects; '
                         'run targets/md/engine/scripts/setup-sgdk-linux.sh again to update it')
    for name in ('font/ui-glyphs.json', 'audio.json', 'manifest.json', 'silhouettes.json', 'profile/profile.json',
                 'credits/staff-roll.json'):
        if not (assets / name).is_file():
            raise ValueError(f'Converted assets are incomplete: {name}')
    if 'bgm_files' not in json.loads((assets / 'audio.json').read_text()):
        raise ValueError('Link prepared music before building')
    work = run / 'workspace'
    # build.sh runs python3 from PATH; use this interpreter so its packages (numpy, Pillow) are found.
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ.get('PATH', '')])
    env = dict(os.environ, PATH=path, TZ='Asia/Tokyo', PORT_IR=str(route.resolve(strict=True)),
               PORT_ASSETS=str(assets.resolve(strict=True)), PORT_TEST_PREFIX='0', PORT_MD_MAPPER=mapper)
    for key in ('TFB_SPRITE', 'PORT_TITLE_ART', 'PORT_NO_TITLE'):
        env.pop(key, None)
    if title_art is not None:
        env['PORT_TITLE_ART'] = str(title_art.resolve(strict=True))
    if not title:
        env['PORT_NO_TITLE'] = '1'

    def engine(room, mode):
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        subprocess.run(['rsync', '-a', *[f'--exclude={p}' for p in EXCLUDES], f'{ENGINE}/', f'{work}/'], check=True)
        (work / 'vendor').symlink_to(sgdk.parent.resolve())
        with (run / 'md-build.log').open(mode) as log:
            log.write(f'== engine build, {room} bytes of the fixed area for sounds ==\n')
            log.flush()
            subprocess.run(['bash', './build.sh', f'-j{jobs}'], cwd=work, env=dict(env, PORT_FIXED_ROOM=str(room)),
                           stdout=log, stderr=subprocess.STDOUT, check=True)

    # What the fixed area has left over keeps sounds out of the PCM windows where that saves a page
    # (pcm_banks.spare), and only the link says how much is left: when the first link leaves room for
    # the page compile_port offers (out/fixed_sounds.json), the engine is built again with that room.
    engine(0, 'w')
    fixed = work / 'out/fixed_sounds.json'
    offer = json.loads(fixed.read_text())['offer'] if fixed.is_file() else None
    room = FIXED_BYTES - content_end(read_symbols(work / 'out/symbol.txt'))
    if offer is not None and offer <= room:
        engine(room, 'a')
    fixed_sounds = json.loads(fixed.read_text()) if fixed.is_file() else dict(bytes=0, sounds={})
    rom = run / 'rom.bin'
    linked = (work / 'out/rom.bin').read_bytes()
    pages = (work / 'out/banks.bin').read_bytes()
    story = (work / 'out/story.bin').read_bytes()
    pcm = (work / 'out/pcm_banks.bin')
    pcm = pcm.read_bytes() if pcm.is_file() else b''
    ambience = (work / 'out/amb_banks.bin')
    ambience = ambience.read_bytes() if ambience.is_file() else b''
    if len(pcm) % PAGE_BYTES or len(ambience) % PAGE_BYTES:
        raise RuntimeError('PCM mapper pages are not page aligned')
    if not story or len(story) % PAGE_BYTES:
        raise RuntimeError('Story mapper pages are missing or not page aligned')
    if len(linked) > FIXED_BYTES:
        raise RuntimeError(f'The fixed ROM area exceeds ${FIXED_BYTES:06X} by {len(linked) - FIXED_BYTES} bytes')
    if not pages or len(pages) % PAGE_BYTES:
        raise RuntimeError('Mapper pages are missing or not page aligned')
    if (mapper == 'everdrive-ssf'
            and FIXED_BYTES + len(story) + len(ambience) + len(pcm) + len(pages) > 30 * PAGE_BYTES):
        raise RuntimeError('The ROM would overlap Extended-SSF reserved banks 30–31')
    # The pages follow the fixed area in window order, so the first page of the first window is the
    # one the cartridge maps into it at reset: the story's ($200000), then the ambiences' ($280000),
    # the one-shots' ($300000) and the background pages. The runtime selects a page of every window
    # before it reads it (main.c storyForgetPage, bankForgetPage, pcmForgetPages), so the pages of
    # the later windows need not sit at their own window's address.
    rom.write_bytes(linked + b'\xff' * (FIXED_BYTES - len(linked)) + story + ambience + pcm + pages)
    shutil.copy2(work / 'out/symbol.txt', run / 'symbols.txt')
    shutil.copy2(work / 'out/port-source-map.json', run / 'port-source-map.json')
    # SGDK places code and C constants before _etext, then binary resources.
    # SRAM transactions require the code to stay below the 2 MiB SRAM window.
    symbols = read_symbols(run / 'symbols.txt')
    if symbols.get('_etext', 0x200000) >= 0x200000:
        raise RuntimeError('Code/C constants overlap the SRAM window')
    witness = symbols.get('port_compiled_font_bytes')
    if witness is None:
        raise RuntimeError('Missing compiled resource-size witness')
    compiled = int.from_bytes(rom.read_bytes()[witness:witness + 4], 'big')
    if compiled != symbols.get('font12_1bpp_size'):
        raise RuntimeError('C compilation used a stale resource header')
    heap_free = heap_bytes(symbols) - int.from_bytes(rom.read_bytes()[symbols['port_heap_need']:][:4], 'big')
    if heap_free < 0:
        raise RuntimeError(f'The RAM variables leave the heap {-heap_free} bytes short of the DMA buffers')
    return dict(rom=str(rom), bytes=rom.stat().st_size, mbit=mbit(rom.stat().st_size), sha256=hashlib.sha256(rom.read_bytes()).hexdigest(),
                fixed_bytes=len(linked), fixed_free_bytes=FIXED_BYTES - len(linked),
                fixed_pad_bytes=pad_bytes(linked), fixed_room_bytes=FIXED_BYTES - content_end(symbols),
                fixed_sound_bytes=fixed_sounds['bytes'],
                fixed_sounds=sum(len(names) for names in fixed_sounds['sounds'].values()),
                bank_pages=len(pages) // PAGE_BYTES,
                story_pages=len(story) // PAGE_BYTES,
                pcm_pages=len(pcm) // PAGE_BYTES, ambience_pages=len(ambience) // PAGE_BYTES,
                heap_free_bytes=heap_free,
                title=title, mapper=mapper,
                route_sha256=hashlib.sha256(route.read_bytes()).hexdigest(), source=source_state())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('route', type=Path)
    parser.add_argument('assets', type=Path)
    parser.add_argument('output', type=Path, help='new directory for the build')
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--title-art', type=Path)
    parser.add_argument('--no-title', action='store_true')
    parser.add_argument('--md-mapper', choices=MD_MAPPERS, default='sega')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a new output directory')
    print(json.dumps(build(args.output, args.route, args.assets, args.jobs,
                            args.title_art, not args.no_title, mapper=args.md_mapper), indent=2))
