#!/usr/bin/env python3
"""The culprit's name entry in the story, for the MSX (docs/msx.md, docs/profile.md#犯人の名前入力).

The source's $103B $04 opens it: a screen of its own (black, no picture) with the hiragana table, the
name's six places and the buttons down the right, written vertically. SCREEN5 is as wide as the source, so
the MSX shows that screen as it is, in the source's own coordinates (rows CROP_TOP.. of its 224):

- BG2: the source's UI tiles (profile_source.UI_TILES, 2 bits a pixel: clear, dark, gray, white) at the
  tiles the Mega Drive version places them (the frames of the name and of the table, the "culprit" label,
  the buttons; checked against the source's screen, MesenCE 2026-12-11).
- BG3: the glyphs of the table and of the name's places (the font's, ink (27, 27, 26) and no shadow),
  each centred in its 16 pixels as its width and a pixel (the source's: (15 - width) / 2 from the cell's
  left), its box's top GLYPH_TOP above the cell's.
- The cursors, sprites between the two: on the table's cell a box like the reading heads' (white top and
  left, dark bottom and right, the cursor's colour inside; the T_HEAD tiles), on the name's place a square
  of the cursor's colour, on a button its tiles' clear pixels in the cursor's colour. All of them are
  one pixel left of and above the cell. The cursor's colour is gray for the first PULSE_GRAY frames, then
  goes through gg_names.PULSE (60 frames a turn).

screen() draws it (palette entries, ENTRY_COLOURS) for a state. The converter puts the screen without
cursors and with the places empty (the placeholder in each) into the stream as msx_runs codes; the runtime
(profile.c's profile_culprit) loads it into the page it shows and into the page it keeps, and draws the
cursors over the one shown with the VDP: a cursor's colour or box with LMMV, then that rectangle of the
kept page laid over it with TIMP (entry 0, the background, left out), so the glyphs stay above it as on
the source; without the cursor the rectangle is copied back from the kept page. A typed glyph is the
table cell's rectangle laid over its place, black first. This needs every cell's glyph within its cursor's
rectangle and nothing else there (layout_checks).

"End" (the button, or RETURN for the source's Start) returns the source's answer and the name for later
text: the person's first listed name on a match, the typed name otherwise. Entry models it in source
codes; culprit_keys() gives the keys to reach each answer, including no match.

The stream: the header (HEADER_FIELDS, words), the palettes, the pulse, the hiragana table, the check's
tables (culprit.c's: words, then the lists' results), then the screen's codes (one bank). As on the Game
Gear, the runtime types and checks in the story font's indices so the name is ready to print.
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx'), str(ROOT / 'converter/gg')]
import profile_source  # noqa: E402
import msx_front  # noqa: E402
import msx_picture  # noqa: E402
import msx_runs  # noqa: E402
import msx_video as video  # noqa: E402
import gg_names  # noqa: E402
import gg_profile  # noqa: E402

BANK = 0x4000
END = 0xFF                              # the codes' end (out.s's vdp_unpack)
SOURCE_HEIGHT = 224
TOP = msx_picture.CROP_TOP              # the source's row shown on the MSX's first

# The source's layout (tiles of 8 pixels; profile.c of the Mega Drive version has the same).
UI_ROW = 0x10                           # the tile below in the UI sheet
FRAME_TILES = dict(top_left=0x0A4, top=0x0A5, left=0x0A6, top_right=0x0A7, bottom_left=0x0A8, right=0x0A9,
                   bottom=0x0AA, bottom_right=0x0AB)
FRAMES = ((8, 2, 23, 5), (5, 6, 26, 25))           # the name's and the table's: left, top, right, bottom
LABEL = (0x0BA, 4, 2, 2, 2)                        # "culprit": first tile, across, down, column, row
HEAD = 0x08E                                       # the reading head's box (2 x 2 tiles): the table's cursor
BUTTON_COLUMN = 28
BUTTONS = ((0x046, 6, 6), (0x044, 12, 6), (0x06A, 18, 4), (0x000, 23, 4))   # space, back, clear, end: first tile,
#                                                                              row, rows (2 tiles across)
SPACE, BACK, CLEAR, FINISH = range(4)
BUTTON_GRID_ROW = (0, 3, 6, 8)         # left from a button: this row's last cell (the source)
GRID_X, GRID_Y, COLUMNS, ROWS = 48, 56, 10, 9
NAME_X, NAME_Y, PLACES = 80, 24, 6
CELL = 16
GLYPH_TOP = 3                           # a glyph's 16 rows start this far above its cell (BG3 a line down)
CURSOR_SHIFT = 1                        # the cursors are a pixel left of and above their cell
TYPED_SPACE = 0                         # an empty cell, or the space button, types this (no glyph)

BLACK, DARK, GRAY, WHITE, INK, CURSOR = range(6)
UI_COLOURS = (BLACK, DARK, GRAY, WHITE)
ENTRY_COLOURS = {BLACK: (0, 0, 0), DARK: (8, 8, 8), GRAY: (15, 15, 15), WHITE: (31, 31, 31), INK: (27, 27, 26),
                 CURSOR: (15, 15, 15)}
PULSE_GRAY = 3                          # frames the cursor is gray when the screen shows (then gg_names.PULSE)
# Frames from the story's command (C) and from the end key (E) (MesenCE, 2026-12-11, as gg_profile.FRAMES):
# the screen shows at C + SHOW, the cursors go at E + CURSORS, black at E + BLACK, the story goes on at E + RESUME.
SHOW, CURSORS_GO, BLACK_AT, RESUME = 40, 2, 4, 25
HEADER_FIELDS = ('palette', 'after', 'pulse', 'pulse_steps', 'hiragana', 'drop', 'suffixes', 'names', 'separator',
                 'results', 'lists', 'people', 'space', 'screen')


def cell_box(row, column):
    """(x, y) of a table cell's cursor rectangle (16 x 16), source pixels."""
    return GRID_X - CURSOR_SHIFT + 16 * column, GRID_Y - CURSOR_SHIFT + 16 * row


