#!/usr/bin/env python3
"""The name entry for the MSX (docs/msx.md, docs/profile.md#名前入力).

"Change the names" on the name check opens the source's entry: the hero's name, then the heroine's. SCREEN5 is as
wide as the source, so the screen is the source's own, in its coordinates (rows CROP_TOP.. of its 224), over the
pension at night as the source shows it (the name screens' picture, msx_profile):

- BG2: the source's UI tiles (profile_source.UI_TILES; value 0 clear: the pension shows) at the tiles the
  Mega Drive's profile.c places them: the name's frame and the table's, the three tables' labels down the left
  (normal, the current table's in gray, the cursor's in its colour), the buttons down the right (their clear
  pixels the cursor's colour under it), the arrows of the kanji table (the frame's edge for the kana tables),
  the person's label at the top left, and the prompt over the table (the person's label, "の名前を 決めて下さい").
- BG3: the glyphs of the table and of the name's places (the font's, INK and no shadow), each placed as the
  culprit's entry places them (msx_culprit.glyph); the kanji table's reading heads in the gray box.
- The cursors: on the table's cell the reading head's box in the cursor's colour, on the name's place a square
  of it (msx_culprit's). Its colour is gray for gg_names.PULSE_DELAY frames, then goes through gg_names.PULSE.

The converter draws what stays where it is with the pension under it: the screen (the frames, the labels and the
buttons as they are first, the kanji table's arrows; no glyph, no person) and, as rectangles the runtime writes
over it (RECTS: x/2, y, bytes, rows, then SCREEN5 bytes, as msx_profile's items), every other state of those
parts. The runtime (names.c) keeps the screen in a page and draws the cells and the places over the page shown:
the kept page's rectangle, a box with LMMV when it has one, then the glyph from the story font with glyph_blit
(blit.s, without a shadow). A whole row of the table (a new table, the kanji's scrolling, the prompt gone) is its
band from the kept page (HMMM) and its glyph layer, drawn here (table_rows), written into page 2 and laid over it
with TIMP: glyph_blit takes more than half a frame a glyph, a row so about a frame and a half. So the story font holds every glyph the tables offer (msx_text.build's extra codes),
and a name is kept in the story font's indices for the text and in the source's codes for the bookmark.

The palette is the name screens' (msx_profile: the pension's twelve colours first) with the rarest of the
pension's colours given to the cursor and the text's four to the UI's: the pension stays as it is on the page
shown when the screens change over.

The stream: bank 0 the header (HEADER_FIELDS: the window's addresses), the palette, the pulse, the tables (story
font indices), the readings (a bit per kanji row), the names' codes (sorted (code, index) pairs, and per story font index its code or 0xFFFF) and the
rectangles' directory (bank, address); then the rectangles from the next bank; then the screen (PICTURE_BANKS).
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx'), str(ROOT / 'converter/gg')]
import profile_source  # noqa: E402
import msx_culprit  # noqa: E402
import msx_front  # noqa: E402
import msx_profile  # noqa: E402
import msx_video as video  # noqa: E402
import gg_names  # noqa: E402

BANK = 0x4000
TOP = msx_culprit.TOP
SOURCE_HEIGHT = msx_culprit.SOURCE_HEIGHT
UI_ROW = msx_culprit.UI_ROW
# The source's layout in tiles (the Mega Drive's profile.c: MODES, BUTTONS, prompt()).
MODES = ((0x068, 0x002, 6, 4), (0x040, 0x00C, 10, 7), (0x042, 0x00E, 17, 7))   # normal, current: first tile;
MODE_COLUMN = 2                                                                  # row, rows (2 tiles across)
BUTTONS = msx_culprit.BUTTONS
BUTTON_COLUMN = msx_culprit.BUTTON_COLUMN
FRAME_NAME, FRAME_TABLE = msx_culprit.FRAMES
T_UP, T_DOWN, T_TOP, T_BOTTOM = 0x0AC, 0x0AE, 0x0A5, 0x0AA
ARROW_COLUMN, ARROW_ROWS = 15, (6, 25)              # 2 tiles across, on the table's frame
PEOPLE = ((0x0B0, 6, 1), (0x0B6, 4, 2))             # the person's label: first tile, across (2 down), column
PERSON_ROW, PERSON_BOX = 2, (1, 7)                  # ... at row 2; the columns the label's place takes
PROMPT_FRAME = (8, 11, 23, 17)                      # left, top, right, bottom
PROMPT_PEOPLE = (9, 10)                             # the label's column in the prompt (row 12)
T_OF, T_OF_REST, T_DECIDE = 0x0BE, 0x0D0, 0x0D5     # "の" (2 across), "名前を" (5), "決めて下さい" (10, at (12, 15))
GRID_X, GRID_Y, COLUMNS, ROWS = msx_culprit.GRID_X, msx_culprit.GRID_Y, msx_culprit.COLUMNS, msx_culprit.ROWS
NAME_X, NAME_Y, PLACES = msx_culprit.NAME_X, msx_culprit.NAME_Y, msx_culprit.PLACES
GLYPH_TOP = msx_culprit.GLYPH_TOP
SPACE = msx_culprit.TYPED_SPACE
BUTTON_GRID_ROW = msx_culprit.BUTTON_GRID_ROW
PICTURE_BYTES = msx_profile.PICTURE_BYTES

# Palette entries beyond the pension's (the first twelve, as msx_profile's name screens).
DARK, GRAY, WHITE, INK = 12, 13, 14, 15
UI_RGB = {DARK: (8, 8, 8), GRAY: (15, 15, 15), WHITE: (31, 31, 31), INK: (27, 27, 26)}
CURSOR_GRAY = (15, 15, 15)
HEADER_FIELDS = ('palette', 'pulse', 'kanji', 'hiragana', 'katakana', 'readings', 'codes', 'index_codes', 'rects')
RECTS = (['mode_normal_0', 'mode_current_0', 'mode_cursor_0', 'mode_normal_1', 'mode_current_1', 'mode_cursor_1',
          'mode_normal_2', 'mode_current_2', 'mode_cursor_2']
         + [f'button_{state}_{b}' for b in range(len(BUTTONS)) for state in ('normal', 'cursor')]
         + ['arrows_kanji_up', 'arrows_kanji_down', 'arrows_kana_up', 'arrows_kana_down',
            'person_none', 'person_0', 'person_1', 'prompt_0', 'prompt_1'])


def cell_xy(row, column):
    """(x, y) of a table cell's glyph box (16 x 16): source pixels."""
    return GRID_X + 16 * column, GRID_Y + 16 * row


