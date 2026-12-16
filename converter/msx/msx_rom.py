#!/usr/bin/env python3
"""Build the MSX2 ROM: an ASCII16-X MegaROM with the runtime in bank 0, the data after it.

The runtime in targets/msx/engine/src is compiled with SDCC's Z80 port (MSX2). The BIOS maps
page 1 ($4000-$7FFF) to the cartridge and calls INIT from the "AB" header at $4000;
crt0 keeps bank 0 there (all code) and selects the cartridge for page 2 too, where the
data banks are switched in through the ASCII16-X register ($7000 + the bank's high 4 bits x $100:
4096 banks, the 8 MB of openMSX's flash at most; its RomFactory knows the mapper by the signature
"ASCII16X" at $4010, which crt0's header holds). Each stream starts at a new 16 KiB bank from bank
1, the pictures last (the only stream the runtime switches to above bank 255); layout.h tells the
runtime where. Bank 1 is code too: BANK1_C_SOURCES, linked for page 1 like bank 0 and called through
far.s. See docs/msx.md.
"""
import re
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'targets/msx/engine'
sys.path[:0] = [str(ROOT / 'converter/common')]
from rom_size import mbit  # noqa: E402
BANK = 0x4000
CODE_START = 0x4000
CODE_LOC = 0x4018                   # after the header and its signature
MAPPER = 'ASCII16-X'                # openMSX's name for it (-romtype)
MAX_ROM = 8 << 20                   # openMSX's ASCII16-X flash (S29GL064S)
LAST_STREAMS = ('figures', 'pictures')  # at the end: their banks may pass 255 (16-bit in the runtime)
CODE_LIMIT = 0x8000                 # page 2 is the data window
FIRST_DATA_BANK = 1
ASM_SOURCES = ('crt0.s', 'far.s', 'blit.s', 'fm.s', 'out.s', 'figure.s', 'flakes.s', 'particles_s.s', 'wave.s')
C_SOURCES = ('main.c', 'vdp.c', 'text.c', 'scene.c', 'music.c', 'save.c', 'front.c', 'profile.c', 'snow.c', 'tones.c',
             'credits.c', 'particles.c', 'shutter.c', 'stretch.c', 'wave_c.c', 'culprit.c', 'music_turn.c', 'story.c',
             'names.c', 'blades.c')
# The culprit's name check is the Mega Drive runtime's culprit.c (with the Game Gear's), from there.
SHARED_SOURCES = ROOT / 'targets/md/engine/src'
# Code that runs only before the story (the screens before it), rarely (the staff roll, the curtains' snow, the
# flash's shutter) or not from
# the frame interrupt (the bookmarks) is linked to RAM at RAM_CODE: its bytes go to the stream 'ramcode' (one bank) and main.c copies
# RAM_CODE_BYTES of it there at power-on, which leaves room in bank 0 (16 KB) for the rest. Its .s files name the
# area RAMCODE themselves. RAM: the variables from $C000, this code from RAM_CODE up to the tables at $F000-$F13F
# (blit.s), the stack below $F380 (576 bytes; docs/msx.md has the depth a whole route takes).
# main.c copies the code before it calls any of it (vdp.c's too).
RAM_C_SOURCES = ('save.c', 'vdp.c', 'snow.c', 'shutter.c', 'wave_c.c')
RAM_CODE, RAM_CODE_BYTES = 0xD000, 0x2000
# The second code bank (2026-11-25: bank 0 had 7 bytes left and RAM 76): these are linked for page 1 as area
# CODE1 at CODE1_BASE (sdld's banked address: the bank above the 16 bits) and go to the stream 'code1', the
# ROM's bank CODE1_BANK, which is the bank number SDCC gives their __banked functions (the area's digit).
# far.s (in RAM) shows the bank in page 1 for a call to a __banked function and puts the caller's back; the
# frame interrupt enters bank 0 through it. Code here may call only RAM (its code and variables), its own
# bank and bank 0's __banked functions; neither it nor RAM_C_SOURCES (which it calls) may use an SDCC library
# routine (multiplication, division: they are in bank 0): check_banks().
BANK1_C_SOURCES = ('front.c', 'profile.c', 'credits.c', 'particles.c', 'stretch.c', 'culprit.c', 'tones.c',
                   'music_turn.c', 'story.c')
