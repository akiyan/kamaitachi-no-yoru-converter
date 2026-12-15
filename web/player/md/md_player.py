"""Assemble a Mega Drive playlist in memory (also runs in Pyodide).

XGM v1 is the file format, XGC is what SGDK's XGM_startPlay actually reads.
The conversion below follows SGDK tools/xgmtool/src/{xgc,xgccom}.c (MIT,
Stephane Dallongeville; see SGDK-LICENSE.txt for source and license).
Only the single-track NTSC format emitted by the music converter is needed.
"""

from pathlib import Path
import struct


OUT = Path(__file__).resolve().parent / 'out'
TRACK = struct.Struct('>IHH32s')  # address, first pass and loop in ticks, title
MBIT = 128 * 1024
MAX_SIZE = 32 * MBIT  # direct addresses, no bank switching
EMPTY_SAMPLE = b'\xff\xff\x01\x00'


def _commands(music):
    pos = 0
    while pos < len(music):
        code = music[pos]
        group, count = code >> 4, (code & 15) + 1
        if code in (0, 0x7f):
            size = 1
        elif code == 0x7e:
            size = 4
        elif group in (1, 4):
            size = 1 + count
        elif group in (2, 3):
            size = 1 + count * 2
        elif group == 5:
            size = 2
        else:
            raise ValueError(f'Unknown XGM command {code:#04x} at {pos:#x}')
        if pos + size > len(music):
            raise ValueError(f'Truncated XGM command at {pos:#x}')
        if code in (0x7e, 0x7f) and pos + size != len(music):
            raise ValueError('Data after XGM loop/end')
        yield pos, code, music[pos + 1:pos + size]
        pos += size
        if code in (0x7e, 0x7f):
            return
    raise ValueError('Missing XGM loop/end')


