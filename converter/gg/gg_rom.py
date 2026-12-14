#!/usr/bin/env python3
"""Build the Game Gear ROM: the runtime (SDCC) in banks 0-2, the streams after it.

The runtime in targets/gg/engine/src is compiled with SDCC's Z80 port. Its main
part must end below $4000 (slot 0): slot 1 maps the font banks while the text
runs. Code that runs now and then (BANKED_SOURCES: the opening, the picture
effects' work, the effects table, text_bank.c's parts of the text) is in bank 1 (SDCC area _BANK1 at $4000, below
the header), and the bookmark, name check and name entry screens (PROFILE_SOURCES,
with overlay.s, and save.c's reading of a bookmark), which run before the text, and the culprit's name entry during it,
are in bank 2 (area _BANK2, linked at $24000: bank 2 in slot 1, PROFILE_CODE_BANK); the
caller maps the bank into slot 1 first. They read their data through slot 2 only.
The culprit's name check is the Mega Drive runtime's culprit.c (SHARED_SOURCES),
plain C. The converter's data goes into 16 KiB banks from bank 3 on (streams and
text through slot 2, the font through slot 1); layout.h tells the runtime where. The ROM carries the "TMR SEGA"
header with the checksum of the first 32 KiB. See docs/gg.md.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

import gg_save

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'targets/gg/engine'
sys.path[:0] = [str(ROOT / 'converter/common')]
from rom_size import mbit  # noqa: E402
BANK = 0x4000
HEADER = 0x7FF0
CODE_LIMIT = 0x4000             # slot 1 maps the font banks
BANKED_SOURCES = ('boot.c', 'blades.c', 'stretch.c', 'sound_data.c', 'wave.c', 'text_bank.c')  # code and constants in bank 1 (slot 1)
PROFILE_SOURCES = ('profile.c', 'culprit.c', 'save.c')    # in bank 2 (slot 1); overlay.s puts its code there too
PROFILE_CODE_BANK = 2                           # (PROFILE_BANK is the profile stream's data)
PROFILE_LINK = PROFILE_CODE_BANK << 16 | BANK        # the linker's address of bank 2's $4000 (read_ihx maps it)
SHARED_SOURCES = ROOT / 'targets/md/engine/src'  # culprit.c and culprit.h, shared with the Mega Drive runtime
BANKED_LIMIT = HEADER
FIRST_DATA_BANK = 3
BANKS = 256                     # the mapper's bank register is one byte ($FFFE, $FFFF): 4 MiB of ROM
# Power-on frames that pass before the runtime counts its first VBlank (setting
# up the VDP and clearing VRAM with interrupts off), measured in MesenCE: in the
# VBlank of power-on frame n the runtime has counted n - 16. Measure again when
# the start-up code changes (docs/gg.md).
BOOT_FRAME_OFFSET = 16


def tool(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f'{name} not found; install SDCC (for example: apt-get install sdcc)')
    return path


def read_ihx(path):
    """Intel HEX records as a bytearray from address 0. An address of $10000 and above is bank (its upper
    bits) at slot 1 ($4000-$7FFF): the ROM's offset bank x $4000 + address within the bank."""
    image, upper = bytearray(), 0
    for line in path.read_text().splitlines():
        if not line.startswith(':'):
            continue
        data = bytes.fromhex(line[1:])
        count, address, kind = data[0], data[1] << 8 | data[2], data[3]
        if kind == 1:
            break
        if kind == 4:
            upper = data[4] << 8 | data[5]
            continue
        if kind != 0:
            raise ValueError(f'Unsupported Intel HEX record type {kind}')
        if upper:
            linked = upper << 16 | address
            if not BANK <= linked & 0xFFFF < 2 * BANK:
                raise ValueError(f'Banked code at ${linked:X} is not in slot 1')
            address = (linked >> 16) * BANK + (linked & (BANK - 1))
        if len(image) < address + count:
            image.extend(bytes(address + count - len(image)))
        image[address:address + count] = data[4:4 + count]
    return image


def symbols(noi):
    """SDCC's NoICE symbol file as {name: address}."""
    result = {}
    for line in noi.read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == 'DEF':
            result[parts[1]] = int(parts[2], 16)
    return result


def areas(map_path):
    """{area: (start, size)} from SDCC's map file."""
    result = {}
    for line in map_path.read_text().splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].startswith('_') and len(parts[1]) == 8 and len(parts[2]) == 8:
            try:
                result[parts[0]] = (int(parts[1], 16), int(parts[2], 16))
            except ValueError:
                pass
    return result


def header(rom):
    """The Sega header at $7FF0: checksum of $0000-$7FEF, Game Gear international, 32 KiB range."""
    rom[HEADER:HEADER + 8] = b'TMR SEGA'
    rom[HEADER + 8:HEADER + 10] = b'\0\0'
    checksum = sum(rom[:HEADER]) & 0xFFFF
    rom[HEADER + 10:HEADER + 12] = checksum.to_bytes(2, 'little')
    rom[HEADER + 12:HEADER + 15] = b'\0\0\0'
    rom[HEADER + 15] = 0x7C


