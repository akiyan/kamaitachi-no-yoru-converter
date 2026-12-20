#!/usr/bin/env python3
"""Build the Mega Drive ROM from a resolved route and converted assets."""
import argparse
from fnmatch import fnmatchcase
import hashlib
from itertools import combinations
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
# A window's page the fixed area keeps (fixed_page_choices) starts on this boundary: a sound page on a
# 32 KB bank, as in the ROM, so the codebooks of its codes stay at the start of theirs (pcm_vq.py).
FIXED_PAGE_ALIGN = dict(story=0x100, backgrounds=0x100, ambiences=0x8000, **{'one-shots': 0x8000})
# Where each window's reports and kept page are (out/).
FIXED_PAGE_FILES = dict(story=('story_banks.json', 'story_fixed.bin'), backgrounds=('banks.json', 'banks_fixed.bin'),
                        ambiences=('amb_banks.json', 'amb_fixed.bin'), **{'one-shots': ('pcm_banks.json', 'pcm_fixed.bin')})
# SGDK's MEMORY_HIGH (memory_base.h): the top of RAM less its 0xA00-byte stack.
MEMORY_HIGH = 0x1000000 - 0x0A00
# Generated or machine-local engine paths are never copied into a build workspace.
EXCLUDES = ['.git', '/vendor', '/out/', '/build/', '/assets/', '/res/*.bin', '/res/port_bgm/',
            '/res/sfx.res', '/src/port_title/', '/src/back_img.*', '/src/effect_img.*', '/src/silhouette_img.*',
            '/src/script.h', '/src/profile_data.h', '/src/credits_data.h', '/src/title_img.*', '/src/bank_img.*', '/src/logo_data.h']


SETUP_SGDK = 'targets/md/engine/scripts/setup-sgdk-linux.sh'


# The SGDK fork's one revision the engine is built with (2026-12-12): its branch moves, and a build from
# its tip could give another ROM from the same converter. setup-sgdk-linux.sh checks this revision out.
SGDK_PIN = ENGINE / 'sgdk.json'


