#!/usr/bin/env python3
"""The route's text for the Game Gear: font, text program and a model of its layout.

The runtime (targets/gg/engine/src/text.c) lays the text out itself, so that
names of other lengths wrap correctly later. layout() is the same algorithm in
Python: the converter uses it for the report and the checks compare the screen
at every button wait with it (docs/gg.md).

Layout (decided 2026-11-21): the source glyphs at full size, the source advance
(width + 2), 8 lines 18 pixels apart. Wrapping follows the source's states
($00:A0E7-$A271, as in the Mega Drive version): normal; at the right edge, where
closing punctuation hangs, an opening bracket waits for the next glyph, and
other glyphs wrap when they would cross the hard edge. Pages break only at the
source's waits: after a wait, when the text up to the next wait does not fit in
the lines left, the screen is cleared first. Only text that does not fit a whole
screen between two waits gets a wait of its own when it reaches the bottom, unless the
source held it for a sound ($1046) since the last glyph: it then starts the next screen
by itself (the cuckoo clock's counting, 2026-11-22 at the user's direction), as a wait
would let the sound run on without the text.

A button wait shows the source's blinking cursor: when the screen is cleared next,
the page glyph right after the last glyph (on the next line after hanging
punctuation); otherwise the arrow at the pen (at the label's column when a choice
follows; after the last glyph when the pen is below the last line). Choices (decided 2026-11-22) show every alternative as
the source does, the label at LABEL_X and the text from OPTION_X. When the alternatives do not
fit one screen (8 lines; 5 of the route's 22 choices), the one under the cursor is shown in full
and every other on one line, cut with an ellipsis (revised 2026-11-22 at the user's direction).
A choice that does not fit below the text before it starts a new screen at the wait before it,
so no wait is added. The cursor (the arrow left of the label, the alternative in the selected
color) starts on the first alternative, as the source's, and moves with up and down, opening the cut
alternatives as it reaches them; only the fixed route's and those with a branch go on.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import profile_source  # noqa: E402
import route_text  # noqa: E402
import gg_credits  # noqa: E402
import gg_music  # noqa: E402
import gg_roll  # noqa: E402
import gg_route  # noqa: E402
import gg_names  # noqa: E402
import gg_scene  # noqa: E402
import gg_sfx  # noqa: E402
import gg_snow  # noqa: E402
import snow_wind  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
X0, Y0, PITCH, LINES = 4, 1, 18, 8
HARD = 148                      # a glyph ending at or past this column wraps (in the right-edge state)
SOFT = HARD - 17                # a glyph ending at or past this column starts the right-edge state
HANG = HARD + 2                 # pen after hanging punctuation: the next glyph wraps
GLYPH_ROWS = 14                 # rows 2-15 of the 16-row source box
WIDTH, HEIGHT = 160, 144
# Layout classes (DBR=$01 table $BBB3): 1 opening bracket, 0 closing punctuation, 2 other.
SOURCE_OPEN = {0x6EB, 0x6DB, 0x6ED, 0x6EF}
SOURCE_CLOSE = {0x6E0, 0x6DF, 0x6EC, 0x6DC, 0x6EE, 0x6F0}

# Text program bytes.
END, LF, PARA, WAIT, CLEAR, SYNC, NAME, NEXT_BANK, PICTURE, FADE_OUT, SHOW, FLASH, GRAY, DARKEN, CURTAINS, SNOW, \
    STILL, CHOICE, OPTION, CHOOSE, MUSIC, MUSIC_FADE, SOUND, SOUND_STOP, SOUND_WAIT, CREDITS, CULPRIT, HELD, \
    BRANCH, DELAY, LINE, BLADES, JUMP, TOP, STRETCH, INPUT_DELAY, MORPH, WAVE, SOUND_SWITCH, MUSIC_SECTION, \
    ROLL_AT, SAVE, ANSWER, WORKING, GATE, DISSOLVE = range(46)
SELECTED_BITS = 3               # of a CHOICE's second byte; the alternatives with a branch above them
LINE_PAUSE = 100                # frames before a LINE's page clears by itself (text.c)
SOUND_HOLD = 0x1046             # the source's wait for a sound effect's end or next marker
# The source's cursor glyphs at a button wait ($00:ADC0 draws them; they blink every 15 frames).
CURSOR_ARROW, CURSOR_PAGE = 0x6F4, 0x6E4
# Choices: the cursor, the A-E label and the text of every alternative (the source: 7, 16 and 32 with
# the text at 13). The source leaves 30 frames between alternatives.
CURSOR_X, LABEL_X, OPTION_X = 0, 8, 20
ELLIPSIS = 0x6EA                # … ends an alternative cut to one line
# Picture effects ($103A) the runtime shows: the camera flash ($11), the luma transform ($01) and the
# effects that end black, as a fade of the whole screen over the frames the source's effect runs
# (decoder docs/scenario_presentation_runtime_v000.md): the fast and slow brightness fades ($22, $45),
# and the vertical stretch ($06) and the shutter of lines from the bottom ($07) when no picture is shown
# (with one: STRETCH, gg_scene.EFFECT_STRETCH / EFFECT_SHUTTER). The blades ($1E closes, $14 opens the
# next picture) and the round iris ($0C, $0D) as BLADES, $1D's red noise, $0E's blood and $4B's end
# glyph: gg_scene.
EFFECT_DARKEN = {0x22: 46, 0x45: 121, 0x06: 151, 0x07: 358}
SHUTTER = 0x80                  # STRETCH n | SHUTTER: the shutter's table, not the stretch's
BLADES_OPEN, BLADES_IRIS = 1, 2                 # BLADES' argument: the next picture opens; the iris's order
EFFECT_FLASH, EFFECT_GRAY = 0x11, 0x01
# The curtains ($30: the runtime steps through the 9 states of their cels from the first), the snow
# ($08 at the pension, $09 in the forest) and the end of both ($00; after the curtains the source
# blanks the picture).
EFFECT_CURTAINS, EFFECT_SNOW, EFFECT_STOP = 0x30, (0x08, 0x09), 0x00
# $103F n: the pictures loaded after it fade in to step n of 31 of their colors (the source's morph from
# black, route_text 'morph'). The story starts at MORPH_FULL, which the pictures' colors are: only steps
# below it change them (as the Mega Drive's PORT_MORPH).
MORPH_FULL = 30
GLYPH = 0x80                    # $80-$86: 0x80 | index >> 8, index & 0xFF
SHORT_GLYPH = 0x87              # $87-$FF: SHORT_GLYPH + index, no second byte
SHORT_COUNT = 256 - SHORT_GLYPH
RECORD = 32                     # bytes per glyph in the font banks: width | class << 6, 0, 14 rows of 2 bytes
TEXT_KINDS = ('glyph', 'name', 'lf', 'para', 'wait', 'clear', 'choice')
BANK = 0x4000


def bdf(path):
    """{code: (width, 16 rows of 16 bits)} from the source font."""
    glyphs, code, width, rows = {}, None, None, None
    for line in path.read_text().splitlines():
        if line.startswith('ENCODING '):
            code = int(line.split()[1])
        elif line.startswith('DWIDTH '):
            width = int(line.split()[1])
        elif line == 'BITMAP':
            rows = []
        elif line == 'ENDCHAR':
            glyphs[code] = (width, rows)
            rows = None
        elif rows is not None:
            rows.append(int(line, 16))
    glyphs.setdefault(0, (8, [0] * 16))     # code 0 is the space (8 pixels, as in the MD font)
    return glyphs


def codes(tokens, names):
    """Every glyph the text uses: the route's, the names', the choices' and the cursors."""
    used = {CURSOR_ARROW, CURSOR_PAGE, ELLIPSIS} | {c for n in names for c in n}
    for token in tokens:
        if token[0] == 'glyph':
            used.add(token[1])
        elif token[0] == 'choice':
            for label, body in token[2]:
                used |= {label} | {t[1] for t in body if t[0] == 'glyph'}
    return used


