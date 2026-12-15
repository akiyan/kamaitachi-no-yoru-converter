#!/usr/bin/env python3
"""The name entry and the names on the name check for the Game Gear (docs/gg.md).

The source's name entry (docs/profile.md) fills its 256x224 screen: the person's
label and the name's 6 places at the top, a table of 10 x 9 cells of 16 pixels,
the labels of the three tables down the left side and space, back, clear all and
end down the right, written vertically. The Game Gear's 160 x 144 pixels hold the
table's 10 columns and nothing beside them, so (decided 2026-11-22) the screen is
nine bands of 16 pixels:

- band 0: the person's label (the source's UI tiles) and the name's places, framed;
- band 1: the labels of the tables, written across;
- bands 2-7: 6 rows of the table. It scrolls like the source's kanji table (the
  kana tables have 9 rows and scroll too); arrows right of the label rows show
  that there are rows above or below;
- band 8: space, back, clear all and end, written across.

The labels are the source's glyphs (font codes below; 漢 of "kanji" is not in the
font and is taken from the source's label tile) in boxes drawn like the source's
reading heads: white top and left edges, dark bottom and right ones. The table
shown has a gray box, the cursor a green one whose green pulses every 60 frames
(the source's cursor sprite and its palette). The source's table, its reading
heads and the order of the buttons stay.

The runtime (profile.c) composes every cell of these screens: the screen's own
tile from the pack (the pension, the person's label or the prompt over the
table), the boxes, then the glyphs, white with the text's shadow (draw.s, as the
story's text). On the name check the runtime places the names the same way: the
strip before a name (the source's 2bpp strip, with its outline) at the left, the
name from the next tile, then the strip after it from the tile after the name
(the source's rule, docs/profile.md), or on the next line from INDENT_X when it
does not fit; the lines share the space between the welcome and the menu.

The culprit's name entry in the story (docs/profile.md) is the same screen with the hiragana
table only: band 1 is empty, the label at the top left is the source's "culprit", the
name starts empty, and the cursor does not leave the table to the left or the top. "End"
goes on only with a name the source's check takes to the fixed route's branch; another
is cleared for another try (as the Mega Drive version). culprit_keys gives the buttons that type
the route's name (for the scripts that play a build).

entry_screen() and check_screen() are the same layout in Python, for the checks.
"""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import profile_source as source_data  # noqa: E402

WIDTH, HEIGHT = 160, 144
KAN = 0x7F00                    # a code for 漢 of the "kanji" label (not in the source font)
# Font codes of the labels' glyphs (matched against the source's label tiles; ー is the horizontal one).
MODES = ([KAN, 0x412], [0x6AE, 0x686, 0x631, 0x6CD], [0x6E7, 0x746, 0x6E7, 0x73A])
BUTTONS = ([0x72F, 0x06A, 0x6E9, 0x72F], [0x6CD, 0x6C7, 0x6C9], [0x3F3, 0x662], [0x451, 0x69D])
SPACE = 0                       # an empty cell of the tables types this (the source)
NAME_X, NAME_PLACES = 56, 6     # the name's places, 16 pixels each, in band 0
NAME_BOX = (54, 153)            # its frame's columns
MODE_Y, TABLE_Y, BUTTON_Y = 16, 32, 128
TABLE_COLUMNS, ROWS_SHOWN = 10, 6
LABEL_LEFT, LABEL_PAD, LABEL_GAP = 2, 1, 3
ARROW_X = 151                   # the arrows' first column (sprites)
ARROW_UP_Y, ARROW_DOWN_Y = MODE_Y + 4, BUTTON_Y + 2   # the arrows' sprites (the up arrow's rows 1-5, the down's 3-7)
POPUP = (2, 6, 17, 12)          # the prompt's frame in tiles (left, top, right, bottom), over the table