def _group(base, values, limit, width=1):
    # Driver dispatch uses 16-bit jump table offsets, hence the doubled opcodes.
    for i in range(0, len(values), limit * width):
        chunk = values[i:i + limit * width]
        yield bytes([(base + len(chunk) // width - 1) << 1]) + chunk


def _frames(music, ends, samples):
    # The last loop operand is a byte offset to a command within the loop's
    # first frame. Record its frame on the way through, not every command.
    target = None if ends else int.from_bytes(music[-3:], 'little')
    loop_start = False
    state, changes = {}, {}
    psg, fm, pcm = [], [], {}
    for pos, code, args in _commands(music):
        if pos == target:
            loop_start = True
        group = code >> 4
        if group == 1:
            # Match the environment/tone classification in SGDK vgmcom.c.
            env = bytes(v for v in args if v & 0x91 == 0x91)
            tone = bytes(v for v in args if v & 0x91 != 0x91)
            psg.extend(_group(0x18, env, 4))
            psg.extend(_group(0x10, tone, 8))
        elif group in (2, 3):
            port = group - 2
            writes = bytearray()
            for reg, value in zip(args[::2], args[1::2]):
                # The Z80 saves release rates and DAC mode for pause/resume.
                # It manages DAC enable itself, so don't write $2B directly.
                if not port and reg == 0x2b:
                    changes[0x60] = value
                    continue
                if 0x80 <= reg < 0x90 and reg % 4 != 3:
                    changes[0x44 + 12 * port + (reg - 0x80) // 4 * 3 + reg % 4] = value
                writes.extend((reg, value))
            fm.extend(_group(group << 4, writes, 16, 2))
        elif group == 4:
            fm.extend(_group(0x40, args, 6))
        elif group == 5:
            if args[0] and args[0] not in samples:
                raise ValueError(f'Undefined XGM sample {args[0]}')
            # Only the last command per PCM channel can take effect.
            channel = code & 3
            pcm.pop(channel, None)
            pcm[channel] = bytes([code << 1, args[0]])
        else:
            commands = psg + fm + list(pcm.values())
            if changes:
                delta = bytearray()
                for address, value in sorted(changes.items()):
                    if state.get(address) != value:
                        delta.extend((address, value))
                state.update(changes)
                changes.clear()
                commands.extend(_group(0x60, delta, 16, 2))
            if code:
                if (code == 0x7f) != ends:
                    raise ValueError('XGM loop/end does not match the track metadata')
                if loop_start:
                    raise ValueError('Empty XGM loop')
                # Keep the final skip/loop/end together; patch the address later.
                commands.append(b'\xfe' if ends else b'\xfa\xfc\x00\x00\x00\xfe')
            yield loop_start, commands
            loop_start = False
            psg.clear()
            fm.clear()
            pcm.clear()


def _music(music, ends, samples):
    # One size byte per block; three empty blocks for the PCM ring buffer.
    frames = [bytearray(1) for _ in range(3)]
    restore = []
    loop = None
    loop_tick = None
    # Count real NTSC frames, not the prefetch or continuation blocks. The
    # last block carries the end/loop command, not another wait.
    for tick, (loop_start, commands) in enumerate(_frames(music, ends, samples)):
        if loop_start:
            loop = len(frames)
            loop_tick = tick
        frame = bytearray(1)
        size = 1
        pcm_at = len(frames[-3])
        for command in commands:
            if size + len(command) >= 250:
                frame.append(0xfa)  # continue in next block without waiting
                frames.append(frame)
                frame = bytearray(1)
                size = 1
                pcm_at = len(frames[-3])
            size += len(command)
            if 0xa0 <= command[0] < 0xc0:
                # SGDK prefetches samples three blocks early, in reverse order.
                # Also prefetch the start of the loop on subsequent passes.
                frames[-3][pcm_at:pcm_at] = command
                if loop is not None and len(frames) - loop < 3:
                    restore.append((len(frames) - loop, command))
            else:
                frame.extend(command)
        frames.append(frame)

    if len(frames) < 5 or (not ends and loop is None):
        raise ValueError('Invalid XGM duration or loop offset')
    for offset, command in reversed(restore):
        frames[offset - 3][1:1] = command
    result = bytearray()
    for i, frame in enumerate(frames):
        if len(frame) > 255:
            raise ValueError('XGC frame exceeds 255 bytes after PCM prefetch')
        if i == loop:
            loop_address = len(result)
        frame[0] = len(frame)
        result.extend(frame)
    if not ends:
        result[-4:-1] = loop_address.to_bytes(3, 'little')
    return result, tick, 0 if ends else tick - loop_tick


def _xgc(data, ends):
    if len(data) < 264 or not data.startswith(b'XGM ') or data[259] & ~2:
        raise ValueError('Expected single-track NTSC XGM v1')
    pages = int.from_bytes(data[256:258], 'little')
    size_at = 260 + 256 * pages
    size = int.from_bytes(data[size_at:size_at + 4], 'little')
    if not size or size_at + 4 + size > len(data):
        raise ValueError('Invalid XGM music size')
    # No GD3/XD3 needed; titles and durations are in our catalog.
    header = bytearray(EMPTY_SAMPLE * 63 + struct.pack('<HH', pages, 0))
    samples = set()
    for i in range(1, 64):
        start, length = struct.unpack_from('<HH', data, i * 4)
        if start == 0xffff or not length:
            continue
        if start + length > pages:
            raise ValueError(f'Invalid XGM sample range {i}')
        samples.add(i)
        struct.pack_into('<HH', header, (i - 1) * 4, start, length)
    commands, duration, loop = _music(data[size_at + 4:size_at + 4 + size], ends, samples)
    return header + data[260:size_at] + struct.pack('<I', len(commands)) + commands, duration, loop


def build(tracks):
    """Return a linear MD cartridge image. No filesystem output, even on failure."""
    if not 1 <= len(tracks) <= 99:
        raise ValueError('Expected 1 to 99 tracks')
    code = (OUT / 'player.dat').read_bytes()
    rom = bytearray(code[:256] + b' ' * 256 + code[256:])
    catalog = len(rom)
    rom.extend(struct.pack('>H', len(tracks)))
    rom.extend(bytes(len(tracks) * TRACK.size))
    rom.extend((OUT / 'SGDK-LICENSE.txt').read_bytes())
    for i, track in enumerate(tracks):
        name = track['display']
        if not name.isascii() or not name.isprintable() or not 1 <= len(name) <= 31:
            raise ValueError(f'Invalid MD track title: {name!r}')
        data, duration, loop = _xgc(track['data'], track['ends'])
        if not 0 < duration <= 65535:
            raise ValueError('Invalid MD song duration')
        rom.extend(bytes(-len(rom) % 256))  # Z80 sample addresses are in pages
        TRACK.pack_into(rom, catalog + 2 + i * TRACK.size, len(rom), duration, loop, name.encode('ascii'))
        rom.extend(data)
        if len(rom) > MAX_SIZE:
            raise ValueError('MD playlist exceeds 32 Mbit')
    rom.extend(bytes(-len(rom) % MBIT))

    # Cartridge header: no SRAM or mapper. Checksum covers all big-endian
    # words after the header, including padding (avoid Python per-word loops).
    rom[0x100:0x110] = b'SEGA MEGA DRIVE '
    rom[0x110:0x120] = b'(C)SGDK         '
    rom[0x120:0x180] = b'XGM PLAYER V3'.ljust(48) * 2
    rom[0x180:0x18e] = b'GM 00000000-00'
    rom[0x190] = ord('J')
    struct.pack_into('>IIII', rom, 0x1a0, 0, len(rom) - 1, 0xff0000, 0xffffff)
    rom[0x1f0:0x1f3] = b'JUE'
    checksum = sum(rom[0x200::2]) * 256 + sum(rom[0x201::2])
    struct.pack_into('>H', rom, 0x18e, checksum & 0xffff)
    return bytes(rom)
