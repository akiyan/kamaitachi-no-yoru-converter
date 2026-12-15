#!/usr/bin/env python3
"""The route's text for the MSX runtime (docs/msx.md, stage M3).

SCREEN5 is 256 pixels wide like the source, so the text keeps the source's own layout
(as the Mega Drive's PORT_SOURCE_GLYPHS, targets/md/engine/src/novel.c): pen from
(13, 13) in source pixels, lines 23 apart, glyph width + 2 per glyph, and the source's
wrapping states ($00:A0E7-$A271): a glyph whose right side reaches 227 starts the
right-edge state; there a closing glyph hangs (the pen goes to 246, the next glyph
wraps), an opening glyph waits for the next one and both go to the next line when they
reach 244 together, any other glyph that reaches 244 goes to the next line. Pages
break only where the source clears them. The screen shows the source's lines from
msx_picture.CROP_TOP down, so a source y is drawn CROP_TOP higher.

A glyph is the source font's 14 rows below its 2 empty ones, ink in colour 15 (13 for
the fixed route's alternative of a choice) with a shadow in 14 one pixel right, down
and right-down where there is no ink.

Program (the runtime's text.c reads it through the page 2 window; no instruction
crosses a bank, NEXT_BANK moves to the next):
  GLYPH | index >> 8, index & 0xFF   a glyph of the font (index < 0x8000 >> 8... see GLYPH)
  NAME n                             name n: 0 and 1 the hero's and the heroine's (names.c's, in RAM), 2-4 the culprit's
  LF                                 new line
  WAIT flags                         button wait (WAIT_*): new line first, page cursor, a choice next
  CLEAR                              clear the page (the text goes back to the start)
  TOP y                              the next line starts at source y
  SYNC n                             wait n x 10 frames
  DELAY n                            n frames more after each glyph
  CHOICE count, selected | branches  then per alternative OPTION label (2 bytes) and its GLYPH /
                                     NAME / LF, then CHOOSE; branches: bits from SELECTED_BITS of the
                                     alternatives a BRANCH follows for
  PICTURE record, speed | FADE_SYNC, change (2 bytes)
                                     load msx_scene's record with the figures of the change from none
                                     burned (msx_figures; 0xFFFF none) and fade it in ($1027 / $1029)
  FADE_OUT speed | FADE_SYNC         fade the picture out ($1028 / $102A)
  MUSIC song, frames (2 bytes)       start a song (msx_music), its volume rising over that many frames
  MUSIC_FADE level, frames (2), stop  the song's volume to level (0-128) over frames; stop at the end
  MUSIC_WAIT frames (2 bytes)         $1046 on a song: wait until it has played that long (its marker)
  PAGE n (2 bytes)                   page n starts (msx_save): save its key into bookmark 1
  SOUND k / SOUND_STOP k              start / stop effect k (msx_sfx)
  SOUND_SWITCH loop, ending, period, point, first (three words): change at the loop's next switch point
  MUSIC_SECTION song, first, period (two words): start the second part at the next boundary
  WAIT_FRAMES n (2 bytes)             wait n frames (a pause, an animation's cel)
  SOUND_WAIT k, n (2 bytes)           $1046: wait while effect k plays, until n frames from its start (its end
                                     or its next marker; gg_sfx.commands)
  SOUND_FADE_IN k, n (2 bytes)        $1043: start effect k from silence, full after n frames (msx_sfx.commands)
  SOUND_FADE_OUT k, n (2 bytes)       $1044: effect k to silence over n frames, then stop it
  SHOW change (2 bytes)               change the figures over the picture (msx_figures; $1031-$1036)
  SHOW_BLIND change (2 bytes), frames as a blind: the first of 8 steps (rows y % 8 == step, 3 frames
                                     apart) that many frames later ($102B-$1030, $00:B0BC)
  FLASH                              $103A $11: the picture from white back to its colours in 16 frames
  GRAY                               $103A $01: the picture in gray until the next picture
  DARKEN frames, after (2 bytes)     $103A $22 / $45: the screen, text too, to black over the frames, from
                                     `after` frames after the last input (the source's, measured)
  SNOW forest, counter (2) / SNOW_STOP  $103A $08 (0) / $09 (1): snow (msx_snow), the forest's wind from
                                     the counter (snow_wind: the source's $1CEC at its start); $00 stops it
  CURTAINS / CURTAINS_STOP after (2)  $103A $30: the curtains move; $00 after them stops them and blanks the
                                     picture `after` frames after the last input
  STRETCH                            $103A $06: the picture stretched down to black (151 frames)
  BLADES_CLOSE after (2) / BLADES_OPEN  $103A $1E: the blades close the picture from `after` frames after the
                                     last input; $14: the next picture opens with them (msx_blades)
  IRIS_CLOSE after (2) / IRIS_OPEN    $103A $0C / $0D: the same with the round iris (msx_blades' other tables)
  CULPRIT list, example               $103B $04 / $21: store the entered name and the result of its check
  ANSWER count                        branch on the result, carrying any remainder to another ANSWER
  WORKING mask, bits / GATE mask      update the two working flags / branch on a flag
  SHUTTER                            $103A $07: the picture closed from the bottom in blinds, to black
  MORPH map + 1 | snow << 7           before the PICTURE of a picture loaded under a $103F step below 30: its
                                     colours go through that step's map of the source's morph from black
                                     (gg_text.morph_maps; the snow's entry not, when it is shown in snow)
  WAVE                               $103A $2A: the screen sways (msx_wave) until SNOW_STOP ($00)
  CREDITS                            $103B $01: the staff roll starts (msx_credits)
  INPUT_DELAY n (2 bytes)            the next PICTURE's or FADE_OUT's fade starts no earlier than n frames
                                     after the last input (the source's first step, measured: gg_text.input_delays,
                                     as the GG's and the Mega Drive's); a FADE_OUT on a black screen drops it
  BRANCH option, bank, address (2)   after CHOOSE: when the cursor took that alternative, the program goes on
                                     there (a way that leaves the route, route_text.ways; program())
  JUMP bank, address (2 bytes)       go on there (a way rejoins the route)
  END
Picture effects are left out at this stage. A fade's speed is the source's
argument (0-127); a sync fade holds the text until it ends.
"""
import json
from pathlib import Path