def place_box(place):
    return NAME_X - CURSOR_SHIFT + 16 * place, NAME_Y - CURSOR_SHIFT


def button_box(button):
    first, row, rows = BUTTONS[button]
    return 8 * BUTTON_COLUMN, 8 * row, 16, 8 * rows


class Parts:
    """What screen() draws from: the UI tiles, the glyphs (code: (width, 16 rows of 16 bits)), the tables."""

    def __init__(self, rom, glyphs):
        self.tiles = gg_names.ui_tiles(rom)
        table = profile_source.table(rom)
        self.hiragana = table['hiragana']
        self.placeholder = table['placeholder']
        self.glyphs = glyphs
        missing = [c for c in self.hiragana + [self.placeholder] if c != TYPED_SPACE and c not in glyphs]
        if missing:
            raise ValueError(f'The font lacks the name entry\'s glyphs {missing}')


def ui(image, tiles, first, column, row, across=1, down=1, colours=UI_COLOURS):
    for r in range(down):
        for c in range(across):
            values = tiles[first + r * UI_ROW + c]
            image[8 * (row + r):8 * (row + r) + 8, 8 * (column + c):8 * (column + c) + 8] = np.array(colours)[values]


def glyph(image, parts, code, x, y):
    """The glyph of `code` centred in the CELL pixels from x, its box's top GLYPH_TOP above y (ink, no shadow)."""
    if code == TYPED_SPACE:
        return
    width, rows = parts.glyphs[code]
    left = x + (CELL - 1 - width) // 2
    for k, bits in enumerate(rows):
        for b in range(16):
            if bits >> (15 - b) & 1:
                image[y - GLYPH_TOP + k, left + b] = INK


def frame(image, tiles, left, top, right, bottom):
    ft = FRAME_TILES
    ui(image, tiles, ft['top_left'], left, top)
    ui(image, tiles, ft['top_right'], right, top)
    ui(image, tiles, ft['bottom_left'], left, bottom)
    ui(image, tiles, ft['bottom_right'], right, bottom)
    for c in range(left + 1, right):
        ui(image, tiles, ft['top'], c, top)
        ui(image, tiles, ft['bottom'], c, bottom)
    for r in range(top + 1, bottom):
        ui(image, tiles, ft['left'], left, r)
        ui(image, tiles, ft['right'], right, r)


def head_box(tiles):
    """The table's cursor (16 x 16 entries): the reading head's tiles, clear as the cursor's colour."""
    box = np.zeros((16, 16), dtype=np.int64)
    ui(box, tiles, HEAD, 0, 0, 2, 2, (CURSOR, DARK, CURSOR, WHITE))
    return box