# The source's UI tiles (profile_source.UI_TILES, 16 a row): labels and the prompt's parts.
UI_ROW = 0x10
UI_KANJI_LABEL = 0x068          # "kanji" written down: 漢 above 字, 2 x 4 tiles
UI_PEOPLE = {'hero': (0x0B0, 6), 'heroine': (0x0B6, 4), 'culprit': (0x0BA, 4)}   # first tile, tiles across (2 down)
UI_OF, UI_OF_REST, UI_DECIDE = (0x0BE, 2), (0x0D0, 5), (0x0D5, 10)
UI_FRAME = dict(top_left=0x0A4, top=0x0A5, left=0x0A6, top_right=0x0A7, bottom_left=0x0A8, right=0x0A9,
                bottom=0x0AA, bottom_right=0x0AB)
UI_UP, UI_DOWN = 0x0AC, 0x0AE   # 2 x 1 tiles each

# Slots of the reserved colors on these screens (gg_profile reserves 12-15 in both palettes).
GREEN, GRAY, DARK, WHITE = 12, 13, 14, 15
# The cursor's green (5-bit levels) and how many frames each lasts, from the 4th frame of the screen
# (gray before; measured on the source with MesenCE).
PULSE = ((28, 4), (24, 4), (20, 6), (16, 6), (12, 8), (8, 8), (12, 8), (16, 6), (20, 6), (24, 4))
PULSE_DELAY = 4
GRAY_RGB5, GREEN_RGB5 = (15, 15, 15), (0, 20, 0)

# The name check: strips before and after the names, between the welcome and the menu.
CHECK_LEFT, INDENT_X = 4, 9
CHECK_TOP, CHECK_BOTTOM, CHECK_PITCH = 40, 106, 20
STRIP_ROWS = 16
CHECK_RIGHT = WIDTH - 4         # the strip after a name ends within this column


