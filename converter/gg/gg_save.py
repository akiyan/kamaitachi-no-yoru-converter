#!/usr/bin/env python3
"""The Game Gear's bookmarks: the pages a bookmark resumes at (docs/gg.md, docs/save-format.md).

A page of the route starts at a page clear with text before the next clear; its resume key is the Mega
Drive's: context 1 (the fixed route) and the source_ready_cursor (bank, address, bit buffer) of its first
glyph, so a rebuilt ROM, or a record another port or a check wrote (scripts/port_save.py), resumes at
the same page. A clear followed by another clear before any text starts no page (a choice's page goes
on to the text after it), and a key seen before resumes at its first page.

A resume runs the page's prologue: text program instructions (gg_text.program) that bring back what the
screen had at the clear, then JUMP to the clear's code. They are the picture with its figures (PICTURE
of the state shown, with the MORPH it was loaded under), GRAY, the curtains, the sway (WAVE), the snow
(SNOW: the pension's, or the forest's from its wind counter at its start), the glyph delay (DELAY) and
the song (MUSIC, from its start). A picture that the page itself loads before its first glyph is left
to the page. After a picture of its own the prologue holds the page RESUME_HOLD x 10 frames (SYNC), as the
source does between its picture and the text after "go on" (81 frames, measured 2026-11-25). Looping sound effects, a song's later section and the effects that end black are not
brought back (the black is: no picture).

save-pages.bin: RECORD bytes per page: the key (four big-endian u32), the prologue's bank from TEXT_BANK,
its address (big-endian, in slot 2), a spare byte; PER_BANK records in each 16 KiB bank (save.c).

The runtime saves a page when its clear has run (SAVE after the clear's CLEAR, gg_text.program): the
record names the bookmark's people by the source's glyph codes, so save-codes.bin (codes_table) has the
font's code of every glyph index, then (code, index) pairs sorted by code for the way back (little-endian
u16s, as the runtime reads them).
"""
import struct

import gg_scene
import gg_snow

RECORD = 20
RESUME_HOLD = 7
PER_BANK = 0x4000 // RECORD
ROUTE_CONTEXT = 1
TEXT = ('glyph', 'name')


def pages(tokens, origins, events):
    """[(clear token index, key)] of the route's pages (the MSX's rule, converter/msx/msx_save.pages)."""
    out, keys = [], set()
    for index, token in enumerate(tokens):
        if token[0] != 'clear':
            continue
        following = next((k for k in range(index + 1, len(tokens)) if tokens[k][0] in TEXT + ('clear',)), None)
        if following is None or tokens[following][0] == 'clear':
            continue
        first = next(k for k in range(index + 1, len(tokens)) if tokens[k][0] == 'glyph')
        cursor = events[origins[first]]['event']['source_ready_cursor']
        key = (ROUTE_CONTEXT, cursor['bank'], cursor['address'], cursor['bit_buffer'])
        if key in keys:
            continue
        keys.add(key)
        out.append((index, key))
    return out


def states(tokens, scene, music, morphs, snowy, forest, at):
    """{token index in `at`: the screen's state then}, replaying the program's commands as
    gg_text.program reads them (scene: one per 'bg', 'bg_out', 'figure' and 'effect' token; music: one per
    'audio' token; forest: the forest snows' wind counters in order)."""
    import gg_text as t
    scene, music, forest = iter(scene), iter(music or ()), list(forest)
    state = dict(picture=None, gray=False, curtains=None, wave=False, snow=None, delay=0, song=None)
    morph, out = t.MORPH_FULL, {}
    wanted = set(at)
    for index, token in enumerate(tokens):
        if index in wanted:
            out[index] = dict(state)
        kind = token[0]
        if kind == 'morph':
            morph = token[1]
        elif kind == 'delay':
            state['delay'] = token[1]
        elif kind == 'bg':
            command = next(scene)
            steps = command['steps']
            state.update(gray=False, curtains=None, picture=dict(
                state=steps[-1][0], load=min(command['load'], 255), speed=token[2],
                arg=command['maximum'] | token[3] << 7,
                morph=morphs.index(morph) + 1 | (token[1] in snowy) << 7 if morph < t.MORPH_FULL else 0))
        elif kind == 'bg_out':
            next(scene)
            state.update(picture=None, gray=False, curtains=None)
        elif kind == 'figure':
            steps = next(scene)['steps']
            if steps and state['picture']:
                state['picture'] = dict(state['picture'], state=steps[-1][0])
        elif kind == 'effect':
            command = next(scene, None)
            effect = token[1]
            steps = command['steps'] if command else []
            if effect == t.EFFECT_CURTAINS and steps:
                state['curtains'] = steps[0][0]
            elif effect in t.EFFECT_SNOW:
                counter = 0xFFFF
                if effect == gg_snow.FOREST_KIND and forest:
                    counter = forest.pop(0)
                state['snow'] = (effect, counter)
            elif effect == t.EFFECT_STOP:
                if state['curtains'] is not None:
                    state['picture'] = None         # still(): the curtains end black
                state.update(snow=None, wave=False, curtains=None)
            elif effect == gg_scene.EFFECT_WAVE:
                state['wave'] = True
            elif effect == t.EFFECT_GRAY:
                state['gray'] = True
            elif effect in t.EFFECT_DARKEN or effect in (gg_scene.EFFECT_STRETCH, gg_scene.EFFECT_SHUTTER) or \
                    effect in (gg_scene.EFFECT_BLADES_CLOSE, gg_scene.EFFECT_IRIS):
                state.update(picture=None, gray=False, curtains=None)
            elif effect in (gg_scene.EFFECT_RED_NOISE, gg_scene.EFFECT_BLOOD) and steps:
                state.update(gray=False, curtains=None, picture=dict(
                    state=steps[-1][0], load=command['load'], speed=122, arg=command['maximum'] | 0x80, morph=0))
            elif effect in (gg_scene.EFFECT_END_GLYPH, gg_scene.EFFECT_COLLAPSE) and steps and state['picture']:
                state['picture'] = dict(state['picture'], state=steps[-1][0])
        elif kind == 'audio':
            command = next(music, None)
            if command and command[0] == 'play':
                state['song'] = command[1]
            elif command and command[0] == 'fade' and command[3]:
                state['song'] = None
    return out