def place_xy(place):
    return NAME_X + 16 * place, NAME_Y


class Board:
    """The entry's picture in palette entries, source rows; UI tiles drawn over the pension (value 0: clear)."""

    def __init__(self, base, tiles, cursor, under=None):
        self.image, self.tiles, self.cursor = np.array(base), tiles, cursor
        self.base = np.array(base if under is None else under)    # the pension alone

    def clear(self, column, row, across=1, down=1):
        """The tiles back to what is under them (a tile of the source's BG2 replaces another: its clear pixels show
        the pension, not the tile that was there)."""
        self.image[8 * row:8 * (row + down), 8 * column:8 * (column + across)] = \
            self.base[8 * row:8 * (row + down), 8 * column:8 * (column + across)]

    def ui(self, first, column, row, across=1, down=1, colours=(None, DARK, GRAY, WHITE)):
        for r in range(down):
            for c in range(across):
                values = self.tiles[first + r * UI_ROW + c]
                area = self.image[8 * (row + r):8 * (row + r) + 8, 8 * (column + c):8 * (column + c) + 8]
                for v, colour in enumerate(colours):
                    if colour is not None:
                        area[values == v] = colour

    def frame(self, left, top, right, bottom):
        ft = msx_culprit.FRAME_TILES
        self.ui(ft['top_left'], left, top)
        self.ui(ft['top_right'], right, top)
        self.ui(ft['bottom_left'], left, bottom)
        self.ui(ft['bottom_right'], right, bottom)
        for c in range(left + 1, right):
            self.ui(ft['top'], c, top)
            self.ui(ft['bottom'], c, bottom)
        for r in range(top + 1, bottom):
            self.ui(ft['left'], left, r)
            self.ui(ft['right'], right, r)

    def mode(self, m, state):
        normal, current, row, rows = MODES[m]
        colours = {'normal': (None, DARK, GRAY, WHITE), 'current': (None, DARK, GRAY, WHITE),
                   'cursor': (None, DARK, self.cursor, WHITE)}[state]
        self.ui(normal if state == 'normal' else current, MODE_COLUMN, row, 2, rows, colours)

    def button(self, b, lit):
        first, row, rows = BUTTONS[b]
        self.ui(first, BUTTON_COLUMN, row, 2, rows, (self.cursor if lit else None, DARK, GRAY, WHITE))

    def arrows(self, kanji):
        for row in ARROW_ROWS:
            self.clear(ARROW_COLUMN, row, 2)
        if kanji:
            self.ui(T_UP, ARROW_COLUMN, ARROW_ROWS[0], 2)
            self.ui(T_DOWN, ARROW_COLUMN, ARROW_ROWS[1], 2)
        else:
            for c in range(2):
                self.ui(T_TOP, ARROW_COLUMN + c, ARROW_ROWS[0])
                self.ui(T_BOTTOM, ARROW_COLUMN + c, ARROW_ROWS[1])

    def person(self, who, column=None, row=PERSON_ROW):
        first, across, at = PEOPLE[who]
        self.ui(first, at if column is None else column, row, across, 2)

    def prompt(self, who, base):
        left, top, right, bottom = PROMPT_FRAME
        self.image[8 * top:8 * bottom + 8, 8 * left:8 * right + 8] = base[8 * top:8 * bottom + 8, 8 * left:8 * right + 8]
        self.frame(*PROMPT_FRAME)
        self.person(who, PROMPT_PEOPLE[who], 12)
        self.ui(T_OF, 15, 12, 2, 2)
        self.ui(T_OF_REST, 17, 12, 5, 2)
        self.ui(T_DECIDE, 12, 15, 10, 2)