# The third (2026-12-15, bank 1 had about 3 KB left): the name entry (names.c), area CODE2 in the ROM's bank 2,
# under the same rules as the second's (a code bank may call its own code, RAM and the other banks' __banked
# functions only).
BANK2_C_SOURCES = ('names.c', 'blades.c')    # the blades and the iris (2026-12-16: bank 0 had no room)
CODE_BANKS = {1: BANK1_C_SOURCES, 2: BANK2_C_SOURCES}     # the ROM's bank: its sources (area CODE<bank>)
CODE1_BANK = 1
CODE1_BASE = CODE1_BANK << 16 | CODE_START
FIRST_STREAMS = tuple(f'code{bank}' for bank in CODE_BANKS)
ROM_NAME = 'rom.rom'
# runtime variables the checks read (build.json symbols)
WATCHED = {'_frames': 2, '_ready': 1, '_text_waits': 2, '_text_done': 1, '_fm_kind': 1, '_fm_slot': 1,
           '_save_count': 2, '_text_resumed': 1, '_profile_waits': 1, '_culprit_called': 1,
           '_culprit_answer': 1, '_text_pc': 2, '_text_bank': 1, '_working': 1}


def tool(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f'{name} not found; install SDCC (for example: apt-get install sdcc)')
    return path


def read_ihx(path):
    """Intel HEX records as {address: byte}; an address above 16 bits is a banked area's (type 4 records
    give the high 16 bits: CODE1_BASE)."""
    image, high = {}, 0
    for line in path.read_text().splitlines():
        if not line.startswith(':'):
            continue
        data = bytes.fromhex(line[1:])
        count, address, kind = data[0], data[1] << 8 | data[2], data[3]
        if kind == 1:
            break
        if kind == 4:
            high = (data[4] << 8 | data[5]) << 16
            continue
        if kind != 0:
            raise ValueError(f'Unsupported Intel HEX record type {kind}')
        for k in range(count):
            image[high + address + k] = data[4 + k]
    return image


def banked_code(image, bank):
    """A code bank's bytes (linked from bank << 16 | CODE_START) and their count."""
    base = bank << 16 | CODE_START
    used = [a for a in image if a >> 16 == bank]
    if used and max(used) >= base + BANK:
        raise ValueError(f'Code bank {bank} takes {max(used) + 1 - base} bytes, more than {BANK}')
    out = bytearray(BANK)
    for address in used:
        out[address - base] = image[address]
    return bytes(out), (max(used) + 1 - base) if used else 0


def references(rel):
    """(the symbols an object file defines, those it refers to)."""
    defined, referred = set(), set()
    for line in rel.read_text().splitlines():
        match = re.match(r'S (\S+) (Def|Ref)', line)
        if match:
            (defined if match.group(2) == 'Def' else referred).add(match.group(1))
    return defined, referred


def check_banks(objects, names):
    """Stop when code would call into a bank that is not in page 1 then. objects: {object file: 'code1' | 'code2'
    | 'ram' | other}; names: symbols(). A code bank's code may refer to RAM, to itself, to constants and to the
    other banks' __banked functions (those with a b_ symbol: SDCC calls them through far.s); bank 0's code to
    the code banks' __banked functions only. The C code in RAM runs under any bank: it may not refer to bank 0
    but for its __banked functions (2026-11-25: save.c's division, SDCC's library, and its SRAM copy, under
    the second bank)."""
    tables = {rel: references(rel) for rel in objects}
    ours = set().union(*(defined for defined, _ in tables.values()))
    for rel, (_, referred) in tables.items():
        kind = objects[rel]
        own = int(kind[4:]) if kind.startswith('code') else 0
        for name in sorted(referred):
            if name not in names:
                continue                    # an area's symbol the linker resolves (s__, l__)
            address = names[name]
            bank = address >> 16 if address >> 16 in CODE_BANKS else 0
            if name.startswith('b_') or f'b{name}' in names:
                continue                    # a bank number; a __banked function
            if not CODE_START <= address & 0xFFFF < CODE_LIMIT or bank == own and (own or kind != 'ram'):
                continue                    # RAM, constants in the data window's place, its own bank
            if own:
                raise ValueError(f'{rel.name} (code bank {own}) refers to {name} in bank {bank}: make it __banked '
                                 'or move it to RAM')
            if bank:
                raise ValueError(f'{rel.name} refers to {name} in code bank {bank}: make it __banked')
            if kind == 'ram':
                raise ValueError(f'{rel.name} (in RAM) refers to {name} in bank 0'
                                 + ('' if name in ours else ' (SDCC\'s library)'))