def glyph_counts(ways, shares):
    """Count only glyph ops that reach the ROM: no repeated prefixes or shared tails, and no OPTION
    labels (a word even for a frequent glyph), cursors or glyphs filled in by NAME."""
    counts = Counter()
    for way, share in zip(ways, shares):
        for token in way.tokens[way.start:share[2] if share else None]:
            if token[0] == 'glyph':
                counts[token[1]] += 1
            elif token[0] == 'choice':
                counts.update(t[1] for _, body in token[2] for t in body if t[0] == 'glyph')
    return counts


def layout_class(code):
    return 1 if code in SOURCE_OPEN else 0 if code in SOURCE_CLOSE else 2


class Font:
    def __init__(self, glyphs, codes):
        self.codes = list(codes)
        self.order(Counter())
        self.width, self.rows = {}, {}
        for c in self.codes:
            width, rows = glyphs[c]
            if any(rows[:2]) or any(r & 1 for r in rows):
                raise ValueError(f'Glyph {c:#x} leaves the 14-row box or its shadow column')
            self.width[c], self.rows[c] = width, rows[2:]

    def order(self, counts):
        """Put the most frequent glyphs first so their short ops need no lookup table in the runtime."""
        self.codes.sort(key=lambda c: (-counts[c], c))
        self.index = {c: k for k, c in enumerate(self.codes)}

    def data(self):
        out = bytearray()
        for c in self.codes:
            out += bytes([self.width[c] | layout_class(c) << 6, 0])
            for row in self.rows[c]:
                out += row.to_bytes(2, 'big')
            out += bytes(RECORD - 2 - 2 * GLYPH_ROWS)
        return bytes(out)


TIMING = ROOT / 'data/config/background-transition-timing.json'


def input_delays(tokens, measured=None):
    """{token index: frames} for the 'bg' and 'bg_out' tokens with a fade measured on the source from the
    input that ended the last wait to its first step (the timing table's from_input, as the Mega Drive's
    port_route: the command's cursor, '#n' for its n-th run from power-on)."""
    if measured is None:
        measured = json.loads(TIMING.read_text()).get('from_input', {})
    runs, out = {}, {}
    for k, token in enumerate(tokens):
        if token[0] in ('bg', 'bg_out') and len(token) > 3:
            cursor = token[-1]
            runs[cursor] = runs.get(cursor, 0) + 1
            frames = measured.get(cursor if runs[cursor] == 1 else f'{cursor}#{runs[cursor]}')
            if frames is not None:
                if not 0 <= frames < 0xFFFF:
                    raise ValueError(f'Invalid fade timing at {cursor}')
                out[k] = frames
    return out