def text_defines(text):
    """layout.h values of the text (gg_text.json): default names and the cursors as glyph indices, the
    morph steps' maps (gg_text.morph_maps)."""
    names = ','.join('{' + ','.join(str(v) for v in n + [0xFFFF]) + '}' for n in text['names'])
    arrow, page = text['cursors']
    maps = text.get('morph_maps') or [list(range(32))]     # (one map: C has no empty arrays)
    return {'TEXT_NAMES': '{' + names + '}', 'TEXT_CURSOR_ARROW': arrow, 'TEXT_CURSOR_PAGE': page,
            'TEXT_SHORT_GLYPH': text.get('short_glyph', 0x100),
            'TEXT_ELLIPSIS': text['ellipsis'], 'TEXT_MORPH_COUNT': len(maps), 'SAVE_PAGES': text.get('save_pages', 0),
            'SAVE_CODES': text['glyphs'], 'SAVE_CRC_TABLE': gg_save.crc_table(),
            'TEXT_MORPH_MAPS': '{' + ','.join('{' + ','.join(map(str, m)) + '}' for m in maps) + '}'}


def boot_defines(boot):
    """The boot stream's timeline and the address of its title fade."""
    title = boot['title']
    bank, offset = divmod(title['fade_offset'], BANK)
    return dict(BOOT_FRAMES=boot['frames'], BOOT_FIRST_FRAME=boot['first_frame'],
                BOOT_TITLE_READY=title['ready'], BOOT_TITLE_FADE_FRAME=title['fade'],
                BOOT_TITLE_FADE_BANK=bank, BOOT_TITLE_FADE_ADDRESS=0x8000 + offset)


def check_banks(banks):
    """Stops a ROM whose data passes the banks the mapper reaches (2026-12-12).

    The bank registers ($FFFE, $FFFF) take a byte, so bank 256 is read as bank 0: a ROM past them builds
    and runs, its last banks' data read from the first ones. The Game Gear grew to 267 banks as the ways
    were added, and the bookmark's own two (265 and 266) were read as the font's, with nothing to say so."""
    if banks > BANKS:
        raise ValueError(f'The data ends at bank {banks - 1}, past the {BANKS} banks the mapper reaches '
                         f'({(banks - BANKS) * BANK // 1024} KiB too much): the streams must give up that much')


