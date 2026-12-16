#!/usr/bin/env python3
"""The pictures behind the Game Gear text: backgrounds and figures (docs/gg.md).

scenes() replays the route's background and figure (silhouette) commands as the
source does and lists every state the screen goes through: a background and the
figures (and animation frames) shown over it. Each state is drawn at the
source's size, the figures subtracting their color from every 5-bit component of
the background (as the source's color math), reduced to the 160x144 screen and
fitted to two palettes (gg_picture.fit), all states of one background together so
that they share their palettes. Slots 13-15 of both palettes belong to the text
(the selected choice, the shadow, the text), so a picture has 13 colors a palette.

The directory points to a state's colors (CRAM, fade levels, tile pool and noise flag)
and its 360 cells (tile index | palette << 15). Only maps read at picture load alone
can use runs; figures and opening effects read cells straight from ROM. The states
of a background share a pool, and pools are as large as the 15-bit index allows,
tile 0 blank, tile 1 the text's shadow color (black whatever the picture's colors:
blades()). commands() gives every 'bg', 'bg_out' and 'figure' token
(route_text) what the runtime needs: the states it shows (and the frames each
animation frame stays), the largest 5-bit component of the source palette (the
range of the source's fades, as the Mega Drive's source_fade_max) and the frames
the source takes to load a background (data/config/background-transition-timing.json).
"""
import argparse
import collections
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import struct
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import gg_picture as picture  # noqa: E402
import gg_profile  # noqa: E402
import gg_video as video  # noqa: E402
import luma_tone  # noqa: E402
import noise_texture  # noqa: E402
import route_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SLOT_SELECTED, SLOT_SHADOW, SLOT_TEXT = 13, 14, 15
TEXT_COLORS = {SLOT_SELECTED: (27, 15, 19), SLOT_SHADOW: (0, 0, 0), SLOT_TEXT: (31, 31, 31)}   # 5-bit SFC
CELLS = 360
BANK = 0x4000
ENTRY = struct.Struct('<HBBHB')  # slot 1 address and bank of the map, runs flag, address and bank of the colors
POOL = 64 + 96                  # after CRAM and fade levels: the pool's first bank from TILES_BANK
SHARED_TILES = 4                # tiles a picture may share (the runtime's VRAM tiles CELLS + 1 on)
SHARED_LEAST = 4                # cells that must share a tile before the runtime draws them by name
POOL_TILES = 0x8000             # a cell's index is 15 bits


def text_cram():
    """4-bit RGB of the text's slots."""
    return {s: tuple(int(v) for v in video.quantize(np.array(c))) for s, c in TEXT_COLORS.items()}