def prologue(state, own_picture, clear_at):
    """The instructions that bring back `state` and go on at the clear's code (program offset clear_at)."""
    import gg_text as t
    out = []
    picture = state['picture']
    if picture and not own_picture:
        if picture['morph']:
            out += [t.MORPH, picture['morph']]
        out += [t.PICTURE, picture['state'] >> 8, picture['state'] & 0xFF, picture['load'], picture['speed'],
                picture['arg']]
        if state['gray']:
            out.append(t.GRAY)
        if state['curtains'] is not None:
            out += [t.CURTAINS, state['curtains'] >> 8, state['curtains'] & 0xFF]
    if state['wave']:
        out.append(t.WAVE)
    if state['snow']:
        kind, counter = state['snow']
        out += [t.SNOW, kind, counter >> 8, counter & 0xFF]
    if state['delay']:
        out += [t.DELAY, state['delay']]
    if state['song'] is not None:
        out += [t.MUSIC, state['song'], 0, 0]
    if picture and not own_picture:
        out += [t.SYNC, RESUME_HOLD]
    out += [t.JUMP, clear_at // t.BANK, (0x8000 + clear_at % t.BANK) >> 8, clear_at & 0xFF]
    return out


def build(tokens, origins, events, scene, music, morphs, snowy, forest, positions, program_length):
    """(prologue bytes to put after a program of program_length bytes, save-pages.bin, [{key, clear,
    prologue}]): positions are the route's tokens' offsets in the program (gg_text.program)."""
    import gg_text as t
    found = pages(tokens, origins, events)
    at = states(tokens, scene, music, morphs, snowy, forest, [index for index, _ in found])
    code, table, listed = bytearray(), bytearray(), []
    for index, key in found:
        first = next(k for k in range(index + 1, len(tokens)) if tokens[k][0] == 'glyph')
        own = any(tokens[k][0] in ('bg', 'bg_out') for k in range(index + 1, first))
        ops = prologue(at[index], own, positions[index])
        offset = program_length + len(code)
        if offset % t.BANK + len(ops) + 1 > t.BANK:         # gg_text.program's rule: no instruction across a bank
            code.append(t.NEXT_BANK)
            code.extend(bytes(-(program_length + len(code)) % t.BANK))
            offset = program_length + len(code)
        code.extend(ops)
        bank, address = offset // t.BANK, 0x8000 + offset % t.BANK
        if listed and len(listed) % PER_BANK == 0:
            table.extend(bytes(-len(table) % t.BANK))
        table += struct.pack('>4IBHx', *key, bank, address)
        listed.append(dict(key=list(key), token=index, clear=positions[index], prologue=offset))
    return bytes(code), bytes(table), listed


def codes_table(codes):
    """save-codes.bin: the source code of every font index, then (code, index) by code (little-endian u16)."""
    if len(codes) * 6 > 0x4000:
        raise ValueError('The glyph codes do not fit a bank')
    pairs = sorted((code, index) for index, code in enumerate(codes))
    return struct.pack(f'<{len(codes)}H', *codes) + b''.join(struct.pack('<HH', c, i) for c, i in pairs)


def crc_table():
    """The CRC-32/ISO-HDLC table (reflected 0xEDB88320) of save.c, as layout.h's initializer."""
    out = []
    for n in range(256):
        c = n
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        out.append(c)
    return '{' + ','.join(f'0x{c:08X}UL' for c in out) + '}'