def build(output, streams, boot_frame_offset=BOOT_FRAME_OFFSET, defines=None):
    """streams: {name: (bytes, {define: value})}, each from a new bank with NAME_BANK defined;
    defines: further layout.h values. Returns the build report."""
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'obj'
    work.mkdir()
    banks, bank = [], FIRST_DATA_BANK
    defines = {'BOOT_FRAME_OFFSET': boot_frame_offset, 'PROFILE_CODE_BANK': PROFILE_CODE_BANK, **(defines or {})}
    for name, (data, values) in streams.items():
        for key in [f'{name.upper()}_BANK', *values]:
            if key in defines:
                raise ValueError(f'layout.h define {key} given twice')
        defines[f'{name.upper()}_BANK'] = bank
        defines.update(values)
        padded = data + bytes(-len(data) % BANK)
        banks.append(padded)
        bank += len(padded) // BANK
    (work / 'layout.h').write_text('/* Generated by converter/gg/gg_rom.py. */\n'
                                   + ''.join(f'#define {k} {v}\n' for k, v in defines.items()))
    asm, cc = tool('sdasz80'), tool('sdcc')
    objects = []
    for source in ('crt0.s', 'player.s', 'upload.s', 'draw.s', 'psg.s', 'pcm.s', 'overlay.s', 'stretch_line.s',
                   'wave_line.s'):
        target = work / source.replace('.s', '.rel')
        subprocess.run([asm, '-plosgff', '-o', str(target), str(ENGINE / 'src' / source)], check=True)
        objects.append(target)
    for source in ('main.c', 'boot.c', 'text.c', 'text_bank.c', 'profile.c', 'sound.c', 'sound_data.c', 'culprit.c', 'blades.c',
                   'stretch.c', 'wave.c', 'save.c'):
        target = work / source.replace('.c', '.rel')
        banked = (['--codeseg', 'BANK1', '--constseg', 'BANK1'] if source in BANKED_SOURCES else
                  ['--codeseg', 'BANK2', '--constseg', 'BANK2'] if source in PROFILE_SOURCES else [])
        path = SHARED_SOURCES / source if source == 'culprit.c' else ENGINE / 'src' / source
        subprocess.run([cc, '-mz80', '-c', '--opt-code-speed', *banked, '-I', str(work), '-I', str(SHARED_SOURCES),
                        '-o', str(target), str(path)], check=True)
        objects.append(target)
    ihx = work / 'rom.ihx'
    subprocess.run([cc, '-mz80', '--no-std-crt0', '--code-loc', '0x0100', '--data-loc', '0xC000',
                    f'-Wl-b_BANK1=0x{BANK:04X}', f'-Wl-b_BANK2=0x{PROFILE_LINK:05X}', '-o', str(ihx)]
                   + [str(o) for o in objects], check=True)
    code = read_ihx(ihx)
    sizes = areas(work / 'rom.map')
    main_end = max(start + size for name, (start, size) in sizes.items() if start < BANK and name not in ('_HEADER0',))
    banked_end = sum(sizes.get('_BANK1', (BANK, 0)))
    profile_end = sum(sizes.get('_BANK2', (PROFILE_LINK, 0)))
    if main_end > CODE_LIMIT:
        raise ValueError(f'The runtime ends at ${main_end:04X}, past slot 0 (${CODE_LIMIT:04X})')
    if banked_end > BANKED_LIMIT:
        raise ValueError(f'The banked runtime ends at ${banked_end:04X}, past ${BANKED_LIMIT:04X}')
    if profile_end > PROFILE_LINK + BANK:
        raise ValueError(f'The profile screens end at ${profile_end:05X}, past bank {PROFILE_CODE_BANK}')
    check_banks(bank)
    rom = code + bytes(FIRST_DATA_BANK * BANK - len(code))
    header(rom)
    for data in banks:
        rom += data
    size = BANK                                 # a power of 2
    while size < len(rom):
        size *= 2
    rom += bytes(size - len(rom))
    (output / 'rom.gg').write_bytes(rom)
    names = symbols(work / 'rom.noi')
    (output / 'symbols.txt').write_text(''.join(f'{a:08x} D {n}\n' for n, a in sorted(names.items(), key=lambda x: x[1])))
    report = dict(format='kamaitachi-gg-build', version=1, rom='rom.gg', rom_bytes=len(rom), rom_mbit=mbit(len(rom)), code_bytes=main_end,
                  banked_code_bytes=banked_end - BANK, profile_code_bytes=profile_end - PROFILE_LINK,
                  data_banks=bank - FIRST_DATA_BANK, defines=defines)
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    import gg_credits
    import gg_music
    import gg_profile
    import gg_sfx
    import gg_scene
    import gg_snow
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assets', type=Path, help='OUTPUT/assets of convert.py --target gg (boot, text, profile, scene, '
                                                  'music, sfx, credits, snow)')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    boot = json.loads((args.assets / 'boot/boot.json').read_text())
    text = json.loads((args.assets / 'text/text.json').read_text())
    profile = json.loads((args.assets / 'profile/profile.json').read_text())
    scene = json.loads((args.assets / 'scene/scene.json').read_text())
    streams = {'boot': ((args.assets / 'boot/boot.stream').read_bytes(), boot_defines(boot)),
               'font': ((args.assets / 'text/font.bin').read_bytes(), {}),
               'text': ((args.assets / 'text/text.bin').read_bytes(), {}),
               'profile': ((args.assets / 'profile/profile.bin').read_bytes(), {}),
               'scene': ((args.assets / 'scene/scene.bin').read_bytes(), {}),
               'tiles': ((args.assets / 'scene/tiles.bin').read_bytes(), {}),
               'stretch': ((args.assets / 'scene/stretch.bin').read_bytes(), {}),
               'iris': ((args.assets / 'scene/iris.bin').read_bytes(), {}),
               'wave': ((args.assets / 'scene/wave.bin').read_bytes(), {}),
               'music': ((args.assets / 'music/music.bin').read_bytes(), {}),
               'sfx': ((args.assets / 'sfx/sfx.bin').read_bytes(), {}),
               'credits': ((args.assets / 'credits/credits.bin').read_bytes(), {}),
               'snow': ((args.assets / 'snow/snow.bin').read_bytes(), {}),
               'save': ((args.assets / 'text/save-pages.bin').read_bytes(), {}),
               'save_codes': ((args.assets / 'text/save-codes.bin').read_bytes(), {})}
    music = json.loads((args.assets / 'music/music.json').read_text())
    sfx = json.loads((args.assets / 'sfx/sfx.json').read_text())
    credits = json.loads((args.assets / 'credits/credits.json').read_text())
    snow = json.loads((args.assets / 'snow/snow.json').read_text())
    defines = {**text_defines(text), **gg_profile.defines(profile, boot['last_frame']),
               **gg_scene.defines(scene), **gg_music.defines(music, boot['title']['first'], boot['title']['black']),
               **gg_sfx.defines(sfx), **gg_credits.defines(credits),
               **gg_snow.defines(snow)}
    print(json.dumps(build(args.output, streams, defines=defines), indent=2))