from msx_picture import CROP_TOP, TEXT_INK, TEXT_SHADOW
import msx_save

X0, Y0, PITCH = 13, 13, 23
SOFT, HARD, HANG = 227, 244, 246
BOTTOM = 216                        # a line with y + 16 past this is not drawn (source y; novel.c)
GAP = 2
GLYPH_ROWS, GLYPH_W, GLYPH_H = 14, 16, 15
CURSOR_X, LABEL_X, OPTION_X = 7, 16, 32
CURSOR_ARROW, CURSOR_PAGE = 0x6F4, 0x6E4
TEXT_SELECTED = 13
SOURCE_OPEN = {0x6EB, 0x6DB, 0x6ED, 0x6EF}
SOURCE_CLOSE = {0x6E0, 0x6DF, 0x6EC, 0x6DC, 0x6EE, 0x6F0}
RECORD = 128                        # width | class << 6, 0, glyph_codes (2 x CODES_PARITY), padding
BANK = 0x4000
# Glyph masks: per glyph, for an even and an odd x, a 2-byte bitmap of the rows drawn and per row 9 bytes of
# (keep, ink, shadow): VRAM byte = (byte & keep) | (ink & colour x 0x11) | shadow. The font holds them as
# glyph_codes (blit.s makes the bytes from the codes); glyph_masks is the model.
MASK_ROW = 9 * 3
MASK_PARITY = 2 + GLYPH_H * MASK_ROW
MASK_RECORD = 2 * MASK_PARITY
GLYPHS_PER_BANK = BANK // RECORD
CODES_ROW = 4                       # a row's 8 bytes' codes, 4 bits each
CODES_PARITY = 2 + GLYPH_H * CODES_ROW
OPTION_GAP = 30                     # frames between alternatives (the source's)
BLINK = 15

(END, NEXT_BANK, LF, WAIT, CLEAR, TOP, SYNC, DELAY, NAME, CHOICE, OPTION, CHOOSE, PICTURE, FADE_OUT, MUSIC,
 MUSIC_FADE, PAGE, SOUND, SOUND_STOP, SOUND_SWITCH, WAIT_FRAMES, SHOW, SHOW_BLIND, FLASH, GRAY, DARKEN,
 SNOW, SNOW_STOP, CURTAINS, CURTAINS_STOP, STRETCH, BLADES_CLOSE, BLADES_OPEN, CREDITS, SOUND_WAIT,
 SOUND_FADE_IN, SOUND_FADE_OUT, INPUT_DELAY, BRANCH, JUMP, IRIS_CLOSE, IRIS_OPEN, SHUTTER, MORPH, WAVE, MUSIC_WAIT,
 CULPRIT, ANSWER, WORKING, GATE, MUSIC_SECTION) = range(51)
SELECTED_BITS = 3                   # of a CHOICE's second byte; the alternatives with a branch above them
EFFECT_CURTAINS, EFFECT_STRETCH = 0x30, 0x06
EFFECT_BLADES_CLOSE, EFFECT_BLADES_OPEN = 0x1E, 0x14
# Effects of the ways that leave the route: the shutter ($07: the blinds, the stretch's runtime) and the round
# iris ($0C closes, $0D opens the next picture: the blades' runtime with its own tables, msx_blades).
EFFECT_SHUTTER, EFFECT_IRIS_CLOSE, EFFECT_IRIS_OPEN = 0x07, 0x0C, 0x0D
EFFECT_WAVE = 0x2A                      # the picture sways until $00 (msx_wave)
IRIS_CLOSE_LEAD = 4                     # frames from $0C to the closing (gg_scene.IRIS_LEAD)
EFFECT_PICTURE_SPEED = 122              # the fade of an effect's own picture (the blood): the GG's
BLADE_CLOSE_LEAD = 6                    # frames from $1E to the closing when the source has no measure
EFFECT_SNOW = {0x08: 0, 0x09: 1}        # the pension's, the forest's
EFFECT_STOP = 0x00
EFFECT_FLASH, EFFECT_GRAY = 0x11, 0x01
EFFECT_DARKEN = {0x22: 42, 0x45: 112}   # frames to black (data/config/background-transition-timing.json)
TIMING = Path(__file__).resolve().parents[2] / 'data/config/background-transition-timing.json'


