#!/usr/bin/env python3
"""Bytes as runs for the MSX runtime: the pictures' bitmaps (msx_scene.stream) and the bytes of the figures'
changes (msx_figures.explicit_record), which the runtime writes to VRAM as it reads them (out.s's vdp_unpack,
figure.s's unpack_from_hl). 2026-12-10: with the first play's ways the ROM took 629 banks of the 512 an
ASCII16-X cartridge has; as runs the pictures take 1.14 MB of 2.20 and the changes' bytes 2.95 MB of 4.18.

A code is a literal, $00-$7F n: n + 1 bytes follow as they are (LITERAL_MOST at most), or a fill, $80-$FD n:
the next byte n - $80 + FILL_FIRST times (FILL_MOST at most). A stream of codes ends where its reader knows
(a change's entry: its bytes; a picture: msx_scene's END).
"""
LITERAL_MOST = 128
FILL_FIRST, FILL_MOST = 3, 128
FILL = 0x80                             # the first fill code; $FE and $FF are left for the readers' marks


def runs(data):
    """The bytes as codes, each a bytes: a fill of FILL_FIRST or more of one byte, else literals."""
    out, literal, at = [], bytearray(), 0

    def flush():
        for k in range(0, len(literal), LITERAL_MOST):
            part = literal[k:k + LITERAL_MOST]
            out.append(bytes([len(part) - 1]) + bytes(part))
        literal.clear()
    while at < len(data):
        n = 1
        while at + n < len(data) and data[at + n] == data[at] and n < FILL_MOST:
            n += 1
        if n >= FILL_FIRST:
            flush()
            out.append(bytes([FILL + n - FILL_FIRST, data[at]]))
        else:
            literal += data[at:at + n]
        at += n
    flush()
    return out


def code(data, at):
    """(the bytes the code at `at` gives, the code's own size)."""
    first = data[at]
    if first < FILL:
        return bytes(data[at + 1:at + 2 + first]), first + 2
    return bytes([data[at + 1]]) * (first - FILL + FILL_FIRST), 2


def read(data, at, count):
    """(the `count` bytes the codes at `at` give, the codes' size)."""
    out, start = bytearray(), at
    while len(out) < count:
        part, size = code(data, at)
        out += part
        at += size
    if len(out) != count:
        raise ValueError('The codes give more bytes than their reader takes')
    return bytes(out), at - start