def ram_code(image):
    """The bytes linked to RAM at RAM_CODE (RAM_CODE_BYTES at most), and their count."""
    used = [a for a in image if RAM_CODE <= a < 0x10000]
    if used and max(used) >= RAM_CODE + RAM_CODE_BYTES:
        raise ValueError(f'The code in RAM takes {max(used) + 1 - RAM_CODE} bytes, more than {RAM_CODE_BYTES}')
    out = bytearray(RAM_CODE_BYTES)
    for address in used:
        out[address - RAM_CODE] = image[address]
    return bytes(out), (max(used) + 1 - RAM_CODE) if used else 0


def code_bank(image):
    """Bank 0 from the linked image: $4000-$7FFF. RAM areas (>= $C000) carry no bytes; the code linked to
    RAM is ram_code's."""
    outside = [a for a in image if not CODE_START <= a < CODE_LIMIT and not RAM_CODE <= a < RAM_CODE + RAM_CODE_BYTES
               and a >> 16 not in CODE_BANKS]
    if outside:
        raise ValueError(f'The runtime has bytes outside bank 0 at ${min(outside):04X}')
    bank = bytearray(BANK)
    inside = [a for a in image if CODE_START <= a < CODE_LIMIT]
    for address in inside:
        bank[address - CODE_START] = image[address]
    if bank[:2] != b'AB':
        raise ValueError('The ROM header "AB" is missing at $4000')
    return bank, max(inside) + 1 - CODE_START


def symbols(noi):
    """SDCC's NoICE symbol file as {name: address}."""
    result = {}
    for line in noi.read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == 'DEF':
            result[parts[1]] = int(parts[2], 16)
    return result


def c_value(value):
    if isinstance(value, (list, tuple)):
        return '{' + ','.join(str(v) for v in value) + '}'
    return str(value)


def stream_order(streams):
    """The streams' names in ROM order: FIRST_STREAMS, the others as given, LAST_STREAMS at the end."""
    return ([n for n in FIRST_STREAMS if n in streams]
            + [n for n in streams if n not in LAST_STREAMS + FIRST_STREAMS] + [n for n in LAST_STREAMS if n in streams])