def snow_starts(tokens, origins, events):
    """{token index: the source's wind counter at the start} of the snows (snow_wind.start, by the cursor)."""
    import snow_wind
    return {k: snow_wind.start(events[origins[k]]['event']['source_ready_cursor'])
            for k, token in enumerate(tokens) if token[0] == 'effect' and token[1] in EFFECT_SNOW}


def effect_delays(tokens, origins, events, missing=None):
    """{token index: frames from the last input to the first step} of the picture effects the source
    was measured on (the timing table's from_input, by the command's cursor, '#n' its n-th run).
    missing: a set that gets the keys of the darkenings ($22, $45) the table has no entry for: they start
    as soon as the program reaches them, which on the stabbing ending's $45 was 1,216 frames early
    (2026-12-13), so the conversion reports them (convert.py) rather than pass them over."""
    measured = json.loads(TIMING.read_text()).get('from_input', {})
    runs, out = {}, {}
    for k, token in enumerate(tokens):
        if token[0] == 'effect' and (token[1] in EFFECT_DARKEN or token[1] in (EFFECT_STOP, 0x1E, 0x0C)):
            cursor = events[origins[k]]['event']['source_ready_cursor']['lorom']
            runs[cursor] = runs.get(cursor, 0) + 1
            key = cursor if runs[cursor] == 1 else f'{cursor}#{runs[cursor]}'
            frames = measured.get(key)
            if frames is not None:
                out[k] = frames
            elif missing is not None and token[1] in EFFECT_DARKEN and key not in measured:
                missing.add(key)
    return out
def script_start(tokens, fade_delays):
    """Frames from the press that starts the story to the source's script starting: its first picture's first
    step from that press (fade_delays, gg_text.input_delays) less the source's loading of the picture (the
    timing table's commands or backgrounds, as gg_scene's; the commands before it take no time)."""
    timing = json.loads(TIMING.read_text())
    k, token = next((k, t) for k, t in enumerate(tokens) if t[0] == 'bg')
    if k not in fade_delays:
        raise ValueError('The first picture has no measured fade')
    return fade_delays[k] - timing['commands'].get(token[4], timing['backgrounds'].get(str(token[1]), 14))


NO_MASK = 0xFFFF
FADE_SYNC = 0x80                    # PICTURE / FADE_OUT: wait until the fade ends
GLYPH = 0x80
WAIT_LINE, WAIT_PAGE, WAIT_CHOICE = 1, 2, 4
TEXT_KINDS = ('glyph', 'name', 'lf', 'para', 'wait', 'clear', 'choice')


def layout_class(code):
    """0: closing (hangs at the right edge), 1: opening (goes with the next glyph), 2: other."""
    return 1 if code in SOURCE_OPEN else 0 if code in SOURCE_CLOSE else 2


class Font:
    """The glyphs the text uses, indexed in code order."""
    def __init__(self, glyphs, codes):
        self.codes = sorted(codes)
        self.index = {c: k for k, c in enumerate(self.codes)}
        self.width, self.rows = {}, {}
        for c in self.codes:
            width, rows = glyphs[c]
            if any(rows[:2]) or any(r & 3 for r in rows):
                raise ValueError(f'Glyph {c:#x} leaves the 14-row box or its shadow columns')
            self.width[c], self.rows[c] = width, rows[2:]

    def data(self):
        out = bytearray()
        for c in self.codes:
            record = bytes([self.width[c] | layout_class(c) << 6, 0]) + glyph_codes(self.rows[c])
            out += record + bytes(RECORD - len(record))
        return bytes(out)


def cell_pixels(rows):
    """The glyph's 16 x 15 cell (rows: its 14 rows of 16 bits): {(x, y): 'ink' | 'shadow'}, the shadow
    right, down and right-down of the ink where there is none (as stamp())."""
    ink = {(x, y) for y, row in enumerate(rows) for x in range(16) if row >> (15 - x) & 1}
    cells = {p: 'ink' for p in ink}
    for x, y in ink:
        for dx, dy in ((1, 0), (0, 1), (1, 1)):
            if x + dx < GLYPH_W and y + dy < GLYPH_H:
                cells.setdefault((x + dx, y + dy), 'shadow')
    return cells


def glyph_codes(rows):
    """The font's form of glyph_masks, for an even x then an odd: the 2-byte bitmap of the rows drawn, then per row
    the codes of its first 8 bytes, 2 a byte (the left's in the high nibble): per byte its left and right
    pixels' ink, then their shadow (bits 3-0). The ninth byte has nothing (Font: the ink stays left of
    column 14)."""
    cells = cell_pixels(rows)
    out = bytearray()
    for parity in (0, 1):
        bitmap, body = 0, bytearray()
        for y in range(GLYPH_H):
            codes = []
            for j in range(9):
                kinds = [cells.get((x, y)) if 0 <= x < GLYPH_W else None for x in (2 * j - parity, 2 * j + 1 - parity)]
                codes.append((kinds[0] == 'ink') << 3 | (kinds[1] == 'ink') << 2
                             | (kinds[0] == 'shadow') << 1 | (kinds[1] == 'shadow'))
            if codes[8]:
                raise ValueError('A glyph reaches the ninth byte')
            if any(codes):
                bitmap |= 1 << y
            body += bytes(codes[k] << 4 | codes[k + 1] for k in range(0, 8, 2))
        out += bitmap.to_bytes(2, 'little') + body
    return bytes(out)


