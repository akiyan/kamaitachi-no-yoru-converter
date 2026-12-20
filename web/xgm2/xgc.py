"""Single-track mml2vgm XGM2 -> SGDK XGC, without Java or file I/O.

Based on SGDK xgm2tool (XGM, XGMFMCommand, XGMPSGCommand, GD3, XD3,
XGCPacker) at akiyan/SGDK cba52b10fd3f7094923962ac8f386116bd35f088.

MIT License - Copyright (c) 2025 Stephane Dallongeville

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"),
to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense,
and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
"""
from bisect import bisect_left, bisect_right
from struct import pack, unpack_from


def _matches(data):
    """Choose the longest copy or one literal at each offset, cheapest suffix first."""
    size = len(data)
    costs = [0] * (size + 1)
    lengths = bytearray(size)
    offsets = bytearray(size)
    for pos in range(size - 1, -1, -1):
        costs[pos] = 1 + costs[pos + 1]
        # SGDK searches 256 bytes backwards, preferring the nearest match
        # on ties. Overlapping copies are allowed. Once we have a match,
        # search only for longer prefixes starting further back.
        first = max(0, pos - 256)
        length = 1
        ref = pos
        limit = min(31, size - pos)
        while length < limit:
            hit = data.rfind(data[pos:pos + length + 1], first, ref + length)
            if hit < 0:
                break
            ref = hit
            length += 1
            while length < limit and data[ref + length] == data[pos + length]:
                length += 1
        if length < 2 or costs[pos + length] + 2 > costs[pos]:
            continue
        # XGCPacker aligns the ends of equal-byte runs *before* imposing
        # the 31-byte limit. This matters only for a capped, uniform match.
        if length == 31 and ref < pos - 1 and data.count(data[pos], pos, pos + 31) == 31:
            while (ref > first and pos + length < size and data[ref - 1] == data[pos]
                   and data[pos + length] == data[pos]):
                ref -= 1
                length += 1
            length = 31
        lengths[pos] = length
        offsets[pos] = (ref - pos) & 255
        costs[pos] = 2 + costs[pos + length]
    return lengths, offsets


def _pack(data, ends, base=0):
    """Compress an intro or loop, keeping the driver's page and frame boundaries."""
    if not data:
        return b''
    if not ends:
        raise ValueError('XGM2 music block has no frame boundary')
    lengths, offsets = _matches(data)
    result = bytearray()
    literals = bytearray()

    def block(length=0, offset=0):
        # One header byte, 0..7 literals and an optional copy offset.
        # A copy length of 1 signals that the next byte is on a new page.
        room = 256 - ((base + len(result)) & 255)
        if 1 + len(literals) + bool(length) > room:
            result.append(((room - 1) << 5) | 1)
            result.extend(literals[:room - 1])
            del literals[:room - 1]
        if literals or length:
            result.append((len(literals) << 5) | length)
            result.extend(literals)
            literals.clear()
            if length:
                result.append(offset)

    def frame_limit(start):
        # Last command ending strictly before 256 unpacked bytes.
        index = max(bisect_right(ends, start), bisect_left(ends, start + 256) - 1)
        if index >= len(ends):
            raise ValueError('Missing XGM2 frame after split')
        return ends[index]

    pos = start = 0
    boundaries = set(ends)
    limit = frame_limit(0)
    while pos < len(data):
        length = lengths[pos]
        if pos - start >= 32 and pos in boundaries:
            if pos - start >= 256:
                raise ValueError('XGM2 frame too large')
            block()
            result.append(0)
            start = pos
            limit = frame_limit(start)
        elif pos + (length or 1) > limit:
            length = 0
        elif pos - start >= 256:
            raise ValueError('XGM2 frame too large')
        if length:
            block(length, offsets[pos])
            pos += length
        else:
            if len(literals) == 7:
                block()
            literals.append(data[pos])
            pos += 1
    block()
    result.append(0)
    return bytes(result)


