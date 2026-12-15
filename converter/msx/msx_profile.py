#!/usr/bin/env python3
"""The MSX's bookmark and name screens after the title (docs/msx.md, docs/profile.md).

The source pictures are profile_source's (as the Mega Drive's and the Game Gear's), whole: SCREEN5 is as
wide as the source, so its rows CROP_TOP.. show, each colour at 3 bits (msx_front.THREE).

- Bookmarks: the source's three screens, one per selected card (the selected card bright); the
  runtime loads them into pages 1-3 and shows the selected one, as the source changes in a frame.
- Name screens: the pension at night (darkened by the source's morph) with the source's menu strips
  at their tiles (BG3 one line down), every item in white. The names and the strips after them are
  the runtime's (names.c, 2026-12-15: the names can change, msx_names): it draws each name from the
  tile after its strip in the story font (cyan, shadowed as the story's text: glyph_blit's entry 14
  is the shadow's black here) and lays the strip after it ("様。", "様ですね。") over the page from the
  tile after the name, as the source does (SUFFIXES: their pixels, 0 clear, for page 2 and TIMP).
  Each screen keeps, per item, its strip in the selected pink and the source's cursor left of it; the
  runtime writes them over the screen and restores the screen from a pristine copy.
  - check: the welcome, the names, "start" / "change the names" (+ "erase the bookmark" when the
    bookmark has a record);
  - where: "where do you read from?", "go on" / "from the start" (a bookmark with a record);
  - erase: "the bookmark is erased. Sure?", "yes" / "no".
- Fades: the pension fades in and out like the source (gg_boot.fade_color, the accumulators of
  gg_profile), its 12 colours; the text's four entries do not fade (no text shows then).

The data (stream 'profile'): the pictures, each in two banks (PICTURE_BYTES), then a bank of
tables: the palettes (32 bytes each: bookmarks, name screens, the fade-in's and the fade-out's
steps), the items' rectangles (x/2, y, bytes, rows, then their pink pixels as SCREEN5 bytes) and the
strips after the names (bytes a row, rows, SCREEN5 bytes).
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx'), str(ROOT / 'converter/gg')]
import profile_source  # noqa: E402
import msx_front  # noqa: E402
import msx_video as video  # noqa: E402
import gg_boot  # noqa: E402
import gg_profile  # noqa: E402

BANK = 0x4000
PICTURE_BYTES = video.WIDTH // 2 * video.HEIGHT
TOP = msx_front.TOP
WHITE, SHADOW, PINK, CYAN = (31, 31, 31), (0, 0, 0), (27, 15, 19), (16, 29, 28)   # docs/profile.md
# The name screens' entries after the pension's twelve: glyph_blit draws the names' shadow in entry 14.
E_WHITE, E_PINK, E_SHADOW, E_CYAN = 12, 13, 14, 15
SUFFIXES = ('guest_suffix', 'companion_suffix')
PEOPLE = ('guest', 'companion')
CURSOR_TILES = 2                    # the cursor sits two tiles left of its item
TEXT_ROW_DOWN = 1                   # BG3 shows a line down (profile_source.PENSION_OFFSET)
SCREENS = {
    'check': (('welcome', 'guest', 'companion'), ('start', 'rename')),
    'check_erase': (('welcome', 'guest', 'companion'), ('start', 'rename', 'erase')),
    'where': (('where',), ('continue', 'restart')),
    'erase': (('erase_notice', 'erase_confirm'), ('yes', 'no')),
}
PICTURES = ('bookmark_0', 'bookmark_1', 'bookmark_2', 'pension') + tuple(SCREENS)


def five_bit(image):
    """An 8-bit RGB picture of profile_source (c x 255 // 31) as 5-bit levels, MSX rows."""
    rgb = np.asarray(image).astype(np.int64)[TOP:TOP + video.HEIGHT]
    return (rgb * 31 + 127) // 255


def to_codes(rgb5):
    return video.codes(msx_front.THREE[np.asarray(rgb5)])


def strip_values(strip):
    """A 2bpp strip as (16, width) values: 0 clear, 1 text, 2 shadow."""
    return gg_profile.strip_image(strip)


class Canvas:
    """A screen as 5-bit RGB (rows, 256, 3) with text drawn over it."""

    def __init__(self, base):
        self.rgb = np.array(base)

    def strip(self, values, x, y, ink=WHITE):
        h, w = values.shape
        area = self.rgb[y:y + h, x:x + w]
        part = values[:area.shape[0], :area.shape[1]]
        area[part == 1] = ink
        area[part == 2] = SHADOW

    def glyph(self, rows, x, y, ink):
        """A font glyph (16 rows of 16 bits), shadowed right, down and right-down like the story's."""
        ink_at = {(x + gx, y + gy) for gy, row in enumerate(rows) for gx in range(16) if row >> (15 - gx) & 1}
        shade = {(px + dx, py + dy) for px, py in ink_at for dx, dy in ((1, 0), (0, 1), (1, 1))} - ink_at
        for points, colour in ((shade, SHADOW), (ink_at, ink)):
            for px, py in points:
                if 0 <= px < video.WIDTH and 0 <= py < video.HEIGHT:
                    self.rgb[py, px] = colour


def strip_place(name, strips, after=None):
    """(x, y) of a strip in MSX pixels: its tile, or (for a strip after a name) the tile after `after`."""
    column, row = strips[name]['column'], strips[name]['row']
    x = column * 8 if column is not None else after
    return x, row * 8 + TEXT_ROW_DOWN - TOP


def name_pens(strips, values):
    """Per person (x, y) where the name starts (the tile after the strip before it) and the y of the strip after it."""
    out = []
    for name in PEOPLE:
        x, y = strip_place(name, strips)
        _, sy = strip_place(f'{name}_suffix', strips, 0)
        out.append(((x + values[name].shape[1] + 7) & ~7, y, sy))
    return out


def named(rgb, strips, values, glyphs, names):
    """A check screen with the names drawn as the runtime draws them (for the checks)."""
    canvas = Canvas(rgb)
    for (pen, y, sy), name, suffix in zip(name_pens(strips, values), names, SUFFIXES):
        for code in name:
            width, rows = glyphs[code]
            canvas.glyph(rows, pen, y, CYAN)
            pen += width + 2
        canvas.strip(values[suffix], (pen + 7) & ~7, sy)            # from the tile after the name
    return canvas.rgb


def screen(base, strips, values, kind):
    """The screen (5-bit RGB) with its strips (not the names, nor the strips after them), and per item (strip box,
    cursor box)."""
    canvas = Canvas(base)
    texts, items = SCREENS[kind]
    for name in texts:
        x, y = strip_place(name, strips)
        canvas.strip(values[name], x, y)
    boxes = []
    for name in items:
        x, y = strip_place(name, strips)
        canvas.strip(values[name], x, y)
        boxes.append(((x, y, values[name].shape[1], 16), (x - 8 * CURSOR_TILES, y, 16, 16)))
    return canvas.rgb, boxes


def highlighted(rgb, boxes, values, cursor, strips, kind):
    """The items' rectangles in pink with the cursor: [(x, y, w, h, 5-bit RGB)] per item, strip then cursor."""
    out = []
    _, items = SCREENS[kind]
    for name, (strip_box, cursor_box) in zip(items, boxes):
        for box, image in ((strip_box, values[name]), (cursor_box, cursor)):
            x, y, w, h = box
            canvas = Canvas(rgb[y:y + h, x:x + w])
            canvas.strip(image, 0, 0, PINK)
            out.append((x, y, w, h, canvas.rgb))
    return out


def fade_palettes(colors5, accumulators):
    """Per accumulator: the colours (5-bit RGB) faded as the source (gg_boot.fade_color)."""
    words = [int(r) | int(g) << 5 | int(b) << 10 for r, g, b in colors5]
    out = []
    for acc in accumulators:
        faded = [gg_boot.fade_color(w, acc) for w in words]
        out.append([(w & 31, w >> 5 & 31, w >> 10 & 31) for w in faded])
    return out


def palette_bytes(codes16):
    return b''.join(video.palette_bytes(int(c)) for c in codes16)


def even_box(x, w):
    """A box widened to whole bytes (x and width even)."""
    x0, x1 = x & ~1, (x + w + 1) & ~1
    return x0, x1 - x0


def build(source, glyphs):
    """(data, defines, report) of the bookmark and name screens."""
    rom = (source / 'original.smc').read_bytes()
    strips = profile_source.strips(rom)
    values = {name: strip_values(s) for name, s in strips.items()}
    cursor = gg_profile.cursor_image(rom)
    bookmarks = [five_bit(image) for image in profile_source.bookmark_screens(rom, source)]
    pension = five_bit(profile_source.pension_screen(rom, source))
    screens, boxes = {}, {}
    for kind in SCREENS:
        screens[kind], boxes[kind] = screen(pension, strips, values, kind)
    # Palettes: the bookmarks' colours; the pension's then the text's four.
    book_codes = np.unique(np.concatenate([to_codes(b).ravel() for b in bookmarks]))
    pension_codes = [int(c) for c in np.unique(to_codes(pension))]
    text_codes = [int(c) for c in video.codes(msx_front.THREE[np.array([WHITE, SHADOW, PINK, CYAN])])]
    white, shadow, pink, cyan = text_codes
    if len(pension_codes) != E_WHITE:
        raise ValueError(f'The pension has {len(pension_codes)} colours: the name screens keep entries 12-15 for the text')
    name_codes = pension_codes + [white, pink, shadow, cyan]             # E_WHITE, E_PINK, E_SHADOW, E_CYAN
    if len(book_codes) > 16:
        raise ValueError('A profile screen needs more than 16 colours')
    book_entry = {int(c): k for k, c in enumerate(book_codes)}
    name_entry = {c: k for k, c in reversed(list(enumerate(name_codes)))}   # the pension's black: entry 0

    def indices(rgb5, entry):
        codes = to_codes(rgb5)
        return video.lookup(entry)[codes]

    pictures = [indices(b, book_entry) for b in bookmarks] + [indices(pension, name_entry)] + \
        [indices(screens[k], name_entry) for k in SCREENS]
    data = bytearray()
    for picture in pictures:
        raw = video.packed(picture)
        data += raw + bytes(2 * BANK - len(raw))
    # Tables: palettes, then the items' pink rectangles.
    tables = bytearray()
    offsets = {}

    def palette(name, codes16):
        offsets[name] = len(tables)
        tables.extend(palette_bytes(list(codes16) + [0] * (16 - len(codes16))))
    palette('bookmarks', book_codes)
    palette('names', name_codes)
    # The pension's colours by entry, 5-bit (the text's entries kept).
    pension_by_entry = []
    for c in name_codes[:len(pension_codes)]:
        mask = to_codes(pension) == c
        pension_by_entry.append(tuple(int(v) for v in pension[mask][0]))
    fade_in = fade_palettes(pension_by_entry, gg_profile.fade_in_accumulators())
    fade_out = fade_palettes(pension_by_entry, gg_profile.fade_out_accumulators())
    offsets['fade_in'] = len(tables)
    for step in fade_in:
        tables.extend(palette_bytes(list(to_codes(np.array(step))) + name_codes[len(step):]))
    offsets['fade_out'] = len(tables)
    for step in fade_out:
        tables.extend(palette_bytes(list(to_codes(np.array(step))) + name_codes[len(step):]))
    items = {}
    for kind in SCREENS:
        items[kind] = len(tables)
        rects = highlighted(screens[kind], boxes[kind], values, cursor, strips, kind)
        for x, y, w, h, rgb5 in rects:
            x0, width = even_box(x, w)
            full = screens[kind][y:y + h, x0:x0 + width].copy()
            full[:, x - x0:x - x0 + w] = rgb5
            raw = video.packed(indices(full, name_entry))
            tables += bytes([x0 // 2]) + y.to_bytes(2, 'little') + bytes([width // 2, h]) + raw
    suffixes = []
    for name in SUFFIXES:
        suffixes.append(len(tables))
        part = values[name]
        pixels = np.where(part == 1, E_WHITE, np.where(part == 2, E_SHADOW, 0))
        tables += bytes([part.shape[1] // 2, part.shape[0]]) + video.packed(pixels)
    if len(tables) > BANK:
        raise ValueError('The profile tables do not fit a bank')
    pens = name_pens(strips, values)
    data += tables
    defines = dict(PROFILE_PICTURES=len(pictures), PROFILE_TABLES=len(pictures) * 2,
                   PROFILE_PALETTE_BOOKMARKS=offsets['bookmarks'], PROFILE_PALETTE_NAMES=offsets['names'],
                   PROFILE_FADE_IN_TABLE=offsets['fade_in'], PROFILE_FADE_IN_STEPS=len(fade_in),
                   PROFILE_FADE_OUT_TABLE=offsets['fade_out'], PROFILE_FADE_OUT_STEPS=len(fade_out),
                   PROFILE_ITEMS='{' + ','.join(str(items[k]) for k in SCREENS) + '}',
                   PROFILE_ITEM_COUNTS='{' + ','.join(str(len(SCREENS[k][1])) for k in SCREENS) + '}',
                   **{f'PROFILE_{name.upper()}': value for name, value in gg_profile.FRAMES.items()},
                   PROFILE_BLINK_FRAMES=gg_profile.BLINK_FRAMES,
                   PROFILE_SUFFIXES='{' + ','.join(map(str, suffixes)) + '}',
                   PROFILE_NAME_PENS='{' + ','.join(str(x) for x, _, _ in pens) + '}',
                   PROFILE_NAME_ROWS='{' + ','.join(str(y + 2) for _, y, _ in pens) + '}',   # the font's first row
                   PROFILE_SUFFIX_ROWS='{' + ','.join(str(sy) for _, _, sy in pens) + '}',
                   PROFILE_NAME_INK=E_CYAN, PROFILE_NAME_SHADOW=E_SHADOW,
                   PROFILE_NAMED='{' + ','.join('1' if k.startswith('check') else '0' for k in SCREENS) + '}')
    report = dict(pictures=list(PICTURES), bytes=len(data), bookmark_colours=len(book_codes),
                  name_colours=len(name_codes), fade_in_steps=len(fade_in), fade_out_steps=len(fade_out),
                  table_bytes=len(tables))
    return bytes(data), defines, report