def layout(streams, defines=None):
    """Bank numbers of the streams (from FIRST_DATA_BANK) and layout.h's values; the banks in stream_order."""
    values, bank, banks = dict(defines or {}), FIRST_DATA_BANK, []
    for name in stream_order(streams):
        data = streams[name]
        if bank > 255 and name not in LAST_STREAMS:
            raise ValueError(f'Stream {name} would start at bank {bank}: only the figures and the pictures may pass 255')
        values[f'{name.upper()}_BANK'] = bank
        padded = data + bytes(-len(data) % BANK)
        banks.append(padded)
        bank += max(1, len(padded) // BANK)
        if not padded:
            banks[-1] = bytes(BANK)
    return values, banks


def assemble(code, banks, names=None):
    """Bank 0 and the data banks, padded to a power of two (names: the streams' of the banks, for the
    error when they do not fit)."""
    rom = bytearray(code)
    for data in banks:
        rom += data
    size = BANK * 2
    while size < len(rom):
        size *= 2
    if size > MAX_ROM:
        largest = sorted(zip(names or [], banks), key=lambda item: -len(item[1]))[:6]
        raise ValueError(f'The ROM takes {len(rom) // BANK} banks, more than the mapper\'s {MAX_ROM // BANK} '
                         f'({MAX_ROM >> 20} MB); the largest: '
                         + ', '.join(f'{name} {len(data) // BANK}' for name, data in largest))
    rom += bytes(size - len(rom))
    return bytes(rom)


def build(output, streams, defines=None):
    """streams: {name: bytes}, each from a new bank with NAME_BANK defined; defines: more
    layout.h values. Returns the build report."""
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'obj'
    work.mkdir()
    streams = dict(streams, ramcode=bytes(RAM_CODE_BYTES), **{f'code{b}': bytes(BANK) for b in CODE_BANKS})  # after the link
    values, banks = layout(streams, dict(defines or {}, RAM_CODE=RAM_CODE, RAM_CODE_BYTES=RAM_CODE_BYTES))
    if any(values[f'CODE{b}_BANK'] != b for b in CODE_BANKS):
        raise ValueError('The code banks are not the ROM\'s banks after bank 0')
    (work / 'layout.h').write_text('/* Generated by converter/msx/msx_rom.py. */\n'
                                   + ''.join(f'#define {k} {c_value(v)}\n' for k, v in values.items()))
    asm, cc = tool('sdasz80'), tool('sdcc')
    objects = {}
    for source in ASM_SOURCES:
        target = work / source.replace('.s', '.rel')
        subprocess.run([asm, '-plosgff', '-o', str(target), str(ENGINE / 'src' / source)], check=True)
        objects[target] = 'asm'
    for source in C_SOURCES:
        target = work / source.replace('.c', '.rel')
        area = 'RAMCODE' if source in RAM_C_SOURCES else next(
            (f'CODE{b}' for b, sources in CODE_BANKS.items() if source in sources), None)
        path = SHARED_SOURCES / source if source == 'culprit.c' else ENGINE / 'src' / source
        subprocess.run([cc, '-mz80', '-c', '--opt-code-speed', *(['--codeseg', area] if area else []), '-I', str(work),
                        '-I', str(SHARED_SOURCES), '-o', str(target), str(path)], check=True)
        objects[target] = 'ram' if area == 'RAMCODE' else area.lower() if area else 'c'
    ihx = work / 'rom.ihx'
    subprocess.run([cc, '-mz80', '--no-std-crt0', '--code-loc', f'{CODE_LOC:#x}', '--data-loc', '0xC000',
                    f'-Wl-bRAMCODE={RAM_CODE:#x}', *(f'-Wl-b_CODE{b}={b << 16 | CODE_START:#x}' for b in CODE_BANKS),
                    '-o', str(ihx)]
                   + [str(o) for o in objects], check=True)
    image = read_ihx(ihx)
    code, code_bytes = code_bank(image)
    ram, ram_bytes = ram_code(image)
    coded = {b: banked_code(image, b) for b in CODE_BANKS}
    names = symbols(work / 'rom.noi')
    check_banks(objects, names)
    ends = [names[f's__{area}'] + names.get(f'l__{area}', 0) for area in ('DATA', 'INITIALIZED', 'BSS')
            if f's__{area}' in names and names[f's__{area}'] < RAM_CODE]
    if max(ends, default=0) > RAM_CODE:
        raise ValueError(f'The variables reach the code in RAM (${max(ends):04X})')
    banks[stream_order(streams).index('ramcode')] = ram + bytes(BANK - len(ram))
    for b, (data, _) in coded.items():
        banks[stream_order(streams).index(f'code{b}')] = data
    rom = assemble(code, banks, stream_order(streams))
    (output / ROM_NAME).write_bytes(rom)
    (output / 'symbols.txt').write_text(''.join(f'{a:08x} D {n}\n' for n, a in sorted(names.items(), key=lambda x: x[1])))
    report = dict(format='kamaitachi-msx-build', version=1, rom=ROM_NAME, mapper=MAPPER, rom_bytes=len(rom), rom_mbit=mbit(len(rom)),
                  code_bytes=code_bytes, ram_code_bytes=ram_bytes, code1_bytes=coded[1][1], code2_bytes=coded[2][1], data_banks=sum(len(b) for b in banks) // BANK, defines=values,
                  symbols={k: dict(address=names[k], bytes=n) for k, n in WATCHED.items() if k in names})
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
    return report