def _command(op, fm):
    """Size and frame count; -1 means a long wait with an extra operand."""
    group = op >> 4
    if fm:
        if op == 0x0F:
            return 2, -1
        if group == 14:
            return 3 + 2 * (op & 7), 0
        if group == 15:
            if op in (0xF8, 0xF9):
                return 2, 0
            if op == 0xF0 or 0xFA <= op <= 0xFD:
                return 1, int(op == 0xF0)
            raise ValueError(f'Unsupported XGM2 FM command {op:#x}')
        size = (1, 2, 31, 3, 1, 1, 1, 1, 3, 2, 2, 2, 2, 2)[group]
        return size, op + 1 if not group else int(group in (8, 11, 13))
    if op == 0x0E:
        return 2, -1
    if not group:
        return 1, op + 1
    if group == 1:
        return 2, op & 1
    if group in (2, 3):
        return 2, group - 2
    return 1, int((group in (4, 5, 6) or group >= 12) and bool(op & 8))


def _music(data, fm):
    if not data:
        return b'', 0, 0
    pos = duration = 0
    ends = []
    times = {}
    while pos < len(data):
        op = data[pos]
        times[pos] = duration
        if op == (0xFF if fm else 0x0F):
            if pos + 4 > len(data):
                raise ValueError('Truncated XGM2 loop command')
            data = data[:pos + 4]  # discard alignment padding
            ends.append(len(data))
            break
        size, wait = _command(op, fm)
        pos += size
        if pos > len(data):
            raise ValueError('Truncated XGM2 music command')
        if wait:
            duration += wait if wait > 0 else data[pos - 1] + (16 if fm else 15)
            ends.append(pos)
    else:
        raise ValueError('XGM2 stream has no end command')

    loop = int.from_bytes(data[-3:], 'little')
    if loop == 0xFFFFFF:
        return _pack(data, ends), duration, 0
    if loop not in times:
        raise ValueError('Invalid XGM2 loop address')
    # The fork restores the loop marker in unpacked .xgm files. The driver
    # wants its offset in *packed* bytes, relative to the start of this stream.
    split = bisect_right(ends, loop)
    intro = _pack(data[:loop], ends[:split])
    repeat = data[loop:-3] + len(intro).to_bytes(3, 'little')
    packed = _pack(repeat, [end - loop for end in ends[split:]], len(intro))
    return intro + packed, duration, duration - times[loop]


def _xd3(tag, duration, loop_duration):
    if tag[:4] != b'Gd3 ':
        raise ValueError('Missing XGM2 GD3 tag')
    fields = tag[12:].decode('utf-16-le').split('\0')
    if len(fields) < 12:
        raise ValueError('Truncated XGM2 GD3 fields')
    signature = 'Optimized with XGMTool'
    if not fields[9].endswith(signature):
        fields[9] += (' - ' if fields[9] else '') + signature
    text = ''.join(fields[i] + '\0' for i in (0, 2, 6, 8, 9, 10))
    content = text.encode('ascii', errors='replace') + pack('<II', duration, loop_duration)
    content += bytes(len(content) % 2)
    return pack('<I', len(content)) + content


def pack_xgm2(data: bytes) -> bytes:
    """Compile one unpacked .xgm into the bytes of a rescomp XGM2 resource."""
    if len(data) < 260 or data[:4] != b'XGM2' or data[5] & 0x0A:
        raise ValueError('Expected an unpacked, single-track XGM2 file')
    samples, fm, psg = unpack_from('<3H', data, 6)
    fm_start = 260 + samples * 256
    psg_start = fm_start + fm * 256
    tags = psg_start + psg * 256
    if tags > len(data):
        raise ValueError('Truncated XGM2 blocks')

    # The pinned fork preserves signed PCM samples when reading XGM2.
    addresses = unpack_from('<124H', data, 12)
    pcm = bytearray()
    table = [0]
    for start, end in zip(addresses, addresses[1:]):
        if 0xFFFF in (start, end):
            continue
        if not start <= end <= samples:
            raise ValueError('Invalid XGM2 sample addresses')
        pcm.extend(data[260 + start * 256:260 + end * 256])
        table.append(len(pcm) // 256)
    table.extend([0xFFFF] * (124 - len(table)))
    fm_data, duration, loop = _music(data[fm_start:psg_start], True)
    psg_data, _, _ = _music(data[psg_start:tags], False)
    fm_data += bytes(-len(fm_data) % 256)
    psg_data += bytes(-len(psg_data) % 256)
    xd3 = _xd3(data[tags:], duration, loop) if data[5] & 4 else b''
    header = pack('<BB3H124H', 0x10, 8 | (data[5] & 5), len(pcm) // 256,
                  len(fm_data) // 256, len(psg_data) // 256, *table)
    return header + pcm + fm_data + psg_data + xd3