def box_shape():
    """The head box as the runtime draws it: white top and left, dark bottom and right, the cursor inside."""
    box = np.full((16, 16), CURSOR, dtype=np.int64)
    box[0, :] = WHITE
    box[:, 0] = WHITE
    box[15, 1:] = DARK
    box[:, 15] = DARK
    return box


def screen(parts, state=None):
    """The entry (source rows, palette entries) for a state: name (6 codes or None), place, row, column
    (COLUMNS: the buttons), side (the button there), cursors (False: none). None: the stream's screen,
    without cursors and with the places empty."""
    state = state or dict(name=[None] * PLACES, place=0, row=0, column=0, side=0, cursors=False)
    image = np.zeros((SOURCE_HEIGHT, 256), dtype=np.int64)
    for f in FRAMES:
        frame(image, parts.tiles, *f)
    first, across, down, column, row = LABEL
    ui(image, parts.tiles, first, column, row, across, down)
    cursors = state.get('cursors', True)
    for b, (first, row, rows) in enumerate(BUTTONS):
        lit = cursors and state['column'] == COLUMNS and state['side'] == b
        ui(image, parts.tiles, first, BUTTON_COLUMN, row, 2, rows,
           (CURSOR if lit else BLACK, DARK, GRAY, WHITE))
    if cursors and state['column'] < COLUMNS:
        x, y = cell_box(state['row'], state['column'])
        image[y:y + 16, x:x + 16] = head_box(parts.tiles)
    if cursors:
        x, y = place_box(state['place'])
        image[y:y + 16, x:x + 16] = CURSOR
    for r in range(ROWS):
        for c in range(COLUMNS):
            glyph(image, parts, parts.hiragana[r * COLUMNS + c], GRID_X + 16 * c, GRID_Y + 16 * r)
    for p, code in enumerate(state['name']):
        glyph(image, parts, parts.placeholder if code is None else code, NAME_X + 16 * p, NAME_Y)
    return image


