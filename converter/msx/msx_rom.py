#!/usr/bin/env python3
"""Build the MSX2 ROM: an ASCII16-X MegaROM with the runtime in bank 0, the data after it.

The runtime in targets/msx/engine/src is compiled with SDCC's Z80 port (MSX2). The BIOS maps
page 1 ($4000-$7FFF) to the cartridge and calls INIT from the "AB" header at $4000;
crt0 keeps bank 0 there (all code) and selects the cartridge for page 2 too, where the
data banks are switched in through the ASCII16-X register ($7000 + the bank's high 4 bits x $100:
4096 banks, the 8 MB of openMSX's flash at most; its RomFactory knows the mapper by the signature
"ASCII16X" at $4010, which crt0's header holds). Each stream starts at a new 16 KiB bank from bank
1, the pictures last (the only stream the runtime switches to above bank 255); layout.h tells the
runtime where. See docs/msx.md.
"""
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'targets/msx/engine'
BANK = 0x4000
CODE_START = 0x4000
CODE_LOC = 0x4018                   # after the header and its signature
MAPPER = 'ASCII16-X'                # openMSX's name for it (-romtype)
MAX_ROM = 8 << 20                   # openMSX's ASCII16-X flash (S29GL064S)
LAST_STREAMS = ('pictures',)        # at the end: their banks may pass 255 (16-bit in the runtime)
CODE_LIMIT = 0x8000                 # page 2 is the data window
FIRST_DATA_BANK = 1
ASM_SOURCES = ('crt0.s', 'blit.s', 'fm.s', 'out.s', 'figure.s', 'flakes.s', 'particles_s.s')
C_SOURCES = ('main.c', 'vdp.c', 'text.c', 'scene.c', 'music.c', 'save.c', 'front.c', 'profile.c', 'snow.c',
             'credits.c', 'particles.c', 'shutter.c')
# Code that runs only before the story (the screens before it), rarely (the staff roll, the curtains' snow, the
# flash's shutter) or not from
# the frame interrupt (the bookmarks) is linked to RAM at RAM_CODE: its bytes go to the stream 'ramcode' (one bank) and main.c copies
# RAM_CODE_BYTES of it there at power-on, which leaves room in bank 0 (16 KB) for the rest. Its .s files name the
# area RAMCODE themselves. RAM: the variables from $C000, this code from RAM_CODE up to the tables at $F000-$F13F
# (blit.s), the stack below $F380 (576 bytes; docs/msx.md has the depth a whole route takes).
# main.c copies the code before it calls any of it (vdp.c's too).
RAM_C_SOURCES = ('front.c', 'profile.c', 'credits.c', 'save.c', 'vdp.c', 'particles.c', 'snow.c', 'shutter.c')
RAM_CODE, RAM_CODE_BYTES = 0xCD00, 0x2300
ROM_NAME = 'rom.rom'
WATCHED = {'_frames': 2, '_ready': 1, '_text_waits': 2, '_text_done': 1, '_fm_kind': 1, '_fm_slot': 1,
           '_save_count': 2, '_text_resumed': 1, '_profile_waits': 1}  # runtime variables the checks read (build.json symbols)


def tool(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f'{name} not found; install SDCC (for example: apt-get install sdcc)')
    return path


def read_ihx(path):
    """Intel HEX records as {address: byte}."""
    image = {}
    for line in path.read_text().splitlines():
        if not line.startswith(':'):
            continue
        data = bytes.fromhex(line[1:])
        count, address, kind = data[0], data[1] << 8 | data[2], data[3]
        if kind == 1:
            break
        if kind != 0:
            raise ValueError(f'Unsupported Intel HEX record type {kind}')
        for k in range(count):
            image[address + k] = data[4 + k]
    return image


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
    outside = [a for a in image if not CODE_START <= a < CODE_LIMIT and not RAM_CODE <= a < RAM_CODE + RAM_CODE_BYTES]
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
    """The streams' names in ROM order: as given, LAST_STREAMS at the end."""
    return [n for n in streams if n not in LAST_STREAMS] + [n for n in LAST_STREAMS if n in streams]


