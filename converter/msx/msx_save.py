#!/usr/bin/env python3
"""Resume points of the MSX bookmarks (docs/msx.md, docs/save-format.md).

A page of the source starts at a page clear; its resume key is the Mega Drive's: context 1 (the
fixed route), then the source_ready_cursor (bank, address, bit buffer) of the page's first text
event. The runtime saves the key into bookmark 1 (FM-PAC SRAM, format 2) when the page starts, and
a resume finds the page by its key, so a rebuilt ROM goes on at the same page. A way that leaves the
route (route_text.ways) has pages of its own, after the route's: a page whose cursor has a page already
(the route's, or a way's before it) takes the way's context instead (extract_route.branch_context, as
the Mega Drive's), and is left out when that has one too (the ways of one choice share their start).

pages.bin: one record per page, RECORD bytes:
  0   16  the key: four big-endian u32 (context, bank, address, bit buffer)
  16  1   the text program's bank (from TEXT_BANK)
  17  2   the PAGE instruction's address in the window (little-endian)
  19  1   the picture shown then (msx_scene record), 0xFF for none
  20  1   the song playing then (msx_music song), 0xFF for none
  21  2   the figures shown then (msx_figures: the change from none, little-endian), 0xFFFF for none
  23  1   bit 0: the picture is in gray ($103A $01); bit 1: it snows ($103A $08 / $09), bit 2: the forest's;
          bit 3: the curtains move ($103A $30); bit 4: the picture sways ($103A $2A)
  24  1   the picture's MORPH (msx_text: the map + 1 | its snow's bit; 0 none): it was loaded under $103F
  25  7   0
"""
import struct

RECORD = 32
BANK = 0x4000
PER_BANK = BANK // RECORD           # no record across a bank (the runtime's PAGES_PER_BANK)
NONE = 0xFF
NO_MASK = 0xFFFF
ROUTE_CONTEXT = 1
TEXT = ('glyph', 'name')


def pages(tokens, origins, events, pictures=None, music=None, figures=None, full=None, start=0, end=None,
          context=ROUTE_CONTEXT, keys=None, morphs=(), snowy=()):
    """[(clear token index, key, picture record or None, song or None, figures)] of the pages that show
    text. A clear followed by another clear before any text starts no page of its own. figures:
    msx_figures' commands (one per 'bg', 'bg_out', 'figure' and 'effect' token) and full its changes
    from no figures per state: a page's figures are the change of its state.
    For a way that leaves the route: its whole tokens, origins and events, its own pages only (the clears
    from token `start` up to `end`: Way.start, Way.merge), `context` its branch's and keys the set of the
    keys of the pages before it (extended). morphs, snowy: msx_text.program()'s: a page's last element is
    the MORPH its picture was loaded with (0: none)."""
    music = list(music) if music is not None else None
    figures = iter(figures) if figures is not None else None
    audio = 0
    picture, song, mask, gray, snow, curtains = None, None, NO_MASK, False, None, False
    step, morph, wave = MORPH_FULL, 0, False
    out, keys = [], set() if keys is None else keys
    for index, token in enumerate(tokens):
        kind = token[0]
        command = next(figures) if figures is not None and kind in ('bg', 'bg_out', 'figure', 'effect') else None
        if command is not None:
            mask = full.get(command['state'], NO_MASK) if command['state'] is not None else NO_MASK
        if command is not None and command.get('picture') is not None and pictures is not None:
            picture, gray = pictures[command['picture']], False     # an effect's own picture (the red noise, the blood)
            morph = morph_arg(step, command['picture'], morphs, snowy)
        if kind == 'morph':
            step = token[1]
        if kind == 'bg' and pictures is not None:
            picture, gray = pictures[token[1]], False
            morph = morph_arg(step, token[1], morphs, snowy)
        elif kind == 'bg_out':
            picture = None
        elif kind == 'effect' and token[1] == 0x01:
            gray = True
        elif kind == 'effect' and token[1] in (0x08, 0x09):
            snow = token[1]
        elif kind == 'effect' and token[1] == 0x30:
            curtains = True
        elif kind == 'effect' and token[1] == 0x2A:
            wave = True
        elif kind == 'effect' and token[1] == 0x00:
            snow, curtains, wave = None, False, False
        elif kind == 'audio' and music is not None:
            command = music[audio]
            audio += 1
            if command and command[0] in ('play', 'section'):
                song = command[1]
            elif command and command[0] == 'fade' and command[3]:
                song = None
        if kind != 'clear' or index < start or (end is not None and index >= end):
            continue
        following = next((k for k in range(index + 1, len(tokens)) if tokens[k][0] in TEXT + ('clear',)), None)
        if following is None or tokens[following][0] == 'clear':
            continue
        first_text = next(k for k in range(index + 1, len(tokens)) if tokens[k][0] == 'glyph')
        cursor = events[origins[first_text]]['event']['source_ready_cursor']
        key = (ROUTE_CONTEXT, cursor['bank'], cursor['address'], cursor['bit_buffer'])
        if key in keys:
            key = (context, *key[1:])   # a way's page at a cursor that has one: in its own context
        if key in keys:
            continue                    # the same source page again: the first one resumes
        keys.add(key)
        out.append((index, key, picture, song, mask, gray, snow, curtains, morph, wave))     # the program goes on from the clear itself
    return out


MORPH_FULL = 30                     # $103F's step from which a picture has its own colours (gg_text.MORPH_FULL)
MORPH_SNOW = 0x80


def morph_arg(step, picture, morphs, snowy):
    """MORPH's argument for a picture loaded under $103F's `step`: the step's map (its place in morphs) + 1,
    | MORPH_SNOW when the picture is shown in snow (its last entry, the snow's, keeps its colour); 0 for
    none (a step from MORPH_FULL, or one morphs has not)."""
    if step >= MORPH_FULL or step not in morphs:
        return 0
    return list(morphs).index(step) + 1 | (MORPH_SNOW if picture in snowy else 0)


def listing(page_list, page_ways, ways):
    """save-pages.json: per page (in the table's order) its key, the way it is on (route_text.ways), its
    clear's token there and the waits (and choices) of the way before it."""
    out = []
    counts = [None] * len(ways)
    for page, number in zip(page_list, page_ways):
        if counts[number] is None:
            total, counts[number] = 0, []
            for token in ways[number].tokens:
                counts[number].append(total)
                total += token[0] in ('para', 'wait', 'choice')
        out.append(dict(key=list(page[1]), way=number, token=page[0], waits=counts[number][page[0]]))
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
    n's PAGE instruction. PER_BANK records a bank, the rest of each bank empty."""
    if len(page_list) != len(positions):
        raise ValueError(f'{len(page_list)} pages and {len(positions)} PAGE instructions')
    out = bytearray()
    for n, ((_, key, picture, song, mask, *more), (bank, address)) in enumerate(zip(page_list, positions)):
        if n and n % PER_BANK == 0:
            out += bytes(-len(out) % BANK)
        gray, snow, curtains, morph, wave = (more + [False, None, False, 0, False])[:5]
        out += struct.pack('>4I', *key)
        out += bytes([bank]) + address.to_bytes(2, 'little')
        out += bytes([NONE if picture is None else picture, NONE if song is None else song])
        flags = (1 if gray else 0) | (2 if snow else 0) | (4 if snow == 0x09 else 0) | (8 if curtains else 0) | (16 if wave else 0)
        out += mask.to_bytes(2, 'little') + bytes([flags, morph]) + bytes(RECORD - 25)
    return bytes(out)
