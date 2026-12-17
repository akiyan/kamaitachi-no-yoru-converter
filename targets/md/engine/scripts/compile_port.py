#!/usr/bin/env python3
"""Compile a bounded SFC IR slice directly to runtime data for save/resume validation.

This is the M1 ski-scene slice, not the full early-solution route compiler. Original glyph
codes and cursors remain in the source map. Display uses original glyph IDs through renderer transport slots; no human
script/DSL is generated or reparsed.
"""
import argparse
import json
import os
import re
from pathlib import Path
import struct
import subprocess
import sys
from port_font import SHORT_FIRST, SourceFont, render as render_glyph, transport
# A program counter in the ROM counts instructions, not words (port_route.instruction_of).
from port_route import by_instruction, instruction_of
import story_program

NODES = ("n_05_fe6c_0054", "n_05_ff2c_03f4")
OPS = dict(BG=0, FADEIN=1, CUT=2, FADEOUT=3, BGM=4, BGMSTOP=5, BGMFADE=6,
           WAIT=7, TEXT=8, RESTART=9, SILHOUETTE=10, UNSILHOUETTE=11, LABEL=12,
           CLEAR=13, ONTYPED=14, SNOWSTART=15, SNOWSTOP=16, SFX=17, GOTO=18,
           TEXTCONT=19, SFX_SYNC=20, KEYWAIT=21, END=23, BGMFADEIN_FRAMES=24, BGMFADEOUT_FRAMES=25, PORT_SFX_PLAY=26, PORT_SFX_STOP=27, PORT_CURY=28, PORT_FLASH=29, PORT_LUMA=30, PORT_SFX_WAIT=31, PORT_CHOICE=32, PORT_BGM_LEVEL=33, PORT_BGM_TARGET=34, PORT_BGM_RAMP=35, PORT_BLANK=36, PORT_STRETCH=37, PORT_CREDITS=38, PORT_BG_LATENCY=39, PORT_SIL_WAIT=40, PORT_CULPRIT=41, PORT_INPUT_DELAY=42, PORT_SIL_BLIND=43, PORT_ON_CHOICE=44, PORT_RED=45, PORT_SIL_COLOR=46, PORT_LENS=47, PORT_BLADES=48, PORT_MORPH=49, PORT_SHUTTER=50, PORT_WAVE=51, PORT_NOISE=52, PORT_NOISE_SIL=53, PORT_COLLAPSE=54, PORT_COLLAPSE_SIL=55, PORT_END_GLYPH=56, PORT_IRIS=57, PORT_BGM_WAIT=60, PORT_COUNT_ENDING=61, PORT_BGM_SECTION=62, PORT_IF_FLAG=63, PORT_SET_FLAG=64, PORT_CLEAR_FLAG=65, PORT_SLIT=66, PORT_TEXT_DISSOLVE=67, PORT_WHITEOUT=68, PORT_RED_WIPE=69, PORT_BGM_FADE_WAIT=70, PORT_CHAPTER=71, PORT_SQUEEZE=72, PORT_BLINK=73, PORT_OVERLAY=74, PORT_TV_OFF=75, PORT_STATIC=76, PORT_SHAKE=77, PORT_FLASHES=78, PORT_SWIRL=79, PORT_CURTAIN=80, PORT_OPTION_ROWS=81, PORT_BAND=82, PORT_WIND=83, PORT_IF_WORK=84, PORT_IF_NOT_WORK=85, PORT_SET_WORK=86,
           PORT_CLEAR_WORK=87, PORT_CHOICE_LOG=88)
PUNCT = dict(zip(range(0x1058, 0x1062), "。」』、！？！？「『"))
NAME_MAX = 6  # source name entry box
MIN_PCM_SEGMENT_GAP = 4 * 256  # keep enough silence to quantize starts to video frames


def sfx_slot(effect):
    """The runtime slot a sound plays on (main.c portPlaySfxNow): 0 the one-shots,
    1 the scene's ambience, 2 a layered ambience or a fade tail of one."""
    if effect.get('release_phases'):
        return effect['release_slot']
    return 2 if effect.get('ambience_layer') else int(effect.get('ambience', effect['loop']))


VQ_START = 128     # samples: the driver starts codes (a byte for two) on XGM2_PCM_START_ALIGN = 64-byte boundaries


def vq_starts(effects, vq):
    """The sounds of ``vq`` that every start of falls on a boundary the driver can start codes on (VQ_START):
    the loop, the variants of a fade tail and the segments of a sparse timeline. Any other one stays plain."""
    starts = {}
    for effect in effects:
        points = starts.setdefault(effect['file'], set())
        points.add(effect.get('loop_offset_bytes', 0))
        points.update(effect.get('release_bytes', 0) * i for i in range(len(effect.get('release_phases', []))))
        points.update(segment['offset_bytes'] for segment in effect.get('segments', []))
    return {name for name in vq if all(point % VQ_START == 0 for point in starts.get(name, ()))}


def sfx_segments(effect):
    """The (start sample, offset, size) of each segment of a sound kept as a timeline, or [].

    A loop's segments leave silence across its wrap; a sound that plays once ends with its
    timeline (build_route_sfx.pack_silences, main.c portSfxServiceTimeline). The starts are video
    frames apart at least (MIN_PCM_SEGMENT_GAP), and the segments together are the packed file."""
    timeline = effect.get('timeline_bytes', 0)
    segments = effect.get('segments', [])
    if not timeline and not segments:
        return []
    loop = effect['loop']
    loop_offset = effect.get('loop_offset_bytes', 0)
    limit = 65535 * (32 if effect['half'] else 64)
    if (not isinstance(timeline, int) or timeline % 256
            or not effect['bytes'] < timeline <= limit or not 0 < len(segments) < 65536
            or not isinstance(loop_offset, int) or loop_offset % 256
            or not (0 <= loop_offset < timeline if loop else loop_offset == 0)
            or (not loop and (effect.get('release_phases') or effect.get('transition')))):
        raise ValueError('Invalid sparse PCM timeline')
    result = []
    packed_end = previous_end = 0
    cycle_start = None
    for segment in segments:
        start, offset, size = (segment[key] for key in ('start_sample', 'offset_bytes', 'bytes'))
        if (any(not isinstance(value, int) or value % 256 for value in (start, offset, size))
                or offset != packed_end or size <= 0 or start < previous_end
                or (result and start - previous_end < MIN_PCM_SEGMENT_GAP)
                or start + size > timeline or (loop and start < loop_offset < start + size)):
            raise ValueError('Invalid sparse PCM segment')
        if cycle_start is None and start >= loop_offset:
            cycle_start = start
        result.append((start, offset, size))
        packed_end = offset + size
        previous_end = start + size
    if packed_end != effect['bytes']:
        raise ValueError('Sparse PCM segments must cover the packed file')
    if loop and (cycle_start is None
                 or cycle_start - loop_offset + timeline - previous_end < MIN_PCM_SEGMENT_GAP):
        raise ValueError('Sparse PCM loop segments must leave silence across the wrap')
    return result


def check_op_handlers(src):
    """Every op the ROM can carry needs a `case NVL_OP_<name>` in the engine's sources.

    The interpreter sends anything it does not handle itself to execAsyncOp (main.c), so a new op
    only needs its case there - but an op with no case anywhere would be run and do nothing, with
    nothing to show for it. Read as text, so a case behind an #ifdef counts: what is looked for is
    that the op has code, not that this build turns it on."""
    text = ''.join(path.read_text() for path in sorted(src.glob('*.c')))
    missing = [name for name in OPS if not re.search(r'case\s+NVL_OP_' + name + r'\s*:', text)]
    if missing:
        raise ValueError('Ops with no case in the engine: ' + ', '.join(sorted(missing)))


def key(cursor, context=1):
    values = [context, cursor["bank"], cursor["address"], cursor["bit_buffer"]]
    if not (0 <= values[0] < 2**32 and 0 <= values[1] < 256 and
            0 <= values[2] <= 65535 and 0 <= values[3] <= 65535):
        raise ValueError("invalid source cursor")
    return values


def extract(ir):
    if ir.get("format") != "kamaitachi-sfc-scenario-ir" or ir.get("version") != 0:
        raise ValueError("unsupported scenario IR")
    nodes = {n["id"]: n for n in ir["nodes"]}
    pages, deferred = [], []
    text, sources, runs = "", [], []
    hidden = False
    quote = 0
    suppress = False

    def flush():
        nonlocal text, sources, runs
        if text.strip():
            while runs and isinstance(runs[-1], str) and not runs[-1].rstrip("\n"):
                runs.pop()
            pages.append(dict(key=key(sources[0]["cursor"]), text=text.rstrip("\n"),
                              source=sources, runs=runs.copy(), scene=dict(bg=0, bgm=3, snow=0, silhouettes=[])))
        text, sources, runs = "", [], []

    for node_id in NODES:
        for event in nodes[node_id]["events"]:
            if event["op"] == "text":
                if not hidden:
                    if len(event["glyph_codes"]) != len(event["text"]):
                        raise ValueError("annotated text/glyph count mismatch")
                    sources.append(dict(cursor=event["source_ready_cursor"], glyph_codes=event["glyph_codes"]))
                    text += event["text"]
                    runs.append(event["glyph_codes"])
                continue
            token = event["token"]
            if token == 0x1024:
                flush()
                hidden = True
            elif token == 0x1025:
                flush()
                hidden = False
            elif hidden:
                continue
            elif token in (0x101B, 0x101C):
                sources.append(dict(cursor=event["source_ready_cursor"], control=token))
                name = "\x0e" if token == 0x101B else "\x0f"  # runtime names (novel.c)
                text += name
                runs.append(name)
            elif token in PUNCT:
                sources.append(dict(cursor=event["source_ready_cursor"], control=token))
                if token == 0x1059: quote &= ~1
                if token == 0x105A: quote &= ~2
                if token == 0x1060: quote |= 1
                if token == 0x1061: quote |= 2
                text += PUNCT[token]
                runs.append(PUNCT[token])
                if not suppress and not quote and token in (0x1058, 0x1059, 0x105C, 0x105D):
                    text += "\n"
                    runs.append("\n")
                if token not in (0x105E, 0x105F): suppress = False
            elif token in (0x1002, 0x1003):
                suppress = True
            else:
                # Explicitly report the effects/flow not covered by the M1 slice.
                deferred.append(dict(node=node_id, token=token, name=event.get("name"),
                                     cursor=event["source_ready_cursor"]))
        flush()
    ids = [tuple(p["key"]) for p in pages]
    if len(ids) != len(set(ids)): raise ValueError("duplicate resume identity")
    return pages, deferred


def glyphs(text):
    for char in text:
        if char == "\n": continue
        b = char.encode("shift_jis")
        if len(b) != 2: raise ValueError(f"unsupported display character {char!r}")
        lead, trail = b
        li = lead - 0x81 if lead <= 0x9F else 31 + lead - 0xE0
        ti = trail - 0x40 if trail <= 0x7E else 63 + trail - 0x80
        yield li * 188 + ti


def name_data(font, profile):
    """Default names and every glyph the name entry can produce, as source glyph codes."""
    if profile is not None:
        data = json.loads(profile.read_text())
        table = data['name_table']
        defaults = data['default_names']
        glyphs = set(table['hiragana'] + table['katakana'] + table['kanji']) | {table['placeholder']}
        # $04:9726: the culprit's check leaves the matched group's first name in the list's name slot,
        # and the text reads it back ($101D-$101F). Those names are written with kanji and an
        # honorific, which the entry's hiragana grid cannot type, so their glyphs are added here.
        glyphs |= {g for person in data['culprit']['people'] for g in person[0]}
    else:
        def raw(char): return font.ui[int.from_bytes(char.encode('shift_jis'), 'big')]
        defaults = [[raw('透')], [raw('真'), raw('理')]]
        glyphs = set()
    # Glyph 0 is the space the name entry inserts.
    glyphs |= {g for name in defaults for g in name} | {0}
    if any(len(name) > NAME_MAX for name in defaults): raise ValueError('Default name too long')
    return defaults, sorted(glyphs)