def program(tokens, font, scene=(), music=None, places=None, branches=(), morphs=(), snowy=(), roll_pages=None,
            forest_starts=(), positions=None, saves=None, shares=(), links=None, offsets=None):
    """Text program bytes, no instruction across a bank boundary. scene: gg_scene.commands(), one per
    'bg' / 'bg_out' / 'figure' token: PICTURE state (2 bytes), load frames, speed, maximum | sync << 7;
    FADE_OUT speed, maximum | sync << 7; SHOW state (2 bytes), frames to stay; FLASH; GRAY; DARKEN frames;
    CURTAINS first state (2 bytes); SNOW kind, the forest's wind counter at its start (2 bytes; forest_starts:
    the route's forest snows' in order, forest_snow_starts(); 0xFFFF: go on); STILL; BLADES 0 (the blades close) or 1 (the next PICTURE
    opens with them), | 2 for the round iris's.
    A choice is CHOICE count, selected; for every
    alternative OPTION and its label's glyph index (2 bytes), then its glyphs, names and line feeds;
    then CHOOSE. music: one command per 'audio' token, gg_music.commands() or gg_sfx.commands() (MUSIC
    song, fade-in frames (2 bytes); MUSIC_FADE level, frames (2 bytes), stop; MUSIC_SECTION song, first,
    period (2 bytes each: the next part of a song at the end of a pass, gg_music.commands); SOUND effect; SOUND_STOP
    effect; SOUND_WAIT effect, frames (2 bytes); SOUND_SWITCH loop, ending, period, point, first (2 bytes
    each, gg_sfx.switch_turns); a pause as SYNC); without it the sounds are left out.
    HELD comes with every $1046, whatever becomes of its sound (Layout: the text may page by itself).
    CREDITS starts the staff roll (gg_credits). CULPRIT list, example: the culprit's name entry (profile.c).
    ANSWER count and GATE mask set the cursor for BRANCH without drawing a menu. WORKING mask, value
    updates a first-play flag. DISSOLVE step removes a fraction of the text, keeping the background.
    places: gets (kind, offset) of every CHOICE and CULPRIT (where a check can start the text,
    scripts/verify_gg_culprit.py and verify_gg_choice.py).
    branches: [(way, scene, music)] of the ways that leave the route (route_text.Way; the commands of
    their whole tokens), in ways()' order. Their own tokens follow the route's END, each to an END. A
    choice they leave from has its alternatives with a branch as bits from SELECTED_BITS of CHOICE's
    second byte, and after CHOOSE, for each, BRANCH alternative, bank from TEXT_BANK, address (2
    bytes): the runtime goes on there when the cursor took that alternative. shares:
    route_text.shared_tails() a way (the route first), where a way's code ends with JUMP bank from
    TEXT_BANK, address (2 bytes) into the code of a way compiled before it, from the token where the two
    carry the same story (2026-12-12; without it a way only rejoins the route at route_text.Way.merge,
    and the story was compiled once a way). TOP line: the page starts at that line (a 'top' token as
    with_tops() gives it). STRETCH n: $06 stretches the picture shown, the n-th of
    gg_scene.stretch_states() (its lines from STRETCH_BANK + n), then the screen is black; n | SHUTTER:
    $07 closes it from the bottom. WAVE: $2A sways the screen until STILL (gg_scene.EFFECT_WAVE). INPUT_DELAY frames
    (2 bytes) before a PICTURE or FADE_OUT: its fade starts no earlier than that many frames after the input
    that ended the last wait (the source's, input_delays()). MORPH map + 1 | snow << 7 before the PICTURE of a
    'bg' token loaded under a 'morph' step below MORPH_FULL: the picture's colors go through morphs[map]'s step
    (morph_maps()), but for the snow's color when its background is in `snowy` (gg_scene.plans).
    ROLL_AT frame (2 bytes): in the staff roll, wait until that frame from the roll's start; it takes the
    place of the roll's SYNCs, gg_roll keeping its picture changes off the pages' appearances (roll_pages:
    gg_credits.page_frames), and the roll's INPUT_DELAYs are left out.
    positions: gets {token index: offset} of the route's tokens (where a bookmark's prologue jumps,
    gg_save). saves: {the route's clear token: page number}: SAVE page (2 bytes) after its CLEAR, where the
    runtime saves the page into the bookmark (gg_save.pages)."""
    out = bytearray()
    forest = list(forest_starts)        # the route's forest snows' wind counters, in order
    roll, roll_start = None, None
    if roll_pages is not None and any(t[0] == 'credits' for t in tokens):
        roll_start = max(i for i, t in enumerate(tokens) if t[0] == 'credits')
        roll = gg_roll.waits(tokens, roll_start, list(scene), roll_pages, input_delays(tokens))
    stretches = gg_scene.stretch_states([scene] + [s for _, s, _ in branches])
    leaving = {}                        # (way, its choice's token): [(alternative, way leaving there)]
    for number, (way, _, _) in enumerate(branches, 1):
        if way.option >> 8 - SELECTED_BITS:
            raise ValueError('An alternative does not fit the choice\'s byte')
        leaving.setdefault((way.parent, way.start - 1), []).append((way.option, (number, way.start)))
    jumps = []                          # forward and backward references, fixed after lowering all ways
    at_of = [{} for _ in range(len(branches) + 1)]      # way: its token -> where its code starts (JUMP)
    route_at = at_of[0]                 # the route's, which a bookmark's prologue jumps into

    def emit(*values):
        if len(out) % BANK + len(values) + 1 > BANK:
            out.append(NEXT_BANK)
            out.extend(bytes(-len(out) % BANK))
        out.extend(values)

    def emit_glyph(code):
        index = font.index[code]
        if index < SHORT_COUNT:
            emit(SHORT_GLYPH + index)
        elif index < (SHORT_GLYPH - GLYPH) << 8:
            emit(GLYPH | index >> 8, index & 0xFF)
        else:
            raise ValueError(f'Glyph index {index:#x} reaches the short glyph ops')

    def lower(number, tokens, start, scene, music, share=None):
        """Way `number`'s own tokens; scene and music are its whole tokens' commands. One that shares a
        tail (partner, the partner's token, its own) stops there and jumps into the partner's code."""
        scene, music = iter(scene), iter(music or ())
        delays = input_delays(tokens)
        moved = roll if number == 0 and roll else {}
        if moved:
            delays = {k: v for k, v in delays.items() if k < roll_start}
        paging = False                  # Layout.paging
        morph = MORPH_FULL
        for index, token in enumerate(tokens):
            if index >= start:
                at_of[number][index] = len(out)
            if share is not None and index == share[2]:
                at = at_of[share[0]][share[1]]
                emit(JUMP, at // BANK, (0x8000 + at % BANK) >> 8, at & 0xFF)
                return
            kind = token[0]
            if kind == 'bg':
                paging = False
            elif kind == 'effect' and token[1] == gg_scene.EFFECT_BLOOD:
                paging = True
            elif kind == 'morph':
                morph = token[1]
            if index < start:
                if kind in ('bg', 'bg_out', 'figure', 'effect'):
                    next(scene, None)
                elif kind == 'audio':
                    next(music, None)
                continue
            if kind == 'glyph':
                emit_glyph(token[1])
            elif kind == 'name':
                emit(NAME, token[1])
            elif kind == 'working':
                emit(WORKING, token[1], token[1] * token[2])
            elif kind in ('choice', 'answer', 'gate'):
                here = number, index
                left = (leaving.get(here, []) if links is None else
                        [(o, dest) for o, dest in links[here].items() if o != token[1]])
                if kind == 'answer':
                    emit(ANSWER, token[2])
                elif kind == 'gate':
                    emit(GATE, token[3])
                else:
                    emit(CHOICE, len(token[2]), token[1] | sum(1 << SELECTED_BITS + option for option, _ in left))
                    if places is not None:
                        places.append(('choice', len(out) - 3))
                    for label, body in token[2]:
                        emit(OPTION, font.index[label] >> 8, font.index[label] & 0xFF)
                        for part in body:
                            if part[0] == 'glyph':
                                emit_glyph(part[1])
                            elif part[0] == 'name':
                                emit(NAME, part[1])
                            else:
                                emit(LF)
                    emit(CHOOSE)
                for option, taken in left:
                    emit(BRANCH, option, 0, 0, 0)
                    jumps.append((len(out) - 3, taken))
            elif kind == 'top':
                emit(TOP, token[2])
            elif kind == 'sync' and index in moved:
                emit(ROLL_AT, moved[index] >> 8, moved[index] & 0xFF)
            elif kind == 'sync':
                emit(SYNC, min(token[1], 255))
            elif kind == 'bg':
                command = next(scene)
                if index in delays:
                    emit(INPUT_DELAY, delays[index] >> 8, delays[index] & 0xFF)
                (first, stay), rest = command['steps'][0], command['steps'][1:]
                if morph < MORPH_FULL:
                    emit(MORPH, morphs.index(morph) + 1 | (token[1] in snowy) << 7)
                emit(PICTURE, first >> 8, first & 0xFF, min(command['load'], 255), token[2],
                     command['maximum'] | token[3] << 7)
                for state, stay in ([(first, stay)] if stay else []) + rest:
                    emit(SHOW, state >> 8, state & 0xFF, min(stay, 255))
            elif kind == 'bg_out':
                if index in delays:
                    emit(INPUT_DELAY, delays[index] >> 8, delays[index] & 0xFF)
                emit(FADE_OUT, token[1], next(scene)['maximum'] | token[2] << 7)
            elif kind == 'figure':
                for state, stay in next(scene)['steps']:
                    emit(SHOW, state >> 8, state & 0xFF, min(stay, 255))
            elif kind == 'effect':
                command = next(scene, None)
                if token[1] == EFFECT_CURTAINS and command and command['steps']:
                    first = command['steps'][0][0]
                    emit(CURTAINS, first >> 8, first & 0xFF)
                elif token[1] in EFFECT_SNOW:
                    # The forest's wind counter at its start (snow_wind.start), the route's forest snows in order.
                    counter = 0xFFFF
                    if token[1] == gg_snow.FOREST_KIND and number == 0 and forest:
                        counter = forest.pop(0)
                    emit(SNOW, token[1], counter >> 8, counter & 0xFF)
                elif token[1] == EFFECT_STOP:
                    emit(STILL)
                elif token[1] == gg_scene.EFFECT_WAVE:
                    emit(WAVE)
                elif token[1] == EFFECT_FLASH:
                    emit(FLASH)
                elif token[1] == EFFECT_GRAY:
                    emit(GRAY)
                elif token[1] in (gg_scene.EFFECT_STRETCH, gg_scene.EFFECT_SHUTTER) and command and 'stretch' in command:
                    emit(STRETCH, stretches.index(command['stretch']) | (token[1] == gg_scene.EFFECT_SHUTTER) * SHUTTER)
                elif token[1] in EFFECT_DARKEN:
                    emit(DARKEN, EFFECT_DARKEN[token[1]])
                elif token[1] in (gg_scene.EFFECT_BLADES_CLOSE, gg_scene.EFFECT_BLADES_OPEN):
                    emit(BLADES, int(token[1] == gg_scene.EFFECT_BLADES_OPEN))
                elif token[1] in (gg_scene.EFFECT_IRIS, gg_scene.EFFECT_IRIS_OPEN):
                    emit(BLADES, BLADES_IRIS | (token[1] == gg_scene.EFFECT_IRIS_OPEN) * BLADES_OPEN)
                elif token[1] in (gg_scene.EFFECT_RED_NOISE, gg_scene.EFFECT_BLOOD) and command and command['steps']:
                    (state, stay), rest = command['steps'][0], command['steps'][1:]
                    if token[1] == gg_scene.EFFECT_RED_NOISE:
                        delay = gg_scene.noise_texture.DELAY
                        emit(INPUT_DELAY, delay >> 8, delay & 0xFF)
                    emit(PICTURE, state >> 8, state & 0xFF, command['load'], 122, command['maximum'] | 0x80)
                    for state, stay in ([(state, stay)] if stay else []) + rest:
                        emit(SHOW, state >> 8, state & 0xFF, min(stay, 255))
                elif token[1] == gg_scene.EFFECT_DISSOLVE:
                    for k in range(gg_scene.DISSOLVE_STEPS):
                        if command and command['steps']:
                            state = command['steps'][k][0]
                            emit(SHOW, state >> 8, state & 0xFF, 0)
                        emit(DISSOLVE, k)
                elif token[1] in (gg_scene.EFFECT_END_GLYPH, gg_scene.EFFECT_COLLAPSE) and command and command['steps']:
                    for state, stay in command['steps']:
                        emit(SHOW, state >> 8, state & 0xFF, min(stay, 255))
            elif kind == 'delay':
                emit(DELAY, token[1])
            elif kind == 'credits':
                emit(CREDITS)
            elif kind == 'culprit':
                emit(CULPRIT, token[1], token[2])
                if places is not None:
                    places.append(('culprit', len(out) - 3))
            elif kind == 'audio':
                command = next(music, None)
                if token[1] == SOUND_HOLD:
                    emit(HELD)
                if command and command[0] == 'play':
                    emit(MUSIC, command[1], command[2] >> 8, command[2] & 0xFF)
                elif command and command[0] == 'fade':
                    emit(MUSIC_FADE, command[1], command[2] >> 8, command[2] & 0xFF, command[3])
                elif command and command[0] == 'section':
                    emit(MUSIC_SECTION, command[1], command[2] >> 8, command[2] & 0xFF, command[3] >> 8, command[3] & 0xFF)
                elif command and command[0] == 'sound':
                    emit(SOUND, command[1])
                elif command and command[0] == 'sound_stop':
                    emit(SOUND_STOP, command[1])
                elif command and command[0] == 'sound_switch':
                    emit(SOUND_SWITCH, command[1], command[2],
                         *(b for value in command[3:] for b in (value >> 8, value & 0xFF)))
                elif command and command[0] == 'sound_wait':
                    emit(SOUND_WAIT, command[1], command[2] >> 8, command[2] & 0xFF)
                elif command and command[0] == 'pause':
                    emit(SYNC, min(255, round(command[1] / 10)))
            elif kind in ('tint', 'morph'):
                pass                    # gg_scene's states have the color; the next PICTURE has its MORPH
            elif kind == 'lf' and paging:
                emit(LINE)
            else:
                emit(dict(lf=LF, para=PARA, wait=WAIT, clear=CLEAR)[kind])
                if kind == 'clear' and number == 0 and saves and index in saves:
                    emit(SAVE, saves[index] >> 8, saves[index] & 0xFF)
        at_of[number][len(tokens)] = len(out)
        emit(END)

    lower(0, tokens, 0, scene, music)
    if positions is not None:
        positions.update(route_at)
    for number, (way, scenes_, sounds) in enumerate(branches, 1):
        share = shares[number] if shares else None if way.merge is None else (0, way.rejoin, way.merge)
        lower(number, way.tokens, way.start, scenes_, sounds, share)
    for at, (number, index) in jumps:
        target = at_of[number][index]
        address = 0x8000 + target % BANK
        out[at:at + 3] = bytes((target // BANK, address >> 8, address & 0xFF))
    if offsets is not None:
        offsets.extend(at_of)
    return bytes(out)


def stamp(font, ink, code, x, line):
    """Draw glyph `code` into the ink bitmap at (x, line)."""
    y = Y0 + PITCH * line
    for k, row in enumerate(font.rows[code]):
        for bit in range(16):
            if row >> (15 - bit) & 1 and x + bit < ink.shape[1]:
                ink[y + k, x + bit] = True


class Layout:
    """The runtime's layout (text.c): pen, line, right-edge state and a deferred opening bracket."""
    def __init__(self, font, names, draw=True):
        self.font, self.names, self.drawing = font, names, draw
        self.ink = np.zeros((HEIGHT, WIDTH + 16), dtype=bool)
        self.measuring, self.added, self.waits = False, 0, 0
        self.held = False                               # a $1046 came after the last glyph
        self.shots, self.highlights = [], []            # every wait's screen and selected rows (or None)
        self.cursors = []                               # every wait's cursor: (glyph, x, line)
        self.picture, self.pictures = None, []          # the picture shown last, and at every shot
        self.scene = None                               # gg_scene.commands() as an iterator
        self.choice_bases = []                          # every choice: (ink before it, its line, cut)
        self.choice_waits = []                          # every choice: the number of its wait
        self.indent = X0                                # where a new line starts (OPTION_X in a choice)
        # On $0E's red screen the source types the ending's lines without waiting, all on one screen. A
        # line feed there (LINE) clears the screen by itself when the line after it does not fit.
        self.paging = False
        self.home()

    def home(self):
        self.x, self.line, self.edge, self.pending = X0, 0, False, None
        self.end = (X0, 0)                              # the pen after the last glyph drawn
        self.overflow = False

    def clear(self):
        self.ink[:] = False
        self.home()

    def newline(self):
        self.line += 1
        self.x, self.edge = self.indent, False

    def stamp(self, ink, code, x, line):
        stamp(self.font, ink, code, x, line)

    def cursor(self, page, following=None):
        """Where the wait's cursor goes (see the module docstring); following: the next text token's kind."""
        if page or self.line >= LINES:
            x, line = self.end
            return (X0, line + 1) if x == HANG and line + 1 < LINES else (x, line)
        return (LABEL_X if following == 'choice' and self.x == X0 else self.x), self.line

    def wait(self, page, cursor=None, highlight=None, added=False, following=None):
        """A button wait: its screen with the cursor, the page glyph when the screen is cleared next."""
        self.waits += 1
        self.added += added
        if not self.drawing:
            return
        if cursor is None:
            cursor = self.cursor(page, following)
        self.shots.append(self.ink[:, :WIDTH].copy())
        self.cursors.append((CURSOR_PAGE if page else CURSOR_ARROW, *cursor))
        self.pictures.append(self.picture)
        self.highlights.append(highlight)

    def put(self, code):
        if self.line >= LINES:
            # The text up to the next wait does not fit even a fresh screen: wait here, unless the source
            # held it for a sound, then clear.
            self.overflow = True
            if not self.measuring:
                if not self.held:
                    self.wait(True, added=True)
                self.ink[:] = False
                self.line, self.x, self.edge = 0, X0, False
                self.end = (X0, 0)
        if self.drawing and not self.measuring:
            self.stamp(self.ink, code, self.x, self.line)
        self.x += self.font.width[code] + 2
        if not self.measuring:
            self.end = (self.x, self.line)
            self.held = False

    def glyph(self, code):
        width = self.font.width[code]
        if self.pending is not None:
            pending, self.pending = self.pending, None
            self.edge = True
            if self.x + self.font.width[pending] + width - 2 >= HARD:
                self.newline()
            self.put(pending)
            self.put(code)
        elif not self.edge:
            self.edge = self.x + width - 1 >= SOFT
            self.put(code)
        else:
            kind = layout_class(code)
            if kind == 1:
                self.pending = code
            elif kind == 0:
                self.put(code)
                self.x = HANG
                if not self.measuring:
                    self.end = (HANG, self.line)
            else:
                if self.x + width - 1 >= HARD:
                    self.newline()
                self.put(code)

    def flush(self, new_line_first):
        if self.pending is not None:
            pending, self.pending = self.pending, None
            if new_line_first:
                self.newline()
            self.put(pending)

    def run(self, token):
        """One token; returns 'wait' when the runtime waits for a button."""
        kind = token[0]
        if kind == 'glyph':
            self.glyph(token[1])
        elif kind == 'name':
            for code in self.names[token[1]]:
                self.glyph(code)
        elif kind == 'lf':
            self.flush(False)
            self.newline()
        elif kind == 'para':
            self.flush(False)
            self.newline()
            return 'wait'
        elif kind == 'wait':
            self.flush(True)
            return 'wait'
        elif kind == 'clear':
            self.flush(True)
            self.clear()
        elif kind == 'top' and not self.measuring:
            self.line, self.end = token[2], (self.x, token[2])
        elif kind == 'audio' and token[1] == SOUND_HOLD and not self.measuring:
            self.held = True
        elif kind in ('bg', 'bg_out', 'figure', 'effect') and not self.measuring:
            if kind == 'bg' or kind == 'effect' and token[1] == gg_scene.EFFECT_BLOOD:
                self.paging = kind == 'effect'
            if self.scene is None:
                self.picture = token[1] if kind == 'bg' else self.picture
            else:
                steps = next(self.scene).get('steps')
                if steps:
                    # The curtains: one of the 9 states from this one, as the runtime's steps reach.
                    curtains = kind == 'effect' and token[1] == EFFECT_CURTAINS
                    self.picture = ('curtains', steps[0][0]) if curtains else steps[-1][0]
        return None

    def state(self):
        return self.x, self.line, self.edge, self.pending, self.indent, self.end, self.overflow, self.measuring

    def restore(self, state):
        self.x, self.line, self.edge, self.pending, self.indent, self.end, self.overflow, self.measuring = state

    def option(self, label, body):
        """An alternative: its label at LABEL_X, its text from OPTION_X; ends on the line after it."""
        self.x, self.edge = LABEL_X, False
        self.put(label)
        self.x, self.indent = OPTION_X, OPTION_X
        for token in body:
            self.run(token)
        self.flush(False)
        self.newline()

    def lines(self, options):
        """The lines the alternatives take from the pen's line."""
        saved = self.state()
        self.measuring = True
        first = self.line
        for label, body in options:
            self.option(label, body)
        count = self.line - first
        self.restore(saved)
        return count

    def start_choice(self):
        self.flush(False)
        if self.x != X0:
            self.newline()

    def short(self, label, body):
        """An alternative cut to one line: its label, its glyphs while they and the ellipsis end before HARD,
        up to its first line feed, then the ellipsis; ends on the line after it. One that takes a line is
        whole."""
        if self.lines([(label, body)]) == 1:
            self.option(label, body)
            return
        self.x, self.edge = LABEL_X, False
        self.put(label)
        self.x, self.indent = OPTION_X, OPTION_X
        ellipsis = self.font.width[ELLIPSIS]
        codes_ = []
        for part in body:
            if part[0] == 'lf':
                break
            codes_ += [part[1]] if part[0] == 'glyph' else list(self.names[part[1]])
        for code in codes_:
            if self.x + self.font.width[code] + 2 + ellipsis > HARD:
                break
            self.put(code)
        self.put(ELLIPSIS)
        self.newline()

    def choice_size(self, options):
        """The lines of every alternative, whether the choice cuts them (they do not fit a screen), and the
        lines it takes (with one alternative open when cut)."""
        per = [self.lines([option]) for option in options]
        short = sum(per) > LINES
        return per, short, len(per) - 1 + max(per) if short else sum(per)

    def draw_choice(self, options, cursor, short):
        """The alternatives from the pen's line with `cursor`'s open; returns its first and last lines."""
        shown = None
        for k, option in enumerate(options):
            first = self.line
            if short and k != cursor:
                self.short(*option)
            else:
                self.option(*option)
            if k == cursor:
                shown = first, self.line - 1
        self.indent = self.x = X0
        return shown

    def choice(self, token):
        """A choice: the alternatives (the ones not under the cursor cut when they do not all fit), the
        first under the cursor in the selected color (the source's cursor starts there), and a wait."""
        _, _, options = token
        self.start_choice()
        per, short, size = self.choice_size(options)
        if size > LINES:
            raise ValueError('A choice does not fit a screen even with its alternatives cut')
        if self.line and self.line + size > LINES:
            self.wait(True, added=True)
            self.clear()
        self.choice_bases.append((self.ink.copy(), self.line, short))
        shown = self.draw_choice(options, 0, short)
        top, bottom = Y0 + PITCH * shown[0], Y0 + PITCH * shown[1] + GLYPH_ROWS
        self.wait(False, cursor=(CURSOR_X, shown[0]), highlight=(top, bottom))
        self.choice_waits.append(self.waits)
        self.clear()

    def choice_view(self, options, cursor, base):
        """The screen of a choice with the cursor on `cursor`: (ink, highlight rows, cursor (glyph, x, line)).
        base: the choice's entry in choice_bases (the screen before the alternatives, their line, cut)."""
        ink, line, short = base
        saved = self.state()
        self.ink = ink.copy()
        self.x, self.line, self.edge, self.pending, self.indent = X0, line, False, None, X0
        shown = self.draw_choice(options, cursor, short)
        out = self.ink[:, :WIDTH].copy()
        self.restore(saved)
        return out, (Y0 + PITCH * shown[0], Y0 + PITCH * shown[1] + GLYPH_ROWS), (CURSOR_ARROW, CURSOR_X, shown[0])

    def fits(self, tokens, start, to_line_feed=False):
        """Whether the text from tokens[start] up to the next wait or clear (a choice's alternatives
        included), or with to_line_feed up to the next line feed, stays within the lines."""
        saved = self.state()
        self.measuring, self.overflow = True, False
        k = start
        while k < len(tokens) and tokens[k][0] not in ('para', 'wait', 'clear', 'choice'):
            if to_line_feed and tokens[k][0] == 'lf':
                self.flush(False)
                break
            self.run(tokens[k])
            k += 1
        if k < len(tokens) and tokens[k][0] in ('para', 'wait'):
            self.flush(tokens[k][0] == 'wait')
        elif k < len(tokens) and tokens[k][0] == 'choice':
            self.start_choice()
            before, top, per = self.overflow, self.line, []
            for option in tokens[k][2]:
                first = self.line
                self.option(*option)
                per.append(self.line - first)
            if sum(per) > LINES:
                # Cut to one line but the open alternative.
                self.overflow = before or top + len(per) - 1 + max(per) > LINES
        fits = not self.overflow
        self.restore(saved)
        return fits


def following(tokens, start):
    """The kind of the next text token from tokens[start] (None: the text ends)."""
    return next((t[0] for t in tokens[start:] if t[0] in TEXT_KINDS), None)


def page_lines(tokens, start, font, names):
    """The lines the page from tokens[start] (up to its clear) takes from the top of a screen."""
    model, used = Layout(font, names, draw=False), 0
    for token in tokens[start:]:
        if token[0] in ('clear', 'choice'):
            break
        model.run(token)
        if token[0] in ('glyph', 'name'):
            used = max(used, model.end[1] + 1)
    return used


def tops(tokens, font, names):
    """{picture: (y, line)} for the pictures shown with pages the source starts lower at y ('top', written
    below the picture): the pages that start at the same y start at the line that leaves room for the
    longest of them, and their pictures are reduced to the screen above it (gg_scene.lowered)."""
    shown, lines, picture = {}, {}, None
    for k, token in enumerate(tokens):
        if token[0] == 'bg':
            picture = token[1]
        elif token[0] == 'top':
            used = page_lines(tokens, k + 1, font, names)
            if not 0 < used < LINES:
                raise ValueError(f'A page the source starts lower takes {used} lines')
            if shown.setdefault(picture, token[1]) != token[1]:
                raise ValueError('The pages on a picture the source starts lower start at different heights')
            lines[token[1]] = min(lines.get(token[1], LINES), LINES - used)
    return {picture: (y, lines[y]) for picture, y in shown.items()}


def with_tops(tokens, lines):
    """tokens with every ('top', y) as ('top', y, line) of the picture shown (tops())."""
    out, picture = [], None
    for token in tokens:
        if token[0] == 'bg':
            picture = token[1]
        out.append(token[:2] + (lines[picture][1],) if token[0] == 'top' else token)
    return out


def layout(tokens, font, names, screens=True, scene=None):
    """Run the whole text; returns the screens at every button wait (ink bitmaps, without the blinking
    cursor) and a report whose 'pictures' holds the picture shown at every wait (None before the first):
    the state of gg_scene.commands() `scene`, or without it the source background loaded last;
    'highlights' the pixel rows drawn in the selected color (top, bottom) or None; 'cursors' the
    cursor (glyph, x, line) to stamp() while it shows."""
    if any(t[0] == 'top' and len(t) == 2 for t in tokens):
        tokens = with_tops(tokens, tops(tokens, font, names))
    model = Layout(font, names, draw=screens)
    model.scene = None if scene is None else iter(scene)
    cleared = choices = 0
    for k, token in enumerate(tokens):
        if token[0] == 'choice':
            model.choice(token)
            choices += 1
        elif model.run(token) == 'wait':
            fits, kind = model.fits(tokens, k + 1), following(tokens, k + 1)
            model.wait(not fits or kind in ('clear', None), following=kind)
            if not fits:
                model.clear()
                cleared += 1
        elif token[0] == 'lf' and model.paging and not model.fits(tokens, k + 1, to_line_feed=True):
            model.clear()               # LINE
    # choice_cut: for every choice, whether its alternatives off the cursor are cut to a line (they do not fit a
    # screen); a recording shows that by moving the cursor (ops' choice_tour.py)
    report = dict(waits=model.waits, added_waits=model.added, page_breaks=cleared, choices=choices,
                  choice_waits=model.choice_waits, choice_cut=[cut for _, _, cut in model.choice_bases])
    if screens:
        report['pictures'] = model.pictures
        report['highlights'] = model.highlights
        report['cursors'] = model.cursors
    return model.shots, report


def morph_steps(ways):
    """The 'morph' steps below MORPH_FULL that the ways use, in order."""
    return sorted({t[1] for way in ways for t in way.tokens if t[0] == 'morph' and t[1] < MORPH_FULL})


def morph_maps(rom, steps):
    """For every step, a 5-bit level's level at that step of the source's morph from black
    (profile_source.blend, the table at $5F:E19A): 32 levels each."""
    table = rom[profile_source.file_offset(profile_source.BLEND_TABLE):][:32 * 64]
    return [[profile_source.blend(0, level, step, table) for level in range(32)] for step in steps]


def forest_snow_starts(source):
    """snow_wind.start() of the route's forest snows ($103A $09), in order (by their events' cursors)."""
    route = json.loads((source / 'route/route.json').read_text())
    origins = []
    plain = route_text.tokens(route, route_text.punctuation_glyphs(ROOT), origins)
    return [snow_wind.start(route['events'][origins[k]]['event']['source_ready_cursor'])
            for k, token in enumerate(plain) if token == ('effect', gg_snow.FOREST_KIND)]


def answer_paths(ways, offsets, links, tables, check, text, keys_for=gg_names.culprit_keys, next_bank=NEXT_BANK):
    """A typeable example and the first instruction after the last automatic choice for each result."""
    for number, (way, positions) in enumerate(zip(ways, offsets)):
        for i, at in positions.items():
            if i == len(way.tokens) or way.tokens[i][0] != 'culprit':
                continue
            _, table, example = way.tokens[i]
            first = next(k for k in range(i + 1, len(way.tokens)) if way.tokens[k][0] == 'answer')
            answers = []
            for result in sorted(set(check['results'][table])):
                keys = keys_for(tables, check, table, result)
                if not keys:
                    raise ValueError(f'No keys for name check {table}, result {result}')
                n, k, remaining = number, first, result
                while True:
                    count = ways[n].tokens[k][2]
                    n, k = links[n, k][min(remaining, count - 1)]
                    remaining -= count
                    if remaining < 0:
                        break
                    if ways[n].tokens[k][0] != 'answer':
                        raise ValueError('No automatic choice for the rest of the name result')
                answers.append(dict(result=result, keys=keys, offset=offsets[n][k]))
            yield dict(list=table, branch=example, keys=next(a['keys'] for a in answers if a['result'] == example),
                       way=number, token=i, offset=at if text[at] != next_bank else (at // BANK + 1) * BANK, answers=answers)


def build(source, output, rom, music=None, sfx=None):
    """music, sfx: gg_music.build()'s and gg_sfx.build()'s reports (the sounds are left out without them)."""
    ways = route_text.load_ways(source, ROOT)
    tokens = ways[0].tokens
    check, tables = profile_source.culprit(rom), gg_names.tables(rom)
    # Reserve room for a long normalized name in the offline layout. At runtime
    # the three slots are filled by the actual answers, not by this estimate.
    normalized = [group[0] for group in check['people']]
    names = route_text.default_names(rom) + [max(normalized, key=len)] * 3
    # The font also holds every glyph the name entry can type or shows (gg_names), as the names go into the text.
    glyphs = gg_names.glyphs_with_labels(rom, bdf(source / 'out/gfx/font/kamaitachi_rom_font.bdf'))
    font = Font(glyphs, set().union(*(codes(way.tokens, names) for way in ways)) | gg_names.codes(rom)
                | {c for name in normalized for c in name})
    lines = {}
    for way in ways:
        for picture, (y, line) in tops(way.tokens, font, names).items():
            lines[picture] = (y, min(lines.get(picture, (y, LINES))[1], line))
    for picture, (y, line) in lines.items():            # the same y on every way: the same line
        lines[picture] = (y, min(other for z, other in lines.values() if z == y))
    carried = [with_tops(way.tokens, lines) for way in ways]
    # Where each way's code can jump into a way compiled before it instead of carrying the rest of the
    # story again (route_text.shared_tails): on the ways' own tokens, which with_tops only rewrote.
    route = json.loads((source / 'route/route.json').read_text())
    punctuation = route_text.punctuation_glyphs(ROOT)
    shares = route_text.shared_tails(route, ways, punctuation, carried)
    sites = {}
    links = gg_route.links(route, ways, punctuation, shares, sites)
    coverage = gg_route.verify(json.loads((source / 'docs/scenario/scenario_ir_v000.json').read_text()),
                               route, ways, shares, links, sites)
    ways = [way._replace(tokens=own) for way, own in zip(ways, carried)]
    counts = glyph_counts(ways, shares)
    font.order(counts)
    tokens = ways[0].tokens
    sounds = []
    for way in ways:
        count = sum(1 for t in way.tokens if t[0] == 'audio')
        songs = gg_music.commands(way.tokens, music) if music else [None] * count
        effects = gg_sfx.commands(way.tokens, sfx) if sfx else [None] * count
        sounds.append([a or b for a, b in zip(songs, effects)])
    _, shown, snowy = gg_scene.plans(ways, source, rom)
    morphs = morph_steps(ways)
    places, positions = [], {}
    data = font.data()
    forest = forest_snow_starts(source)
    # The bookmarks' pages: each saves itself after its clear, and a prologue after the program resumes it (gg_save).
    import gg_save
    origins, offsets = [], []
    if len(route_text.tokens(route, route_text.punctuation_glyphs(ROOT), origins)) != len(tokens):
        raise ValueError('The route\'s tokens and their events do not line up')
    saves = {index: n for n, (index, _) in enumerate(gg_save.pages(tokens, origins, route['events']))}
    text = program(tokens, font, shown[0], sounds[0], places,
                   list(zip(ways[1:], shown[1:], sounds[1:])), morphs, snowy,
                   gg_credits.page_frames(rom), forest, positions, saves, shares, links, offsets)
    prologues, save_table, save_pages = gg_save.build(tokens, origins, route['events'], shown[0], sounds[0], morphs,
                                                      snowy, forest, positions, len(text))
    text += prologues
    _, report = layout(tokens, font, names, screens=False)
    branches = []
    for way in ways[1:]:
        choice = sum(1 for t in way.tokens[:way.start] if t[0] == 'choice')
        branches.append(dict(parent=way.parent, choice=choice, option=way.option, start=way.start,
                             tokens=len(way.tokens), **layout(way.tokens, font, names, screens=False)[1]))
    output.mkdir(parents=True, exist_ok=True)
    (output / 'font.bin').write_bytes(data)
    (output / 'text.bin').write_bytes(text)
    (output / 'save-pages.bin').write_bytes(save_table)
    (output / 'save-codes.bin').write_bytes(gg_save.codes_table(font.codes))
    (output / 'save-pages.json').write_text(json.dumps(save_pages) + '\n')
    result = dict(format='kamaitachi-gg-text', version=5, coverage=coverage, short_glyph=SHORT_GLYPH,
                  glyph_ops=sum(counts.values()), short_glyph_ops=sum(counts[c] for c in font.codes[:SHORT_COUNT]),
                  cursors=[font.index[CURSOR_ARROW], font.index[CURSOR_PAGE]], ellipsis=font.index[ELLIPSIS],
                  glyphs=len(font.codes), font_bytes=len(data),
                  program_bytes=len(text), tokens=len(tokens), names=[[font.index[c] for c in n] for n in names[:2]],
                  save_pages=len(save_pages), prologue_bytes=len(prologues),
                  pages=sum(1 for t in tokens if t[0] == 'clear'), codes=font.codes,
                  culprit=list(answer_paths(ways, offsets, links, tables, check, text)),
                  choice_offsets=[o for kind, o in places if kind == 'choice'], branches=branches,
                  morphs=morphs, morph_maps=morph_maps(rom, morphs),
                  lowered={p: dict(y=y, line=line, rows=Y0 + PITCH * line - 1) for p, (y, line) in lines.items()},
                  **report)
    (output / 'text.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, (args.source / 'original.smc').read_bytes()), indent=2))