def sgdk_revision(sgdk):
    """The commit vendor/sgdk has checked out, or None where git cannot say."""
    done = subprocess.run(['git', '-C', str(sgdk), 'rev-parse', 'HEAD'], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 and (sgdk / '.git').exists() else None


def sgdk_problems(sgdk=ENGINE / 'vendor/sgdk', pin=SGDK_PIN):
    """What is wrong with the SGDK setup-sgdk-linux.sh leaves in vendor/sgdk (empty when nothing is)."""
    if not (sgdk / 'makefile.gen').is_file():
        return [f'SGDK is missing; run {SETUP_SGDK} first']
    problems = []
    # The fork's own pieces (the loop point of xgm2tool, the packed PCM of the sound effects; pcm_vq.py)
    # come with the pinned revision, so it is the revision that is checked.
    revision = json.loads(Path(pin).read_text())['revision']
    found = sgdk_revision(sgdk)
    if found != revision:
        problems.append(f"SGDK in {sgdk} is {found[:7] if found else 'not a git checkout'}, and the engine is "
                        f'built with {revision[:7]} ({Path(pin).relative_to(ROOT) if Path(pin).is_relative_to(ROOT) else pin}); '
                        f'run {SETUP_SGDK} again')
    if not (sgdk / 'lib/libmd.a').is_file() or not all((sgdk / 'bin' / t).is_file() for t in SGDK_TOOLS):
        problems.append(f"SGDK's library or host tools are not built; run {SETUP_SGDK} again")
    return problems


# The host tools setup-sgdk-linux.sh builds into vendor/sgdk/bin.
SGDK_TOOLS = ('bintos', 'convsym', 'sjasm', 'xgmtool')


def missing_tools(env=None):
    """The programs the engine build runs that this machine lacks, each with what to do (empty when none).

    Checked before a conversion starts (convert.py), since the build is its last stage: without this a
    missing compiler or Java was found half an hour in. The compiler is looked for as build.sh looks:
    $MARSDEV/m68k-elf/bin (default $HOME/toolchains/mars), then PATH."""
    env = os.environ if env is None else env
    mars = Path(env.get('MARSDEV') or Path(env.get('HOME') or Path.home()) / 'toolchains/mars')
    prefix = env.get('PREFIX', 'm68k-elf-')
    path = env.get('PATH', '')
    missing = []
    if not shutil.which(f'{prefix}gcc', path=os.pathsep.join([str(mars / 'm68k-elf/bin'), path])):
        missing.append(f'{prefix}gcc is missing: unpack the marsdev toolchain into $HOME/toolchains/mars '
                       'or point MARSDEV at it (README)')
    for tool, use in (('java', "SGDK's rescomp"), ('make', 'the engine build'), ('ffmpeg', 'the sound effects')):
        if not shutil.which(tool, path=path):
            missing.append(f'{tool} is missing ({use}; README)')
    return missing


def check_song_samples(rom, assets):
    """Stop where a song's PCM samples are not in the ROM as its XGM2 file has them.

    rescomp's XGM2 resource reads each .xgm and writes it again; SGDK's xgm2tool loaded an XGM2 file's signed
    samples without unsigning them and signed them again on output, so every song's samples went into the ROM
    sign-flipped: silence at the DAC's floor and each drum hit a loud full-scale step (akiyan/SGDK#4, fixed in
    the fork's cba52b1). A stretch of each song's first sample that is not silence must be found as it is."""
    audio = json.loads((assets / 'audio.json').read_text())
    for entry in audio.get('bgm_files', {}).values():
        data = (assets / 'bgm' / entry['file']).read_bytes()
        if data[:4] != b'XGM2' or data[5] & 2:
            continue
        samples = int.from_bytes(data[6:8], 'little') * 256
        block = data[0x104:0x104 + samples]
        probe = next((block[at:at + 32] for at in range(0, max(0, len(block) - 32), 32)
                      if len(set(block[at:at + 32])) > 8), None)
        if probe is None:
            continue
        if probe not in rom:
            flipped = bytes(b ^ 0x80 for b in probe) in rom
            raise ValueError(f"Song {entry['file']}: its PCM samples are not in the ROM as written"
                             + (' (sign-flipped: an SGDK without akiyan/SGDK cba52b1; run '
                                f'{SETUP_SGDK} again)' if flipped else ''))


def excluded(rel, is_dir):
    """Whether EXCLUDES leaves out the engine path rel (POSIX, relative), read as rsync reads them: a pattern
    with a leading '/' matches the whole path from the engine's root, one without matches the last name,
    one with a trailing '/' matches directories only, and '*' stays within one name."""
    parts = rel.split('/')
    for pattern in EXCLUDES:
        if pattern.endswith('/') and not is_dir:
            continue
        pattern = pattern.rstrip('/')
        if pattern.startswith('/'):
            names = pattern[1:].split('/')
            if len(names) == len(parts) and all(fnmatchcase(p, n) for p, n in zip(parts, names)):
                return True
        elif fnmatchcase(parts[-1], pattern):
            return True
    return False


def copy_engine(source, target):
    """Copy the engine into a build workspace without EXCLUDES, keeping links and modes (rsync -a's job,
    done here so the build needs no rsync)."""
    for top, dirs, files in os.walk(source):
        rel = Path(top).relative_to(source)
        (target / rel).mkdir(parents=True, exist_ok=True)
        for name in sorted(dirs):
            path = Path(top) / name
            if excluded((rel / name).as_posix(), True) or path.is_symlink():
                dirs.remove(name)
                if path.is_symlink() and not excluded((rel / name).as_posix(), False):
                    os.symlink(os.readlink(path), target / rel / name)
        for name in files:
            if not excluded((rel / name).as_posix(), False):
                shutil.copy2(Path(top) / name, target / rel / name, follow_symlinks=False)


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


def fixed_blocks(out):
    """The top of the space for the link and kept pages, and the blocks reserved above it."""
    blocks = {}
    layers = out / 'layers.json'
    if layers.is_file():
        blocks['layers'] = json.loads(layers.read_text())
    shapes = json.loads((out / 'banks.json').read_text()).get('lens_shapes')
    if shapes:
        blocks['lens'] = shapes
    top, data = FIXED_BYTES, {}
    for name in sorted(blocks, key=lambda k: -blocks[k]['address']):
        address = blocks[name]['address']
        blob = (out / f'{name}_fixed.bin').read_bytes()
        if len(blob) != blocks[name]['bytes'] or address < 0 or address + len(blob) > top:
            raise RuntimeError(f'The fixed {name} block does not fit at ${address:06X}')
        data[address] = blob
        top = address
    return top, data


def fixed_page_choices(room, reports, top=FIXED_BYTES):
    """The sets of windows' pages the fixed area's room can keep, best first: [{window: [page, address]}].

    The candidates are the story's last page (story_banks.py) and the smallest page of each other
    window (rom_banks.keep_fixed, pcm_banks.keep_fixed); each one kept is a page less in the ROM. The
    most pages come first, then the fewest bytes, so the rest of the room stays for what the story
    adds. Each page goes at the highest aligned address that fits below the last block, with the
    most aligned pages first (FIXED_PAGE_ALIGN). reports: {window: its report
    (FIXED_PAGE_FILES)} of a build that kept none; a window without one has no candidate. room is
    what that build's link left: the next link only gives the addresses new values, so it should
    end where this one did, and build() checks that it does. top: the start of the layers and
    lens shapes (fixed_blocks), not necessarily on a sound bank boundary."""
    candidates = []
    for name, report in reports.items():
        pages = report['pages']
        if pages:
            index = len(pages) - 1 if name == 'story' else min(range(len(pages)), key=lambda i: pages[i]['bytes'])
            # The story's pages after the first start with its runs' table, which the window still
            # holds while the fixed part's page is read (story_banks.new_page).
            head = report.get('head', 0) if name == 'story' and index else 0
            candidates.append((name, index, pages[index]['bytes'] - head))

    def placed(chosen):
        at, kept = top, {}
        for name, index, size in sorted(chosen, key=lambda c: -FIXED_PAGE_ALIGN[c[0]]):
            at = (at - size) // FIXED_PAGE_ALIGN[name] * FIXED_PAGE_ALIGN[name]
            kept[name] = [index, at]
        return kept

    # Taking a story or sound page away can send the tables in its tail back to the
    # background pages. Don't rely on a measured background size in that same choice.
    tables = reports.get('backgrounds', {}).get('tables', {})
    tails = {t['bank'] for t in tables.values()}

    def need(kept):
        return top - min(address for _, address in kept.values())

    def fits(kept):
        if 'backgrounds' in kept and any(reports[name]['pages'][index]['bank'] in tails
                                         for name, (index, _) in kept.items() if name != 'backgrounds'):
            return False
        return need(kept) <= room

    choices = (placed(c) for count in range(len(candidates), 0, -1) for c in combinations(candidates, count))
    return sorted(filter(fits, choices), key=lambda c: (-len(c), need(c)))


def build(run, route, assets, jobs=2, title_art=None, title=True, mapper='sega', gallery=None):
    """Compile the SGDK engine in a fresh workspace below ``run``."""
    if mapper not in MD_MAPPERS:
        raise ValueError(f'Unsupported Mega Drive mapper: {mapper!r}')
    sgdk = ENGINE / 'vendor/sgdk'
    problems = sgdk_problems(sgdk) + missing_tools()
    if problems:
        raise ValueError('; '.join(problems))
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
    for key in ('TFB_SPRITE', 'PORT_TITLE_ART', 'PORT_NO_TITLE', 'PORT_BG_GALLERY'):
        env.pop(key, None)
    if gallery:
        env['PORT_BG_GALLERY'] = str(gallery)
    if title_art is not None:
        env['PORT_TITLE_ART'] = str(title_art.resolve(strict=True))
    if not title:
        env['PORT_NO_TITLE'] = '1'

    def engine(room, mode, kept=None):
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        copy_engine(ENGINE, work)
        (work / 'vendor').symlink_to(sgdk.parent.resolve())
        with (run / 'md-build.log').open(mode) as log:
            log.write(f'== engine build, {room} bytes of the fixed area for sounds, pages kept there: {kept or {}} ==\n')
            log.flush()
            subprocess.run(['bash', './build.sh', f'-j{jobs}'], cwd=work,
                           env=dict(env, PORT_FIXED_ROOM=str(room), PORT_FIXED_PAGES=json.dumps(kept or {})),
                           stdout=log, stderr=subprocess.STDOUT, check=True)

    return assemble(run, route, assets, title, mapper, engine, source_state)


def assemble(run, route, assets, title, mapper, engine, source_state):
    """Relink as space allows, then place and validate the cartridge for either build host."""
    work = run / 'workspace'
    # What the fixed area has left over keeps sounds out of the PCM windows where that saves a page
    # (pcm_banks.spare), and only the link says how much is left: when the first link leaves room for
    # the page compile_port offers (out/fixed_sounds.json), the engine is built again with that room.
    # What is left after that can keep whole pages of the windows (fixed_page_choices), with a third
    # link that reads them at the top of the fixed area. Should that link end above them after all,
    # the next choice is linked instead, and without any the build is linked again keeping none.
    engine(0, 'w')
    fixed = work / 'out/fixed_sounds.json'
    offer = json.loads(fixed.read_text())['offer'] if fixed.is_file() else None
    top, _ = fixed_blocks(work / 'out')
    room = top - content_end(read_symbols(work / 'out/symbol.txt'))
    sound_room = room if offer is not None and offer <= room else 0
    if sound_room:
        engine(sound_room, 'a')
        room = top - content_end(read_symbols(work / 'out/symbol.txt'))
    choices = fixed_page_choices(room, {name: json.loads((work / 'out' / report).read_text())
                                        for name, (report, _) in FIXED_PAGE_FILES.items()
                                        if (work / 'out' / report).is_file()}, top)
    kept = {}
    for choice in choices:
        engine(sound_room, 'a', choice)
        if content_end(read_symbols(work / 'out/symbol.txt')) <= min(address for _, address in choice.values()):
            kept = choice
            break
    if choices and not kept:
        engine(sound_room, 'a')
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
    if len(story) % PAGE_BYTES or (not story and 'story' not in kept):
        raise RuntimeError('Story mapper pages are missing or not page aligned')
    if len(linked) > FIXED_BYTES:
        raise RuntimeError(f'The fixed ROM area exceeds ${FIXED_BYTES:06X} by {len(linked) - FIXED_BYTES} bytes')
    if len(pages) % PAGE_BYTES or (not pages and 'backgrounds' not in kept):
        raise RuntimeError('Mapper pages are missing or not page aligned')
    # Kept pages, layers and lens shapes go above the linked content at the addresses used by
    # the runtime. Everything between these and the end of the fixed area is padding.
    image = bytearray(linked + b'\xff' * (FIXED_BYTES - len(linked)))
    end = content_end(read_symbols(work / 'out/symbol.txt'))
    final_top, blocks = fixed_blocks(work / 'out')
    if final_top != top or top < end:
        raise RuntimeError(f'The fixed blocks at ${final_top:06X} moved or overlap the linked image')
    for address, blob in blocks.items():
        image[address:address + len(blob)] = blob
    kept_bytes = {}
    for name, (_, file) in FIXED_PAGE_FILES.items():
        if name not in kept:
            continue
        blob, address = (work / 'out' / file).read_bytes(), kept[name][1]
        if address < end:
            raise RuntimeError(f'The {name} page kept in the fixed area overlaps the linked image by {end - address} bytes')
        if address + len(blob) > top or any(address < k[1] + kept_bytes[n] and k[1] < address + len(blob)
                                                    for n, k in kept.items() if n in kept_bytes):
            raise RuntimeError(f'The {name} page kept in the fixed area does not fit where it was given')
        image[address:address + len(blob)] = blob
        kept_bytes[name] = len(blob)
    if (mapper == 'everdrive-ssf'
            and FIXED_BYTES + len(story) + len(ambience) + len(pcm) + len(pages) > 30 * PAGE_BYTES):
        raise RuntimeError('The ROM would overlap Extended-SSF reserved banks 30–31')
    # The pages follow the fixed area in window order, so the first page of the first window is the
    # one the cartridge maps into it at reset: the story's ($200000), then the ambiences' ($280000),
    # the one-shots' ($300000) and the background pages. The runtime selects a page of every window
    # before it reads it (main.c storyForgetPage, bankForgetPage, pcmForgetPages), so the pages of
    # the later windows need not sit at their own window's address.
    rom.write_bytes(bytes(image) + story + ambience + pcm + pages)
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
    check_song_samples(rom.read_bytes(), assets)
    return dict(rom=str(rom), bytes=rom.stat().st_size, mbit=mbit(rom.stat().st_size), sha256=hashlib.sha256(rom.read_bytes()).hexdigest(),
                fixed_bytes=len(linked), fixed_free_bytes=FIXED_BYTES - len(linked),
                fixed_pad_bytes=pad_bytes(linked),
                fixed_room_bytes=min([top] + [address for _, address in kept.values()]) - content_end(symbols),
                fixed_page_bytes=kept_bytes,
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
    parser.add_argument('--gallery', type=int, metavar='FRAMES',
                        help='a check build: no story, every background in turn for FRAMES frames each '
                             '(picture i from power-on frame 60 + i * FRAMES)')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a new output directory')
    print(json.dumps(build(args.output, args.route, args.assets, args.jobs,
                            args.title_art, not args.no_title, mapper=args.md_mapper,
                            gallery=args.gallery), indent=2))