def c_words(values):
    return '{' + ','.join(f'0x{v:04x}' for v in values) + '}'


GRID_COLUMNS, CELL = 10, 16
HEAD_TILES = (0x08E, 0x08F, 0x09E, 0x09F)   # reading box of the source UI sheet
UI_COLORS = (0, 1, 2, 15)                    # profile.c UI_MAP


TILE_BYTES = 32


def packed_rows(data, size):
    """data as LZ4W blocks of size bytes each (lz4w.py): a big-endian u16 for each, the words from the
    start to its block, then the blocks. The name entry's kanji rows are drawn a tile row at a time
    (profile.c gridHalf), so each tile row is a block, unpacked on the stack: 148,480 bytes plain,
    70,968 packed (2026-12-10). Their colours are few (the glyphs, their outline and the boxes)."""
    import lz4w
    blocks = [lz4w.pack(data[k:k + size]) for k in range(0, len(data), size)]
    if any(len(block) % 2 or lz4w.unpack(block) != data[k * size:(k + 1) * size] for k, block in enumerate(blocks)):
        raise ValueError('A row of the grid does not pack to whole words that unpack to it')
    out = bytearray(2 * len(blocks))
    for k, block in enumerate(blocks):
        if len(out) // 2 > 0xFFFF:
            raise ValueError('The packed grid rows exceed the u16 word offsets')
        out[2 * k:2 * k + 2] = (len(out) // 2).to_bytes(2, 'big')
        out += block
    return bytes(out)


def grid_strips(font, table, ui, banked):
    """Pre-drawn rows of the name-entry grid: 20x2 MD tiles per row.

    The kanji rows (about 150 KB, read by the name screens only) go to banked,
    for the mapper pages. Each 16px cell holds its glyph centered like the source, one pixel higher
    than the tile row (no table glyph uses the top glyph row), over the gray
    reading box at the start of a reading in the kanji table."""
    def strip(codes, reading):
        pixels = [[0] * (GRID_COLUMNS * CELL) for _ in range(CELL)]
        if reading:
            for k, tile in enumerate(HEAD_TILES):
                data = ui[16 * tile:16 * tile + 16]
                for y in range(8):
                    for x in range(8):
                        v = (data[2 * y] >> (7 - x) & 1) | (data[2 * y + 1] >> (7 - x) & 1) << 1
                        pixels[(k // 2) * 8 + y][(k % 2) * 8 + x] = UI_COLORS[v]
        for c, raw in enumerate(codes):
            if not raw:
                continue
            glyph = render_glyph(font.rows[raw], False)
            offset = c * CELL + (CELL - (font.meta[raw]['width'] & 0x3F)) // 2
            for gy in range(1, CELL):
                for gx in range(CELL):
                    v = glyph[gy * 8 + gx // 2] >> (0 if gx & 1 else 4) & 15
                    x = offset + gx
                    if v and x < GRID_COLUMNS * CELL and (v == 15 or not pixels[gy - 1][x]):
                        pixels[gy - 1][x] = v
        tiles = bytearray()
        for ty in range(2):
            for tx in range(GRID_COLUMNS * 2):
                for y in range(8):
                    row = pixels[ty * 8 + y][tx * 8:tx * 8 + 8]
                    tiles.extend(row[i] << 4 | row[i + 1] for i in range(0, 8, 2))
        return tiles
    if any(font.rows[c][2] for c in set(table['hiragana'] + table['katakana'] + table['kanji']) if c):
        raise ValueError('A name-entry glyph uses the top glyph row')
    readings = set(table['kanji_readings'])
    lines = []
    for name, codes, rows in (('HIRAGANA', table['hiragana'], 9), ('KATAKANA', table['katakana'], 9),
                              ('KANJI', table['kanji'], len(table['kanji']) // GRID_COLUMNS)):
        data = bytearray()
        for r in range(rows):
            data += strip(codes[r * GRID_COLUMNS:(r + 1) * GRID_COLUMNS], name == 'KANJI' and r in readings)
        if name == 'KANJI':
            banked['KANJI_GRID'] = packed_rows(bytes(data), GRID_COLUMNS * 2 * TILE_BYTES)
            lines.append('#define PRF_GRID_KANJI ((const u16 *)BANK_KANJI_GRID_DATA)')
            continue
        lines.append(f'static const unsigned long PRF_GRID_{name}[] = {{' +
                     ','.join(f'0x{int.from_bytes(data[i:i + 4], "big"):08x}' for i in range(0, len(data), 4)) + '};')
    lines.append(f'#define PRF_GRID_STRIP_LONGS {GRID_COLUMNS * 4 * 8}')
    return lines


def chapter_numbers(pages, count):
    """The number shown for each title: a branch's title counts from the chapters on its own way."""
    numbers = list(range(1, count + 1))
    for page in reversed(pages):
        scene = page.get('scene', {})
        if scene.get('chapter'): numbers[scene['chapter'] - 1] = scene['chapter_number']
    return numbers


def profile_header(font, profile, chapters, numbers, banked):
    """Data for profile.c: names, bookmark glyphs, menu strips and chapter titles. Tables for the
    mapper pages are added to banked."""
    data = json.loads(profile.read_text()) if profile is not None else None
    defaults, name_glyphs = name_data(font, profile)
    font.used.update(name_glyphs)
    code = lambda raw: font.mapping[raw]
    lines = ['#ifndef _PROFILE_DATA_H_', '#define _PROFILE_DATA_H_',
             f'#define PRF_NAME_MAX {NAME_MAX}', f'#define PRF_NAME_GLYPHS {len(name_glyphs)}',
             f'static const unsigned short PRF_NAME_RAW[] = {c_words(name_glyphs)};',
             f'static const unsigned short PRF_NAME_CODE[] = {c_words(code(g) for g in name_glyphs)};',
             'static const unsigned short PRF_DEFAULT_NAMES[2][PRF_NAME_MAX] = {' +
             ','.join(c_words(name + [0xFFFF] * (NAME_MAX - len(name))) for name in defaults) + '};']
    titles = [font.encode_runs(runs) for runs in chapters]
    lines += [f'#define PRF_CHAPTERS {len(titles)}',
              f'static const unsigned char PRF_CHAPTER_NUMBERS[] = {c_words(numbers or [0])};',
              'static const char *const PRF_CHAPTER_TITLES[] = {' + (','.join(titles) or '""') + '};']
    if data is None:
        lines += ['#define PRF_SCREENS 0', '#define PRF_CHOICE_FIELDS 0', '#endif']
        return '\n'.join(lines) + '\n'
    cards = data['card_glyphs']
    font.used.update(cards['digits'] + [cards['to'], cards['times'], cards['ordinal'], cards['chapter']])
    lines += ['#define PRF_SCREENS 1',
              f'static const unsigned short PRF_DIGITS[11] = {c_words(code(g) for g in cards["digits"])};',
              f'#define PRF_GLYPH_TO 0x{code(cards["to"]):04x}', f'#define PRF_GLYPH_TIMES 0x{code(cards["times"]):04x}',
              f'#define PRF_GLYPH_ORDINAL 0x{code(cards["ordinal"]):04x}', f'#define PRF_GLYPH_CHAPTER 0x{code(cards["chapter"]):04x}',
              'typedef struct { const unsigned char *tiles; unsigned char count, column, row; } PrfStrip;']
    names = list(data['strips'])
    for name in names:
        strip = data['strips'][name]
        lines.append(f'static const unsigned char PRF_STRIP_{name.upper()}_TILES[] = {{' +
                     ','.join(str(b) for b in bytes.fromhex(strip['data'])) + '};')
    lines.append('enum { ' + ', '.join(f'PRF_{name.upper()}' for name in names) + ', PRF_STRIP_COUNT };')
    lines.append('static const PrfStrip PRF_STRIPS[] = {' + ','.join(
        f'{{PRF_STRIP_{name.upper()}_TILES, {data["strips"][name]["tiles"]}, '
        f'{255 if data["strips"][name]["column"] is None else data["strips"][name]["column"]}, {data["strips"][name]["row"]}}}'
        for name in names) + '};')
    lines.append('static const unsigned char PRF_CURSOR_TILES[] = {' + ','.join(str(b) for b in bytes.fromhex(data['cursor'])) + '};')
    lines.append('static const signed short PRF_CARD_OFFSETS[3][2] = {' +
                 ','.join(f'{{{x},{y}}}' for x, y in data['card_offsets']) + '};')
    stack = data['stack']
    stack_tiles = bytes.fromhex(stack['tiles'])
    def longs(data_):
        return '{' + ','.join(f'0x{int.from_bytes(data_[i:i + 4], "big"):08x}' for i in range(0, len(data_), 4)) + '}'
    lines += [f'#define PRF_STACK_TILE_COUNT {len(stack_tiles) // 32}',
              f'static const unsigned long PRF_STACK_TILES[] = {longs(stack_tiles)};',
              f'static const unsigned short PRF_STACK_MAP[] = {c_words(stack["tilemap"])};',
              # By the bookmark's colour (plain, pink, gold): a card's 16 colors and its darker edge's.
              'static const unsigned short PRF_STACK_PALS[3][2][16] = {' + ','.join(
                  '{' + ','.join(c_words(colors) for colors in variant) + '}' for variant in stack['variants']) + '};',
              # The first line of the second and of the third card's band (PAL1's colors 6-15 change there).
              f'static const unsigned char PRF_STACK_BANDS[2] = {{{stack["bands"][0]},{stack["bands"][1]}}};',
              # Bit 0: PAL2 (source row 5) and bit 1: PAL3 (row 6) use the darker colors.
              'static const unsigned char PRF_EDGE_SHADOW[3] = {' + ','.join(
                  str((5 in rows) | (6 in rows) << 1) for rows in data['shadow_rows']) + '};']
    table = data['name_table']
    ui = bytes.fromhex(data['ui_tiles'])
    lines += grid_strips(font, table, ui, banked)
    ui4 = bytearray()
    for t in range(len(ui) // 16):
        for y in range(8):
            values = [UI_COLORS[(ui[16 * t + 2 * y] >> (7 - x) & 1) | (ui[16 * t + 2 * y + 1] >> (7 - x) & 1) << 1] for x in range(8)]
            ui4.extend(values[i] << 4 | values[i + 1] for i in range(0, 8, 2))
    lines.append('static const unsigned long PRF_UI4[] = {' +
                 ','.join(f'0x{int.from_bytes(ui4[i:i + 4], "big"):08x}' for i in range(0, len(ui4), 4)) + '};')
    lines += [f'#define PRF_UI_TILE_COUNT {len(ui) // 16}',
              'static const unsigned char PRF_UI_TILES[] = {' + ','.join(map(str, ui)) + '};',
              f'#define PRF_PLACEHOLDER {table["placeholder"]}',
              f'static const unsigned short PRF_HIRAGANA[] = {c_words(table["hiragana"])};',
              f'static const unsigned short PRF_KATAKANA[] = {c_words(table["katakana"])};',
              f'#define PRF_KANJI_ROWS {len(table["kanji"]) // 10}',
              f'static const unsigned short PRF_KANJI[] = {c_words(table["kanji"])};']
    # The culprit's name check ($04:9629): culprit.c reads these as the source does.
    check = data['culprit']
    names = []
    for index, person in enumerate(check['people']):
        names += ([check['separator']] if index else []) + [code for name in person for code in name + [0xFFFF]]
    lines += [f'static const unsigned short PRF_CULPRIT_DROP[] = {c_words(check["drop"] + [0xFFFF])};',
              'static const unsigned short PRF_CULPRIT_SUFFIXES[] = ' +
              c_words([code for suffix in check['suffixes'] for code in suffix + [0xFFFF]] + [0xFFFF]) + ';',
              f'static const unsigned short PRF_CULPRIT_NAMES[] = {c_words(names + [0xFFFF])};',
              f'#define PRF_CULPRIT_SEPARATOR 0x{check["separator"]:04x}',
              f'#define PRF_CULPRIT_LISTS {len(check["results"])}',
              f'static const unsigned char PRF_CULPRIT_RESULTS[{len(check["results"])}][{len(check["results"][0])}] = {{' +
              ','.join('{' + ','.join(map(str, r)) + '}' for r in check['results']) + '};']
    card = data['card']
    tiles = bytes.fromhex(card['tiles'])
    lines += [f'#define PRF_CARD_TILE_COUNT {len(tiles) // 32}', f'#define PRF_CARD_TOP {card["top"]}',
              f'#define PRF_CARD_COLORS {len(card["palettes"][0])}',
              'static const unsigned long PRF_CARD_TILES[] __attribute__((aligned(2))) = {' +
              ','.join(f'0x{int.from_bytes(tiles[i:i + 4], "big"):08x}' for i in range(0, len(tiles), 4)) + '};',
              'static const unsigned short PRF_CARD_PALS[3][' + str(len(card["palettes"][0])) + '] = {' +
              ','.join(c_words(colors) for colors in card['palettes']) + '};',
              'typedef struct { short x, y; unsigned short width, height, tile; } PrfSprite;',
              f'#define PRF_CARD_SPRITES {len(card["sprites"])}',
              'static const PrfSprite PRF_CARD_SPRITE[] = {' +
              ','.join('{%d,%d,%d,%d,%d}' % tuple(sprite) for sprite in card['sprites']) + '};']
    lines += choice_log_lines(data)
    lines.append('#endif')
    return '\n'.join(lines) + '\n'


def choice_log_lines(data):
    """The choice log and the gold bookmark (profile_source.choice_log, docs/profile.md), and the welcome
    screen's three menus with the persistent flags that choose the looped one (profile_source.welcome_menus)."""
    log, menus = data['choice_log'], data['welcome_menus']
    order = ('fresh', 'saved', 'looped')
    def row_of(menu, part):
        return '{' + ','.join([str(part(option)) for option in menus[menu]] + ['0'] * (3 - len(menus[menu]))) + '}'
    return [f'#define PRF_CHOICE_FIELDS {log["fields"]}',
            f'static const unsigned char PRF_CHOICE_ITEM_BITS[6] = {{{",".join(map(str, log["item_bits"]))}}};',
            f'static const unsigned char PRF_CHOICE_FILL[6] = {{{",".join(map(str, log["fill"]))}}};',
            f'#define PRF_CHOICE_UNSEEN_COUNT {len(log["unseen"])}',
            # (persistent flag, field, item): the item an ending takes back without the flag.
            'static const unsigned char PRF_CHOICE_UNSEEN[][3] = {' +
            ','.join('{%d,%d,%d}' % tuple(entry) for entry in log['unseen']) + '};',
            'enum { ' + ', '.join(f'PRF_MENU_{menu.upper()}' for menu in order) + ' };',
            'static const unsigned char PRF_WELCOME_COUNT[3] = {' + ','.join(str(len(menus[m])) for m in order) + '};',
            'static const unsigned short PRF_WELCOME_STRIPS[3][3] = {' +
            ','.join(row_of(m, lambda option: f'PRF_{option[0].upper()}') for m in order) + '};',
            'static const unsigned char PRF_WELCOME_ROWS[3][3] = {' + ','.join(row_of(m, lambda option: option[1]) for m in order) + '};',
            'static const unsigned char PRF_LOOPED_MENU_FLAGS[] = {' + ','.join(map(str, data['looped_menu_flags'])) + '};']


def credits_header(roll):
    """Data for credits.c: the source staff roll as 1bpp tiles and per-row line numbers."""
    lines = ['#ifndef _CREDITS_DATA_H_', '#define _CREDITS_DATA_H_']
    if roll is None:
        return '\n'.join(lines + ['#define CRD_LINES 0', '#endif']) + '\n'
    data = json.loads(roll.read_text())
    if data.get('format') != 'kamaitachi-staff-roll' or data.get('version') != 1:
        raise ValueError('Unsupported staff roll data')
    if (data['columns'], data['line_rows'], data['row_pixels'], data['slots']) != (32, 3, 32, 8):
        raise ValueError('The MD staff roll expects 8 slots of 32x3 tiles in a 256-line plane')
    if len(data['rows']) > 255 or len(data['lines']) > 254:
        raise ValueError('Staff roll too long for byte indices')
    slot_tiles = max(len(line['tiles']) for line in data['lines'])
    first, tiles = [], []
    for line in data['lines']:
        first.append(len(tiles))
        tiles += [bytes.fromhex(t) for t in line['tiles']]
    lines += [f'#define CRD_LINES {len(data["lines"])}', f'#define CRD_ROWS {len(data["rows"])}',
              f'#define CRD_SLOT_TILES {slot_tiles}',
              f'#define CRD_FRAMES_PER_PIXEL {data["frames_per_pixel"]}',
              f'#define CRD_START_DELAY {data["start_delay_frames"]}',
              f'#define CRD_FIRST_ROW_PIXELS {data["first_row_pixels"]}',
              f'#define CRD_STOP_PIXELS {data["stop_pixels"]}',
              f'#define CRD_SLOW_COUNT {len(data.get("pixel_frames", {}))}',
              'static const unsigned short CRD_SLOW_PIXEL[] = {' +
              (','.join(str(int(k)) for k in sorted(data.get('pixel_frames', {}), key=int)) or '0') + '};',
              'static const unsigned char CRD_SLOW_FRAMES[] = {' +
              (','.join(str(data['pixel_frames'][k]) for k in sorted(data.get('pixel_frames', {}), key=int)) or '0') + '};',
              'static const unsigned char CRD_ROW_LINE[] = {' +
              ','.join('255' if v is None else str(v) for v in data['rows']) + '};',
              'static const unsigned short CRD_LINE_FIRST[] = {' + ','.join(map(str, first)) + '};',
              'static const unsigned char CRD_LINE_TILES[] = {' +
              ','.join(str(len(line['tiles'])) for line in data['lines']) + '};',
              'static const unsigned char CRD_LINE_MAP[][96] = {' +
              ','.join('{' + ','.join(str(v) for row in line['map'] for v in row) + '}' for line in data['lines']) + '};',
              'static const unsigned char CRD_TILES[] = {' + ','.join(str(b) for t in tiles for b in t) + '};',
              '#endif']
    return '\n'.join(lines) + '\n'


PCM_RATES = (13300, 6650)           # XGM2's PCM rate, full and half
FRAME_RATE = 53693175 / (3420 * 262)


def scene_row(page):
    """A page's scene as the words of its PortResumeScene row (main.c portResumeScene)."""
    scene = page["scene"]
    sils = scene['silhouettes']
    if len(sils) > 8: raise ValueError('Too many active silhouettes')
    row = (scene['bg'], scene['bgm'], scene['snow'], len(sils),
           *sils, *([0] * (8 - len(sils))),
           scene.get('ambience', 65535), scene.get('ambience_layer', 65535),
           scene.get('text_y', 65535), scene.get('palette_mode', 0),
           scene.get('bgm_level', 128), scene.get('sil_color', 65535),
           scene.get('lens', 0), scene.get('morph', 0), scene.get('wave', 0),
           scene.get('noise', 0), scene.get('overlay_id', 0xFFFF),
           scene.get('black', 0) | scene.get('overlay', 0) * 2 | scene.get('overlay_later', 0) * 4 | scene.get('red', 0) * 8 | scene.get('alone', 0) * 16 | scene.get('overlay_once', 0) * 32 | scene.get('overlay_next', 0) * 64 | (1 if scene.get('shake', 0) else 0) * 128 | max(scene.get('shake', 0) - 1, 0) * 2048 | scene.get('wind', 0) * 8192 | (scene.get('flashes', 0) == 1) * 256 | scene.get('curtain', 0) * 512 | (scene.get('flashes', 0) == 2) * 1024)
    if any(not 0 <= word <= 0xFFFF for word in row):
        raise ValueError(f'A scene does not fit the resume table: {page["key"]}')
    return row


def scene_widths(rows):
    """The bytes each word of the scene rows takes in the window (main.c portSceneRow): none for a word
    that is 0 in every row (the silhouettes past the most a scene shows), one for a word whose values
    are all under 0xFF or 0xFFFF (which the byte 0xFF stands for), else two. 2026-12-10: 46 bytes a
    scene took 73,140 bytes for 1,590 scenes."""
    widths = []
    for column in zip(*rows):
        if not any(column):
            widths.append(0)
        elif all(value < 0xFF or value == 0xFFFF for value in column):
            widths.append(1)
        else:
            widths.append(2)
    return widths


def pack_scene(row, widths):
    out = bytearray()
    for value, width in zip(row, widths):
        if width == 1:
            out.append(0xFF if value == 0xFFFF else value)
        elif width == 2:
            out += value.to_bytes(2, 'big')
    return bytes(out)


def unpack_scene(data, widths):
    """A scene row's words from pack_scene, as main.c portSceneRow reads them."""
    row, at = [], 0
    for width in widths:
        if width == 1:
            row.append(0xFFFF if data[at] == 0xFF else data[at])
        elif width == 2:
            row.append(int.from_bytes(data[at:at + 2], 'big'))
        else:
            row.append(0)
        at += width
    return row


def resume_row(context, bank, address, bit_buffer, pc, scene):
    """A page's PortResume row: the index of its key's context in PORT_CONTEXTS, a byte, and words
    (2026-12-10: the context as two words and a word of padding took 16 bytes a page, 112,896 bytes
    for 7,056 pages)."""
    if not 0 <= context < 256 or not 0 <= bank < 256:
        raise ValueError(f'A page\'s key does not fit the resume table: context {context}, bank {bank}')
    if any(not 0 <= word <= 0xFFFF for word in (address, bit_buffer, pc, scene)):
        raise ValueError(f'A page does not fit the resume table: address {address}, pc {pc}, scene {scene}')
    return struct.pack('>BBHHHH', context, bank, address, bit_buffer, pc, scene)


def jingle_cases(effects, jingles):
    """PORT_JINGLE_CASES: the effects that a song plays (audio.json "jingles"), with the frames that
    their PCM lasts, which a marker wait for the sound keeps."""
    cases = []
    for index, effect in enumerate(effects):
        entry = jingles.get(str(effect['logical_id']))
        if entry is None:
            continue
        if (effect['loop'] or effect.get('transition') or effect.get('marker_frames') or effect.get('ambience')
                or effect.get('segments')):
            raise ValueError(f'A jingle replaces a plain one-shot only: logical {effect["logical_id"]}')
        frames = int(effect['bytes'] / PCM_RATES[bool(effect['half'])] * FRAME_RATE) + 1
        cases.append(f'case {index}: *frames = {frames}; return {entry["song"]};')
    return [f'#define PORT_JINGLE_CASES {" ".join(cases)}'] if cases else []


def compile_ir(ir_path, header, used_path, prefix=False, backgrounds=None, silhouettes=None, audio=None,
               title_art=None, title_source=None, profile=None, credits=None, logo=None):
    ir = json.loads(ir_path.read_text())
    check_op_handlers(header.parent)
    audio_config = json.loads(audio.read_text()) if audio else None
    route_mode = ir.get("format") == "kamaitachi-resolved-route"
    source_sha1 = ir.get("source_sha1") if route_mode else ir.get("source", {}).get("rom_sha1")
    if source_sha1 != "4c8f357bd86f9ed909d6a89afb0dbe74913fb333":
        raise ValueError("unsupported SFC source revision; resume identities require an explicit namespace")
    if route_mode:
        if not backgrounds or prefix: raise ValueError("Resolved route needs backgrounds and no synthetic prefix")
        from port_route import extract as extract_route
        pages, deferred, route_program, route_pcs, chapters, name_checks, gates = extract_route(ir, json.loads(backgrounds.read_text()), OPS, PUNCT, key, json.loads(silhouettes.read_text()) if silhouettes else None, audio_config, strict=True, profile=json.loads(profile.read_text()) if profile is not None else None)
        from port_route import boot_program
        boot_ops = boot_program(ir['boot'], json.loads(backgrounds.read_text()), OPS) if 'boot' in ir else None
    else:
        pages, deferred = extract(ir)
        chapters = name_checks = gates = []
        boot_ops = None
    if prefix:
        pages.insert(0, dict(key=[0xFFFFFFFF, 0, 0, 0], text="再開位置の検証", source=[],
                             runs=["再開位置の検証"], scene=dict(bg=0, bgm=3, snow=0, silhouettes=[])))
    font = SourceFont(header.parent.parent, "透真理再開位置の検証" + "".join(PUNCT.values()))
    # The story's text goes to its own mapper window ($200000, scripts/story_banks.py). It is the
    # part that grows with the story — about 17 bytes of every event — and the fixed part is 2 MB.
    # A page's own text and the text of the choice it carries make one block, so the runtime selects
    # the window once for the page it shows and reads nothing of another page while it is up.
    # The glyphs and runs of glyphs it uses most are a byte each there (story_tokens.encode, novel.c
    # NVL_setShortCodes), chosen from this build's own text.
    import story_banks
    story_texts = [[page['runs']] + ([page['choice_intro_runs']] + page['choice_options'] if 'choice_options' in page else [])
                   for page in pages]
    # The runs of glyphs it repeats are a code each as well, their glyphs kept once in a table at the
    # start of the window's page (story_tokens.py, novel.c NVL_setTokens); the byte codes go to what
    # it uses most of both.
    import story_tokens
    coded = story_tokens.encode([list(font.codes(runs)) for block in story_texts for runs in block],
                                font.token_codes(), short_first=SHORT_FIRST)
    items = iter(coded['items'])
    story_blocks = [[next(items) for _ in block] for block in story_texts]
    story_short = coded['short']
    # The link can leave room for the story's last page in the fixed part: converter/md/build_rom.py
    # builds again with it in PORT_FIXED_PAGES, {window: [page, address]}, and that page is read there.
    fixed_pages = json.loads(os.environ.get('PORT_FIXED_PAGES') or '{}')
    story_fixed = fixed_pages.get('story')
    # The tables a page is read by go to the window as well (main.c portResume, portChoice,
    # portResumeScene): they grow with the story the way the text does, and together they are what
    # was filling the fixed part up. The room is reserved here, before the later windows' pages are
    # counted, and filled in once the tables are built. A scene is kept once and the pages name it
    # (PortResume.scene), so its table takes the scenes the pages name: room for one a page left
    # most of a story page empty (2026-12-09: 1,501 scenes for 6,740 pages, 240,994 bytes).
    # A table stays whole in one page and a block of text is small, so the tables go first and the
    # text fills what they leave: the last page, which the fixed part can keep, is then only what
    # does not fit (2026-12-10: the 70,656-byte scene table had a page of its own after 20 KB the
    # first one had left).
    story_head = coded['table'] + bytes(-len(coded['table']) % 4)
    story_pages = [bytearray(story_head)]
    PORT_RESUME_BYTES, PORT_CHOICE_BYTES = 10, 16
    story_options = sum(len(page['choice_options']) for page in pages if 'choice_options' in page)
    option_bank, option_addr, option_where = story_banks.place(story_pages, 4 * story_options, fixed=story_fixed, head=story_head)
    resume_bank, resume_addr, resume_where = story_banks.place(
        story_pages, PORT_RESUME_BYTES * len(pages), fixed=story_fixed, head=story_head)
    # Only the pages with a choice have a row, after the list of those pages (u16 each, in order) that
    # the runtime looks the page up in (main.c portChoiceRow): a row for every page left 16 bytes on
    # each of the thousands without one (2026-12-09: 63 KB of the default build, its second story page).
    choice_pages = [i for i, page in enumerate(pages) if 'choice_options' in page]
    choice_bank, choice_addr, choice_where = story_banks.place(
        story_pages, (2 + PORT_CHOICE_BYTES) * len(choice_pages), fixed=story_fixed, head=story_head)
    scene_rows = list(dict.fromkeys(scene_row(page) for page in pages))
    scene_at = {row: i for i, row in enumerate(scene_rows)}
    widths = scene_widths(scene_rows)
    scene_bank, scene_addr, scene_where = story_banks.place(
        story_pages, sum(widths) * len(scene_rows), fixed=story_fixed, head=story_head)
    story_pages, story_places = story_banks.pack(story_blocks, fixed=story_fixed, pages=story_pages, head=story_head)
    lines = ["#ifndef _SCRIPT_H_", "#define _SCRIPT_H_", '#include "savegame.h"',
             "#define NVL_PORT_SAVE 1", f"#define NVL_SKIP_TITLE {int(title_art is None and title_source is None)}",
             "#define NVL_SKIP_INTRO 1",
             '#define NVL_FONT_NAME "kamaitachi"']
    title_music = None
    if title_art is not None or title_source is not None:
        # User artwork replaces the converted source title when both are available.
        title_input = ['--art-dir', str(title_art)] if title_art is not None else ['--source-dir', str(title_source)]
        subprocess.run([sys.executable, str(Path(__file__).with_name('gentitle.py')), *title_input,
                        '--output-dir', str(header.parent / 'port_title'), '--symbol-prefix', 'port_'], check=True)
        lines.append('#define PORT_TITLE 1')
        title_music = 1 if title_art is not None else json.loads((title_source / 'title.json').read_text())['music']
    snow_tables = {}
    resource = header.parent.parent / 'res/resources.res'
    if resource.is_file():
        from gen_port_snow import HEAVY_FRAME_BYTES, HEAVY_FRAMES, LIGHT_FRAMES, build as build_snow
        build_snow(resource.parent)
        snow_bins = ('BIN snow_tiles ', 'BIN snow_mid_tiles ', 'BIN port_snow_light ', 'BIN port_snow_heavy ')
        contents = [line for line in resource.read_text().splitlines() if not line.startswith(snow_bins)]
        resource.write_text('\n'.join(contents) + '\n')
        # The frames go to the mapper window, not the fixed area ($000000-$27FFFF, which the music
        # needs because the Z80 reads it at any time): only the CPU reads them,
        # inside one call that puts the window back (main.c portSnowLoadFrame). See docs/rom-layout.md.
        snow_tables = {f'SNOW_{mode.upper()}': (resource.parent / f'port_snow_{mode}.bin').read_bytes()
                       for mode in ('light', 'heavy')}
        lines += [f'#define PORT_SNOW_LIGHT_FRAMES {LIGHT_FRAMES}',
                  f'#define PORT_SNOW_HEAVY_FRAMES {HEAVY_FRAMES}',
                  f'#define PORT_SNOW_HEAVY_FRAME_BYTES {HEAVY_FRAME_BYTES}']
        flakes = json.loads(Path(backgrounds).read_text()).get('snow_flakes') if backgrounds else None
        if flakes:
            # The source's snow sprites (snow_flake_tables.py): shapes, choice and wander lists.
            import snow_flake_tables
            lines += snow_flake_tables.header_lines(flakes)
    if audio_config:
        jingles = audio_config.get('jingles', {})
        sections = audio_config.get('sections', [])
        tracks = sorted(set(audio_config['bgm'].values()) | set(audio_config.get('screens', {}).values())
                        | {entry['song'] for entry in [*jingles.values(), *audio_config.get('selections', [])]}
                        | {section[part]['song'] for section in sections for part in ('intro', 'theme')})
        # Art titles keep their earlier track number; source titles name the original sound.
        track = title_music if title_art is not None else audio_config['bgm'].get(str(title_music))
        if title_music is not None and track in tracks:
            lines.append(f'#define PORT_TITLE_BGM {track}')
        if 'profile' in audio_config.get('screens', {}):
            lines.append(f"#define PORT_PROFILE_BGM {audio_config['screens']['profile']}")
        lines += ['#define PORT_BGM_CASES ' + ' '.join(f'case {i}: return bgm{i:02d};' for i in tracks),
                  # The song an id outside the table falls back to: the first track, since which songs
                  # exist depends on the table (the ROM's own sequences are numbered 300 and up).
                  f'#define PORT_BGM_DEFAULT bgm{tracks[0]:02d}']
        if sections:
            # Songs in parts (port_route PORT_BGM_SECTION): the next part, and when the intro's passes end.
            lines += [f'#define PORT_BGM_SECTION_COUNT {len(sections)}',
                      'typedef struct { u16 song, first, period; } PortBgmSection;',
                      'static const PortBgmSection port_bgm_sections[] = {' + ','.join(
                          f"{{{s['theme']['song']},{round(s['first_seconds'] * 60)},{round(s['period_seconds'] * 60)}}}"
                          for s in sections) + '};']
        contents = [line for line in resource.read_text().splitlines() if not line.startswith('XGM2 ')]
        if 'bgm_files' not in audio_config:
            raise ValueError('Link prepared music into audio.json before compiling')
        import hashlib, shutil
        for i in tracks:
            entry = audio_config['bgm_files'][str(i)]
            name = entry['file']
            if Path(name).name != name: raise ValueError('Invalid VGM basename')
            source = audio.parent / 'bgm' / name
            if hashlib.sha256(source.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError('VGM hash mismatch')
            target = resource.parent / 'port_bgm' / name
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(source, target)
            contents.append(f'XGM2 bgm{i:02d} "port_bgm/{name}"')
        resource.write_text('\n'.join(contents)+'\n')
    effects = (audio_config or {}).get('sfx', [])
    import pcm_banks
    # The story's pages come first in the ROM, right after the fixed 2 MB, so every later window
    # starts further in than its own address says (story_banks.py, converter/md/build_rom.py).
    story_window = story_banks.window_pages(story_pages, story_fixed)
    pcm_banks_first = story_banks.FIRST_BANK + len(story_window)
    pcm_pages, amb_pages, pcm_places = [], [], {}   # pcm_places: both windows, by file
    layer_at, layer_block = pcm_banks.FIXED_BYTES, b''
    if effects:
        import shutil
        pcm_out = header.parent.parent / 'res/port_pcm'
        pcm_out.mkdir(exist_ok=True)
        resources, samples = {}, {}
        for effect in effects:
            filename = effect['file']
            if Path(filename).name != filename: raise ValueError('Invalid PCM basename')
            source = audio.parent / 'pcm' / filename
            data = source.read_bytes()
            import hashlib
            if hashlib.sha256(data).hexdigest() != effect['sha256'] or len(data) != effect['bytes']:
                raise ValueError('PCM resource hash/size mismatch')
            if len(data) % 256: raise ValueError('Unaligned PCM size')
            shutil.copy2(source, pcm_out / filename)
            if filename not in resources: resources[filename] = f'port_pcm_resource_{len(resources)}'
            samples[filename] = data
        # Each window takes the sounds of one slot: the one-shots go to the $300000 window and the
        # scene ambiences to the $280000 one. The runtime switches either window only once what
        # sounds in it has been stopped and the Z80 has let the page go (main.c pcmReady).
        # A sound played as a layer shares the music's PCM channel and can sound beside the scene's
        # ambience, so it stays in the fixed area (scripts/pcm_banks.py).
        played, layered = pcm_banks.plays(route_program, OPS) if route_mode else ([], set())
        banked, ambient, barred = set(), set(), set()
        for i, effect in enumerate(effects):
            if effect.get('md_id', i) != i:
                raise ValueError('SFX ids must index the sound table')
            slot = sfx_slot(effect)
            group = barred if i in layered or slot == 2 else banked if slot == 0 else ambient
            group.add(effect['file'])
        banked -= barred
        ambient -= barred | banked
        # The sounds of the windows that never sound beside another one while the music plays
        # (pcm_banks.crowded) are kept as codes, half their size (pcm_vq.py). The driver starts codes
        # every 128 samples (vq_starts), which takes every start the sounds have: loops, the segments of
        # a sparse timeline, fade tails. The menus' sounds play outside the program, so they stay plain.
        slots = {i: sfx_slot(effect) for i, effect in enumerate(effects)}
        loops = {i for i, effect in enumerate(effects) if effect['loop']}
        busy = (pcm_banks.crowded(route_program, OPS, slots, loops) if route_mode
                else set(range(len(effects))))
        menu = set((audio_config or {}).get('menu_sfx', {}).values())
        plain = {effect['file'] for i, effect in enumerate(effects) if i in busy or i in menu}
        vq = vq_starts(effects, (banked | ambient) - plain)
        for name in vq:
            (pcm_out / name).write_bytes(samples[name])

        def play_order(files):
            order = []
            for i in played:
                if effects[i]['file'] in files and effects[i]['file'] not in order:
                    order.append(effects[i]['file'])
            return order

        # The one-shots a way plays one after the other with nothing waiting in between share a page
        # where they fit in one, so that the runtime has nothing to stop and wait for (pcm_banks).
        order, amb_order = play_order(banked), play_order(ambient)
        ids = {i for i, effect in enumerate(effects) if effect['file'] in banked}
        together = [(effects[a]['file'], effects[b]['file'])
                    for a, b in sorted(pcm_banks.close_plays(route_program, OPS, ids))]
        # The variants of one ambience (its selectors, its fade tail) have to share a page too: the
        # runtime goes from one to the next without a gap, so it cannot stop the slot in between.
        variants = {}
        for i, effect in enumerate(effects):
            if effect['file'] in ambient:
                variants.setdefault(effect['sequence_id'], []).append(effect['file'])
        amb_together = [(group[0], other) for group in variants.values() for other in group[1:]]
        # What the fixed area has left keeps sounds out of the windows where that saves a page
        # (pcm_banks.spare). It is known once the engine is linked: converter/md/build_rom.py links
        # again with it in PORT_FIXED_ROOM when the first link leaves room for the page that
        # out/fixed_sounds.json offers.
        fixed_room = int(os.environ.get('PORT_FIXED_ROOM') or 0)
        kept, fixed_used, fixed_offer = pcm_banks.spare(
            {'ambiences': ({name: samples[name] for name in ambient}, amb_order, amb_together, vq),
             'one-shots': ({name: samples[name] for name in banked}, order, together, vq)}, fixed_room)
        ambient -= kept['ambiences']
        banked -= kept['one-shots']
        vq &= ambient | banked                  # a sound spare keeps in the fixed area is plain
        # The layers are laid out at the top of the fixed area (pcm_banks.layers), where those that are
        # not crowded are kept as codes as well; converter/md/build_rom.py reads out/layers.json.
        layer_vq = vq_starts(effects, barred - plain)
        # Share silence only in plain fade tails placed here, not linked resources or menu sounds.
        original = samples
        shareable = (banked | ambient | barred) - vq - layer_vq - {effects[i]['file'] for i in menu}
        samples = pcm_banks.share_fades(original, effects, shareable)
        layer_block, layer_at, layer_places = pcm_banks.layers({name: samples[name] for name in barred}, layer_vq)
        vq |= layer_vq
        amb_pages, amb_places = pcm_banks.pack({name: samples[name] for name in ambient}, amb_order,
                                               window=pcm_banks.AMBIENCE_WINDOW,
                                               first_bank=pcm_banks_first, together=amb_together, vq=vq,
                                               original=original)
        # A window's smallest page can be kept in the fixed area whole (pcm_banks.keep_fixed), where the
        # link leaves room for it (converter/md/build_rom.py fixed_pages).
        amb_pages, amb_places, amb_kept = pcm_banks.keep_fixed(
            amb_pages, amb_places, pcm_banks_first, fixed_pages.get('ambiences'), window=pcm_banks.AMBIENCE_WINDOW)
        pcm_first = pcm_banks_first + len(amb_pages)
        pcm_pages, one_places = pcm_banks.pack({name: samples[name] for name in banked}, order,
                                               first_bank=pcm_first, together=together, vq=vq, original=original)
        pcm_pages, one_places, one_kept = pcm_banks.keep_fixed(pcm_pages, one_places, pcm_first,
                                                               fixed_pages.get('one-shots'))
        pcm_places = {**amb_places, **one_places, **layer_places}
        (header.parent.parent / 'res/sfx.res').write_text(''.join(
            f'BIN {symbol} "port_pcm/{name}" 256 256 0 NONE FALSE\n'
            for name, symbol in resources.items() if name not in pcm_places))
        out = header.parent.parent / 'out'
        out.mkdir(parents=True, exist_ok=True)
        (out / 'fixed_sounds.json').write_text(json.dumps(dict(
            room=fixed_room, bytes=fixed_used, offer=fixed_offer,
            sounds={key: sorted(names) for key, names in kept.items()}), indent=2) + '\n')
        (out / 'layers_fixed.bin').write_bytes(layer_block)
        (out / 'layers.json').write_text(json.dumps(dict(
            address=layer_at, bytes=len(layer_block), plain_bytes=sum(len(samples[name]) for name in barred),
            sounds=sorted(barred), vq_sounds=sorted(layer_vq)), indent=2) + '\n')
        for kept_file, kept_page in (('amb_fixed.bin', amb_kept), ('pcm_fixed.bin', one_kept)):
            if kept_page:
                (out / kept_file).write_bytes(kept_page)
        for record_file, record, window_name, kept_page in (
                ('amb_banks.json', pcm_banks.report(
                    amb_pages, amb_places, amb_order, window=pcm_banks.AMBIENCE_WINDOW,
                    register=pcm_banks.AMBIENCE_REGISTER, first_bank=pcm_banks_first,
                    together=amb_together, vq=vq), 'ambiences', amb_kept),
                ('pcm_banks.json', pcm_banks.report(
                    pcm_pages, one_places, order, first_bank=pcm_first, together=together, vq=vq), 'one-shots', one_kept)):
            if kept_page:
                record['fixed'] = dict(address=fixed_pages[window_name][1], bytes=len(kept_page))
            (out / record_file).write_text(json.dumps(record, indent=2) + '\n')
        # main.c pcmWindowOf tells a sound's window by its page, so each window's pages are named by
        # where they are in the ROM: after the story's (2026-12-09 the ambiences' were still named by the
        # window's own offset, 5, while they began at 7, and the sounds on their later pages were
        # switched through the one-shots' register and sounded the wrong page).
        for places, first, count in ((amb_places, pcm_banks_first, len(amb_pages)),
                                     (one_places, pcm_first, len(pcm_pages))):
            if any(not first <= bank < first + count for bank, _ in places.values() if bank != pcm_banks.NO_PAGE):
                raise ValueError('A PCM sound lies outside its window\'s pages')
        if amb_pages:
            lines += [f'#define PORT_AMB_BANK_FIRST {pcm_banks_first}',
                      f'#define PORT_AMB_BANK_REGISTER 0x{pcm_banks.AMBIENCE_REGISTER:06X}',
                      f'#define PORT_AMB_BANK_PAGES {len(amb_pages)}']
        if pcm_pages:
            lines += [f'#define PORT_PCM_BANK_FIRST {pcm_first}',
                      f'#define PORT_PCM_BANK_REGISTER 0x{pcm_banks.REGISTER:06X}',
                      f'#define PORT_PCM_BANK_PAGES {len(pcm_pages)}']
        lines.append(f'#define PORT_PCM_NO_PAGE 0x{pcm_banks.NO_PAGE:04X}')
        schedules = [sfx_segments(effect) for effect in effects]
        lines += ['#include "sfx.h"', f'#define PORT_SFX_COUNT {len(effects)}',
                  *(f'#define PORT_SFX_{name.upper()} {index}'
                    for name, index in sorted(audio_config.get('menu_sfx', {}).items())),
                  'typedef struct { unsigned long start, offset, size; } PortSfxSegment;',
                  'typedef struct { const unsigned char *data; unsigned long size, loop_offset; unsigned short half, loop, ambience, transition, marker_min_frames, marker_count, switch_delay, switch_period, switch_count, switch_first; const unsigned short *markers, *switch_points; unsigned short release_parent, release_count, release_bytes; const unsigned long *release_phases; unsigned long timeline_size; unsigned short segment_count; const PortSfxSegment *segments; unsigned short page, vq; } PortSfx;']
        for i,effect in enumerate(effects):
            markers=effect.get('marker_frames',[])
            if any(not isinstance(m,int) or not 0 < m < 65536 for m in markers) or markers!=sorted(set(markers)):
                raise ValueError('SFX markers must be strictly increasing frame offsets')
            if markers:lines.append(f'static const unsigned short PORT_MARKERS_{i}[] = {{'+','.join(map(str,markers))+'};')
            points = effect.get('switch_points_16', [])
            if any(not isinstance(point, int) or not 0 < point < 65536 for point in points) or points != sorted(set(points)):
                raise ValueError('Switch points must be strictly increasing 1/16-frame offsets')
            if points: lines.append(f'static const unsigned short PORT_SWITCH_POINTS_{i}[] = {{'+','.join(map(str,points))+'};')
            phases = effect.get('release_phases', [])
            if phases:
                lines.append(f'static const unsigned long PORT_RELEASE_PHASES_{i}[] = {{'+','.join(map(str,phases))+'};')
            if schedules[i]:
                initializers = ','.join(f'{{{start}, {offset}, {size}}}' for start, offset, size in schedules[i])
                lines.append(f'static const PortSfxSegment PORT_SEGMENTS_{i}[] = {{{initializers}}};')
        lines += jingle_cases(effects, audio_config.get('jingles', {}))
        lines.append('static const PortSfx PORT_SFX[] = {')
        for i,effect in enumerate(effects):
            symbol = resources[effect['file']]
            # A banked sample is read through the window, so it is no linked resource (pcm_banks.py).
            place = pcm_places.get(effect['file'])
            data = f'(const unsigned char *)0x{place[1]:06X}UL' if place else symbol
            size = str(len(samples[effect['file']])) if place else f'sizeof({symbol})'
            page = str(place[0]) if place and place[0] != pcm_banks.NO_PAGE else 'PORT_PCM_NO_PAGE'
            markers=effect.get('marker_frames',[])
            pointer=f'PORT_MARKERS_{i}' if markers else '0'
            offset = effect.get('loop_offset_bytes', 0)
            delay = effect.get('switch_delay_frames', 0)
            period = effect.get('switch_period_16', 0)
            points = effect.get('switch_points_16', [])
            first = effect.get('switch_first_frames', 0)
            point_pointer = f'PORT_SWITCH_POINTS_{i}' if points else '0'
            slot = sfx_slot(effect)
            phases = effect.get('release_phases', [])
            release_parent = effect.get('release_parent', 0)
            release_bytes = effect.get('release_bytes', 0)
            phase_pointer = f'PORT_RELEASE_PHASES_{i}' if phases else '0'
            timeline = effect.get('timeline_bytes', 0)
            segment_pointer = f'PORT_SEGMENTS_{i}' if schedules[i] else '0'
            if phases and (not 0 <= release_parent < i or release_bytes % 256
                           or slot not in (0, 1, 2)
                           or release_bytes * len(phases) != effect['bytes']
                           or not 0 < release_bytes < 65536
                           or any(not 0 <= phase < effects[release_parent].get('timeline_bytes', effects[release_parent]['bytes'])
                                  for phase in phases)
                           or phases != sorted(set(phases)) or effect['loop']):
                raise ValueError('Invalid PCM fade-release bank')
            if slot == 2 and not phases and (not effect['loop'] or effect.get('transition')):
                raise ValueError('Layered SFX must be a base loop or a fade tail')
            if not isinstance(offset, int) or offset < 0 or offset % 256 or offset >= (timeline or effect['bytes']):
                raise ValueError('Invalid SFX loop offset')
            if offset and (not effect['loop'] or not effect.get('ambience', True) or (timeline or effect['bytes']) < 2048):
                raise ValueError('SFX intro needs a sufficiently long ambience loop')
            if not isinstance(delay, int) or not 0 <= delay < 65536 or (delay and not effect.get('transition')):
                raise ValueError('Invalid SFX switch delay')
            if not isinstance(period, int) or not 0 <= period < 65536 or bool(period) != bool(points) or (period and not effect.get('transition')):
                raise ValueError('Invalid SFX switch schedule')
            if not isinstance(first, int) or not 0 <= first < 65536 or (first and (not points or first * 16 < points[0])):
                raise ValueError('Invalid SFX first switch time')
            lines.append(f"{{{data}, {size}, {offset}, {int(effect['half'])}, {int(effect['loop'])}, {slot}, {int(effect.get('transition',False))}, {effect.get('marker_min_frames',0)}, {len(markers)}, {delay}, {period}, {len(points)}, {first}, {pointer}, {point_pointer}, {release_parent}, {len(phases)}, {release_bytes}, {phase_pointer}, {timeline}, {len(schedules[i])}, {segment_pointer}, {page}, {int(effect['file'] in vq)}}},")
        lines += ['};']
    lines += [f"#define NVL_OP_{name} {value}" for name, value in OPS.items()]
    lines.append(f"#define PORT_CHAPTERS {len(chapters)}")
    # Each page's text is in the window, not in the linked image: an address to read through it and
    # the page to select first (main.c portPageText).
    lines += ["#define PORT_STORY_WINDOW 0x%06XUL" % story_banks.WINDOW,
              "#define PORT_STORY_REGISTER 0xA130F9",
              "#define PORT_STORY_NONE 0xFF",
              f"#define PORT_STORY_FIXED 0x{story_banks.FIXED_PAGE:02X}"]
    lines += story_banks.page_header(story_places)
    if story_short:
        lines += [f"#define PORT_SHORT_FIRST 0x{SHORT_FIRST:02X}",
                  "static const unsigned short port_short_codes[] = {"
                  + ','.join(f'0x{code:04X}' for code in story_short) + "};"]
    if coded['runs']:
        # The runs' table opens every window page of the story (story_banks.pack's head), or the
        # page the fixed part keeps when that is the only one.
        _, tokens_at = story_banks.locate(story_pages[:1], fixed=story_fixed)
        # The window holds the first page while the page the fixed part keeps is read (main.c
        # storySelect), so its text finds the table there as well.
        lines += [f"#define PORT_STORY_TOKENS ((const unsigned short *)0x{tokens_at:06X}UL)",
                  f"#define PORT_STORY_FIRST 0x{story_banks.FIRST_BANK:02X}",
                  f"#define PORT_TOKEN_FIRST_CODE 0x{transport(coded['first']):04X}",
                  f"#define PORT_TOKEN_FIRST {coded['first']}",
                  f"#define PORT_TOKEN_LAST {coded['last']}"]
    if route_mode:
        entries = sorted(json.loads(backgrounds.read_text())['resources'], key=lambda e:e['md_id'])
        lines.append('static const unsigned short PORT_BG_LOAD_FRAMES[] = {' + ','.join(str(e.get('source_load_frames',14)) for e in entries) + '};')
    # movable: the options the cursor can take (bit per option): the route's and those with a branch.
    # A page's choice: the question and the options are in the page's own block, so they are read on
    # the window page the text is already on (story_banks.pack). The row of each page, and the
    # addresses of its options, are in the window's tables; the runtime copies the row and the
    # addresses into RAM and then puts the window back on the text (main.c portChoice).
    lines.append('typedef struct { const char *const *options; const char *intro; unsigned short count, selected, movable, pad; } PortChoice;')
    option_blob, most_options = bytearray(), 0
    choice_blob = bytearray(struct.pack(f'>{len(choice_pages)}H', *choice_pages))
    for i in choice_pages:
        page = pages[i]
        intro, *options = story_places[i][1][1:]
        movable = sum(1 << option for option in page.get('choice_movable', [page.get('choice_selected', 0)]))
        most_options = max(most_options, len(options))
        choice_blob += struct.pack('>IIHHHH', option_addr + len(option_blob), intro,
                                   len(options), page['choice_selected'], movable, 0)
        option_blob += struct.pack(f'>{len(options)}I', *options)
    story_banks.write_at(story_pages, option_where, option_blob)
    story_banks.write_at(story_pages, choice_where, choice_blob)
    lines += [f'#define PORT_CHOICE_BANK {choice_bank}',
              f'#define PORT_CHOICE_COUNT {len(choice_pages)}',
              '#define PORT_CHOICE_PAGES ((const unsigned short *)0x%06XUL)' % choice_addr,
              '#define PORT_CHOICE_AT ((const PortChoice *)0x%06XUL)' % (choice_addr + 2 * len(choice_pages)),
              f'#define PORT_OPTION_BANK {option_bank}',
              f'#define PORT_CHOICE_OPTIONS_MAX {max(most_options, 1)}']
    program = [OPS["BG"], 0, OPS["BGM"], 3, OPS["FADEIN"], 0]
    resumes = []
    if route_mode:
        program = route_program
        resumes = list(zip(pages, route_pcs))
    else:
        for i, page in enumerate(pages):
            resumes.append((page, len(program)))
            program += [OPS["TEXT"], i]
        program += [OPS["RESTART"], 0]
    if backgrounds is None or silhouettes is None:
        raise ValueError('Mapper pages need the background and silhouette assets')
    from rom_banks import build as build_banks
    banked = dict(snow_tables)
    profile_text = profile_header(font, profile, chapters, chapter_numbers(pages, len(chapters)), banked)
    if OPS['PORT_BLADES'] in program[::2]:
        # Picture effects $1E/$14 (scripts/blades.py): the covered pixels per frame, read by the CPU.
        import blades
        blades.check_unflipped((Path(backgrounds).parent / 'back_maps.bin').read_bytes())
        lines += blades.header_lines()
        banked['BLADES'] = blades.table()
    if OPS['PORT_OPTION_ROWS'] in program[::2]:
        # Engine services $23/$27 (converter/common/option_rows.py): the rows the source draws by
        # itself and the cursor's path over them, both read from the ROM into the profile. They are
        # the same wherever the two services run, so they belong to the fixed part, not the story's
        # window. The row is drawn as a choice's option is - the label at novel.c's own label x,
        # the row at the x its wrapped lines take - so the run only has to move the pen once.
        from port_route import PEN_X
        services = json.loads(profile.read_text())['option_rows']
        if services['label_x'] != 16 or services['row_x'] != 32:
            raise ValueError("The source's option rows are not where the engine draws a choice's")
        runs, first, counts, table = [], [], [], []
        for service in services['services']:
            first.append(len(runs))
            counts.append(len(service['rows']))
            runs += [[[row['label']], PEN_X + chr(0x40 + (services['row_x'] >> 4))
                      + chr(0x40 + (services['row_x'] & 15)), row['glyphs']] for row in service['rows']]
            table.append(service['steps'])
        longest = max(len(steps) for steps in table)
        lines += ['#define PORT_OPTION_ROWS 1',
                  f"#define PORT_OPTION_ROW_WAIT {services['row_wait']}",
                  f'#define PORT_OPTION_COUNT_MAX {max(counts)}',
                  'static const char *const port_option_rows[] = {'
                  + ','.join(font.encode_runs(run) for run in runs) + '};',
                  'static const unsigned char port_option_first[] = {' + ','.join(map(str, first)) + '};',
                  'static const unsigned char port_option_count[] = {' + ','.join(map(str, counts)) + '};',
                  'static const unsigned char port_option_steps_count[] = {'
                  + ','.join(str(len(steps)) for steps in table) + '};',
                  f'static const unsigned char port_option_steps[][{longest}][2] = {{'
                  + ','.join('{' + ','.join(['{%d,%d}' % (frames, row | visible << 7)
                                             for frames, row, visible in steps]
                                            + ['{0,0}'] * (longest - len(steps))) + '}'
                             for steps in table) + '};']
    if OPS['PORT_BAND'] in program[::2]:
        # Picture effects $1B/$1C (converter/common/slit_band.py): the lines the source's window
        # hides at the top and at the bottom, a frame, for the close and for the open. The engine
        # hides whole cell rows, so it takes the lines themselves and rounds them, as the vertical
        # slit rounds its dots a frame.
        band = json.loads(profile.read_text())['slit_band']
        lines += [f"#define PORT_BAND_HALF {band['half']}",
                  f"#define PORT_BAND_CLOSE_STEPS {len(band['close'])}",
                  f"#define PORT_BAND_OPEN_STEPS {len(band['open'])}",
                  'static const unsigned char port_band_close[] = {' + ','.join(map(str, band['close'])) + '};',
                  'static const unsigned char port_band_open[] = {' + ','.join(map(str, band['open'])) + '};']
    if OPS['PORT_MORPH'] in program[::2]:
        # $103F (port_route.morph_lut): each step's component levels, indexed by the step.
        from port_route import morph_lut
        lines += ['#define PORT_MORPHS 1', 'static const unsigned char port_morph_lut[32][8] = {' +
                  ','.join('{' + ','.join(map(str, morph_lut(step))) + '}' for step in range(32)) + '};']
    if OPS['PORT_LUMA'] in program[::2]:
        # Picture effect $01 (converter/md/build_profile.luma): the 5-bit value of each MD level, and
        # the tone table's colours in MD words. The table's last entry is the black past it, which the
        # pictures of the effect never reach on the source (port_route checks); the runtime keeps a
        # colour that its levels put there on the entry before.
        luma = json.loads(profile.read_text())['luma']
        if len(luma['levels']) != 8 or len(luma['colors']) < 2:
            raise ValueError('The tone table of $103A 1 is not whole')
        lines += ['#define PORT_LUMA_TONE 1',
                  f"#define PORT_LUMA_LAST {len(luma['colors']) - 2}",
                  'static const unsigned char port_luma_levels[8] = {' + ','.join(map(str, luma['levels'])) + '};',
                  'static const unsigned short port_luma_colors[] = {'
                  + ','.join(f'0x{c:03x}' for c in luma['colors'][:-1]) + '};']
        # Picture effect $1D (noise_tables.py): the people of each scene, as the program lists them.
        import noise_tables
        from port_route import NOISE_DELAY
        scenes, pairs = [], list(zip(program[::2], program[1::2]))
        for at, (op, arg) in enumerate(pairs):
            if op == OPS['PORT_NOISE'] and arg:
                people = []
                for op2, arg2 in pairs[at + 1:]:
                    if op2 != OPS['PORT_NOISE_SIL']: break
                    people.append(arg2)
                if arg != len(scenes) + 1: raise ValueError('Red noise scenes out of order')
                scenes.append(people)
        manifest = json.loads(Path(backgrounds).read_text())
        sil_info = json.loads(Path(silhouettes).read_text())
        blob = (Path(silhouettes).parent / 'silhouette_masks.bin').read_bytes()
        banked['NOISE'], counts = noise_tables.table(manifest['red_noise'], scenes, blob, sil_info['mask_cells'], 640)
        lines += noise_tables.header_lines(manifest['red_noise'], NOISE_DELAY) + [f'#define PORT_NOISE_EDGES {max(counts)}']
    if OPS['PORT_COLLAPSE'] in program[::2]:
        # Picture effect $4E (collapse.py): each collapsing person's sprites, from its burn mask made whole.
        import collapse, noise_tables
        sil_info = json.loads(Path(silhouettes).read_text())
        blob = (Path(silhouettes).parent / 'silhouette_masks.bin').read_bytes()
        pairs = list(zip(program[::2], program[1::2]))
        people = [pairs[at + 1][1] for at, (op, arg) in enumerate(pairs) if op == OPS['PORT_COLLAPSE'] and arg]
        lines += collapse.header_lines([collapse.sprites(noise_tables.solid(noise_tables.masks_of(blob, sil_info['mask_cells'], md)))
                                        for md in people])
    if OPS['PORT_RED'] in program[::2]:
        # Picture effect $0E (blood_tables.py): the blood's tiles and tilemaps, its colour steps.
        import blood_tables
        blood = json.loads(Path(backgrounds).read_text())['blood_fall']
        banked['BLOOD'] = blood_tables.table(blood)
        lines += blood_tables.header_lines(blood)
    if OPS['PORT_IRIS'] in program[::2] or OPS['PORT_FLASH'] in program[::2]:
        # Picture effects $0C/$0D and the flash $11 (iris_tables.py): the circle's lines, the same for every picture; the
        # runtime makes each frame from them and the picture on the screen (iris_a.s).
        import iris_tables
        iris_tables.check_unflipped((Path(backgrounds).parent / 'back_maps.bin').read_bytes())
        lines += iris_tables.header_lines(json.loads(Path(backgrounds).read_text())['iris'])
    fade_steps = json.loads(Path(backgrounds).read_text()).get('fade_steps') if backgrounds else None
    if fade_steps:
        # Fade speeds past the source's own table ($01:8030): the word the source reads there, which
        # the conversion carries (converter/md/fade_steps.py). port_route names one by its place here.
        lines += [f'#define PORT_FADE_PAST {len(fade_steps)}',
                  'static const u16 port_fade_past[PORT_FADE_PAST] = {'
                  + ','.join(str(step) for _, step in fade_steps) + '};']
    if OPS['PORT_END_GLYPH'] in program[::2]:
        # Picture effect $4B (end_glyph_tables.py): 「終」 as one sprite.
        import end_glyph_tables
        lines += end_glyph_tables.header_lines(json.loads(Path(backgrounds).read_text())['end_glyph'])
    if OPS['PORT_TEXT_DISSOLVE'] in program[::2]:
        # Picture effect $50: the text goes two pixels of every tile at a time (end_glyph_tables.py).
        import end_glyph_tables
        lines += end_glyph_tables.dissolve_lines()
    if OPS['PORT_TV_OFF'] in program[::2]:
        # Picture effect $2F (converter/md/television.py): the television's steps, from the ROM's table.
        steps = json.loads(Path(backgrounds).read_text())['television']['steps']
        lines.append(f'#define PORT_TV_STEPS {len(steps)}')
        lines += [f'static const unsigned char port_tv_{key}[PORT_TV_STEPS] = {{'
                  + ','.join(str(step[key]) for step in steps) + '};'
                  for key in ('top', 'bottom', 'left', 'right', 'white')]
    if OPS['PORT_STATIC'] in program[::2]:
        # Picture effect $0F (converter/md/television.py): the television's static, as the source
        # builds it - the ramp it picks the colours from, the colour its seed tile holds and the
        # counts of its tiles, bit flips and map cells, all read from the ROM.
        static = json.loads(Path(backgrounds).read_text())['television']['static']
        if static['cells'] != 32 * 28:
            raise ValueError(f"The static fills {static['cells']} cells, not the screen's 896")
        if not json.loads(Path(backgrounds).read_text())['television']['static_backgrounds']:
            raise ValueError('The static runs on no picture: PAL0 was not freed for its colours')
        import noise_tables
        colors = [sum(noise_tables.md_level(color >> (5 * c) & 31) << (1 + 4 * c) for c in range(3))
                  for color in static['ramp']]
        lines += [f"#define PORT_STATIC_TILES {static['tiles']}",
                  f"#define PORT_STATIC_FLIPS {static['flips']}",
                  f"#define PORT_STATIC_COLORS {len(colors)}",
                  'static const u16 port_static_colors[PORT_STATIC_COLORS] = {'
                  + ','.join(map(str, colors)) + '};']
    if OPS['PORT_SHAKE'] in program[::2]:
        # The shakes the route runs (converter/md/shake.py): each one's own table of pairs, in the
        # order PORT_SHAKE's argument names them (port_route.shake_kinds, the same sorted ids). The
        # source puts each pair into the scroll of the planes its handler writes a frame apart; the
        # MD scrolls plane B, and its horizontal scroll runs the other way round (the wave negates
        # the source's the same way). A table with a second part - the car's long runs - carries it
        # right after the short one, with the counts that decide when the long one comes.
        shakes = json.loads(Path(backgrounds).read_text())['shake']
        across, down, kinds = [], [], []
        for effect in sorted(int(key) for key in shakes):
            spec = shakes[str(effect)]
            at, long_steps = len(across), spec.get('long_steps', [])
            for step in spec['steps'] + long_steps:
                across.append(-step[0])
                down.append(step[1])
            # `once`: a shake whose sentinel ends it instead of sending it back to the first pair
            # ($34, a single tremor of the earthquake's table), which the runtime stops there.
            kinds.append((at, len(spec['steps']), at + len(spec['steps']), len(long_steps),
                          spec.get('passes', 0), spec.get('interval_mask', 0),
                          spec.get('interval_add', 0), 0 if spec['repeats'] else 1))
        lines += [f'#define PORT_SHAKE_KINDS {len(kinds)}',
                  f'#define PORT_SHAKE_STEPS {len(across)}',
                  'static const signed char port_shake_across[PORT_SHAKE_STEPS] = {'
                  + ','.join(map(str, across)) + '};',
                  'static const signed char port_shake_down[PORT_SHAKE_STEPS] = {'
                  + ','.join(map(str, down)) + '};',
                  'typedef struct { u16 at, len, longAt, longLen, passes, mask, add, once; } PortShakeKind;',
                  'static const PortShakeKind port_shake_kinds[PORT_SHAKE_KINDS] = {'
                  + ','.join('{' + ','.join(map(str, kind)) + '}' for kind in kinds) + '};']
    if OPS['PORT_WIND'] in program[::2]:
        # The winds the snow can follow besides the forest's ($103A $47-$4A, snow_wind.py): a table
        # of 64 entries, one every 64 frames of the counter, whose item k + 1 is entry k's wind and
        # item k the one the fine grains follow, an entry behind. The across is negated, as every
        # scroll of the MD's is. PORT_WIND's argument is the source's own number for the table.
        winds = json.loads(Path(backgrounds).read_text())['snow_winds']
        tables = winds['tables']
        numbers = sorted(int(key) for key in tables)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f'The winds of the snow are not numbered from one: {numbers}')
        entries = winds['entries']
        if any(len(tables[str(number)]) != entries + 1 for number in numbers):
            raise ValueError('A wind of the snow does not carry an entry more than it has')
        lines += [f'#define PORT_WIND_TABLES {len(numbers)}',
                  f'#define PORT_WIND_ENTRIES {entries}',
                  f"#define PORT_WIND_STEP {winds['step']}",
                  'static const signed char port_wind_x[PORT_WIND_TABLES][PORT_WIND_ENTRIES + 1] = {'
                  + ','.join('{' + ','.join(str(-step[0]) for step in tables[str(number)]) + '}'
                             for number in numbers) + '};',
                  'static const signed char port_wind_y[PORT_WIND_TABLES][PORT_WIND_ENTRIES + 1] = {'
                  + ','.join('{' + ','.join(str(step[1]) for step in tables[str(number)]) + '}'
                             for number in numbers) + '};']
    if OPS['PORT_FLASHES'] in program[::2]:
        # Picture effects $40 and $31 (converter/md/flashes.py): the colour they write, as the level
        # nearest on the MD, and then what each one's rhythm is - $40's wait (the source's random
        # masked and offset), $31's table of frame counts and the dark colour it strobes against.
        import noise_tables
        flashes = json.loads(Path(backgrounds).read_text())['flashes']

        def level(colour, effect):
            greys = {colour >> (5 * c) & 31 for c in range(3)}
            if len(greys) != 1:
                raise ValueError(f'Picture effect ${effect:02X} flashes ${colour:04X}, not a grey: '
                                 'the runtime takes every channel to the one level')
            return greys.pop()

        whites = {flash['colour'] for flash in flashes.values()}
        if len(whites) != 1:
            raise ValueError('The flashing effects of this route write different colours: '
                             'the runtime has one white')
        # The five-bit grey as well as the MD level: the people show the picture's colour less the one
        # they subtract, and the runtime works that out in the source's own five bits (portSilOnWhite).
        grey = level(whites.pop(), 0x40)
        lines += [f"#define PORT_FLASH_LEVEL {noise_tables.md_level(grey)}",
                  f"#define PORT_FLASH_WHITE5 {grey}"]
        if str(0x40) in flashes:
            flash = flashes[str(0x40)]
            lines += [f"#define PORT_FLASH_MASK {flash['mask']}", f"#define PORT_FLASH_ADD {flash['add']}"]
        if str(0x31) in flashes:
            strobe = flashes[str(0x31)]
            dark = level(strobe['dark'], 0x31)
            lines += [f"#define PORT_FLASH_DARK_LEVEL {noise_tables.md_level(dark)}",
                      f"#define PORT_FLASH_DARK5 {dark}",
                      f"#define PORT_FLASH_STEPS {len(strobe['steps'])}",
                      'static const unsigned char port_flash_dark[PORT_FLASH_STEPS] = {'
                      + ','.join(str(step[0]) for step in strobe['steps']) + '};',
                      'static const unsigned char port_flash_white[PORT_FLASH_STEPS] = {'
                      + ','.join(str(step[1]) for step in strobe['steps']) + '};']
    if OPS['PORT_WHITEOUT'] in program[::2]:
        # Picture effects $15 and $16 (converter/md/whiteout.py): each whiteout's own numbers. The
        # source's accumulator takes `out` of $10000 towards the target colour every frame and `back`
        # away from it, and every step the ROM holds is a whole number of 64ths of the way there, so
        # the runtime counts in 64ths and takes the frames from the step as the source does.
        import noise_tables
        white = json.loads(Path(backgrounds).read_text())['whiteout']
        for effect, name in ((0x15, 'SLOW'), (0x16, 'FAST')):
            if str(effect) not in white:
                continue
            numbers = white[str(effect)]
            greys = {numbers['color'] >> (5 * c) & 31 for c in range(3)}
            if len(greys) != 1:
                raise ValueError(f"Picture effect ${effect:02X} washes to ${numbers['color']:04X}, "
                                 'not a grey: the runtime takes every channel to the one level')
            steps = {key: numbers[key] * 64 / 0x10000 for key in ('out', 'back')}
            if any(step != int(step) for step in steps.values()):
                raise ValueError(f'Picture effect ${effect:02X} steps {numbers["out"]}/{numbers["back"]} '
                                 'of $10000, which is not a whole number of 64ths')
            grey = greys.pop()
            lines += [f"#define PORT_WHITEOUT_{name}_LEVEL {noise_tables.md_level(grey)}",
                      f"#define PORT_WHITEOUT_{name}_WHITE5 {grey}",
                      f"#define PORT_WHITEOUT_{name}_OUT {int(steps['out'])}",
                      f"#define PORT_WHITEOUT_{name}_BACK {int(steps['back'])}",
                      f"#define PORT_WHITEOUT_{name}_HOLD {numbers['hold']}"]
    if OPS['PORT_SWIRL'] in program[::2]:
        # Picture effect $3B (converter/md/swirl.py): how the dots move, the wobble of the point
        # they are drawn to, and the blob itself as one MD tile per colour of a palette - the source
        # names its tile by the pixel's own colour, so each dot is that colour and that colour only.
        COLOURS = 16                      # a palette's colours, the same number on both machines
        dots = json.loads(Path(backgrounds).read_text())['swirl'][str(0x3B)]
        wobble = len(dots['centres'])
        if wobble & (wobble - 1):
            raise ValueError(f'The swirl wobbles over {wobble} points: the runtime masks the frame')
        lines += [f"#define PORT_SWIRL_PARTICLES {dots['particles']}",
                  f"#define PORT_SWIRL_SEED_FRAMES {dots['seed_frames']}",
                  f"#define PORT_SWIRL_SHIFT {dots['shift']}",
                  f"#define PORT_SWIRL_SPENT {dots['spent']}",
                  f"#define PORT_SWIRL_CEILING {dots['ceiling']}",
                  f"#define PORT_SWIRL_TOP {dots['top']}", f"#define PORT_SWIRL_BOTTOM {dots['bottom']}",
                  f"#define PORT_SWIRL_LEFT {dots['left']}", f"#define PORT_SWIRL_RIGHT {dots['right']}",
                  f"#define PORT_SWIRL_WOBBLE {wobble}",
                  f"#define PORT_SWIRL_COLOURS {COLOURS}",
                  'static const unsigned char port_swirl_centre[PORT_SWIRL_WOBBLE][2] = {'
                  + ','.join('{%d,%d}' % tuple(point) for point in dots['centres']) + '};']
        tiles = []
        for colour in range(COLOURS):
            rows = [sum(colour << (4 * (7 - x)) for x in range(8) if row >> (7 - x) & 1)
                    for row in dots['dot']]
            tiles.append('{' + ','.join(f'0x{row:08X}UL' for row in rows) + '}')
        lines.append('static const unsigned long port_swirl_tiles[PORT_SWIRL_COLOURS][8] = {'
                     + ','.join(tiles) + '};')
    if OPS['PORT_WAVE'] in program[::2]:
        # Picture effect $2A: the source's 128-step sine ($5F:BE92 equals the rounded sine).
        import math
        lines += ['#define PORT_WAVES 1', 'static const short port_wave_sine[128] = {' +
                  ','.join(str(round(32767 * math.sin(2 * math.pi * i / 128))) for i in range(128)) + '};']
    # Report just the story and sound payloads for fixed_page_choices. The background packer
    # may append independent tables to the remaining window pages before we pad and write them.
    story_report = story_banks.report(story_pages, fixed=story_fixed, head=story_head)
    build_banks(backgrounds, silhouettes, program, OPS,
                [(page['scene']['bg'], page['scene']['silhouettes']) for page, _ in resumes],
                header.parent, header.parent.parent / 'out', banked,
                first_bank=pcm_banks_first + len(amb_pages) + len(pcm_pages), fixed=fixed_pages.get('backgrounds'),
                layers=(layer_at, len(layer_block)), earlier_pages=story_window + amb_pages + pcm_pages)
    if logo is not None and (title_art is not None or title_source is not None):
        # Power-on logo before the title (converter/md/build_logo.py).
        import shutil
        shutil.copy2(logo / 'logo_data.h', header.parent / 'logo_data.h')
        lines.append('#define PORT_LOGO 1')
    if boot_ops is not None:
        # Power-on launcher before the title: the copyright picture (port_route.boot_program).
        lines += ['#define PORT_BOOT 1', f'#define PORT_BOOT_PROG_LEN {len(boot_ops)}',
                  'static const unsigned short PORT_BOOT_PROG[] = {' + ','.join(map(str, boot_ops)) + '};']
    lines += story_program.header(by_instruction(program, OPS))
    lines += [f"#define NVL_PAGE_COUNT {len(pages)}", "#define NVL_LABEL_COUNT 1",
              'static const char *const NVL_LABEL_NAMES[] = {"SFC_IR"};',
              "static const unsigned short NVL_LABEL_PC[] = {0};",
              "typedef struct { const unsigned char *s; unsigned long len; unsigned char half; } NvlSfx;",
              "#define NVL_SFX_COUNT 0", "static const NvlSfx NVL_SFX[] = {{0,0,0}};",
              # screen: bit0 the page is on a black screen, bit1 BG2 is on ($0377.1), bit2 the
              # flag that puts BG2 on the pictures that load ($091A.2), bit3 the red screen,
              # bit4 the screen the television leaves (the picture off, the overlay on),
              # bit5 that BG2 belongs to the picture on screen alone (the next load drops it,
              # $0916 taken at $00:AB17), bit6 that $1037 has armed it for the picture to come,
              # bit7 the earthquake, bit8 the flashes of $40, bit9 the flapping curtains and their
              # snow, bit10 the strobe of $31 (port_route's flashes: 1 and 2). The
              # fixed ROM area is full (3103 pages), so they share one word (main.c RESUME_BLACK,
              # RESUME_OVERLAY, RESUME_OVERLAY_LATER, RESUME_RED).
              "typedef struct { unsigned short bg, bgm, snow, sil_count, sil[8], ambience, ambience_layer, text_y, palette_mode, bgm_level, sil_color, lens, morph, wave, noise, overlay, screen; } PortResumeScene;",
              # A page holds its own start (the key the save writes) and the scene to come back to.
              # Pages come back to the same scene over and over - a picture stands while the story
              # reads page after page - so the scenes are kept once and a page names one of them.
              # The key is written as words, not the save's ResumeKey, because the ROM would
              # otherwise hold four longs for every page (main.c portResumeKey): the way of the
              # fifth repeat gate took the fixed area 129,670 bytes over its 3 MiB with a scene and
              # a long key for each of 3817 pages.
              # The key's context is the index of one in PORT_CONTEXTS: a way has a few dozen.
              "typedef struct { unsigned char context, bank; unsigned short address, bit_buffer, pc, scene; } PortResume;"]
    # Both tables are in the window (story_banks.place), so a page costs the fixed part nothing.
    contexts = list(dict.fromkeys(page["key"][0] for page, _ in resumes))
    resume_rows = []
    for page, pc in resumes:
        context, bank, address, bit_buffer = page["key"]
        resume_rows.append(resume_row(contexts.index(context), bank, address, bit_buffer,
                                      instruction_of(pc, program), scene_at[scene_row(page)]))
    story_banks.write_at(story_pages, resume_where, b''.join(resume_rows))
    story_banks.write_at(story_pages, scene_where, b''.join(pack_scene(row, widths) for row in scene_rows))
    lines += [f'#define PORT_RESUME_BANK {resume_bank}',
              '#define PORT_RESUME_AT ((const PortResume *)0x%06XUL)' % resume_addr,
              f'#define PORT_CONTEXT_COUNT {len(contexts)}',
              'static const unsigned long PORT_CONTEXTS[] = {' + ','.join(f'0x{c:08X}UL' for c in contexts) + '};',
              f'#define PORT_SCENE_BANK {scene_bank}',
              '#define PORT_SCENE_AT ((const unsigned char *)0x%06XUL)' % scene_addr,
              f'#define PORT_SCENE_COUNT {len(scene_rows)}',
              f'#define PORT_SCENE_BYTES {sum(widths)}',
              f'#define PORT_SCENE_WORDS {len(widths)}',
              'static const unsigned char port_scene_widths[PORT_SCENE_WORDS] = {' + ','.join(map(str, widths)) + '};',
              "#endif"]
    story_out = header.parent.parent / 'out'
    story_out.mkdir(parents=True, exist_ok=True)
    if effects:
        (story_out / 'amb_banks.bin').write_bytes(pcm_banks.page_bytes(amb_pages))
        (story_out / 'pcm_banks.bin').write_bytes(pcm_banks.page_bytes(pcm_pages))
    (story_out / 'story.bin').write_bytes(story_banks.page_bytes(story_pages, story_fixed))
    if story_fixed is not None:
        (story_out / 'story_fixed.bin').write_bytes(story_banks.fixed_bytes(story_pages, story_fixed))
    (story_out / 'story_banks.json').write_text(json.dumps(story_report, indent=2) + '\n')
    header.write_text('\n'.join(lines) + '\n')
    (header.parent / 'profile_data.h').write_text(profile_text)
    if OPS['PORT_CREDITS'] in program[::2] and credits is None:
        raise ValueError('The route starts the staff roll; pass --credits')
    (header.parent / 'credits_data.h').write_text(credits_header(credits))
    font_report = font.write(header.parent.parent / "res")
    used_path.write_text(''.join(f"{g}\n" for g in sorted(font.used)))
    (header.parent.parent / "out/port-source-map.json").write_text(json.dumps(
        dict(format="kamaitachi-md-route" if route_mode else "kamaitachi-md-resume-slice", version=2, pages=pages, deferred=deferred, font=font_report,
             name_checks=name_checks, gates=gates,
             metrics=dict(sfx_play_commands=sum(op == OPS['PORT_SFX_PLAY'] for op in program[::2]), flash_commands=sum(op == OPS['PORT_FLASH'] for op in program[::2])),
             audio_limitations=(audio_config or {}).get('sfx_limitations', []),
             limitations=(["Full route text/background stage; optional OAM silhouettes", "silhouette animation plays once; transition parameters and subtract color are approximate", "MIDI music mapping enabled; rate parameters approximated" if audio else "music temporarily fixed to track 3", "unsupported effects listed explicitly"] if route_mode else ["M1 ski slice only", "existing assets; source glyphs in renderer transport slots", "deferred effects listed explicitly"])),
        ensure_ascii=False, indent=2) + '\n')
    if not effects: (header.parent.parent / "res/sfx.res").write_text('// No SFX in the M1 resume slice.\n')
    print(f"SFC IR: {len(pages)} pages, {len(deferred)} deferred events")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ir", type=Path)
    p.add_argument("header", type=Path)
    p.add_argument("used_glyphs", type=Path)
    p.add_argument("--prepend-test-page", action="store_true")
    p.add_argument("--backgrounds", type=Path)
    p.add_argument("--silhouettes", type=Path)
    p.add_argument("--audio", type=Path)
    p.add_argument("--title-art", type=Path)
    p.add_argument("--title-source", type=Path, help="title.json directory from the conversion pipeline")
    p.add_argument("--profile", type=Path, help="profile.json with the source names and name-entry table")
    p.add_argument("--credits", type=Path, help="staff-roll.json from converter/common/staff_roll.py")
    p.add_argument("--logo", type=Path, help="logo directory from converter/md/build_logo.py")
    args = p.parse_args()
    compile_ir(args.ir, args.header, args.used_glyphs, args.prepend_test_page, args.backgrounds,
               args.silhouettes, args.audio, args.title_art, args.title_source, args.profile, args.credits, args.logo)