def glyph_masks(rows):
    """blit.s's masks of a glyph: for x even, then odd, the rows' bitmap and (keep, ink, shadow) per byte."""
    cells = cell_pixels(rows)
    out = bytearray()
    for parity in (0, 1):
        bitmap, body = 0, bytearray()
        for y in range(GLYPH_H):
            if any((x, y) in cells for x in range(GLYPH_W)):
                bitmap |= 1 << y
            for j in range(9):
                keep, ink, shadow = 0xFF, 0, 0
                for shift, x in ((4, 2 * j - parity), (0, 2 * j + 1 - parity)):
                    kind = cells.get((x, y)) if 0 <= x < GLYPH_W else None
                    if kind:
                        keep &= ~(0xF << shift) & 0xFF
                    if kind == 'ink':
                        ink |= 0xF << shift
                    elif kind == 'shadow':
                        shadow |= TEXT_SHADOW << shift
                body += bytes([keep, ink, shadow])
        out += bitmap.to_bytes(2, 'little') + body
    return bytes(out)


def used_codes(tokens, names):
    used = {CURSOR_ARROW, CURSOR_PAGE} | {c for n in names for c in n}
    for token in tokens:
        if token[0] == 'glyph':
            used.add(token[1])
        elif token[0] == 'choice':
            for label, body in token[2]:
                used.add(label)
                used.update(p[1] for p in body if p[0] == 'glyph')
    return used


def next_text(tokens, start):
    """The kind of the first text token from `start` (None at the end)."""
    return next((t[0] for t in tokens[start:] if t[0] in TEXT_KINDS), None)


def wait_flags(tokens, index):
    kind = tokens[index][0]
    following = next_text(tokens, index + 1)
    return ((WAIT_LINE if kind == 'para' else 0) | (WAIT_PAGE if following == 'clear' else 0)
            | (WAIT_CHOICE if following == 'choice' else 0))