def layout_checks(parts):
    """What the runtime's drawing takes for granted: each cell's and place's glyph within its cursor's
    rectangle, nothing else of the screen there, the head box as the runtime draws it."""
    if not np.array_equal(head_box(parts.tiles), box_shape()):
        raise ValueError('The reading head\'s tiles are not the box the runtime draws')
    plain = screen(parts)
    boxes = [cell_box(r, c) for r in range(ROWS) for c in range(COLUMNS)] + [place_box(p) for p in range(PLACES)]
    for k, (x, y) in enumerate(boxes):
        alone = np.zeros_like(plain)
        code = parts.hiragana[k] if k < ROWS * COLUMNS else parts.placeholder
        cx, cy = (GRID_X + 16 * (k % COLUMNS), GRID_Y + 16 * (k // COLUMNS)) if k < ROWS * COLUMNS else \
            (NAME_X + 16 * (k - ROWS * COLUMNS), NAME_Y)
        glyph(alone, parts, code, cx, cy)
        inside = np.zeros(plain.shape, dtype=bool)
        inside[y:y + 16, x:x + 16] = True
        if (alone & ~inside).any() or not np.array_equal(plain[inside], alone[inside]):
            raise ValueError(f'A glyph of the name entry is not alone in its cursor\'s rectangle ({x}, {y})')
    for b in range(len(BUTTONS)):
        x, y, w, h = button_box(b)
        if x % 2 or w % 2:
            raise ValueError('A button is not on whole bytes')
    top = min(y for _, y in boxes)
    if top < TOP or max(y for _, y in boxes) + 16 > TOP + video.HEIGHT:
        raise ValueError('The name entry\'s cursors leave the MSX\'s rows')


class Entry:
    """The entry's state as the runtime moves it (the source's moves, as the Mega Drive's profile.c editName
    has them for the culprit): keys up, down, left, right, one (A: space or the button), two (B: ESC, back)
    and end (RETURN, the source's Start). culprit: (check, list). Each press returns the sounds it plays
    ('decide', 'switch'). On "end", answer and stored are the result and the six codes the story keeps."""

    def __init__(self, parts, culprit):
        self.parts, self.culprit = parts, culprit
        self.name = [None] * PLACES
        self.place = self.row = self.column = self.side = 0
        self.ended = False
        self.answer = self.stored = None

    def state(self):
        return dict(name=list(self.name), place=self.place, row=self.row, column=self.column, side=self.side,
                    cursors=not self.ended)

    def put(self, code, sounds):
        if self.name[PLACES - 1] is not None:
            return False
        self.name[self.place] = code
        if self.place + 1 < PLACES:
            self.place += 1
        sounds.append('decide')
        return True

    def back(self, sounds):
        if self.name[self.place] is None and self.place > 0:
            self.place -= 1
        if self.name[self.place] is None:
            return
        self.name[self.place] = None
        sounds.append('switch')

    def end(self, sounds):
        if self.name[0] is not None:
            sounds.append('decide')
        check, list_index = self.culprit
        typed = [profile_source.CULPRIT_END if c is None else c for c in self.name]
        self.answer, self.stored = profile_source.culprit_check(check, list_index, typed)
        self.ended = True

    def press(self, key):
        sounds = []
        if key == 'end':
            self.end(sounds)
            return sounds
        if key == 'two':
            self.back(sounds)
        elif self.column == COLUMNS:
            if key == 'up' and self.side > 0:
                self.side -= 1
            elif key == 'down' and self.side < len(BUTTONS) - 1:
                self.side += 1
            elif key == 'left':
                self.column, self.row = COLUMNS - 1, BUTTON_GRID_ROW[self.side]
            elif key == 'one':
                if self.side == SPACE:
                    if not self.put(TYPED_SPACE, sounds):
                        self.side = FINISH
                elif self.side == BACK:
                    self.back(sounds)
                elif self.side == CLEAR:
                    self.name, self.place = [None] * PLACES, 0
                    sounds.append('switch')
                    self.column = self.row = 0
                else:
                    self.end(sounds)
        else:
            if key == 'up' and self.row > 0:
                self.row -= 1
            elif key == 'down' and self.row + 1 < ROWS:
                self.row += 1
            elif key == 'left' and self.column > 0:
                self.column -= 1
            elif key == 'right':
                if self.column + 1 < COLUMNS:
                    self.column += 1
                else:
                    self.column, self.side = COLUMNS, button_for_row(self.row)
            elif key == 'one':
                if not self.put(self.parts.hiragana[self.row * COLUMNS + self.column], sounds):
                    self.column, self.side = COLUMNS, FINISH
        return sounds


def button_for_row(row):
    """The button right of a table row: the first whose tiles reach below the row's top."""
    for b, (_, first, rows) in enumerate(BUTTONS):
        if GRID_Y // 8 + 2 * row < first + rows:
            return b
    return FINISH


def culprit_keys(parts, check, list_index, branch):
    """Keys (Entry.press) that type the first name of the people the check takes to `branch` that the table
    can type, then end it; [] when there is none. The cursor goes down or up to the glyph's row, then left
    or right."""
    cells = {code: divmod(k, COLUMNS) for k, code in enumerate(parts.hiragana) if code != TYPED_SPACE}
    # Result zero in the table (not necessarily branch 0) is for an unknown person.
    for person, names in enumerate([[[code] for code in cells], *check['people']]):
        if check['results'][list_index][person] != branch:
            continue
        for name in names:
            if len(name) > PLACES or any(code not in cells for code in name):
                continue
            entry, keys = Entry(parts, (check, list_index)), []
            for code in name:
                r, c = cells[code]
                while entry.row != r:
                    keys.append('down' if entry.row < r else 'up')
                    entry.press(keys[-1])
                while entry.column != c:
                    keys.append('right' if entry.column < c else 'left')
                    entry.press(keys[-1])
                keys.append('one')
                entry.press('one')
            entry.press('end')
            if entry.answer == branch:
                return keys + ['end']
    return []


def c_array(values):
    return '{' + ','.join(str(v) for v in values) + '}'


def rgb_codes(colours):
    return [int(c) for c in video.codes(msx_front.THREE[np.array(colours)])]


def palette_bytes(colours):
    return b''.join(video.palette_bytes(c) for c in rgb_codes(colours))


def words(values):
    return b''.join(int(v).to_bytes(2, 'little') for v in values)


def stored_codes(check, hiragana):
    """Every possible stored name: typed characters (including space) and each person's first name."""
    return {TYPED_SPACE, *hiragana, *(c for group in check['people'] for c in group[0])}


def story_codes(rom):
    return stored_codes(profile_source.culprit(rom), profile_source.table(rom)['hiragana'])


def check_tables(check, hiragana, index):
    """Build both the keyboard and culprit.c's tables with the same story font indices."""
    if any(len(results) != len(check['people']) + 1 for results in check['results']):
        raise ValueError('A list of the check\'s results is not one for no match and one per person')
    missing = stored_codes(check, hiragana) - index.keys()
    if missing:
        raise ValueError(f'The story font lacks stored culprit name glyphs: {sorted(missing)}')
    tables = gg_profile.culprit_tables(check, index)
    return dict(hiragana=words(index[c] for c in hiragana),
                **{name.removeprefix('culprit_'): data for name, data in tables.items()})


def build(rom, glyphs, text_palette, story_font):
    """(stream, defines, report). text_palette: the story's 16 entries (msx_picture.TEXT_PALETTE, RGB 3-bit
    triples) for after the entry: the picture's black, the text's as they are. story_font: msx_text's
    report['codes'], in font order."""
    parts = Parts(rom, glyphs)
    layout_checks(parts)
    if PLACES != profile_source.CULPRIT_NAME_MAX:
        raise ValueError('The name entry\'s places are not the check\'s (culprit.h CULPRIT_NAME_MAX)')
    check = profile_source.culprit(rom)
    plain = screen(parts)[TOP:TOP + video.HEIGHT]
    codes = b''.join(msx_runs.runs(video.packed(plain))) + bytes([END])
    colours = [ENTRY_COLOURS.get(e, (0, 0, 0)) for e in range(16)]
    after = bytearray()
    for e, (r, g, b) in enumerate(text_palette):
        after += bytes([(r << 4) | b, g]) if e >= 13 else bytes(2)
    pulse = bytearray()
    for level, frames in gg_names.PULSE:
        pulse += palette_bytes([(0, level, 0)]) + bytes([frames])
    index = {code: i for i, code in enumerate(story_font)}
    tables = check_tables(check, parts.hiragana, index)
    parts_ = dict(palette=palette_bytes(colours), after=bytes(after), pulse=bytes(pulse),
                  **tables, screen=codes)
    header = 2 * len(HEADER_FIELDS)
    data, offsets = bytearray(header), {}
    for name, blob in parts_.items():
        offsets[name] = 0x8000 + len(data)
        data += blob
    values = dict(offsets, pulse_steps=len(gg_names.PULSE), separator=gg_profile.CULPRIT_SEPARATOR,
                  lists=len(check['results']), people=len(check['people']), space=index[TYPED_SPACE])
    data[:header] = words(values[name] for name in HEADER_FIELDS)
    if len(data) > BANK:
        raise ValueError(f'The culprit\'s name entry takes {len(data)} bytes, more than a bank')
    defines = dict(CULPRIT_SHOW=SHOW, CULPRIT_CURSORS=CURSORS_GO, CULPRIT_BLACK=BLACK_AT, CULPRIT_RESUME=RESUME,
                   CULPRIT_PULSE_GRAY=PULSE_GRAY, CULPRIT_PULSE_MOST=len(gg_names.PULSE), CULPRIT_TOP=TOP,
                   CULPRIT_GRID_X=GRID_X, CULPRIT_GRID_Y=GRID_Y, CULPRIT_COLUMNS=COLUMNS, CULPRIT_ROWS=ROWS,
                   CULPRIT_NAME_X=NAME_X, CULPRIT_NAME_Y=NAME_Y, CULPRIT_BUTTON_X=8 * BUTTON_COLUMN,
                   CULPRIT_BUTTON_Y=c_array(8 * row for _, row, _ in BUTTONS),
                   CULPRIT_BUTTON_H=c_array(8 * rows for _, _, rows in BUTTONS),
                   CULPRIT_BUTTON_GRID_ROW=c_array(BUTTON_GRID_ROW),
                   CULPRIT_BUTTON_FOR_ROW=c_array(button_for_row(r) for r in range(ROWS)),
                   CULPRIT_CURSOR=CURSOR, CULPRIT_WHITE=WHITE, CULPRIT_DARK=DARK)
    report = dict(bytes=len(data), screen_bytes=len(codes))
    return bytes(data), defines, report