def ui_tiles(rom):
    """The source's UI tiles as (count, 8, 8) values 0-3."""
    offset = source_data.file_offset(source_data.UI_TILES)
    data = rom[offset:offset + source_data.UI_TILE_BYTES]
    out = np.zeros((len(data) // 16, 8, 8), dtype=np.int64)
    for t in range(len(out)):
        for y in range(8):
            p0, p1 = data[16 * t + 2 * y], data[16 * t + 2 * y + 1]
            for x in range(8):
                out[t, y, x] = (p0 >> (7 - x) & 1) | (p1 >> (7 - x) & 1) << 1
    return out


def ui_block(tiles, first, across, down=2):
    return np.vstack([np.hstack([tiles[first + r * UI_ROW + c] for c in range(across)]) for r in range(down)])


def kan_glyph(rom, glyphs):
    """漢 from the "kanji" label, placed in a glyph box as the font's 字 (the label's other glyph): the
    same columns, its top on the same row."""
    label = ui_block(ui_tiles(rom), UI_KANJI_LABEL, 2, 4)
    ink = np.zeros(label.shape, dtype=bool)
    ink[2:-2, 2:14] = label[2:-2, 2:14] == 3          # inside the label's 2-pixel frame
    used = ink.any(axis=1)
    gap = next(y for y in range(int(np.argmax(used)), len(used)) if not used[y])
    kan, ji = ink[:gap], ink[gap:]
    width, rows = glyphs[0x412]
    font = np.array([[r >> (15 - x) & 1 for x in range(16)] for r in rows], dtype=bool)

    def placed(part, top):
        ys, xs = np.nonzero(part)
        out = np.zeros((16, 16), dtype=bool)
        dx = int(np.nonzero(font)[1].min()) - int(np.nonzero(ji)[1].min())
        for y, x in zip(ys, xs):
            out[y - ys.min() + top, x + dx] = True
        return out

    top = int(np.nonzero(font)[0].min())
    if not np.array_equal(placed(ji, top), font):
        raise ValueError('The "kanji" label does not show the font\'s glyph under its first one')
    return width, [int(''.join('1' if v else '0' for v in row), 2) for row in placed(kan, top)]


def codes(rom):
    """Font codes the name entry can draw: the tables, the space, the empty place and the labels."""
    table = source_data.table(rom)
    used = {c for c in table['hiragana'] + table['katakana'] + table['kanji'] if c}
    return used | {SPACE, table['placeholder']} | {c for group in MODES + BUTTONS for c in group}


def glyphs_with_labels(rom, glyphs):
    """The font's glyphs with 漢 added."""
    return {**glyphs, KAN: kan_glyph(rom, glyphs)}


def text_width(codes_, width):
    return sum(width[c] + 2 for c in codes_) - 2


def label_boxes(groups, width):
    """[(left frame column, right frame column, first glyph's x)] of a row of labels."""
    boxes, x = [], LABEL_LEFT
    for group in groups:
        right = x + 1 + LABEL_PAD + text_width(group, width) + LABEL_PAD
        boxes.append((x, right, x + 1 + LABEL_PAD))
        x = right + 1 + LABEL_GAP
    if boxes[-1][1] >= ARROW_X:
        raise ValueError('The labels reach the arrows')
    return boxes


def layout(width):
    """The labels' boxes and their glyphs' x: {'modes': [...], 'buttons': [...]}, each [(x0, x1, [(code, x)])]."""
    out = {}
    for name, groups in (('modes', MODES), ('buttons', BUTTONS)):
        rows = []
        for (x0, x1, x), group in zip(label_boxes(groups, width), groups):
            glyphs = []
            for c in group:
                glyphs.append((c, x))
                x += width[c] + 2
            rows.append((x0, x1, glyphs))
        out[name] = rows
    return out


def tables(rom):
    """The three tables as rows of 10 codes, and the kanji rows that start a reading."""
    table = source_data.table(rom)
    split = lambda codes_: [codes_[k:k + TABLE_COLUMNS] for k in range(0, len(codes_), TABLE_COLUMNS)]  # noqa: E731
    return dict(kanji=split(table['kanji']), hiragana=split(table['hiragana']), katakana=split(table['katakana']),
                readings=set(table['kanji_readings']), placeholder=table['placeholder'])


# ---- Drawing (the runtime's rules, for the checks) -----------------------------------------

def box(slots, x0, y0, x1, y1, fill=None):
    """A box like the source's reading head: white top and left, dark bottom and right, filled or not."""
    for y in range(max(y0, 0), min(y1 + 1, HEIGHT)):
        for x in range(max(x0, 0), min(x1 + 1, WIDTH)):
            if x == x1 or (y == y1 and x > x0):
                slots[y, x] = DARK
            elif x == x0 or y == y0:
                slots[y, x] = WHITE
            elif fill is not None:
                slots[y, x] = fill


def stamp(ink, rows, x, y):
    """A glyph's 14 rows (rows 2-15 of its box) into an ink bitmap at (x, y)."""
    for k, row in enumerate(rows[2:]):
        for bit in range(16):
            if row >> (15 - bit) & 1 and 0 <= y + k < HEIGHT and 0 <= x + bit < WIDTH:
                ink[y + k, x + bit] = True


def compose(slots, ink, color=WHITE):
    """Ink in `color` with the text's shadow (1 pixel right, down and down-right) in DARK."""
    shadow = np.zeros_like(ink)
    shadow[:, 1:] |= ink[:, :-1]
    shadow[1:, :] |= ink[:-1, :]
    shadow[1:, 1:] |= ink[:-1, :-1]
    out = slots.copy()
    out[shadow & ~ink] = DARK
    out[ink] = color
    return out


def centered(width, code, x):
    return x + (16 - width[code]) // 2


def frames(base, glyphs, modes=True):
    """The name entry's fixed parts: the name's frame and the labels with their glyphs (the runtime draws the
    filled boxes over them); modes: with the tables' labels (not on the culprit's)."""
    width = {c: g[0] for c, g in glyphs.items()}
    slots, ink = base.copy(), np.zeros((HEIGHT, WIDTH), dtype=bool)
    box(slots, NAME_BOX[0], 0, NAME_BOX[1], 15)
    for name, y in (('modes', MODE_Y), ('buttons', BUTTON_Y)):
        if name == 'modes' and not modes:
            continue
        for x0, x1, row in layout(width)[name]:
            box(slots, x0, y, x1, y + 15)
            for code, x in row:
                stamp(ink, glyphs[code][1], x, y + 1)
    return compose(slots, ink)


def label_variant(base, glyphs, group, k, fill):
    """The name entry's slots with label k of 'modes' or 'buttons' filled (the runtime shows these tiles for
    the table shown, gray, and the label under the cursor, green)."""
    width = {c: g[0] for c, g in glyphs.items()}
    slots, ink = base.copy(), np.zeros((HEIGHT, WIDTH), dtype=bool)
    y = MODE_Y if group == 'modes' else BUTTON_Y
    x0, x1, row = layout(width)[group][k]
    box(slots, x0, y, x1, y + 15, fill)
    for code, x in row:
        stamp(ink, glyphs[code][1], x, y + 1)
    return compose(slots, ink)


def quadrant_masks(fill):
    """The runtime's overlay masks (gg_profile: per row the plane 0 bits, plane 1 bits and all of them) of the
    4 tiles of a 16 x 16 box with `fill`, top left, top right, bottom left, bottom right."""
    slots = np.zeros((16, 16), dtype=np.int64)
    box(slots, 0, 0, 15, 15, fill)
    out = []
    for qy in (0, 8):
        for qx in (0, 8):
            for y in range(qy, qy + 8):
                row = slots[y, qx:qx + 8]
                bits = lambda keep: int(''.join('1' if keep(v) else '0' for v in row), 2)  # noqa: E731
                out += [bits(lambda v: v and v & 1), bits(lambda v: v and v & 2), bits(lambda v: v != 0)]
    return out


def entry_screen(base, glyphs, data, state, popup=False):
    """Slots of the name entry. base: the screen's slots from the pack (the person's label or the prompt);
    state: name (6 codes, None empty), place, mode (0 kanji, 1 hiragana, 2 katakana), top, row, column
    (-1: the tables' labels, TABLE_COLUMNS: the buttons), side (the label under the cursor there),
    culprit (no tables' labels), cursors (False: the name has ended and the cursors are gone);
    popup: the prompt shows (nothing is drawn over its frame). The cursors show under the prompt too,
    as in the source (their slot is gray for the screen's first PULSE_DELAY frames)."""
    cursors = state.get('cursors', True)
    width = {c: g[0] for c, g in glyphs.items()}
    slots, ink = base.copy(), np.zeros((HEIGHT, WIDTH), dtype=bool)
    labels = layout(width)
    box(slots, NAME_BOX[0], 0, NAME_BOX[1], 15)
    if cursors:
        box(slots, NAME_X + 16 * state['place'], 0, NAME_X + 16 * state['place'] + 15, 15, GREEN)
    for k, code in enumerate(state['name']):
        code = data['placeholder'] if code is None else code
        stamp(ink, glyphs[code][1], centered(width, code, NAME_X + 16 * k), 1)
    for name, y, cursor_side in (('modes', MODE_Y, -1), ('buttons', BUTTON_Y, TABLE_COLUMNS)):
        if name == 'modes' and state.get('culprit'):
            continue
        for k, (x0, x1, row) in enumerate(labels[name]):
            fill = None
            if name == 'modes' and k == state['mode']:
                fill = GRAY
            if cursors and state['column'] == cursor_side and state['side'] == k:
                fill = GREEN
            box(slots, x0, y, x1, y + 15, fill)
            for code, x in row:
                stamp(ink, glyphs[code][1], x, y + 1)
    rows = data[('kanji', 'hiragana', 'katakana')[state['mode']]]
    for r in range(ROWS_SHOWN):
        source_row = state['top'] + r
        y = TABLE_Y + 16 * r
        for c, code in enumerate(rows[source_row]):
            if state['mode'] == 0 and c == 0 and source_row in data['readings']:
                box(slots, 16 * c, y, 16 * c + 15, y + 15, GRAY)
            if cursors and state['row'] == r and state['column'] == c:
                box(slots, 16 * c, y, 16 * c + 15, y + 15, GREEN)
            if code:
                stamp(ink, glyphs[code][1], centered(width, code, 16 * c), y + 1)
    if popup:
        left, top, right, bottom = POPUP
        ink[8 * top:8 * bottom + 8, 8 * left:8 * right + 8] = False
        held = base[8 * top:8 * bottom + 8, 8 * left:8 * right + 8]
        out = compose(slots, ink)
        out[8 * top:8 * bottom + 8, 8 * left:8 * right + 8] = held
        return out
    return compose(slots, ink)


def arrows(state, rows):
    """(up, down): the arrows show when the table has rows above or below the ones shown."""
    return state['top'] > 0, state['top'] + ROWS_SHOWN < rows


def check_places(names, width, strips):
    """Where the name check draws: [(strip name, x, y)] and [(codes, x, y)] for both people.

    strips: {name: (16, w) values 0-2}; a name goes on the line of the strip before it when the strip
    after it still ends within CHECK_RIGHT, else on the next line from INDENT_X."""
    people = (('guest', 'guest_suffix'), ('companion', 'companion_suffix'))
    plans, lines = [], 0
    for (before, after), name in zip(people, names):
        x = ((CHECK_LEFT + strips[before].shape[1] + 7) & ~7) + 1
        ink_after = int(np.nonzero(strips[after].any(axis=0))[0][-1]) + 1
        end = x + text_width(name, width) + 2 if name else x
        same = ((end + 7) & ~7) + ink_after <= CHECK_RIGHT
        if not same:
            x = INDENT_X
            end = x + text_width(name, width) + 2 if name else x
        plans.append((before, after, x, (end + 7) & ~7, same))
        lines += 1 if same else 2
    pitch = min(CHECK_PITCH, (CHECK_BOTTOM - CHECK_TOP - STRIP_ROWS) // (lines - 1))
    y = CHECK_TOP + (CHECK_BOTTOM - CHECK_TOP - STRIP_ROWS - pitch * (lines - 1)) // 2
    strip_places, name_places = [], []
    for (before, after, x, after_x, same), name in zip(plans, names):
        strip_places.append((before, CHECK_LEFT, y))
        if not same:
            y += pitch
        name_places.append((name, x, y + 1))
        strip_places.append((after, after_x, y))
        y += pitch
    return strip_places, name_places


def check_screen(base, glyphs, strips, names, name_slot):
    """Slots of the name check: the base (welcome and menu) with the strips and the names (`name_slot`)."""
    width = {c: g[0] for c, g in glyphs.items()}
    slots, ink = base.copy(), np.zeros((HEIGHT, WIDTH), dtype=bool)
    strip_places, name_places = check_places(names, width, strips)
    for name, x, y in strip_places:
        image = strips[name]
        h, w = image.shape
        area = slots[y:y + h, x:x + w]
        part = image[:, :area.shape[1]]
        area[part == 1] = WHITE
        area[part == 2] = DARK
    for codes_, x, y in name_places:
        for code in codes_:
            stamp(ink, glyphs[code][1], x, y)
            x += width[code] + 2
    return compose(slots, ink, name_slot)


class Entry:
    """The name entry's state as the runtime (profile.c edit_name) moves it, for the checks. Buttons: up,
    down, left, right, one (A), two (back) and pause (Start, end). culprit: (check, list, branch) for the
    culprit's entry (profile_source.culprit and the route's 'culprit' token): hiragana only. The result
    is recorded on "end" even when it differs from the example branch."""
    MODES_SIDE, BUTTONS_SIDE = -1, TABLE_COLUMNS

    def __init__(self, data, name, culprit=None):
        self.data = data
        self.culprit = culprit
        self.name = list(name) + [None] * (NAME_PLACES - len(name))
        self.place = self.mode = self.top = self.row = self.column = self.side = 0
        self.table_row = self.table_column = 0
        self.fresh = True       # the name it began with: the first glyph replaces it, "back" keeps it (the source's)
        if culprit:
            self.mode = 1

    def rows(self):
        return len(self.data[('kanji', 'hiragana', 'katakana')[self.mode]])

    def state(self):
        return dict(name=list(self.name), place=self.place, mode=self.mode, top=self.top, row=self.row,
                    column=self.column, side=self.side, culprit=bool(self.culprit))

    def end(self):
        if self.culprit:
            check, list_index, _ = self.culprit
            typed = [source_data.CULPRIT_END if c is None else c for c in self.name]
            self.answer = source_data.culprit_branch(check, list_index, typed)
        return True

    def put(self, code):
        if self.fresh:
            self.fresh = False
            self.name[1:] = [None] * (NAME_PLACES - 1)
        self.name[self.place] = code
        if self.place + 1 < NAME_PLACES:
            self.place += 1

    def back(self):
        if self.fresh:
            return
        if self.name[self.place] is None and self.place > 0:
            self.place -= 1
        self.name[self.place] = None

    def set_mode(self, mode):
        if mode != self.mode:
            self.mode, self.top = mode, 0

    def press(self, button):
        """Move with a button; True when the name is ended."""
        if button == 'pause':
            return self.end()
        if button == 'two':
            self.back()
        if self.column == self.MODES_SIDE:
            if button == 'left' and self.side > 0:
                self.side -= 1
                self.set_mode(self.side)
            elif button == 'right' and self.side < 2:
                self.side += 1
                self.set_mode(self.side)
            elif button in ('down', 'one'):
                self.column, self.row = self.table_column, self.table_row
        elif self.column == self.BUTTONS_SIDE:
            if button == 'left' and self.side > 0:
                self.side -= 1
            elif button == 'right' and self.side < 3:
                self.side += 1
            elif button == 'up':
                self.column, self.row = self.table_column, self.table_row
            elif button == 'one':
                if self.side == 0:
                    self.put(SPACE)
                elif self.side == 1:
                    self.back()
                elif self.side == 2:
                    self.name, self.place, self.fresh = [None] * NAME_PLACES, 0, False
                else:
                    return self.end()
        else:
            leave = None
            if button == 'up':
                if self.row > 0:
                    self.row -= 1
                elif self.top > 0:
                    self.top -= 1
                elif not self.culprit:
                    leave = self.MODES_SIDE
            elif button == 'down':
                if self.row + 1 < ROWS_SHOWN:
                    self.row += 1
                elif self.top + ROWS_SHOWN < self.rows():
                    self.top += 1
                else:
                    leave = self.BUTTONS_SIDE
            elif button == 'left':
                if self.column > 0:
                    self.column -= 1
                elif not self.culprit:
                    leave = self.MODES_SIDE
            elif button == 'right':
                if self.column + 1 < TABLE_COLUMNS:
                    self.column += 1
                else:
                    leave = self.BUTTONS_SIDE
            elif button == 'one':
                rows = self.data[('kanji', 'hiragana', 'katakana')[self.mode]]
                self.put(rows[self.top + self.row][self.column])
            if leave is not None:
                self.table_row, self.table_column = self.row, self.column
                self.side = self.mode if leave == self.MODES_SIDE else self.row * 4 // ROWS_SHOWN
                self.column = leave
        return False

    def result(self, default):
        """The entered name: its glyphs in order, or the default when it is empty."""
        name = [c for c in self.name if c is not None]
        return name or list(default)


def culprit_keys(data, check, list_index, branch):
    """Buttons (Entry.press) that type the first name of the people the check takes to `branch` that the
    hiragana table can type and that the check takes there, then end it (pause); [] when there is none.
    The cursor moves down or up to the name's glyph's row, then left or right."""
    cells = {code: (r, c) for r, row in enumerate(data['hiragana']) for c, code in enumerate(row) if code}
    for person, names in enumerate([[[code] for code in cells], *check['people']]):
        if check['results'][list_index][person] != branch:
            continue
        for name in names:
            if len(name) > NAME_PLACES or any(code not in cells for code in name):
                continue
            entry, keys = Entry(data, [], (check, list_index, branch)), []
            for code in name:
                r, c = cells[code]
                while entry.top + entry.row != r:
                    keys.append('down' if entry.top + entry.row < r else 'up')
                    entry.press(keys[-1])
                while entry.column != c:
                    keys.append('right' if entry.column < c else 'left')
                    entry.press(keys[-1])
                keys.append('one')
                entry.press('one')
            if entry.press('pause') and entry.answer == branch:
                return keys + ['pause']
    return []