def program(tokens, font, pictures=None, music=None, pages=None, positions=None, sounds=None, figures=None,
            delays=None, fade_delays=None, snow_starts=None, branches=(), places=None, morphs=(), snowy=(),
            shares=None, links=None, offsets=None):
    """pictures: {picture: msx_scene record}; figures: msx_figures' commands (one per 'bg', 'bg_out',
    'figure' and 'effect' token: the changes it makes and the frames after each); music: msx_music.commands() (one per 'audio' token);
    without them the pictures or the songs are left out. pages: {clear token index: page number}
    (msx_save.pages): a PAGE follows that CLEAR, and positions (a list) gets each PAGE's (bank from
    the program's first, window address). delays: effect_delays(); fade_delays: {'bg' / 'bg_out' token
    index: frames from the last input to the source's first step} (gg_text.input_delays) for INPUT_DELAY;
    snow_starts: {snow 'effect' token index: the wind's counter at its start} (snow_starts()).
    branches: the ways that leave the route (route_text.ways()[1:], in that order), each a dict of its `way`
    and its own whole tokens' music, sounds, figures, delays, fade_delays and snow_starts, and `pages`: its
    own pages' {clear token index: page number} (numbered on from the route's; positions gets them in turn). Their own tokens
    follow the route's END, each to an END or, when the way rejoins the route (Way.merge), to JUMP bank,
    address: the route's code from the token it rejoins at. The choice a way leaves from has, after CHOOSE,
    BRANCH alternative, bank (from the program's first), address (2 bytes) for each way leaving there, and
    those alternatives as bits from SELECTED_BITS of CHOICE's second byte: the button goes on from them too.
    places: gets {way: where its own code starts}. morphs: the $103F steps below 30 the ways use, in the order
    of their maps (gg_text.morph_steps); snowy: the pictures shown in snow (msx_figures' 'snowy')."""
    out = bytearray()
    pages = pages or {}
    if links is not None:
        leaving = {here: [(option, dest) for option, dest in sorted(edges.items())
                          if dest != (here[0], here[1] + 1)] for here, edges in links.items()}
    else:
        leaving = {}
        for number, branch in enumerate(branches, 1):
            way = branch['way']
            leaving.setdefault((way.parent, way.start - 1), []).append((way.option, (number, way.start)))
    jumps, at_of = [], []               # patch after all the ways, including forward references
    starts = {}                         # way: where its own code starts

    def emit(*values):
        if len(out) % BANK + len(values) + 1 > BANK:
            out.append(NEXT_BANK)
            out.extend(bytes(-len(out) % BANK))
        out.extend(values)

    def show(steps):
        for change, frames, *blind in steps:
            if change != NO_MASK and blind and blind[0] is not None:
                emit(SHOW_BLIND, change & 0xFF, change >> 8, min(blind[0], 255))
            elif change != NO_MASK:
                emit(SHOW, change & 0xFF, change >> 8)
            if frames:
                emit(WAIT_FRAMES, frames >> 8, frames & 0xFF)

    def glyph(code):
        index = font.index[code]
        emit(GLYPH | index >> 8, index & 0xFF)

    def lower(number, tokens, start, music, sounds, figures, delays, fade_delays, snow_starts, share=None):
        """Way `number`'s own tokens (from `start`; the commands are its whole tokens'). One that rejoins the
        route stops at tokens[merge] and jumps to the route's token `rejoin`."""
        at_of.append({})
        music = iter(music) if music is not None else None
        sounds = iter(sounds) if sounds is not None else None
        figures = iter(figures) if figures is not None else None
        curtains = False
        step = msx_save.MORPH_FULL          # $103F's, for the pictures loaded from here
        marks = pages if number == 0 else branches[number - 1].get('pages') or {}

        def input_delay(index):
            if index in (fade_delays or {}):
                frames = fade_delays[index]
                if not 0 <= frames < 0xFFFF:
                    raise ValueError(f'Invalid fade timing at token {index}')
                emit(INPUT_DELAY, frames >> 8, frames & 0xFF)

        def morph(picture):
            arg = msx_save.morph_arg(step, picture, morphs, snowy)
            if arg:
                emit(MORPH, arg)

        text_on = faded = False              # glyphs on the page; the picture faded out (for CULPRIT)
        for index, token in enumerate(tokens):
            if index >= start:
                at_of[number][index] = len(out)
            if share and index == share[2]:
                emit(JUMP, 0, 0, 0)
                jumps.append((len(out) - 3, share[:2]))
                return
            kind = token[0]
            if kind == 'morph':
                step = token[1]
            if kind == 'culprit' and index >= start and (text_on or not faded):
                raise ValueError(f'The culprit\'s name entry at token {index} comes with text on the page or a '
                                 'picture shown (the MSX draws it over a black screen with no text)')
            if kind in ('glyph', 'name', 'lf'):
                text_on = True
            elif kind in ('clear', 'choice'):
                text_on = False             # a choice clears the page once it is made
            elif kind == 'bg_out':
                faded = True
            elif kind == 'bg':
                faded = False
            if index < start:
                # before its own: the commands of the tokens are taken, the state they leave kept
                if kind in ('bg', 'bg_out', 'figure', 'effect') and figures is not None:
                    next(figures)
                if kind == 'audio':
                    if music is not None:
                        next(music)
                    if sounds is not None:
                        next(sounds)
                if kind == 'effect' and token[1] == EFFECT_CURTAINS:
                    curtains = True
                elif kind == 'effect' and token[1] == EFFECT_STOP:
                    curtains = False
                continue
            if kind == 'glyph':
                glyph(token[1])
            elif kind == 'name':
                emit(NAME, token[1])
            elif kind == 'lf':
                emit(LF)
            elif kind in ('para', 'wait'):
                emit(WAIT, wait_flags(tokens, index))
            elif kind == 'clear':
                emit(CLEAR)
                if index in marks:
                    emit(PAGE, marks[index] & 0xFF, marks[index] >> 8)
                    at = len(out) - 3
                    if positions is not None:
                        positions.append((at // BANK, 0x8000 + at % BANK))
            elif kind == 'top':
                emit(TOP, token[1])
            elif kind == 'sync':
                emit(SYNC, min(token[1], 255))
            elif kind == 'delay':
                emit(DELAY, token[1])
            elif kind == 'bg' and pictures is not None:
                steps = next(figures)['steps'] if figures is not None else [(NO_MASK, 0)]
                first, frames = steps[0][:2]
                input_delay(index)
                morph(token[1])
                emit(PICTURE, pictures[token[1]], min(token[2], 127) | (FADE_SYNC if token[3] else 0),
                     first & 0xFF, first >> 8)
                show([(NO_MASK, frames)] + steps[1:])
            elif kind == 'bg_out' and pictures is not None:
                if figures is not None:
                    next(figures)
                input_delay(index)
                emit(FADE_OUT, min(token[1], 127) | (FADE_SYNC if token[2] else 0))
            elif kind in ('figure', 'effect') and figures is not None:
                command = next(figures)
                if command.get('picture') is not None and pictures is not None and command['steps']:
                    # an effect's own picture (the red noise, the blood): loaded like a background's, with its
                    # first state, and faded in at once; its other states follow
                    first, frames = command['steps'][0][:2]
                    morph(command['picture'])
                    # the red noise brightens as the source's from the input (scene.c, NOISE_RECORD: its speed
                    # is not read), and the text waits for it
                    emit(PICTURE, pictures[command['picture']], EFFECT_PICTURE_SPEED | FADE_SYNC,
                         first & 0xFF, first >> 8)
                    show([(NO_MASK, frames)] + command['steps'][1:])
                else:
                    show(command['steps'])
            if kind == 'effect' and pictures is not None:
                if token[1] == EFFECT_FLASH:
                    emit(FLASH)
                elif token[1] == EFFECT_GRAY:
                    emit(GRAY)
                elif token[1] in EFFECT_DARKEN:
                    after = min((delays or {}).get(index, 0), 0xFFFF)
                    emit(DARKEN, EFFECT_DARKEN[token[1]], after >> 8, after & 0xFF)
                elif token[1] in EFFECT_SNOW:
                    counter = (snow_starts or {}).get(index, 0)
                    emit(SNOW, EFFECT_SNOW[token[1]], counter & 0xFF, counter >> 8)
                elif token[1] == EFFECT_CURTAINS:
                    emit(CURTAINS)
                    curtains = True
                elif token[1] in (EFFECT_STRETCH, EFFECT_SHUTTER):
                    emit(STRETCH if token[1] == EFFECT_STRETCH else SHUTTER)
                elif token[1] == EFFECT_BLADES_CLOSE:
                    after = min((delays or {}).get(index, BLADE_CLOSE_LEAD), 0xFFFF)
                    emit(BLADES_CLOSE, after >> 8, after & 0xFF)
                elif token[1] == EFFECT_IRIS_CLOSE:
                    after = min((delays or {}).get(index, IRIS_CLOSE_LEAD), 0xFFFF)
                    emit(IRIS_CLOSE, after >> 8, after & 0xFF)
                elif token[1] in (EFFECT_BLADES_OPEN, EFFECT_IRIS_OPEN):
                    emit(BLADES_OPEN if token[1] == EFFECT_BLADES_OPEN else IRIS_OPEN)
                elif token[1] == EFFECT_WAVE:
                    emit(WAVE)
                elif token[1] == EFFECT_STOP:
                    emit(SNOW_STOP)
                    if curtains:
                        after = min((delays or {}).get(index, 0), 0xFFFF)
                        emit(CURTAINS_STOP, after >> 8, after & 0xFF)
                        curtains = False
            elif kind == 'audio':
                command = next(music) if music is not None else None
                if command and command[0] == 'play':
                    emit(MUSIC, command[1], command[2] >> 8, command[2] & 0xFF)
                elif command and command[0] == 'fade':
                    emit(MUSIC_FADE, command[1], command[2] >> 8, command[2] & 0xFF, command[3])
                elif command and command[0] == 'wait':
                    emit(MUSIC_WAIT, command[1] >> 8, command[1] & 0xFF)
                elif command and command[0] == 'section':
                    emit(MUSIC_SECTION, command[1], command[2] >> 8, command[2] & 255, command[3] >> 8, command[3] & 255)
                elif command:
                    raise ValueError(f'Unknown music command {command}')
                effect = next(sounds) if sounds is not None else None
                if command:
                    effect = None               # the songs' command: the sound is a song here, not an effect
                if effect and effect[0] == 'sound':
                    emit(SOUND, effect[1])
                elif effect and effect[0] == 'sound_stop':
                    emit(SOUND_STOP, effect[1])
                elif effect and effect[0] == 'sound_switch':
                    _, loop, ending, period, point, first = effect
                    emit(SOUND_SWITCH, loop, ending, period >> 8, period & 255, point >> 8, point & 255,
                         first >> 8, first & 255)
                elif effect and effect[0] in ('sound_fade_in', 'sound_fade_out'):
                    frames = min(effect[2], 65535)
                    emit(SOUND_FADE_IN if effect[0] == 'sound_fade_in' else SOUND_FADE_OUT, effect[1], frames >> 8,
                         frames & 0xFF)
                elif effect and effect[0] == 'sound_wait':
                    frames = min(effect[2], 65535)
                    emit(SOUND_WAIT, effect[1], frames >> 8, frames & 0xFF)
                elif effect and effect[0] == 'pause':
                    frames = min(effect[1], 65535)
                    emit(WAIT_FRAMES, frames >> 8, frames & 0xFF)
            elif kind == 'credits' and pictures is not None:
                emit(CREDITS)
            elif kind == 'culprit':
                emit(CULPRIT, token[1], token[2])
            elif kind == 'working':
                emit(WORKING, token[1], token[1] * token[2])
            elif kind == 'answer':
                emit(ANSWER, token[2])
            elif kind == 'gate':
                emit(GATE, token[3])
            elif kind == 'choice':
                left = leaving.get((number, index), [])
                if len(token[2]) > 8 - SELECTED_BITS:
                    raise ValueError('Too many alternatives for the choice byte')
                emit(CHOICE, len(token[2]), token[1] | sum(1 << SELECTED_BITS + option for option, _ in left))
                for label, body in token[2]:
                    index_ = font.index[label]
                    emit(OPTION, index_ >> 8, index_ & 0xFF)
                    for part in body:
                        if part[0] == 'glyph':
                            glyph(part[1])
                        elif part[0] == 'name':
                            emit(NAME, part[1])
                        else:
                            emit(LF)
                emit(CHOOSE)
            if kind in ('choice', 'gate', 'answer'):
                for option, taken in leaving.get((number, index), []):
                    emit(BRANCH, option, 0, 0, 0)
                    jumps.append((len(out) - 3, taken))
        at_of[number][len(tokens)] = len(out)
        emit(END)

    lower(0, tokens, 0, music, sounds, figures, delays, fade_delays, snow_starts)
    for number, branch in enumerate(branches, 1):
        way = branch['way']
        starts[number] = len(out)          # (a NEXT_BANK there is followed, as anywhere)
        share = shares[number] if shares else (0, way.rejoin, way.merge) if way.merge is not None else None
        lower(number, way.tokens, way.start, branch.get('music'), branch.get('sounds'), branch.get('figures'),
              branch.get('delays'), branch.get('fade_delays'), branch.get('snow_starts'), share)
    for pos, (number, index) in jumps:
        at = at_of[number][index]
        out[pos:pos + 3] = bytes([at // BANK, at % BANK & 0xFF, 0x80 | at % BANK >> 8])
    if offsets is not None:
        offsets.extend(at_of)
    if places is not None:
        places.update(starts)
    if font.index and max(font.index.values()) >= 0x8000:
        raise ValueError('Too many glyphs')
    return bytes(out)


def stamp(screen, font, code, x, y, ink=TEXT_INK):
    """Draw glyph `code` at source (x, y) into screen (a dict {(x, y): colour} in screen pixels)."""
    y -= CROP_TOP
    cells = {}
    rows = font.rows[code]
    for gy, row in enumerate(rows):
        for gx in range(16):
            if row >> (15 - gx) & 1:
                cells[(x + gx, y + gy)] = ink
    for (px, py) in list(cells):
        for dx, dy in ((1, 0), (0, 1), (1, 1)):
            cells.setdefault((px + dx, py + dy), TEXT_SHADOW)
    for p, c in cells.items():
        if 0 <= p[0] < 256 and 0 <= p[1] < 212:
            screen[p] = c


class Layout:
    """The runtime's layout (text.c), giving the screen at every button wait."""
    def __init__(self, font, names, render=True):
        self.render = render
        self.font, self.names = font, names
        self.screen = {}
        self.shots = []                         # per wait: (screen copy, cursor (code, x, y))
        self.chosen = []                        # per choice: the same as it is pressed (the route's alternative)
        self.chosen_bare = []                   # ... without the arrow (it blinks)
        self.indent = X0
        self.clipped = 0                        # glyphs below the screen (the runtime leaves them out)
        self.home()

    def home(self):
        self.x, self.y, self.edge, self.pending = X0, Y0, False, None
        self.end = (X0, Y0)

    def newline(self):
        self.y += PITCH
        self.x, self.edge = self.indent, False

    def put(self, code, ink=TEXT_INK):
        if self.y + 16 <= BOTTOM:
            if self.render:
                stamp(self.screen, self.font, code, self.x, self.y, ink)
        else:
            self.clipped += 1
        self.x += self.font.width[code] + GAP
        self.end = (self.x, self.y)

    def glyph(self, code, ink=TEXT_INK):
        width = self.font.width[code]
        if self.pending is not None:
            pending, self.pending = self.pending, None
            self.edge = True
            if self.x + self.font.width[pending] + width >= HARD:
                self.newline()
            self.put(pending, ink)
            self.put(code, ink)
        elif not self.edge:
            self.edge = self.x + width >= SOFT
            self.put(code, ink)
        else:
            kind = layout_class(code)
            if kind == 1:
                self.pending = code
            elif kind == 0:
                self.put(code, ink)
                self.x = HANG
                self.end = (HANG, self.y)
            else:
                if self.x + width >= HARD:
                    self.newline()
                self.put(code, ink)

    def flush(self, new_line_first, ink=TEXT_INK):
        if self.pending is not None:
            pending, self.pending = self.pending, None
            if new_line_first:
                self.newline()
            self.put(pending, ink)

    def cursor(self, flags):
        if flags & WAIT_PAGE:
            x, y = self.end
            if x >= HARD and y + PITCH + 16 <= BOTTOM:
                return CURSOR_PAGE, X0, y + PITCH
            return CURSOR_PAGE, x, y
        if flags & WAIT_CHOICE and self.x == X0:
            return CURSOR_ARROW, LABEL_X, self.y
        return CURSOR_ARROW, self.x, self.y

    def wait(self, flags):
        self.flush(not flags & WAIT_LINE)
        if flags & WAIT_LINE:
            self.newline()
        if not self.render:
            return
        code, x, y = self.cursor(flags)
        shot = dict(self.screen)
        if y + 16 <= BOTTOM:
            stamp(shot, self.font, code, x, y)
        self.shots.append((shot, (code, x, y)))

    def option(self, label, body, ink=TEXT_INK):
        self.x, self.edge = LABEL_X, False
        self.put(label, ink)
        self.x, self.indent = OPTION_X, OPTION_X
        for part in body:
            if part[0] == 'glyph':
                self.glyph(part[1], ink)
            elif part[0] == 'name':
                for c in self.names[part[1]]:
                    self.glyph(c, ink)
            else:
                self.flush(False, ink)
                self.newline()
        self.flush(False, ink)
        self.newline()
        self.indent = X0

    def choice(self, selected, options):
        self.flush(False)
        if self.x != X0:
            self.newline()
        tops = []
        for label, body in options:
            tops.append(self.y)
            self.option(label, body)
        white = dict(self.screen)
        for k, at in ((0, self.shots), (selected, self.chosen)):
            # the cursor's alternative in the selected colour with the arrow: on the first as the wait
            # begins (the source's), on the fixed route's when it is pressed
            self.screen = dict(white)
            self.y = tops[k]
            self.option(*options[k], ink=TEXT_SELECTED)
            if at is self.chosen:
                self.chosen_bare.append(dict(self.screen))
            shot = dict(self.screen)
            stamp(shot, self.font, CURSOR_ARROW, CURSOR_X, tops[k])
            at.append((shot, (CURSOR_ARROW, CURSOR_X, tops[k])))
        self.screen = {}                        # the source clears the page once a choice is made
        self.home()

    def run(self, tokens):
        for index, token in enumerate(tokens):
            kind = token[0]
            if kind == 'glyph':
                self.glyph(token[1])
            elif kind == 'name':
                for c in self.names[token[1]]:
                    self.glyph(c)
            elif kind == 'lf':
                self.flush(False)
                self.newline()
            elif kind in ('para', 'wait'):
                self.wait(wait_flags(tokens, index))
            elif kind == 'clear':
                self.flush(True)
                self.screen = {}
                self.home()
            elif kind == 'top':
                self.y = token[1]
            elif kind == 'choice':
                self.choice(token[1], token[2])
        return self.shots


def build(output, tokens, glyphs, names, pictures=None, music=None, pages=None, sounds=None, figures=None,
          delays=None, fade_delays=None, snow_starts=None, branches=(), morphs=(), snowy=(),
          ways=None, shares=None, links=None, coverage=None, rom=None):
    """Write font.bin and text.bin into output; returns (streams, defines, report).
    pictures: {picture: msx_scene record} for PICTURE; music: msx_music.commands() for MUSIC;
    pages: msx_save.pages() for PAGE (the report's 'page_positions'); branches: program()'s (the ways that
    leave the route; the report's 'branches': per way its parent, the number of its choice among its tokens'
    choices, the alternative, and where its own code starts)."""
    output.mkdir(parents=True, exist_ok=False)
    extra, entry = [], []
    if rom is not None:
        import gg_text, msx_culprit, msx_names, profile_source
        extra = sorted(msx_culprit.story_codes(rom))
        # every glyph a name can take (the name entry's tables, its empty place: msx_names, names.c)
        entry = msx_names.table_codes(rom) + [profile_source.table(rom)['placeholder']]
    font = Font(glyphs, set(extra).union(entry, used_codes(tokens, names),
                                         *(used_codes(b['way'].tokens, names) for b in branches)))
    # the widest names the entries can make (the hero's and the heroine's since 2026-12-15) must keep the text on the screen
    widest = [[max(set(extra) | set(entry), key=font.width.get)] * 6] if extra else []
    sample = widest * 5 if extra else names
    for number, own in enumerate([tokens] + [b['way'].tokens[b['way'].start:] for b in branches]):
        layout = Layout(font, sample, render=False)
        layout.run(own)
        if layout.clipped:
            raise ValueError(f'{layout.clipped} glyphs fall below the screen on way {number}')
    positions, places, offsets = [], {}, []
    marks = {page[0]: n for n, page in enumerate(pages or [])}
    data, text = font.data(), program(tokens, font, pictures, music, marks, positions, sounds, figures, delays,
                                              fade_delays, snow_starts, branches, places, morphs, snowy, shares, links, offsets)
    (output / 'font.bin').write_bytes(data)
    (output / 'text.bin').write_bytes(text)
    report = dict(glyphs=len(font.codes), font_bytes=len(data), text_bytes=len(text),
                  waits=sum(1 for t in tokens if t[0] in ('para', 'wait')) + sum(1 for t in tokens if t[0] == 'choice'),
                  codes=font.codes, page_positions=positions,
                  branches=[dict(parent=b['way'].parent, option=b['way'].option, start=b['way'].start,
                                 choice=sum(1 for t in b['way'].tokens[:b['way'].start] if t[0] == 'choice') - 1,
                                 merge=b['way'].merge, tokens=len(b['way'].tokens),
                                 bank=places[n] // BANK, address=0x8000 + places[n] % BANK,
                                 waits=sum(1 for t in b['way'].tokens[b['way'].start:b['way'].merge]
                                           if t[0] in ('para', 'wait', 'choice')))
                            for n, b in enumerate(branches, 1)])
    if ways is not None:
        report.update(shares=shares, coverage=coverage, culprit=list(gg_text.answer_paths(
            ways, offsets, links, msx_culprit.Parts(rom, glyphs), profile_source.culprit(rom), text,
            msx_culprit.culprit_keys, NEXT_BANK)))
    (output / 'text.json').write_text(json.dumps(report, indent=2) + '\n')
    defines = dict(TEXT_OPTION_GAP=OPTION_GAP, TEXT_BLINK=BLINK,
                   TEXT_CURSOR_ARROW=font.index[CURSOR_ARROW], TEXT_CURSOR_PAGE=font.index[CURSOR_PAGE],
                   GLYPHS_PER_BANK=GLYPHS_PER_BANK, CROP_TOP=CROP_TOP)
    if extra:
        if len(extra) > 255:
            raise ValueError('The bookmark needs one byte per name glyph')
        defines['STORED_GLYPHS'] = '{65535,' + ','.join(str(font.index[c]) for c in extra) + '}'
    return {'font': data, 'text': text}, defines, report