def resources(source):
    manifest = json.loads((source / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    return {r['gfx_id']: r for r in manifest['resources']}


def source_image(source, resource):
    from PIL import Image
    primary = next(v for v in resource['variants'] if v['role'] == 'primary')
    return Image.open(source / primary['output'][0])


def fade_maximum(rom, resource):
    """The largest 5-bit component of the background's source palette."""
    offset = int(resource['palette_pointer']['file_offset'].replace('$', ''), 16)
    count = resource['palette']['color_count']
    colors = [int.from_bytes(rom[offset + 1 + 2 * i:offset + 3 + 2 * i], 'little') for i in range(count)]
    return max(c >> shift & 31 for c in colors for shift in (0, 5, 10))


def figure_sets(source):
    manifest = json.loads((source / 'out/silhouettes/silhouette_manifest_oam_v000.json').read_text())
    return {s['control_input']: s for s in manifest['sets']}


def allocation_blocks(rom, number):
    """Graphics blocks (1-4) a figure needs: $02:82FA finds its base frame, $4B:B306 its allocation,
    rounded to 128-unit blocks ($02:8310, $01:8448), as the Mega Drive's build_route_silhouettes."""
    pointer = int.from_bytes(rom[0x258000 + number * 3:0x258003 + number * 3], 'little')
    offset = (pointer >> 16) * 0x8000 + (pointer & 0xFFFF) - 0x8000
    frame = int.from_bytes(rom[offset:offset + 2], 'little') & 0x1FFF
    owner = int.from_bytes(rom[0x25B306 + frame * 2:0x25B308 + frame * 2], 'little')
    size = int.from_bytes(rom[0x25C340 + owner * 2:0x25C342 + owner * 2], 'little')
    if not 1 <= size <= 1024:
        raise ValueError(f'Unexpected figure allocation: {number}: {size}')
    return min(4, (size + 127) // 128)


# Curtain cels of picture effect $30 (decoder tools/picture_effect_30.py): blank, first, second.
CURTAIN_LEFT, CURTAIN_RIGHT = (None, 0, 1), (None, 3, 4)
EFFECT_CURTAINS, EFFECT_SNOW, EFFECT_STOP = 0x30, (0x08, 0x09), 0x00
# $1D: the picture's record marks a turning palette, also when loaded from a bookmark.
EFFECT_RED_NOISE, RED_NOISE = 0x1D, 0x100 | 0x1D
NOISE_FLAG = POOL + 1
NOISE_SLOTS = SLOT_SELECTED - 1                         # ground 0, trails 1-12, text 13-15
NOISE_OFFSETS = np.rint(np.linspace(0, noise_texture.TRAIL_COLOURS - 1, NOISE_SLOTS)).astype(int)
# $0E lets blood run down from the top of the black screen until it is flat red (216 frames, measured;
# the text of the ending goes over it). Stages of a procedural picture stand for the source's: the
# band and its drips over the first 100 frames, then the gaps fill and the screen turns red.
EFFECT_BLOOD, BLOOD = 0x0E, 0x100 | 0x0E
BLOOD_STAGE = 0x10000 | 0x0E                            # in a state's figures: (BLOOD_STAGE, stage)
BLOOD_STAYS = (9, 9, 9, 9, 9, 9, 9, 9, 9, 10, 55, 60)   # frames each stage stands
BLOOD_DRIPS = ((.13, .05, 1.0), (.27, .03, .55), (.42, .055, 1.0), (.56, .03, .62), (.7, .035, .5),
               (.87, .05, 1.0), (.97, .03, .7))         # middle, half width (of the screen), length
BLOOD_DARK, BLOOD_BAND, BLOOD_FULL, BLOOD_RED = (8, 0, 2), (11, 0, 3), (17, 0, 1), (25, 0, 0)     # 5-bit
# $4B writes the end's glyph (終: 32x32 of 2bpp at $04:BF04, $03:851A) at the lower right in sparkles
# (here in three steps).
EFFECT_END_GLYPH, END_GLYPH = 0x4B, 0x10000 | 0x4B      # END_GLYPH: in a state's figures (with its step)
END_GLYPH_DATA, END_GLYPH_AT = 4 * 0x8000 + 0x3F04, (208, 168)
END_GLYPH_STEPS = ((.2, 18), (.55, 18), (1, 30))        # the part of its dots, frames it stands
# $51 dissolves both the text and the end glyph. The source actually takes 8 frames per pair of
# dots including the rewrite (256 frames measured on the glyph, not just the 6-frame wait).
# Group four rewrites together. The glyph's steps continue after END_GLYPH_STEPS.
EFFECT_DISSOLVE, DISSOLVE_STEPS = 0x51, 8
DISSOLVE_STAY = 32 * 8 // DISSOLVE_STEPS
# $0B and $37 (the flashbacks) subtract a round gray overlay from the picture, but not from its figures
# (decoder tools/picture_effect_0b.py, variants 0 and 1): black outside, a ramp at the rim. The source
# starts one while the screen is black and stops it ($00) after the picture faded out. Its states keep to
# the colors of their background's others (fit's `more`; one conversion per background), with the text's
# shadow (black) where that is closer.
EFFECT_LENS = {0x0B: 0, 0x37: 1}
LENS = 0x10000 | 0x0B                                   # in a state's figures: (LENS, variant)
# $4C moves the figures to BG2 (nothing shows) and $4E squashes that layer down out of the screen in 112 frames
# (the source's $03:8701 with its line table $03:A82B; the script waits): in frame n the layer's rows go into
# the lines from 2n to min(223 + n/2, 255) (collapse_rows()). Here, as the end glyph's, states of the picture:
# the figures squashed at frames COLLAPSE_STEPS, each shown COLLAPSE_STAY frames (the runtime writes a step's
# cells within them), then the picture without them.
EFFECT_COLLAPSE, COLLAPSE = 0x4E, 0x10000 | 0x4E       # COLLAPSE: in a state's figures (with its frame)
COLLAPSE_FRAMES, COLLAPSE_STAY = 112, 8
COLLAPSE_STEPS = list(range(COLLAPSE_STAY, COLLAPSE_FRAMES, COLLAPSE_STAY))
# $103C-$103E give the next figure another color to subtract (route_text 'tint').
TINT = 0x20000                                          # in a state's figures: (TINT | figure, (bgr15, given))
# $0C closes a round iris on the picture and $0D opens the next one with it (the source's window of a
# circle around (128, 112) whose radius goes from 255 down by 4 a frame, or from 0 up; converter/md/iris.py
# runs the source's routine for the lines). The text stays. Here the cells go to black (close) or to the
# picture (open) as the circle passes their middles, the order the runtime takes (iris(), as the blades'):
# closing from IRIS_LEAD frames after the command, opening from the frame after the picture's first step.
EFFECT_IRIS, EFFECT_IRIS_OPEN = 0x0C, 0x0D
IRIS_FRAMES = 64
IRIS_LEAD = 4
# $1E closes the picture with two blades and $14 makes the next background open with them; the text
# stays (blades()).
EFFECT_BLADES_CLOSE, EFFECT_BLADES_OPEN = 0x1E, 0x14
BLADE_FRAMES = 85                       # a half turn, as the source (MesenCE frames, 2026-11-23)
BLADE_RAY = 45                          # degrees: where they start, from the middle up and right
BLADE_LEADS = (6, 30)                   # frames from the command to the blades' start: $1E's (close),
                                        # the background's after $14 (open; not before its colors)
# $06 stretches the picture down (the source's per-line scroll, $03:A5E2 and $03:A667; the Mega Drive's
# docs/runtime.md): a boundary from 223 down to -63 by 2 a frame, the lines above it as they are, below it
# the source rows from the boundary on, the first once, the next twice... (stretch_rows()). The Game Gear
# cannot scroll per line: its runtime writes the window's tile rows again from the picture's lines
# (stretch_data(), every display line from the picture line stretch_lines() gives) while the tables
# go by, as often as it can (text.c / stretch.c). The picture it stretches is fitted to one palette, so
# that any of its lines shows right in any cell. Then the screen is black.
EFFECT_STRETCH = 0x06
STRETCH_FIRST, STRETCH_STEP, STRETCH_LAST = 223, 2, -63
STRETCH_LEAD = 5                        # frames before the first table shows (the source's 6th frame)
STRETCH_END = 150                       # frames before the screen is black (151 with its frame)
STRETCH_BLACK = 255                     # a black display line in stretch_lines()
SOURCE_LINES = 224
# The picture lines of a display line and back: display line y shows source line SOURCE_OF[y]; source
# line r is picture line DISPLAY_OF[r] (the two give every display line itself while nothing moves).
SOURCE_OF = [-(-y * SOURCE_LINES // video.HEIGHT) for y in range(video.HEIGHT)]
DISPLAY_OF = [r * video.HEIGHT // SOURCE_LINES for r in range(SOURCE_LINES)] + [STRETCH_BLACK]
EFFECT_GRAY = 0x01
# $07 closes the picture from the bottom in venetian blinds (the source's $03:A6E4, its table $03:A75D, as
# the Mega Drive's portShutterTable): for s from 223 down to -128, a frame each, the lines above s as they
# are and below it black, but line s + 1 + k(k + 1)/2 shows row s + 1 + k (k = 1, 2...); the rows fall
# apart downwards. The runtime writes the tile rows as for $06 (stretch.c), from STRETCH_LEAD on; then the
# screen is black on SHUTTER_END. Its picture keeps its two palettes: a line it moves to a cell of the other
# palette shows in that palette's nearest colors (stretch_data()'s second version).
EFFECT_SHUTTER = 0x07
SHUTTER_FIRST, SHUTTER_LAST = 223, -128
SHUTTER_END = STRETCH_LEAD + (SHUTTER_FIRST - SHUTTER_LAST + 1) + 1


def stretch_rows(boundary):
    """The source row every source line shows for one boundary (SOURCE_LINES: black), as the Mega Drive's
    portStretchTable: above the boundary itself, below it runs of 1, 2, 3... lines of the rows from it. A
    negative boundary -n: the first n(n + 1)/2 lines black (none for -1: the source's ADC carries), then
    runs of n, n + 1... lines of rows 0, 1..."""
    if boundary >= 0:
        start, row, run = boundary, boundary, 1
        rows = list(range(boundary))
    else:
        run = -boundary
        start = 0 if run == 1 else min(run * (run + 1) // 2, SOURCE_LINES)
        row, rows = 0, [SOURCE_LINES] * start
    while len(rows) < SOURCE_LINES:
        rows += [row] * run
        row, run = row + 1, run + 1
    return rows[:SOURCE_LINES]


def stretch_lines(boundary):
    """The picture line every display line shows for one boundary (STRETCH_BLACK: black)."""
    rows = stretch_rows(boundary)
    return [DISPLAY_OF[rows[SOURCE_OF[y]]] for y in range(video.HEIGHT)]


# $2A sways the picture sideways line by line until $00 (the source's $03:913D, as the Mega Drive's waveTick):
# line y moves by floor(S[(c + 3y) & 127] x A / 65536), S the sine at $5F:BE92 (128 words), A = min(2 + c/16, 23),
# c the frame. The Game Gear scrolls each display line (the line interrupt, crt0.s) and its text is in the same
# cells, so the whole screen sways, by at most WAVE_MAX pixels either way where the source's go to 11 (its sine
# is +-32767; 2026-11-24, the user's choice: the text stays readable). The uncovered strip shows the black of
# tile 0 outside the window.
EFFECT_WAVE = 0x2A
# Picture effects that ask the source to free every figure ($03:AA3B sets $1684): the squeeze, the stretch, the
# shutter, the scanline waves and $4C. It frees them ($00:B0C4, $02:8259) just before the next figure's load or
# background ('bg', $1027 / $1029), not at a fade-out ('bg_out'). After the shutter in the stabbing route the
# figure of the lounge from above (528) finds its graphics blocks free, where the corridor's figure (267, 4
# blocks) held them (the Mega Drive's port_route.RESET_PEOPLE_EFFECTS; the MD session, 2026-11-25).
RESET_PEOPLE_EFFECTS = {0x04, 0x05, 0x06, 0x07, 0x13, 0x26, 0x29, 0x2A, 0x2B, 0x4C}
WAVE_SINE = 0x5FBE92
WAVE_MAX = 3
WAVE_AMPLITUDES = list(range(2, 24))


def wave_data(rom):
    """The wave's tables: per amplitude of WAVE_AMPLITUDES a page of 256 scroll values (the 128 shifts in Game Gear
    pixels twice, negated: the source's shift to the left is a negative scroll), then the phase of each display line
    (3 x its source line, & 127). The runtime indexes a page with the frame plus the phase, without a mask."""
    at = (WAVE_SINE >> 16) * 0x8000 + (WAVE_SINE & 0x7FFF)
    sine = [int.from_bytes(rom[at + 2 * i:at + 2 * i + 2], 'little', signed=True) for i in range(128)]
    out = bytearray()
    for amplitude in WAVE_AMPLITUDES:
        out += bytes(-(v * amplitude * 2 * WAVE_MAX // (WAVE_AMPLITUDES[-1] * 65536)) & 0xFF for v in sine) * 2
    out += bytes(3 * SOURCE_OF[y] & 127 for y in range(video.HEIGHT))
    return bytes(out)


def shutter_rows(s):
    """The source row every source line shows for one s of $07 (SOURCE_LINES: black), with the source's
    16-bit arithmetic (its ADC takes the carry of the CMP before it while the line is negative)."""
    rows = [r if r < s else SOURCE_LINES for r in range(SOURCE_LINES)]
    carry, k, line, row = 1, 0, s & 0xFFFF, s & 0xFFFF
    while True:
        k += 1
        line = (line + k + carry) & 0xFFFF
        row = (row + 1) & 0xFFFF
        if not row & 0x8000 and line < SOURCE_LINES:
            rows[line] = row + 1
        carry = int(line >= 0xE0)
        if not (line - 0xE0) & 0x8000:
            break
    return rows


def shutter_lines(s):
    """The picture line every display line shows for one s of $07 (STRETCH_BLACK: black)."""
    rows = shutter_rows(s)
    return [DISPLAY_OF[min(rows[SOURCE_OF[y]], SOURCE_LINES)] for y in range(video.HEIGHT)]


def stretch_boundaries():
    return list(range(STRETCH_FIRST, STRETCH_LAST - 1, -STRETCH_STEP))


def stretch_data(slots, palette=None, cram=None):
    """A picture's tile rows line by line: for every line its 20 cells' 4 planes (80 bytes a line). With
    the cells' palettes (18, 20) and the CRAM (32 words): two versions, the lines for cells of palette 0
    and of palette 1 (a pixel of the other palette's cell as the nearest of the palette's picture slots or
    the shadow's black), each a bank long; the runtime takes for each cell the version of its palette."""
    if palette is not None:
        per_pixel = np.repeat(np.repeat(np.asarray(palette), 8, 0), 8, 1)
        shown = video.word_rgb(np.array(cram)[np.asarray(slots) + 16 * per_pixel]).astype(np.float64)
        out = b''
        for p in (0, 1):
            candidates = list(range(SLOT_SELECTED)) + [SLOT_SHADOW]
            colors = video.word_rgb(np.array([cram[16 * p + c] for c in candidates])).astype(np.float64)
            nearest = np.array(candidates)[((shown[..., None, :] - colors) ** 2).sum(-1).argmin(-1)]
            version = np.where(per_pixel == p, slots, nearest)
            out += stretch_data(version).ljust(0x4000, b'\0')
        return out
    rows, columns = video.HEIGHT, video.WIDTH // 8
    bits = np.asarray(slots, dtype=np.uint8).reshape(rows, columns, 8)
    weights = np.array([128, 64, 32, 16, 8, 4, 2, 1], dtype=np.uint8)
    planes = [((bits >> plane & 1) * weights).sum(-1, dtype=np.uint16).astype(np.uint8) for plane in range(4)]
    return np.stack(planes, axis=-1).tobytes()


def stretch_states(commands, shutter=None):
    """The states $06 stretches and $07 closes, in order, from the commands of every way (plan()); with
    shutter False / True only those of $06 / $07."""
    return list(dict.fromkeys(c['stretch'] for way in commands for c in way
                              if 'stretch' in c and (shutter is None or c.get('shutter', False) == shutter)))


def grayed(ways):
    """The backgrounds that $01 turns gray at every load, before any text."""
    every = {}
    for way in ways:
        for k, token in enumerate(way.tokens):
            if token[0] == 'bg':
                gray = any(later == ('effect', EFFECT_GRAY) for later in _until_text(way.tokens, k + 1))
                every[token[1]] = every.get(token[1], True) and gray
    return {background for background, gray in every.items() if gray}


def _until_text(tokens, start):
    for token in tokens[start:]:
        if token[0] in ('glyph', 'name', 'wait', 'para', 'choice', 'bg'):
            return
        yield token


SHADOW = video.ring_tiles(np.full((8, 8), SLOT_SHADOW))[0, 0].tobytes()
SHADOW_CELL = 1                         # the cell of SHADOW in every pool (palette 0)


def iris(rom, opening):
    """The cells as the round iris of $0C (closing) or $0D (opening) passes their middles, taken back to
    the source's screen: cell | frame << 9 for every cell, in order (the cells it never passes, on
    IRIS_FRAMES)."""
    sys.path.insert(0, str(ROOT / 'converter/md'))
    import iris as source_iris
    radii = source_iris.OPEN_RADII if opening else source_iris.CLOSE_RADII
    windows = [source_iris.windows(rom, radius) for radius in radii]
    out = []
    for cell in range(CELLS):
        row, column = divmod(cell, video.WIDTH // 8)
        x = int((column * 8 + 4) * 256 / video.WIDTH)
        y = int((row * 8 + 4) * 224 / video.HEIGHT)
        shown = [left <= x <= right for left, right in (w[y] for w in windows)]
        frame = next((f for f, on in enumerate(shown) if on == opening), IRIS_FRAMES)
        out.append((frame, cell))
    return [cell | frame << 9 for frame, cell in sorted(out)]


def blades():
    """The source's two blades as the cells they pass: cell | frame << 9 for every cell, in order. Two
    opposite blades turn counterclockwise from BLADE_RAY at a steady speed for a half turn (measured on
    the source's screen: each of its pixels within a frame or so); a cell goes when they pass its middle,
    taken back to the source's 256x224 screen."""
    out = []
    for cell in range(CELLS):
        row, column = divmod(cell, video.WIDTH // 8)
        x = (column * 8 + 4) * 256 / video.WIDTH - 128
        y = (row * 8 + 4) * 224 / video.HEIGHT - 112
        turn = (np.degrees(np.arctan2(-y, x)) - BLADE_RAY) % 180
        out.append((min(int(turn / 180 * BLADE_FRAMES), BLADE_FRAMES - 1), cell))
    return [cell | frame << 9 for frame, cell in sorted(out)]


def scenes(tokens, animations, blocks, states=None):
    """Replay the background, figure and picture effect commands as the source does (and the Mega
    Drive's port_route): a load needs a free run of the 4 graphics blocks and does nothing when the
    figure is loaded already (the effects of RESET_PEOPLE_EFFECTS free them all before the next load or
    background); a figure loaded while the screen is black (also after $06 and $07) shows with the next
    background; an animated figure steps through its frames once. The curtains ($30) add the 9
    combinations of their cels (CURTAIN_LEFT x CURTAIN_RIGHT, in that order) as states of the
    background; the runtime steps through them. animations: {figure: [(frame, frames shown)]};
    blocks: {figure: blocks}. states: the states so far of other ways, extended (they share the records).

    Returns the states [(background, ((figure, frame), ...), curtain cels or None)] in order of first
    use, per 'bg', 'figure' and 'effect' token the states it shows ([(state, frames to stay before the
    next command)]; for the curtains the first of their 9 states) and the backgrounds shown in snow."""
    states, out, snowy = [] if states is None else states, [], set()
    slots, active, pending, black, background, snowing, curtains = [None] * 4, {}, [], False, None, False, False
    lens = None                         # the flashback's variant (EFFECT_LENS) for the pictures loaded
    reset = False                       # a picture effect asked to free every figure (RESET_PEOPLE_EFFECTS)
    tint, tints = None, {}              # for the next figure loaded; of the figures loaded

    def state(cels=None):
        key = (background, tuple(sorted(active.items())), cels)
        if key not in states:
            states.append(key)
        return states.index(key)

    def animate(figure):
        steps = []
        if figure in tints:
            active[TINT | figure] = tints[figure]
        for frame, frames in animations[figure]:
            active[figure] = frame
            steps.append((state(), frames if len(animations[figure]) > 1 else 0))
        return steps

    def take_reset():
        nonlocal reset, slots, active, pending
        if reset:
            reset, slots, pending = False, [None] * 4, []
            active = {k: v for k, v in active.items() if k > 0xFFFF and not k & TINT}
            tints.clear()

    for token in tokens:
        kind = token[0]
        if kind == 'bg':
            take_reset()
            background, active = token[1], {} if lens is None else {LENS: lens}
            if not pending:
                slots = [None] * 4
            for figure in pending:
                active[figure] = animations[figure][0][0]
                if figure in tints:
                    active[TINT | figure] = tints[figure]
            steps = [(state(), 0)]
            for figure in pending:
                if len(animations[figure]) > 1:
                    steps += animate(figure)
            pending, black, curtains = [], False, False
            if snowing:
                snowy.add(background)
            out.append(steps)
        elif kind == 'effect':
            steps = []
            reset |= token[1] in RESET_PEOPLE_EFFECTS
            if token[1] in (EFFECT_STRETCH, EFFECT_SHUTTER):
                black = True            # the screen is black after them: a figure loaded now shows with the next picture
            if token[1] == EFFECT_CURTAINS and background is not None:
                blank = (background, tuple(sorted(active.items())), (None, None))
                first = states.index(blank) if blank in states else len(states)
                for left in CURTAIN_LEFT:
                    for right in CURTAIN_RIGHT:
                        if state((left, right)) != first + CURTAIN_LEFT.index(left) * 3 + CURTAIN_RIGHT.index(right):
                            raise ValueError('The curtain states are not in order')
                steps, curtains = [(first, 0)], True
            elif token[1] in EFFECT_SNOW:
                snowing = True
                if background is not None and not black:
                    snowy.add(background)
            elif token[1] in EFFECT_LENS:
                lens = EFFECT_LENS[token[1]]
            elif token[1] == EFFECT_STOP:
                snowing = curtains = False
                lens = None
            elif token[1] == EFFECT_RED_NOISE:
                background, active = RED_NOISE, {f: animations[f][0][0] for f in pending}
                steps, pending, black, curtains = [(state(), 0)], [], False, False
            elif token[1] == EFFECT_BLOOD:
                background, active, pending, black, curtains = BLOOD, {}, [], False, False
                for stage, stay in enumerate(BLOOD_STAYS):
                    active[BLOOD_STAGE] = stage
                    steps.append((state(), stay))
            elif token[1] == EFFECT_COLLAPSE and background is not None and not black:
                for frame in COLLAPSE_STEPS:
                    active[COLLAPSE] = frame
                    steps.append((state(), COLLAPSE_STAY))
                active = {k: v for k, v in active.items() if k > 0xFFFF and k != COLLAPSE and not k & TINT}
                steps.append((state(), COLLAPSE_STAY))
            elif token[1] == EFFECT_END_GLYPH and background is not None and not black:
                for step, (_, stay) in enumerate(END_GLYPH_STEPS):
                    active[END_GLYPH] = step
                    steps.append((state(), stay))
            elif token[1] == EFFECT_DISSOLVE and END_GLYPH in active and not black:
                for step in range(DISSOLVE_STEPS - 1):
                    active[END_GLYPH] = len(END_GLYPH_STEPS) + step
                    steps.append((state(), DISSOLVE_STAY))
                del active[END_GLYPH]
                steps.append((state(), DISSOLVE_STAY))
            out.append(steps)
        elif kind == 'bg_out':
            black, slots = True, [None] * 4
        elif kind == 'tint':
            tint = token[1:]
        elif kind == 'figure':
            figure, load, steps = token[1], token[2], []
            if load and background is not None:
                take_reset()
            if load:
                if tint is not None:
                    tints[figure], tint = tint, None
                elif figure not in slots:
                    tints.pop(figure, None)
            if curtains:
                raise ValueError('Figures change while the curtains move')
            if background is None:
                pass
            elif load and figure not in slots:
                count = blocks[figure]
                start = next((s for s in range(5 - count) if all(v is None for v in slots[s:s + count])), None)
                if start is not None:
                    slots[start:start + count] = [figure] * count
                    if black:
                        if figure not in pending:
                            pending.append(figure)
                    else:
                        steps = animate(figure)
            elif not load:
                slots = [None if v == figure else v for v in slots]
                if figure in pending:
                    pending.remove(figure)
                if figure in active:
                    del active[figure]
                    active.pop(TINT | figure, None)
                    steps = [(state(), 0)]
            out.append(steps)
    return states, out, snowy


def plan(tokens, source, rom, states=None):
    """(states, per 'bg' / 'bg_out' / 'figure' token: dict(steps, maximum, load) / dict(maximum) / dict(steps))."""
    timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    found = resources(source)
    sets = figure_sets(source)
    figures = {t[1] for t in tokens if t[0] == 'figure'}
    animations = {f: [(a['frame_id'], a['duration_frames']) for a in sets[f]['animation']] for f in figures}
    states, steps, snowy = scenes(tokens, animations, {f: allocation_blocks(rom, f) for f in figures}, states)
    steps = iter(steps)
    out, current, shown = [], None, None
    for token in tokens:
        if token[0] == 'bg':
            current = token[1]
            load = timing['commands'].get(token[4], timing['backgrounds'].get(str(current), 14))
            out.append(dict(steps=next(steps), maximum=largest(current, rom, found), load=load))
        elif token[0] == 'bg_out':
            # After a fade-in the source's palette is one level below its largest component.
            maximum = largest(current, rom, found) - 1 if current is not None else 0
            out.append(dict(maximum=max(maximum, 0)))
        elif token[0] in ('figure', 'effect'):
            command = dict(steps=next(steps))
            if token[0] == 'effect' and token[1] == EFFECT_RED_NOISE:
                current = RED_NOISE
                command.update(maximum=largest(current, rom, found), load=0)
            elif token[0] == 'effect' and token[1] == EFFECT_BLOOD:
                current = BLOOD
                command.update(maximum=largest(current, rom, found), load=0)
            elif token[0] == 'effect' and token[1] in (EFFECT_STRETCH, EFFECT_SHUTTER) and shown is not None:
                command.update(stretch=shown, shutter=token[1] == EFFECT_SHUTTER)
            out.append(command)
        if out and out[-1].get('steps') and token[0] in ('bg', 'figure', 'effect'):
            shown = out[-1]['steps'][-1][0]
    return states, out, snowy


def largest(background, rom, found):
    """fade_maximum of a background, also of the effects' pictures."""
    if background == RED_NOISE:
        return max(map(max, noise_texture.colours(rom)))
    if background == BLOOD:
        return 31                       # the glyph on it is white
    return fade_maximum(rom, found[background])


def plans(ways, source, rom):
    """plan() of every way (route_text.ways) with one list of states, the route's first: (states, the
    commands of each way, the backgrounds shown in snow on any)."""
    states, out, snowy = [], [], set()
    for way in ways:
        _, steps, snow = plan(way.tokens, source, rom, states)
        out.append(steps)
        snowy |= snow
    return states, out, snowy


def direct_states(ways, shown):
    """Maps read in place by show() or blades_frame(), even on just one way. As in gg_text.program,
    only the first step of a load is a PICTURE, followed by SHOW of that same step too if it stays."""
    direct = set()
    for way, commands in zip(ways, shown, strict=True):
        opening = False
        tokens = (t for t in way.tokens if t[0] in ('bg', 'bg_out', 'figure', 'effect'))
        for token, command in zip(tokens, commands, strict=True):
            if token[0] == 'effect' and token[1] in (EFFECT_BLADES_OPEN, EFFECT_IRIS_OPEN):
                opening = True
            steps = command.get('steps', ())
            if not steps:
                continue
            first, stay = steps[0]
            if token[0] == 'effect' and token[1] == EFFECT_CURTAINS:
                direct.update(range(first, first + len(CURTAIN_LEFT) * len(CURTAIN_RIGHT)))
            if 'load' in command:
                if not opening and not stay:
                    steps = steps[1:]
                opening = False
            direct.update(index for index, _ in steps)
    return direct


def commands(tokens, source, rom):
    return plan(tokens, source, rom)[1]


FIVE_OF_8BIT = np.zeros(256, dtype=np.int64)
FIVE_OF_8BIT[video.sfc_8bit(np.arange(32))] = np.arange(32)


def lens_overlay(source, rom, variant):
    """The 5-bit components the flashback lens `variant` subtracts from each pixel (224, 256, 3)."""
    if str(source / 'tools') not in sys.path:
        sys.path.insert(0, str(source / 'tools'))
    import picture_effect_0b
    return picture_effect_0b.overlay(rom, variant)


def lensed(state):
    """Whether a state has the flashback lens."""
    return any(figure == LENS for figure, _ in state[1])


def curtain_effect(source):
    """The decoder's picture effect $30 module (tools/picture_effect_30.py of the prepared source)."""
    if str(source / 'tools') not in sys.path:
        sys.path.insert(0, str(source / 'tools'))
    import picture_effect_30
    return picture_effect_30


def collapse_rows(n):
    """The figures' row every source line shows in frame n of $4E (224 and more: none), as the source's
    $03:A82B builds the line table: the rows go into the lines from 2n to min(223 + n/2, 255), its error term
    (223 minus the band, from half of it) taking a row more whenever it passes the band."""
    top, bottom = 2 * n, min(0xDF + n // 2, 0xFF)
    rows = [y + 0xE0 for y in range(224)]
    if bottom < top:
        raise ValueError('The collapse\'s band turned over')
    band = bottom - top
    gain, scroll, error = 0xDF - band, -top, (0xDF - band) // 2
    for y in range(top, min(bottom, 224)):
        if y > top:
            error += gain
            scroll += error // band
            error %= band
        rows[y] = y + scroll
    return rows


def blood(stage):
    """$0E's screen at a stage (224, 256, 3), 5-bit."""
    last = len(BLOOD_STAYS) - 1
    five = np.zeros((224, 256, 3), dtype=np.int64)
    if stage == last:
        five[:] = BLOOD_RED
        return five
    if stage == last - 1:
        five[:] = BLOOD_FULL
        return five
    grown = stage / (last - 2)          # 0..1 over the stages of the band and the drips
    x = (np.arange(256) + .5) / 256
    band = min(grown / .55, 1) * (78 + 8 * np.sin(2 * np.pi * 3.3 * x) + 5 * np.sin(2 * np.pi * 8.1 * x + 1))
    drips = np.zeros(256)
    for middle, half, length in BLOOD_DRIPS:
        shape = np.clip(1 - (abs(x - middle) / half) ** 3, 0, 1)
        drips = np.maximum(drips, shape * length * max(grown - .45, 0) / .55 * 170)
    rows = np.arange(224)[:, None]
    five[rows < band + drips] = BLOOD_DARK
    five[rows < band * .55] = BLOOD_BAND
    return five


def dissolve_masks():
    """$03:8602: the bits to keep at each step, one byte per row of an 8x8 tile. Apply in order to
    the ink left by the preceding steps. As in the MD's end_glyph_tables.dissolve_lines, the sequence
    is the one for writing the glyph with the rows shifted up by one."""
    s, masks = 0, []
    for _ in range(DISSOLVE_STEPS):
        rows = [255] * 8
        for _ in range(64 // DISSOLVE_STEPS):
            s = (13 * s + 5) & 63
            rows[((s >> 3) - 1) & 7] &= ~(1 << (s & 7))
        masks.append(rows)
    return masks


def end_glyph(rom, step):
    """(32, 32) whether a dot of the end's glyph shows at a step."""
    data = np.frombuffer(rom[END_GLYPH_DATA:END_GLYPH_DATA + 256], np.uint8).reshape(4, 4, 8, 2)
    dots = np.unpackbits(data.max(axis=3)[..., None], axis=3).transpose(0, 2, 1, 3).reshape(32, 32).astype(bool)
    if step >= len(END_GLYPH_STEPS):
        masks = dissolve_masks()[:step - len(END_GLYPH_STEPS) + 1]
        rows = np.bitwise_and.reduce(np.asarray(masks, np.uint8))
        return dots & np.tile(np.unpackbits(rows).reshape(8, 8).astype(bool), (4, 4))
    return dots & (np.random.default_rng(EFFECT_END_GLYPH).random((32, 32)) < END_GLYPH_STEPS[step][0])


def noise_indices(source, sets, figures, rom):
    """Source colour numbers, with the figures in black (0)."""
    from PIL import Image
    numbers = noise_texture.screen(rom, noise_texture.walk())
    for figure, frame in figures:
        if figure & TINT:
            continue
        entry = next(f for f in sets[figure]['frames'] if f['frame_id'] == frame)
        numbers[np.asarray(Image.open(source / entry['output']).convert('RGBA'))[:224, :, 3] > 0] = 0
    return numbers


def fit_noise(numbers, colors):
    """Keep the trails' phases: neither average pixels nor merge equal RGBs at phase zero."""
    from PIL import Image
    places = np.rint(np.linspace(1, NOISE_SLOTS, noise_texture.TRAIL_COLOURS)).astype(int)
    lookup = np.array([SLOT_SHADOW, 0, *places], dtype=np.uint8)
    slots = lookup[np.asarray(Image.fromarray(numbers).resize((video.WIDTH, video.HEIGHT), Image.NEAREST))]
    levels = np.zeros((32, 3), dtype=int)
    levels[0] = colors[0]
    levels[1:SLOT_SELECTED] = np.asarray(colors)[1 + NOISE_OFFSETS]
    for s, rgb in TEXT_COLORS.items():
        levels[s] = levels[16 + s] = rgb
    return (video.color_word(video.quantize(levels)).tolist(), levels, slots,
            np.zeros((video.HEIGHT // 8, video.WIDTH // 8), dtype=np.uint8))


def render(source, found, sets, state, rom=None):
    """A state at the source's size: the background with its figures subtracted and the curtain
    overlay ($30, with the snow fixed on the sill and the bed) over it, 8-bit RGB (224, 256, 3)."""
    from PIL import Image
    background, figures, cels = state
    marks = dict(figures)
    if background == BLOOD or END_GLYPH in marks:
        if background == BLOOD:
            five = blood(marks.get(BLOOD_STAGE, len(BLOOD_STAYS) - 1))
        else:
            rest = tuple(f for f in figures if f[0] != END_GLYPH)
            five = FIVE_OF_8BIT[np.asarray(render(source, found, sets, (background, rest, cels), rom))]
        if END_GLYPH in marks:
            x, y = END_GLYPH_AT
            five[y:y + 32, x:x + 32][end_glyph(rom, marks[END_GLYPH])] = (31, 31, 31)
        return Image.fromarray(video.sfc_8bit(five).astype(np.uint8))
    if background == RED_NOISE:
        five = np.array([(0, 0, 0), *noise_texture.colours(rom)])[noise_indices(source, sets, figures, rom)]
        return Image.fromarray(video.sfc_8bit(five).astype(np.uint8))
    five = FIVE_OF_8BIT[np.asarray(source_image(source, found[background]).convert('RGB'))[:224]]
    covered = np.zeros(five.shape[:2], dtype=bool)
    for figure, frame in figures:
        if figure & TINT or figure > 0xFFFF:
            continue                    # the color of the figure it names; a mark (the lens: below)
        entry = next(f for f in sets[figure]['frames'] if f['frame_id'] == frame)
        mask = np.asarray(Image.open(source / entry['output']).convert('RGBA'))[:224, :, 3] > 0
        if COLLAPSE in marks:
            rows = collapse_rows(marks[COLLAPSE])
            mask = np.array([mask[r] if r < 224 else np.zeros(256, dtype=bool) for r in rows])
        color = sets[figure]['silhouette_color_bgr15']
        if TINT | figure in marks:      # the components $103C-$103E gave, over its own (route_text 'tint')
            value, given = marks[TINT | figure]
            color = color & ~given | value
        new = mask & ~covered               # overlapping figures: the first one's color
        five[new] = np.maximum(five[new] - [color & 31, color >> 5 & 31, color >> 10 & 31], 0)
        covered |= mask
    if LENS in marks:
        five[~covered] = np.maximum(five[~covered] - lens_overlay(source, rom, marks[LENS])[~covered], 0)
    rgb = video.sfc_8bit(five).astype(np.uint8)
    if cels is not None:
        effect = curtain_effect(source)
        data = effect.load(rom)
        rgb = effect.composite(rgb, data, cels[0], cels[1], effect.fixed_sprites(data, rom))
    return Image.fromarray(rgb)


SLOT_SNOW = 12                  # palette slot of the falling snow (sprites use palette 1) in snowy backgrounds
SNOW_COLOR = (24, 24, 26)       # 5-bit


def fit(images, maximum, reference=0, snow=False, more=(), single=False, dark=()):
    """The states of one background, reduced (144, 160, 3): (CRAM words (32), fade levels (32, 3),
    [(slots (144, 160), cell palettes (18, 20))]). Cells a state shows as images[reference] does keep
    its tiles, so that they are shared. snow: keep SLOT_SNOW for the snow's color. more: states after
    the images that only use their palettes (those of the other ways, so that they leave the route's
    pictures as they are). single: one palette (a picture $06 stretches). dark: indices of states (in
    images then more) whose pixels take the text's shadow (black) where it is closer than their color."""
    reserved = text_cram()
    if snow:
        reserved[SLOT_SNOW] = tuple(int(v) for v in video.quantize(np.array(SNOW_COLOR)))
    words, fitted = picture.fit(images, reserved=reserved, smoothness=2.0, single=single)
    if len(more):
        fitted = fitted + picture.fit(more, reserved=reserved, smoothness=2.0, words=words, single=single)[1]
        images = [*images, *more]
    cram = words[0] + words[1]
    levels = np.array([[gg_profile.FIVE_BIT[w >> shift & 15] for shift in (0, 4, 8)] for w in cram])
    base_slots, base_palette = fitted[reference]
    base = picture.cells(images[reference])
    shared = []
    for image, (slots, palette) in zip(images, fitted):
        same = (picture.cells(image) == base).all(axis=(1, 2)).reshape(palette.shape)
        pixels = np.repeat(np.repeat(same, 8, 0), 8, 1)
        shared.append((np.where(pixels, base_slots, slots), np.where(same, base_palette, palette)))
    for index in dark:
        slots, palette = shared[index]
        image = np.asarray(images[index], dtype=np.float64)
        error = ((image - picture.render(words, slots, palette)) ** 2).sum(-1)
        shared[index] = (np.where((image ** 2).sum(-1) < error, SLOT_SHADOW, slots), palette)
    return cram, np.minimum(levels, maximum), shared


def pack(fitted, backgrounds=None):
    """[(colors, shared tiles, cells)] and the tiles of fitted pictures [(cram, levels, slots, palette)]. backgrounds: the
    pictures' backgrounds: those of one share a pool (the runtime compares cell indices between a
    background's states only, gg_text SHOW). A pool takes backgrounds while the 15-bit index holds
    their tiles; the next starts a bank, which the records of its pictures name (POOL)."""
    backgrounds = [0] * len(fitted) if backgrounds is None else backgrounds
    pools, where = [{video.BLANK: 0, SHADOW: SHADOW_CELL}], {}
    for background in dict.fromkeys(backgrounds):
        members = [k for k, b in enumerate(backgrounds) if b == background]
        tiles = {}
        for k in members:
            ring = video.ring_tiles(fitted[k][2])
            tiles[k] = [ring[row, column].tobytes() for row in range(video.HEIGHT // 8)
                        for column in range(video.WIDTH // 8)]
        new = dict.fromkeys(t for k in members for t in tiles[k])
        if len(pools[-1]) + sum(1 for t in new if t not in pools[-1]) > POOL_TILES:
            pools.append({video.BLANK: 0, SHADOW: SHADOW_CELL})
            if len(pools[-1]) + sum(1 for t in new if t not in pools[-1]) > POOL_TILES:
                raise ValueError(f'The picture tiles of background {background} exceed the 15-bit cell index')
        pool = pools[-1]
        for k in members:
            where[k] = len(pools) - 1, [pool.setdefault(t, len(pool)) for t in tiles[k]]
    data, banks = bytearray(), []
    for pool in pools:
        data += bytes(-len(data) % BANK)
        banks.append(len(data) // BANK)
        data += b''.join(pool)
    records = []
    for k, (cram, levels, slots, palette) in enumerate(fitted):
        number, indices = where[k]
        colors = struct.pack('<32H', *cram) + bytes(int(v) for v in levels.reshape(-1))
        colors += bytes((banks[number], int(backgrounds[k] == RED_NOISE)))
        cells = [index | int(high) << 15 for index, high in zip(indices, palette.reshape(-1))]
        # The value the most cells share, for the runtime to put in one VRAM tile and point their name
        # table entries at, instead of writing the same 32 bytes into each cell's own tile (2026-12-13,
        # the user: the red ending filled the screen a pattern at a time). A flat screen is one tile and
        # 360 entries; a picture with a wide band saves that band's cells.
        shared = [value for value, count in collections.Counter(cells).most_common(SHARED_TILES)
                  if count >= SHARED_LEAST]
        shared += [0xFFFF] * (SHARED_TILES - len(shared))
        records.append((colors, struct.pack(f'<{SHARED_TILES}H', *shared), cells))
    return records, bytes(data), sum(len(pool) for pool in pools)


def cell_runs(cells):
    """draw.s unpack_cells: 1..127 literal words, $80..BF repeat, $C0..FF count up (2..65 words),
    0 ends. Count the full word, including the palette bit."""
    out = bytearray()
    start = i = 0
    while i < len(cells):
        step = cells[i + 1] - cells[i] if i + 1 < len(cells) else None
        if step not in (0, 1):
            i += 1
            if i - start < 127 and i < len(cells):
                continue
        if i > start:
            out.append(i - start)
            out += struct.pack(f'<{i - start}H', *cells[start:i])
        if step in (0, 1):
            end = i + 2
            while end < min(i + 65, len(cells)) and cells[end] - cells[end - 1] == step:
                end += 1
            out += struct.pack('<BH', 0x80 | step << 6 | (end - i - 2), cells[i])
            i = end
        start = i
    out.append(0)
    return bytes(out)


def compact(records, direct):
    """Put the directory first, then unique maps and palettes, largest first. No read crosses a bank."""
    size = ENTRY.size * len(records)
    if size > BANK:
        raise ValueError('The scene directory does not fit a bank')
    entries, blocks = [], {}
    for index, (colors, shared, cells) in enumerate(records):
        raw = struct.pack(f'<{CELLS}H', *cells)
        encoded = raw if index in direct else cell_runs(cells)
        runs = len(encoded) < len(raw)
        mapping = shared + (encoded if runs else raw)
        blocks[mapping] = blocks[colors] = None
        entries.append((mapping, runs, colors))
    banks = [bytearray(size)]
    for block in sorted(blocks, key=len, reverse=True):
        number = next((k for k, b in enumerate(banks) if len(b) + len(block) <= BANK), len(banks))
        if number == len(banks):
            banks.append(bytearray())
        blocks[block] = BANK + len(banks[number]), number
        banks[number] += block
    for k, (mapping, runs, colors) in enumerate(entries):
        ENTRY.pack_into(banks[0], k * ENTRY.size, *blocks[mapping], runs, *blocks[colors])
    data = b''.join(b.ljust(BANK, b'\0') for b in banks[:-1]) + banks[-1]
    return data, dict(palettes=len({colors for _, _, colors in entries}), run_maps=sum(runs for _, runs, _ in entries))


def expected(cram, slots, palette):
    """The picture as the Game Gear shows it with a CRAM (32 words): (144, 160, 3) 8-bit RGB."""
    return picture.render([list(cram[:16]), list(cram[16:])], slots, palette)


def lowered(image, y, rows):
    """A source screen (PIL, 256x224) whose pages the source writes below the picture from its line y:
    its part above y reduced to the Game Gear screen's top `rows` (the text starts below them, gg_text.tops)
    with the usual proportions, centered, the rest black; (144, 160, 3) as picture.shrink()."""
    from PIL import Image
    scale = rows / (y * picture.HEIGHT / 224)
    width = round(picture.WIDTH * scale)
    screen = Image.new('RGB', (picture.WIDTH, picture.HEIGHT))
    screen.paste(image.convert('RGB').crop((0, 0, 256, y)).resize((width, rows), Image.BOX),
                 ((picture.WIDTH - width) // 2, 0))
    return np.asarray(screen, dtype=np.float64)


def ending_slots(slots, rom, step, layout=None):
    """Keep the white end mark out of the background's palette fit. Some backgrounds have
    no light colors at all; use the text slot shared by both palettes for the surviving dots."""
    from PIL import Image
    mask = Image.new('L', (256, 224))
    mask.paste(Image.fromarray(end_glyph(rom, step).astype(np.uint8) * 255), END_GLYPH_AT)
    ink = lowered(mask, layout['y'], layout['rows']) if layout else picture.shrink(mask)
    return np.where(ink[:, :, 0] >= 128, SLOT_TEXT, slots)


def build(source, output, rom, tokens=None, jobs=None, low=None):
    """low: {background: dict(y, rows)} of the pictures whose pages start lower (gg_text's 'lowered')."""
    ways = route_text.load_ways(source, ROOT) if tokens is None else [route_text.Way(tokens)]
    found = resources(source)
    sets = figure_sets(source)
    states, shown, snowy = plans(ways, source, rom)
    direct = direct_states(ways, shown)
    route_states = len(plan(ways[0].tokens, source, rom)[0])
    stretched = stretch_states(shown)
    single, gray = {states[k][0] for k in stretch_states(shown, False)}, grayed(ways)
    fitted = [None] * len(states)
    with ProcessPoolExecutor(jobs or os.cpu_count()) as executor:
        waiting = []
        for background in dict.fromkeys(b for b, _, _ in states):
            members = [k for k, (b, _, _) in enumerate(states) if b == background]
            if background == RED_NOISE:
                for k in members:
                    fitted[k] = fit_noise(noise_indices(source, sets, states[k][1], rom), noise_texture.colours(rom))
                continue
            # A background of the route has the route's states' palettes; its states on other ways and its
            # states in the lens keep to them.
            first = [k for k in members if k < route_states and not lensed(states[k])]
            if first:
                members = first + [k for k in members if k not in first]
            own = len(first) or sum(1 for k in members if k < route_states) or len(members)
            # The cells the figures leave alone keep the tiles of the background alone (or of its first state).
            reference = next((i for i, k in enumerate(members[:own]) if not states[k][1] and states[k][2] is None), 0)
            images = []
            layout = (low or {}).get(background)
            for k in members:
                b, figures, cels = states[k]
                scene = (b, tuple(f for f in figures if f[0] != END_GLYPH), cels)
                image = render(source, found, sets, scene, rom)
                images.append(lowered(image, layout['y'], layout['rows']) if layout else picture.shrink(image))
            if background in single and background in gray:
                # Turned by $01 at once: its one palette from the picture in the source's tones, as the runtime
                # turns the palette (text.c's gray, luma_tone.image).
                images = [luma_tone.image(i, rom) for i in images]
            waiting.append((members, executor.submit(fit, images[:own], largest(background, rom, found),
                                                     reference, background in snowy, images[own:],
                                                     background in single,
                                                     [i for i, k in enumerate(members) if lensed(states[k])])))
        for members, future in waiting:
            cram, levels, shown = future.result()
            for k, (slots, palette) in zip(members, shown):
                b, figures, _ = states[k]
                step = dict(figures).get(END_GLYPH)
                if step is not None:
                    slots = ending_slots(slots, rom, step, (low or {}).get(b))
                fitted[k] = (cram, levels, slots, palette)
    records, tiles, count = pack(fitted, [b for b, _, _ in states])
    data, stats = compact(records, direct)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'scene.bin').write_bytes(data)
    (output / 'tiles.bin').write_bytes(tiles)
    # Every stretched picture's lines, the version for cells of palette 0 then of palette 1, each from a bank.
    (output / 'stretch.bin').write_bytes(b''.join(stretch_data(fitted[k][2], fitted[k][3], fitted[k][0])
                                                  for k in stretched))
    (output / 'wave.bin').write_bytes(wave_data(rom))
    # The round iris's orders (iris()), closing then opening: a word a cell.
    orders = [iris(rom, False), iris(rom, True)]
    (output / 'iris.bin').write_bytes(b''.join(v.to_bytes(2, 'little') for order in orders for v in order))
    np.savez_compressed(output / 'pictures.npz', **{f'slots_{k}': f[2] for k, f in enumerate(fitted)},
                        **{f'palette_{k}': f[3] for k, f in enumerate(fitted)},
                        **{f'cram_{k}': np.array(f[0]) for k, f in enumerate(fitted)})
    script = curtain_effect(source).load(rom)['script'] if any(c for _, _, c in states) else []
    report = dict(format='kamaitachi-gg-scene', version=5, curtain_script=[list(p) for p in script],
                  noise_colors=noise_texture.colours(rom),
                  states=[[b, [list(f) for f in figs], list(cels) if cels else None] for b, figs, cels in states],
                  snowy=sorted(snowy), backgrounds=len({b for b, _, _ in states}), tiles=count, tile_bytes=len(tiles),
                  scene_bytes=len(data), **stats, stretched=stretched)
    (output / 'scene.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def defines(report):
    """layout.h values for text.c."""
    if report['version'] != 5:
        raise ValueError('Rebuild the Game Gear scenes with the map directory')
    timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    colors = text_cram()
    words = [int(video.color_word(colors[s])) for s in (SLOT_SELECTED, SLOT_SHADOW, SLOT_TEXT)]
    text = ','.join(f'{w & 0xFF},{w >> 8}' for w in words)
    columns = video.WIDTH // 8
    rows = '{' + ','.join(str(cell // columns) for cell in range(CELLS)) + '}'
    # Name table entries of the window: 32 a row from $3800, the window at row 3, column 6.
    names = '{' + ','.join(str(0x3800 + ((3 + cell // columns) * 32 + 6 + cell % columns) * 2) for cell in range(CELLS)) + '}'
    stretch = dict(SCENE_STRETCH_SOURCE='{' + ','.join(map(str, SOURCE_OF)) + '}',
                   SCENE_STRETCH_DISPLAY='{' + ','.join(map(str, DISPLAY_OF)) + '}',
                   SCENE_STRETCH_FIRST=STRETCH_FIRST, SCENE_STRETCH_STEP=STRETCH_STEP,
                   SCENE_STRETCH_TABLES=len(stretch_boundaries()), SCENE_STRETCH_LEAD=STRETCH_LEAD,
                   SCENE_STRETCH_END=STRETCH_END)
    return dict(**stretch, SCENE_POOL=POOL, SCENE_SHARED_TILES=SHARED_TILES, SCENE_CELL_ROWS=rows,
                SCENE_NT_ADDRESSES=names, SCENE_SHADOW_CELL=SHADOW_CELL,
                DISSOLVE_STEPS=DISSOLVE_STEPS, DISSOLVE_STAY=DISSOLVE_STAY,
                DISSOLVE_MASKS='{' + ','.join('{' + ','.join(map(str, m)) + '}' for m in dissolve_masks()) + '}',
                NOISE_FLAG=NOISE_FLAG, NOISE_BRIGHTEN=noise_texture.BRIGHTEN,
                NOISE_SLOTS=NOISE_SLOTS, NOISE_RAMP=noise_texture.TRAIL_COLOURS,
                NOISE_OFFSETS='{' + ','.join(map(str, NOISE_OFFSETS)) + '}',
                NOISE_COLORS='{' + ','.join('{%d,%d,%d}' % tuple(c) for c in report['noise_colors']) + '}',
                SCENE_BLADES='{' + ','.join(map(str, blades())) + '}', SCENE_BLADE_CLOSE_LEAD=BLADE_LEADS[0],
                SCENE_IRIS_LEAD=IRIS_LEAD, SCENE_WAVE_TABLES=len(WAVE_AMPLITUDES),
                SCENE_SHUTTER_FIRST=SHUTTER_FIRST, SCENE_SHUTTER_TABLES=SHUTTER_FIRST - SHUTTER_LAST + 1,
                SCENE_SHUTTER_END=SHUTTER_END,
                SCENE_BLADE_OPEN_LEAD=BLADE_LEADS[1],
                SCENE_FADE_OUT_DELAY=timing['fade_out_frames'],
                SCENE_SNOW_SLOT=16 + SLOT_SNOW,
                SCENE_NEAREST='{' + ','.join(str(int(v)) for v in video.NEAREST) + '}', SCENE_TEXT_CRAM='{' + text + '}',
                SCENE_TEXT_LEVELS='{' + ','.join(str(v) for s in (SLOT_SELECTED, SLOT_SHADOW, SLOT_TEXT)
                                                 for v in TEXT_COLORS[s]) + '}',
                # The curtains' script ($03:D575): frames to wait - 1, cel (0/1 left, 3/4 right).
                SCENE_CURTAIN_STEPS=max(1, len(report['curtain_script'])),
                SCENE_CURTAIN_SCRIPT='{' + ','.join(str(v) for pair in report['curtain_script'] or [[0, 0]]
                                                    for v in pair) + '}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, (args.source / 'original.smc').read_bytes()), indent=2))
