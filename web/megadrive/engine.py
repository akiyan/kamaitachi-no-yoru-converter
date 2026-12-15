"""Link the main Mega Drive engine in the browser after compile_port has run."""

from functools import reduce
import json
from operator import xor
from pathlib import Path
import re
import struct
import sys
import tempfile
import zipfile


SDK = Path(__file__).with_name('out') / 'sdk.zip'
FLAGS = ('-quiet', '-mcpu=68000', '-std=gnu11', '-nostdinc', '-Isrc', '-Ires', '-Iinc',
         '-DSGDK_GCC', '-DPORT_SOURCE_GLYPHS', '-fno-builtin', '-ffunction-sections',
         '-fdata-sections', '-fms-extensions', '-O3', '-fno-web', '-fno-gcse', '-fomit-frame-pointer')


def main_source():
    """compile_port.check_op_handlers needs to see the same main.c we compile."""
    with zipfile.ZipFile(SDK) as sdk:
        return sdk.read('src/main.c')


def image(elf):
    """SGDK md.ld puts only .text and .data in ROM, contiguously, in this order.

    Extract those sections and nm-style symbols from the same big-endian ELF32.
    build_rom finds the unpadded end through _stext + _sdata.
    """
    if elf[:7] != b'\x7fELF\x01\x02\x01' or elf[16:20] != b'\0\2\0\4':
        raise ValueError('Expected an m68k ELF32 executable')
    table, = struct.unpack_from('>I', elf, 32)
    stride, count, strings = struct.unpack_from('>HHH', elf, 46)
    if stride != 40 or not strings or strings >= count or table + stride * count > len(elf):
        raise ValueError('Invalid ELF section table')
    headers = [struct.unpack_from('>10I', elf, table + stride * i) for i in range(count)]

    def payload(header):
        offset, size = header[4:6]
        if offset + size > len(elf):
            raise ValueError('Truncated ELF section')
        return elf[offset:offset + size]

    def string(data, index):
        return data[index:data.index(b'\0', index)].decode('ascii')

    names = payload(headers[strings])
    sections = [string(names, header[0]) for header in headers]
    rom = b''.join(payload(headers[sections.index(name)]) for name in ('.text', '.data') if name in sections)
    symtab = headers[sections.index('.symtab')]
    symbols = payload(headers[symtab[6]])
    values = {}
    rows = []
    for index, addr, _, info, _, section in struct.iter_unpack('>IIIBBH', payload(symtab)):
        if not index or not section or (info & 15) in (3, 4):  # skip section / file markers
            continue
        name = string(symbols, index)
        kind = 'A' if section == 0xfff1 else {'.text': 'T', '.data': 'D', '.bss': 'B'}.get(sections[section], '?')
        if not info >> 4:
            kind = kind.lower()
        rows.append(f'{addr:08x} {kind} {name}\n')
        values[name] = addr
    if len(rom) != values['_stext'] + values['_sdata'] or len(rom) % 2 or '_bend' not in values:
        raise ValueError('Unexpected SGDK memory layout')
    return rom, ''.join(sorted(rows))


def sizebnd(rom):
    """SGDK release: sizebnd -sizealign 131072 -checksum, before bank placement."""
    padded = bytearray(rom)
    padded.extend(bytes(-len(rom) % 131072))
    padded[0x18e:0x190] = b'\0\0'
    # SGDK XORs every longword (including the header) and folds the halves.
    # XORing native shorts and writing in the same byte order is equivalent.
    check = reduce(xor, memoryview(padded).cast('H'))
    padded[0x18e:0x190] = check.to_bytes(2, sys.byteorder)
    return padded


def resource_assembly(resources):
    """rescomp's direct binary resources, including each absolute size witness."""
    lines = ['.section .rodata_binf,"a"']
    for name in resources:
        if not re.fullmatch(r'[A-Za-z_]\w*', name, re.ASCII):
            raise ValueError('Invalid resource symbol')
        alignment = 2 if name.startswith('font12_') else 256
        lines.extend((f'.balign {alignment}', f'.global {name}, {name}_size', f'{name}:',
                      f'.incbin "bin/{name}"', f'{name}_size = . - {name}'))
    return '\n'.join(lines) + '\n'


def _compile(root, mapper, resources):
    from m68k_js import run

    def invoke(name, args, inputs, output):
        run(str(root), json.dumps(dict(name=name, args=args, inputs=inputs, output=output)))

    def assemble(source, output, extra=()):
        invoke('m68k-elf-as', ['-march=68000', source], [source, *extra], output)

    def files(pattern):
        return sorted(p.relative_to(root).as_posix() for p in root.glob(pattern))

    (root / 'bin').mkdir()
    (root / 'resources.s').write_text(resource_assembly(resources))
    for name, data in resources.items():
        (root / 'bin' / name).write_bytes(data)
    assemble('resources.s', 'resources.o', files('bin/*'))

    headers = files('**/*.h')
    flags = list(FLAGS)
    if mapper == 'everdrive-ssf':
        flags.append('-DPORT_EVERDRIVE_SSF')
    objects = {f'src/{Path(name).stem}.c': name for name in files('c/*.o')}
    objects['src/savegame.c'] = f'{mapper}/savegame.o'
    for i, source in enumerate(files('src/**/*.c')):
        invoke('cc1-m68k', [*flags, source], [source, *headers], 'unit.s')
        obj = f'unit{i}.o'
        assemble('unit.s', obj)
        objects[source] = obj
    # SGDK order: reset vectors first, then binary resources, assembly, C,
    # then the fork's driver/library and its 68000-safe libgcc before MARSDEV.
    order = sorted(objects, key=lambda path: (path.count('/'), path))
    units = [f'{mapper}/boot.o', 'resources.o', *files('asm/*.o'),
             *(objects[key] for key in order), 'libmd.a', 'libgcc.a', 'mars.a']
    invoke('m68k-elf-ld', ['-n', '-T', 'md.ld', '--gc-sections', *units],
           ['md.ld', *units], 'linked.elf')
    return image((root / 'linked.elf').read_bytes())


def link(work: Path, mapper: str, resources: dict[str, bytes]) -> None:
    """Generate the same two inputs to build_rom's layout checks for each pass."""
    if mapper not in ('sega', 'everdrive-ssf'):
        raise ValueError(f'Unsupported MD mapper: {mapper}')
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with zipfile.ZipFile(SDK) as sdk:
            sdk.extractall(root)
        for pattern in ('src/**/*.c', 'src/**/*.h', 'res/*.h'):
            for path in work.glob(pattern):
                dest = root / path.relative_to(work)
                if dest.exists():
                    if dest.read_bytes() != path.read_bytes():
                        raise ValueError(f'Conflicting MD source: {path.name}')
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(path.read_bytes())
        rom, symbols = _compile(root, mapper, resources)
    out = work / 'out'
    out.mkdir(exist_ok=True)
    (out / 'rom.bin').write_bytes(sizebnd(rom))
    (out / 'symbol.txt').write_text(symbols)
