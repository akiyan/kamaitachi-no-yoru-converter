#!/usr/bin/env python3
"""Resume points of the MSX bookmarks (docs/msx.md, docs/save-format.md).

A page of the source starts at a page clear; its resume key is the Mega Drive's: context 1 (the
fixed route), then the source_ready_cursor (bank, address, bit buffer) of the page's first text
event. The runtime saves the key into bookmark 1 (FM-PAC SRAM, format 2) when the page starts, and
a resume finds the page by its key, so a rebuilt ROM goes on at the same page.

pages.bin: one record per page, RECORD bytes:
  0   16  the key: four big-endian u32 (context, bank, address, bit buffer)
  16  1   the text program's bank (from TEXT_BANK)
  17  2   the PAGE instruction's address in the window (little-endian)
  19  1   the picture shown then (msx_scene record), 0xFF for none
  20  1   the song playing then (msx_music song), 0xFF for none
  21  3   0
"""
import struct

RECORD = 24
NONE = 0xFF
ROUTE_CONTEXT = 1
TEXT = ('glyph', 'name')


def pages(tokens, origins, events, pictures=None, music=None):
    """[(clear token index, key, picture record or None, song or None)] of the pages that show text.
    A clear followed by another clear before any text starts no page of its own."""
    music = list(music) if music is not None else None
    audio = 0
    picture, song = None, None
    out, keys = [], set()
    for index, token in enumerate(tokens):
        kind = token[0]
        if kind == 'bg' and pictures is not None:
            picture = pictures[token[1]]
        elif kind == 'bg_out':
            picture = None
        elif kind == 'audio' and music is not None:
            command = music[audio]
            audio += 1
            if command and command[0] == 'play':
                song = command[1]
            elif command and command[0] == 'fade' and command[3]:
                song = None
        if kind != 'clear':
            continue
        following = next((k for k in range(index + 1, len(tokens)) if tokens[k][0] in TEXT + ('clear',)), None)
        if following is None or tokens[following][0] == 'clear':
            continue
        first_text = next(k for k in range(index + 1, len(tokens)) if tokens[k][0] == 'glyph')
        cursor = events[origins[first_text]]['event']['source_ready_cursor']
        key = (ROUTE_CONTEXT, cursor['bank'], cursor['address'], cursor['bit_buffer'])
        if key in keys:
            continue                    # the same source page again: the first one resumes
        keys.add(key)
        out.append((index, key, picture, song))     # the program goes on from the clear itself
    return out


def crc_table():
    """The CRC-32/ISO-HDLC table (reflected 0xEDB88320) of the runtime's save.c."""
    out = []
    for n in range(256):
        c = n
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        out.append(c)
    return out


def table(page_list, positions):
    """pages.bin: page_list from pages(), positions[n] = (bank from TEXT_BANK, window address) of page
    n's PAGE instruction."""
    out = bytearray()
    for (_, key, picture, song), (bank, address) in zip(page_list, positions):
        out += struct.pack('>4I', *key)
        out += bytes([bank]) + address.to_bytes(2, 'little')
        out += bytes([NONE if picture is None else picture, NONE if song is None else song, 0, 0, 0])
    return bytes(out)