def layout(streams, defines=None):
    """Bank numbers of the streams (from FIRST_DATA_BANK) and layout.h's values; the banks in stream_order."""
    values, bank, banks = dict(defines or {}), FIRST_DATA_BANK, []
    for name in stream_order(streams):
        data = streams[name]
        if bank > 255 and name not in LAST_STREAMS:
            raise ValueError(f'Stream {name} would start at bank {bank}: only the pictures may pass 255')
        values[f'{name.upper()}_BANK'] = bank
        padded = data + bytes(-len(data) % BANK)
        banks.append(padded)
        bank += max(1, len(padded) // BANK)
        if not padded:
            banks[-1] = bytes(BANK)
    return values, banks


def assemble(code, banks):
    """Bank 0 and the data banks, padded to a power of two."""
    rom = bytearray(code)
    for data in banks:
        rom += data
    size = BANK * 2
    while size < len(rom):
        size *= 2
    rom += bytes(size - len(rom))
    if len(rom) > MAX_ROM:
        raise ValueError(f'The ROM takes {len(rom) >> 20} MB, more than the mapper\'s {MAX_ROM >> 20} MB')
    return bytes(rom)


def build(output, streams, defines=None):
    """streams: {name: bytes}, each from a new bank with NAME_BANK defined; defines: more
    layout.h values. Returns the build report."""
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'obj'
    work.mkdir()
    streams = dict(streams, ramcode=bytes(RAM_CODE_BYTES))     # filled after the link
    values, banks = layout(streams, dict(defines or {}, RAM_CODE=RAM_CODE, RAM_CODE_BYTES=RAM_CODE_BYTES))
    (work / 'layout.h').write_text('/* Generated by converter/msx/msx_rom.py. */\n'
                                   + ''.join(f'#define {k} {c_value(v)}\n' for k, v in values.items()))
    asm, cc = tool('sdasz80'), tool('sdcc')
    objects = []
    for source in ASM_SOURCES:
        target = work / source.replace('.s', '.rel')
        subprocess.run([asm, '-plosgff', '-o', str(target), str(ENGINE / 'src' / source)], check=True)
        objects.append(target)
    for source in C_SOURCES:
        target = work / source.replace('.c', '.rel')
        ram = ['--codeseg', 'RAMCODE'] if source in RAM_C_SOURCES else []
        subprocess.run([cc, '-mz80', '-c', '--opt-code-speed', *ram, '-I', str(work),
                        '-o', str(target), str(ENGINE / 'src' / source)], check=True)
        objects.append(target)
    ihx = work / 'rom.ihx'
    subprocess.run([cc, '-mz80', '--no-std-crt0', '--code-loc', f'{CODE_LOC:#x}', '--data-loc', '0xC000',
                    f'-Wl-bRAMCODE={RAM_CODE:#x}', '-o', str(ihx)] + [str(o) for o in objects], check=True)
    image = read_ihx(ihx)
    code, code_bytes = code_bank(image)
    ram, ram_bytes = ram_code(image)
    names = symbols(work / 'rom.noi')
    ends = [names[f's__{area}'] + names.get(f'l__{area}', 0) for area in ('DATA', 'INITIALIZED', 'BSS')
            if f's__{area}' in names and names[f's__{area}'] < RAM_CODE]
    if max(ends, default=0) > RAM_CODE:
        raise ValueError(f'The variables reach the code in RAM (${max(ends):04X})')
    banks[stream_order(streams).index('ramcode')] = ram + bytes(BANK - len(ram))
    rom = assemble(code, banks)
    (output / ROM_NAME).write_bytes(rom)
    (output / 'symbols.txt').write_text(''.join(f'{a:08x} D {n}\n' for n, a in sorted(names.items(), key=lambda x: x[1])))
    report = dict(format='kamaitachi-msx-build', version=1, rom=ROM_NAME, mapper=MAPPER, rom_bytes=len(rom),
                  code_bytes=code_bytes, ram_code_bytes=ram_bytes, data_banks=sum(len(b) for b in banks) // BANK, defines=values,
                  symbols={k: dict(address=names[k], bytes=n) for k, n in WATCHED.items() if k in names})
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
    return report
