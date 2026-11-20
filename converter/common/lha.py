"""Read LHA (.lzh) archives with level 0/1 headers and -lh0-/-lh5-/-lh6-/-lh7- members.

Small, dependency-free reader for the fan-made MIDI archives. Every member is
checked against the CRC-16 stored in its header.
"""
from __future__ import annotations

from pathlib import Path

DICTIONARY_BITS = {b'-lh5-': 13, b'-lh6-': 15, b'-lh7-': 16}
NC = 510            # 256 literals + 256 - 3 + 1 match lengths
NT = 19             # code-length alphabet
CBIT = 9
TBIT = 5


def crc16(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


class _Bits:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def bit(self):
        byte = self.pos >> 3
        value = (self.data[byte] >> (7 - (self.pos & 7))) & 1 if byte < len(self.data) else 0
        self.pos += 1
        return value

    def bits(self, count):
        value = 0
        for _ in range(count):
            value = value << 1 | self.bit()
        return value

    def peek(self, count):
        saved = self.pos
        value = self.bits(count)
        self.pos = saved
        return value


class _Code:
    """Canonical Huffman code as assigned by LHA's make_table."""

    def __init__(self, lengths, single=None):
        self.single = single
        self.codes = {}
        code = 0
        for length in range(1, 17):
            code <<= 1
            for symbol, size in enumerate(lengths):
                if size == length:
                    self.codes[(length, code)] = symbol
                    code += 1

    def decode(self, bits):
        if self.single is not None:
            return self.single
        code = 0
        for length in range(1, 17):
            code = code << 1 | bits.bit()
            symbol = self.codes.get((length, code))
            if symbol is not None:
                return symbol
        raise ValueError('Invalid LHA Huffman code')


def _read_pt(bits, count, width, special):
    n = bits.bits(width)
    if n == 0:
        return _Code([0] * count, single=bits.bits(width))
    lengths = []
    while len(lengths) < n:
        length = bits.bits(3)
        if length == 7:
            while bits.bit():
                length += 1
        lengths.append(length)
        if len(lengths) == special:
            lengths.extend([0] * bits.bits(2))
    return _Code((lengths + [0] * count)[:count])


def _read_c(bits, pt):
    n = bits.bits(CBIT)
    if n == 0:
        return _Code([0] * NC, single=bits.bits(CBIT))
    lengths = []
    while len(lengths) < n:
        c = pt.decode(bits)
        if c == 0:
            lengths.append(0)
        elif c == 1:
            lengths.extend([0] * (bits.bits(4) + 3))
        elif c == 2:
            lengths.extend([0] * (bits.bits(CBIT) + 20))
        else:
            lengths.append(c - 2)
    return _Code((lengths + [0] * NC)[:NC])


def _decode(data, size, dictionary_bits):
    np_count = dictionary_bits + 1
    pbit = 4 if dictionary_bits == 13 else 5
    bits = _Bits(data)
    out = bytearray()
    while len(out) < size:
        block = bits.bits(16)
        pt = _read_pt(bits, NT, TBIT, 3)
        c_code = _read_c(bits, pt)
        p_code = _read_pt(bits, np_count, pbit, -1)
        for _ in range(block):
            if len(out) >= size:
                break
            c = c_code.decode(bits)
            if c < 256:
                out.append(c)
                continue
            length = c - 256 + 3
            p = p_code.decode(bits)
            if p:
                p = (1 << (p - 1)) + bits.bits(p - 1)
            start = len(out) - p - 1
            if start < 0:
                raise ValueError('Invalid LHA back reference')
            for i in range(length):
                out.append(out[start + i])
    return bytes(out[:size])


def members(data):
    """Yield (name, bytes) for every member of an LHA archive."""
    pos = 0
    while pos < len(data) and data[pos]:
        size = data[pos]
        header = data[pos + 2:pos + 2 + size]
        method, packed = header[0:5], int.from_bytes(header[5:9], 'little')
        original, level = int.from_bytes(header[9:13], 'little'), header[18]
        name_length = header[19]
        name = header[20:20 + name_length].decode('cp932')
        crc = int.from_bytes(header[20 + name_length:22 + name_length], 'little')
        start = pos + 2 + size
        if level == 1:
            following = int.from_bytes(header[size - 2:size], 'little')
            while following:
                extension = data[start:start + following]
                if extension[0] == 1:
                    name = extension[1:-2].decode('cp932')
                packed -= following
                start += following
                following = int.from_bytes(extension[-2:], 'little')
        elif level != 0:
            raise ValueError(f'Unsupported LHA header level {level}')
        body = data[start:start + packed]
        if method == b'-lh0-':
            content = bytes(body)
        elif method in DICTIONARY_BITS:
            content = _decode(body, original, DICTIONARY_BITS[method])
        else:
            raise ValueError(f'Unsupported LHA method {method!r}')
        if len(content) != original or crc16(content) != crc:
            raise ValueError(f'LHA member failed its CRC check: {name}')
        yield name, content
        pos = start + packed


def extract_bytes(data):
    return dict(members(data))


def extract(path):
    return extract_bytes(Path(path).read_bytes())