def glyph_ink(glyphs, code, x, y):
    """The pixels (px, py) a glyph's ink takes when placed in the box at (x, y) as msx_culprit.glyph places it."""
    if code == SPACE:
        return []
    width, rows = glyphs[code]
    left = x + (msx_culprit.CELL - 1 - width) // 2
    return [(left + b, y - GLYPH_TOP + k) for k, bits in enumerate(rows) for b in range(16) if bits >> (15 - b) & 1]


def layout_checks(glyphs, codes):
    """What the runtime's drawing takes for granted: every glyph the tables offer within its cursor's box (the box
    restored, a cursor filled, the glyph drawn again leaves nothing behind) and within the story font's rows (its
    records leave out the first two of the 16: msx_text.Font)."""
    for code in codes:
        width, rows = glyphs[code]
        if any(rows[:2]):
            raise ValueError(f'The glyph {code:#x} reaches above the rows the story font draws')
        ink = glyph_ink(glyphs, code, 0, 0)
        if any(not -1 <= px < 15 or not -1 <= py < 15 for px, py in ink):
            raise ValueError(f'The glyph {code:#x} leaves its box in the name entry')


BAND_X, BAND_BYTES = GRID_X - 2, (16 * COLUMNS + 2) // 2   # a table row's band: whole bytes over its cells' boxes
ROWS_PER_BANK = BANK // (16 * BAND_BYTES)


