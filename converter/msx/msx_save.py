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
  21  2   the figures shown then (msx_figures: the change from none, little-endian), 0xFFFF for none
  23  1   bit 0: the picture is in gray ($103A $01); bit 1: it snows ($103A $08 / $09), bit 2: the forest's;
          bit 3: the curtains move ($103A $30)
"""
import struct

RECORD = 24
NONE = 0xFF
NO_MASK = 0xFFFF
ROUTE_CONTEXT = 1
TEXT = ('glyph', 'name')


def pages(tokens, origins, events, pictures=None, music=None, figures=None, full=None):
    """[(clear token index, key, picture record or None, song or None, figures)] of the pages that show
    text. A clear followed by another clear before any text starts no page of its own. figures:
    msx_figures' commands (one per 'bg', 'bg_out', 'figure' and 'effect' token) and full its changes
    from no figures per state: a page's figures are the change of its state."""
    music = list(music) if music is not None else None
    figures = iter(figures) if figures is not None else None
    audio = 0
    picture, song, mask, gray, snow, curtains = None, None, NO_MASK, False, None, False
    out, keys = [], set()
    for index, token in enumerate(tokens):
        kind = token[0]
        command = next(figures) if figures is not None and kind in ('bg', 'bg_out', 'figure', 'effect') else None
        if command is not None:
            mask = full.get(command['state'], NO_MASK) if command['state'] is not None else NO_MASK
        if kind == 'bg' and pictures is not None:
            picture, gray = pictures[token[1]], False
        elif kind == 'bg_out':
            picture = None
        elif kind == 'effect' and token[1] == 0x01:
            gray = True
        elif kind == 'effect' and token[1] in (0x08, 0x09):
            snow = token[1]
        elif kind == 'effect' and token[1] == 0x30:
            curtains = True
        elif kind == 'effect' and token[1] == 0x00:
            snow, curtains = None, False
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
        out.append((index, key, picture, song, mask, gray, snow, curtains))     # the program goes on from the clear itself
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
    for (_, key, picture, song, mask, *more), (bank, address) in zip(page_list, positions):
        gray, snow, curtains = (more + [False, None, False])[:3]
        out += struct.pack('>4I', *key)
        out += bytes([bank]) + address.to_bytes(2, 'little')
        out += bytes([NONE if picture is None else picture, NONE if song is None else song])
        flags = (1 if gray else 0) | (2 if snow else 0) | (4 if snow == 0x09 else 0) | (8 if curtains else 0)
        out += mask.to_bytes(2, 'little') + bytes([flags])
    return bytes(out)
