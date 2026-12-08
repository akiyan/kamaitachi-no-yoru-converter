#!/usr/bin/env python3
"""The unit a cartridge's size is spoken of in.

2026-12-08, the user: give the ROM's size in Mbit. A cartridge is ordered and sold by its megabits
(1 Mbit = 131,072 bytes, the ROM chip's bits), so each build's report carries both the bytes the file
is made of and the Mbit the cartridge would be.
"""

MBIT = 1 << 17                                  # 131,072 bytes


def mbit(size):
    """SIZE in megabits: a whole number when it is a whole number of them, else one decimal."""
    whole, left = divmod(size, MBIT)
    return whole if not left else round(size / MBIT, 1)


def said(size):
    """SIZE as a report gives it: '100 Mbit (13,107,200 bytes)'."""
    return f'{mbit(size)} Mbit ({size:,} bytes)'