def row_layer(glyphs, codes, reading):
    """A table row's glyph layer (16 x 2 BAND_BYTES entries, 0 clear) over its cells' boxes: the reading head's gray
    box in the first cell when the row has one, every glyph in INK (the runtime lays it over the screen with TIMP)."""
    layer = np.zeros((16, 2 * BAND_BYTES), dtype=np.int64)
    for c, code in enumerate(codes):
        x = GRID_X - 1 + 16 * c - BAND_X              # the cell's box
        if reading and c == 0:
            box = msx_culprit.box_shape()
            box[box == msx_culprit.CURSOR] = GRAY
            box[box == msx_culprit.WHITE] = WHITE
            box[box == msx_culprit.DARK] = DARK
            layer[:, x:x + 16] = box
        for px, py in glyph_ink(glyphs, code, x + 1, 1):
            layer[py, px] = INK
    return layer


def table_rows(table, glyphs):
    """The tables' rows' layers as SCREEN5 bytes, the kanji's, the hiragana's then the katakana's."""
    readings = set(table['kanji_readings'])
    out = []
    for name in ('kanji', 'hiragana', 'katakana'):
        codes = table[name]
        for r in range(len(codes) // COLUMNS):
            out.append(video.packed(row_layer(glyphs, codes[r * COLUMNS:(r + 1) * COLUMNS],
                                              name == 'kanji' and r in readings)))
    return out


def rect_bytes(image, x, y, w, h):
    """A rectangle of the picture (source rows) as msx_profile's: x/2, y (MSX row), bytes, rows, SCREEN5 bytes."""
    x0, width = msx_profile.even_box(x, w)
    part = image[y:y + h, x0:x0 + width]
    if y < TOP or y + h > TOP + video.HEIGHT:
        raise ValueError(f'A part of the name entry leaves the MSX\'s rows ({x}, {y})')
    return bytes([x0 // 2]) + (y - TOP).to_bytes(2, 'little') + bytes([width // 2, h]) + video.packed(part)


def rects(base, tiles, cursor, pension):
    """{name: bytes} of RECTS: each state drawn over the screen's picture (base; pension: without the UI) and cut out."""
    out = {}

    def cut(draw, box):
        board = Board(base, tiles, cursor, pension)
        draw(board)
        return rect_bytes(board.image, *box)

    for m, (_, _, row, rows) in enumerate(MODES):
        for state in ('normal', 'current', 'cursor'):
            out[f'mode_{state}_{m}'] = cut(lambda b: b.mode(m, state), (8 * MODE_COLUMN, 8 * row, 16, 8 * rows))
    for b, (_, row, rows) in enumerate(BUTTONS):
        for state in ('normal', 'cursor'):
            out[f'button_{state}_{b}'] = cut(lambda d: d.button(b, state == 'cursor'),
                                             (8 * BUTTON_COLUMN, 8 * row, 16, 8 * rows))
    for kind in ('kanji', 'kana'):
        for k, side in enumerate(('up', 'down')):
            out[f'arrows_{kind}_{side}'] = cut(lambda d: d.arrows(kind == 'kanji'),
                                               (8 * ARROW_COLUMN, 8 * ARROW_ROWS[k], 16, 8))
    box = (8 * PERSON_BOX[0], 8 * PERSON_ROW, 8 * (PERSON_BOX[1] - PERSON_BOX[0]), 16)
    out['person_none'] = cut(lambda d: None, box)
    for who in range(2):
        out[f'person_{who}'] = cut(lambda d: d.person(who), box)
        left, top, right, bottom = PROMPT_FRAME
        out[f'prompt_{who}'] = cut(lambda d: d.prompt(who, pension),
                                   (8 * left, 8 * top, 8 * (right + 1 - left), 8 * (bottom + 1 - top)))
    return out


def palette(pension_codes, pension_counts):
    """The entry's 16 entries as MSX codes (the pension's twelve with the rarest one the cursor's: its entry) and
    the pension's codes mapped to entries (the rarest to the nearest kept)."""
    if len(pension_codes) != DARK:
        raise ValueError(f'The pension has {len(pension_codes)} colours: the name entry takes its entries 0-11')
    rare = int(np.argmin(pension_counts))
    rgb = {int(c): np.array(three_of(int(c))) for c in pension_codes}
    kept = [int(c) for k, c in enumerate(pension_codes) if k != rare]
    near = min(kept, key=lambda c: int(((rgb[c] - rgb[int(pension_codes[rare])]) ** 2).sum()))
    entry = {int(c): k for k, c in enumerate(pension_codes)}
    entry[int(pension_codes[rare])] = entry[near]
    codes = [int(c) for c in pension_codes] + msx_culprit.rgb_codes([UI_RGB[e] for e in (DARK, GRAY, WHITE, INK)])
    return codes, entry, rare


def three_of(code):
    """An MSX colour code (msx_video.codes) as its 3-bit RGB."""
    return [(code >> 6) & 7, (code >> 3) & 7, code & 7]


def words(values):
    return b''.join(int(v).to_bytes(2, 'little') for v in values)


def table_codes(rom):
    """Every code the name entry can put in a name: the tables', the space and the default names'."""
    table = profile_source.table(rom)
    return sorted({SPACE, *(c for c in table['hiragana'] + table['katakana'] + table['kanji'] if c)})


def build(rom, source, glyphs, story_font, defaults):
    """(stream, defines, report). story_font: msx_text's report['codes'] (font order); defaults: the two default
    names (source codes)."""
    table = profile_source.table(rom)
    offered = table_codes(rom)
    index = {code: i for i, code in enumerate(story_font)}
    missing = [c for c in offered + [table['placeholder']] + [c for n in defaults for c in n] if c not in index]
    if missing:
        raise ValueError(f'The story font lacks the name entry\'s glyphs {sorted(set(missing))[:8]}')
    layout_checks(glyphs, [c for c in offered + [table['placeholder']] if c != SPACE])
    pension5 = msx_profile.five_bit(profile_source.pension_screen(rom, source))
    pension_codes = msx_profile.to_codes(pension5)
    codes, counts = np.unique(pension_codes, return_counts=True)
    entries, entry, rare = palette(codes, counts)
    base = np.zeros((SOURCE_HEIGHT, 256), dtype=np.int64)
    base[TOP:TOP + video.HEIGHT] = video.lookup(entry)[pension_codes]
    tiles = gg_names.ui_tiles(rom)
    board = Board(base, tiles, rare)
    board.frame(*FRAME_NAME)
    board.frame(*FRAME_TABLE)
    for m in range(len(MODES)):
        board.mode(m, 'normal')
    for b in range(len(BUTTONS)):
        board.button(b, False)
    board.arrows(True)
    screen = board.image
    picture = video.packed(screen[TOP:TOP + video.HEIGHT])
    parts = rects(screen, tiles, rare, base)
    pulse = bytearray()
    for level, frames in gg_names.PULSE:
        pulse += msx_culprit.palette_bytes([(0, level, 0)]) + bytes([frames])
    colours = list(entries)
    colours[rare] = msx_culprit.rgb_codes([CURSOR_GRAY])[0]
    kanji_rows = len(table['kanji']) // COLUMNS
    readings = bytearray((kanji_rows + 7) // 8)
    for row in table['kanji_readings']:
        readings[row >> 3] |= 1 << (row & 7)
    pairs = sorted((code, index[code]) for code in set(offered) | {c for n in defaults for c in n})
    head = dict(palette=b''.join(video.palette_bytes(c) for c in colours), pulse=bytes(pulse),
                kanji=words(index[c] if c else index[SPACE] for c in table['kanji']),
                hiragana=words(index[c] if c else index[SPACE] for c in table['hiragana']),
                katakana=words(index[c] if c else index[SPACE] for c in table['katakana']),
                readings=bytes(readings), codes=b''.join(words(p) for p in pairs),
                index_codes=words(dict((i, c) for c, i in pairs).get(i, 0xFFFF) for i in range(len(story_font))))
    data, offsets = bytearray(2 * len(HEADER_FIELDS)), {}
    for name, blob in head.items():
        offsets[name] = 0x8000 + len(data)
        data += blob
    offsets['rects'] = 0x8000 + len(data)
    directory_at = len(data)
    data += bytes(3 * len(RECTS))
    if len(data) > BANK:
        raise ValueError(f'The name entry\'s tables take {len(data)} bytes, more than a bank')
    data[:2 * len(HEADER_FIELDS)] = words(offsets[name] for name in HEADER_FIELDS)
    data += bytes(BANK - len(data))
    for k, name in enumerate(RECTS):
        blob = parts[name]
        if len(data) % BANK + len(blob) > BANK:
            data += bytes(-len(data) % BANK)
        data[directory_at + 3 * k:directory_at + 3 * k + 3] = bytes([len(data) // BANK]) + \
            (0x8000 + len(data) % BANK).to_bytes(2, 'little')
        data += blob
    data += bytes(-len(data) % BANK)
    picture_bank = len(data) // BANK
    data += picture + bytes(2 * BANK - len(picture))
    rows_bank = len(data) // BANK
    for k, layer in enumerate(table_rows(table, glyphs)):
        if k % ROWS_PER_BANK == 0:
            data += bytes(-len(data) % BANK)
        data += layer
    data += bytes(-len(data) % BANK)
    space = index[SPACE]
    defines = dict(NAMES_PICTURE=picture_bank, NAMES_ROWS_BANK=rows_bank, NAMES_ROWS_PER_BANK=ROWS_PER_BANK,
                   NAMES_BAND_X=BAND_X, NAMES_BAND_BYTES=BAND_BYTES, NAMES_KANJI_ROWS=kanji_rows, NAMES_CODES=len(pairs),
                   NAMES_PLACEHOLDER=index[table['placeholder']], NAMES_SPACE=space, NAMES_SPACE_CODE=SPACE,
                   NAMES_DEFAULTS='{' + ','.join('{' + ','.join(str(c) for c in (list(n) + [0xFFFF] * PLACES)[:PLACES])
                                                 + '}' for n in defaults) + '}',
                   NAMES_DARK=DARK, NAMES_GRAY=GRAY, NAMES_WHITE=WHITE, NAMES_INK=INK, NAMES_CURSOR=rare,
                   NAMES_PULSE_STEPS=len(gg_names.PULSE), NAMES_PULSE_DELAY=gg_names.PULSE_DELAY,
                   NAMES_GRID_X=GRID_X, NAMES_GRID_Y=GRID_Y - TOP, NAMES_COLUMNS=COLUMNS, NAMES_ROWS=ROWS,
                   NAMES_NAME_X=NAME_X, NAMES_NAME_Y=NAME_Y - TOP, NAMES_GLYPH_TOP=GLYPH_TOP - 2,   # the font's first row
                   NAMES_BUTTON_GRID_ROW=msx_culprit.c_array(BUTTON_GRID_ROW),
                   NAMES_BUTTON_FOR_ROW=msx_culprit.c_array(msx_culprit.button_for_row(r) for r in range(ROWS)),
                   NAMES_PROMPT_ROWS=msx_culprit.c_array(grid_rows_under(PROMPT_FRAME)),
                   NAMES_PROMPT_LEFT=8 * PROMPT_FRAME[0], NAMES_PROMPT_RIGHT=8 * (PROMPT_FRAME[2] + 1),
                   NAMES_PROMPT_TOP=8 * PROMPT_FRAME[1] - TOP, NAMES_PROMPT_BOTTOM=8 * (PROMPT_FRAME[3] + 1) - TOP,
                   **{f'NAMES_RECT_{name.upper()}': k for k, name in enumerate(RECTS)})
    report = dict(bytes=len(data), banks=len(data) // BANK, codes=len(pairs), kanji_rows=kanji_rows,
                  cursor_entry=rare, rect_bytes=sum(len(b) for b in parts.values()))
    return bytes(data), defines, report


def grid_rows_under(frame):
    """The first and the last table row a frame (tiles) covers part of: the prompt's, drawn again after it."""
    _, top, _, bottom = frame
    rows = [r for r in range(ROWS) if GRID_Y - 1 + 16 * r < 8 * bottom + 8 and GRID_Y - GLYPH_TOP + 16 * r + 15 > 8 * top]
    return rows[0], rows[-1]


class Entry:
    """The entry as the runtime moves it (the Mega Drive's profile.c editName for a person, but for the name the entry
    begins with: the source's first glyph replaces it and "back" keeps it, unlike the Mega Drive's and the Game Gear's): keys up, down, left,
    right, one (A, space: type or press), two (B, ESC: back) and end (RETURN, the source's Start). Codes are the
    source's; returns the sounds of each press. On "end", name is the six codes kept (an empty name: the default)."""

    def __init__(self, table, name, default):
        self.table, self.default = table, default
        self.name = (list(name) + [None] * PLACES)[:PLACES]
        self.place = self.row = self.column = self.side = self.mode = self.top = 0
        self.ended = False
        self.fresh = True           # the name the entry began with: the first glyph replaces it, "back" keeps it

    def cell(self):
        rows = {0: self.table['kanji'], 1: self.table['hiragana'], 2: self.table['katakana']}[self.mode]
        return rows[(self.row + (self.top if self.mode == 0 else 0)) * COLUMNS + self.column]

    def put(self, code, sounds):
        if self.fresh:
            self.fresh = False
            self.name[1:] = [None] * (PLACES - 1)
        if self.name[PLACES - 1] is not None:
            return False
        self.name[self.place] = code
        if self.place + 1 < PLACES:
            self.place += 1
        sounds.append('decide')
        return True

    def back(self, sounds):
        if self.fresh:
            return
        if self.name[self.place] is None and self.place > 0:
            self.place -= 1
        if self.name[self.place] is None:
            return
        self.name[self.place] = None
        sounds.append('switch')

    def set_mode(self, mode):
        if mode != self.mode:
            self.mode, self.top = mode, 0

    def press(self, key):
        sounds = []
        if key == 'end':
            if self.name[0] is not None:
                sounds.append('decide')
            kept = [c for c in self.name if c is not None]
            self.name = kept or list(self.default)
            self.ended = True
            return sounds
        if key == 'two':
            self.back(sounds)
        if self.column < 0:
            if key == 'up' and self.side > 0:
                self.side -= 1
                self.set_mode(self.side)
            elif key == 'down' and self.side < 2:
                self.side += 1
                self.set_mode(self.side)
            elif key in ('right', 'one'):
                self.column = 0
        elif self.column >= COLUMNS:
            if key == 'up' and self.side > 0:
                self.side -= 1
            elif key == 'down' and self.side < len(BUTTONS) - 1:
                self.side += 1
            elif key == 'left':
                self.column, self.row = COLUMNS - 1, BUTTON_GRID_ROW[self.side]
            elif key == 'one':
                if self.side == msx_culprit.SPACE:
                    if not self.put(SPACE, sounds):
                        self.side = msx_culprit.FINISH
                elif self.side == msx_culprit.BACK:
                    self.back(sounds)
                elif self.side == msx_culprit.CLEAR:
                    self.name, self.place, self.fresh = [None] * PLACES, 0, False
                    sounds.append('switch')
                    self.column = self.row = self.top = 0
                else:
                    return self.press('end')
        else:
            kanji_rows = len(self.table['kanji']) // COLUMNS
            if key == 'up':
                if self.row > 0:
                    self.row -= 1
                elif self.mode == 0 and self.top > 0:
                    self.top -= 1
            elif key == 'down':
                if self.row + 1 < ROWS:
                    self.row += 1
                elif self.mode == 0 and self.top + ROWS < kanji_rows:
                    self.top += 1
            elif key == 'left':
                if self.column > 0:
                    self.column -= 1
                else:
                    self.column, self.side = -1, self.mode
            elif key == 'right':
                if self.column + 1 < COLUMNS:
                    self.column += 1
                else:
                    self.column, self.side = COLUMNS, msx_culprit.button_for_row(self.row)
            elif key == 'one':
                if not self.put(self.cell(), sounds):
                    self.column, self.side = COLUMNS, msx_culprit.FINISH
        return sounds
