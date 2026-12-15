#!/usr/bin/env python3
"""The bookmark, name check and name entry screens for the Game Gear (docs/gg.md).

The source pictures come from profile_source.py (the same as the Mega Drive
version): the three bookmark screens with the selected card bright, and the
pension at night darkened by the morph. Each is reduced to 160x144 and fitted to
two palettes (gg_picture.fit). The bookmark screens are the whole source screen
reduced; the stereo/mono switch is left out. On the name check the source's
menu text strips (2bpp, bank $04) keep their size and are laid out again for
160 pixels: the welcome line in two and the menu. The names and the strips
around them are placed by the runtime (gg_names.check_places), as the names
change on the name entry (gg_names), whose screens' own parts (the person's label
and the prompt) are here too.

pack() turns the screens into a tile pool, 360 cells per screen, the palettes
of every frame of the fades and the name entry's data (its tables as font
indices, the strips around the names, the arrows), which the runtime
(profile.c) shows on the source's frames (FRAMES below, measured with MesenCE).
"""
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import profile_source as source_data  # noqa: E402
import gg_boot  # noqa: E402
import gg_names as names_layout  # noqa: E402
import gg_picture as picture  # noqa: E402
import gg_text  # noqa: E402
import gg_video as video  # noqa: E402

# Frames measured on the source (power-on frames, MesenCE; P and Q are the frames
# the button went down): after the title's black frame the bookmarks appear 51
# frames later (the source shows them after a button on the title; without one it
# plays its demo, which this port leaves out like the Mega Drive's). A choice at P
# cuts the screen at P+4, the pension fades in from P+44 to P+62 and the text
# shows at P+74. "Start" at Q clears the text at Q+2, fades the pension out from
# Q+23 (black at Q+118) and the story begins at Q+329. "Change the names" at R
# clears the text at R+2 too, the name entry shows at R+57 with its prompt for
# 184 frames; "end" at S shows the next person's at S+9, and after the second one
# the entry goes at S+5 and the name check's text shows again at S+32.
# With a bookmark that holds a save, "start" at Q asks where to read from: the text clears at Q+2, the
# question and its items show at Q+34 and the cursor at Q+35 (it blinks every 16 frames; a move at M shows at
# M+2, button 2 does nothing). "Go on" at R clears the text at R+2 and fades the pension out as "start" does a
# frame later (the fade's accumulator from 0 at R+22), and its page shows; "from the beginning" goes on as
# "start" (measured 2026-11-25 with MesenCE and a bookmark of scripts/sfc_save.py).
# The culprit's entry in the story (engine service $04 in frame C, MesenCE from a savestate before
# it) shows at C+40; "end" at E (with a name that takes the route's branch) takes the cursors away
# at E+2 and the screen to black at E+4, and the story goes on at E+25 (the next picture command).
# The text of a resumed page starts this long after "go on": its prologue's picture (gg_save) then fades in
# from R+161, as the source's does on a page that has no picture of its own (measured 2026-11-25).
RESUME = 127
FRAMES = dict(bookmarks_after_black=51, cut=4, fade_in=44, text=74, clear=2, fade_out=23, fade_out_frames=96,
              story=329, entry=57, prompt=184, next_person=9, entry_clear=5, check_again=32,
              culprit=40, culprit_cursors=2, culprit_black=4, culprit_resume=25,
              where=34, where_cursor=35, resume_fade_out=24, resume=RESUME)
# Both fades subtract levels from every color (gg_boot.fade_color, as the copyright's). The
# accumulator of the fade-in is 19,120 at P+44 and falls by fade_delta(122) a frame; the
# fade-out's rises by fade_delta(100) a frame from 0 at Q+21 (fitted to the source's CGRAM).
FADE_IN_ACC, FADE_IN_SELECTOR = 19120, 122
FADE_OUT_ZERO, FADE_OUT_SELECTOR = 21, 100
# The culprit's check tables in font indices (entry_data): the separator, and the codes the font lacks.
CULPRIT_SEPARATOR, CULPRIT_UNTYPED = 0x7FFD, 0x7FFE
BLINK_FRAMES = 16               # the cursor blinks every 16 frames
# The names are drawn by the runtime's text composition, whose second ink color is slot 13.
SLOT_SELECTED, SLOT_NAME, SLOT_SHADOW, SLOT_TEXT = 12, 13, 14, 15
TEXT_COLORS = {SLOT_NAME: (16, 29, 28), SLOT_SELECTED: (27, 15, 19), SLOT_SHADOW: (0, 0, 0), SLOT_TEXT: (31, 31, 31)}
PEOPLE = ('hero', 'heroine')
CHECK_NAMES = ['start_on', 'start_off', 'rename_on', 'rename_off']
SCREENS = ['bookmark_0', 'bookmark_1', 'bookmark_2', 'pension'] + CHECK_NAMES + \
    [f'entry_{who}' for who in PEOPLE] + [f'prompt_{who}' for who in PEOPLE] + [f'{name}_named' for name in CHECK_NAMES] + \
    ['entry_culprit'] + ['continue_on', 'continue_off', 'restart_on', 'restart_off']
# The name check without the names (the runtime places other names), and with the default ones (shown as they are).
CHECK_SCREENS = range(4, 8)
NAMED_SCREENS = range(12, 16)
WHERE_SCREENS = range(17, 21)           # where to read from: "go on" or "from the beginning" selected, cursor on/off
LEFT, LINE = 4, 18
MENU = dict(start=(24, names_layout.CHECK_BOTTOM), rename=(24, names_layout.CHECK_BOTTOM + LINE))
WHERE_MENU = dict(zip(('continue', 'restart'), MENU.values()))     # where the name check's items are
WHERE_TOP = names_layout.CHECK_TOP      # the question, on the line of the guest's (the source's row 6)
CHECK_STRIPS = ('guest', 'guest_suffix', 'companion', 'companion_suffix')
SPRITE_SLOTS = {1: names_layout.DARK, 2: names_layout.GRAY, 3: names_layout.WHITE}


def strip_image(strip):
    """A 2bpp text strip as (16, width) values: 0 clear, 1 text, 2 shadow."""
    data, n = bytes.fromhex(strip['data']), strip['tiles']
    image = np.zeros((16, n * 8), dtype=np.int64)
    for half in range(2):
        for t in range(n):
            base = (half * n + t) * 16
            for y in range(8):
                p0, p1 = data[base + 2 * y], data[base + 2 * y + 1]
                for x in range(8):
                    image[half * 8 + y, t * 8 + x] = (p0 >> (7 - x) & 1) | (p1 >> (7 - x) & 1) << 1
    return image


def cursor_image(rom):
    """The source's selection cursor (2x2 2bpp tiles) as (16, 16) values."""
    offset = source_data.file_offset(source_data.CURSOR)
    return strip_image(dict(data=rom[offset:offset + 64].hex(), tiles=2))


def split_welcome(image, room):
    """The welcome strip cut at its last clear column that leaves the first part within `room`."""
    clear = [c for c in range(1, min(room, image.shape[1])) if not image[:, c].any()]
    cut = max(c for c in clear if image[:, :c].any())
    second = image[:, cut:]
    first_ink = np.nonzero(second.any(axis=0))[0][0]
    return image[:, :cut], second[:, first_ink:]


class Canvas:
    """Slots of a screen: the picture's slots with 2bpp parts drawn over them."""
    def __init__(self, slots):
        self.slots = slots.copy()

    def strip(self, image, x, y, text=SLOT_TEXT):
        h, w = image.shape
        area = self.slots[y:y + h, x:x + w]
        part = image[:, :area.shape[1]]
        area[part == 1] = text
        area[part == 2] = SLOT_SHADOW
        return x + w

    def ui(self, block, x, y):
        """Source UI tiles (0 clear, 1 dark, 2 gray, 3 white) in the name entry's slots."""
        h, w = block.shape
        area = self.slots[y:y + h, x:x + w]
        for value, slot in SPRITE_SLOTS.items():
            area[block[:, :area.shape[1]] == value] = slot


def name_check(base, strips, cursor, selected, cursor_on):
    """Slots of one name check screen without the names and the strips around them (gg_names places them)."""
    canvas = Canvas(base)
    first, second = split_welcome(strips['welcome'], video.WIDTH - 2 * LEFT)
    canvas.strip(first, LEFT, 4)
    canvas.strip(second, LEFT + 12, 4 + LINE)
    for item, (x, y) in MENU.items():
        canvas.strip(strips[item], x, y, SLOT_SELECTED if item == selected else SLOT_TEXT)
    if cursor_on:
        x, y = MENU[selected]
        canvas.strip(cursor, x - 16, y, SLOT_SELECTED)
    return canvas.slots


def where(base, strips, cursor, selected, cursor_on):
    """Slots of the question where to read from, `selected` ('continue' or 'restart') in its color."""
    canvas = Canvas(base)
    question = strips['where']
    ink = np.nonzero(question.any(axis=0))[0]
    question = question[:, :ink[-1] + 2]
    canvas.strip(question, max(0, (video.WIDTH - question.shape[1]) // 2), WHERE_TOP)
    for item, (x, y) in WHERE_MENU.items():
        canvas.strip(strips[item], x, y, SLOT_SELECTED if item == selected else SLOT_TEXT)
    if cursor_on:
        x, y = WHERE_MENU[selected]
        canvas.strip(cursor, x - 16, y, SLOT_SELECTED)
    return canvas.slots


def entry_screens(base, tiles, glyphs):
    """The name entry's own parts on black (gg_names: the runtime draws the rest there): the name's frame, the
    labels' frames and glyphs, and the person's label at the top left, then the prompt over the table
    ("<person> の名前を 決めて下さい" in the source's UI tiles and frame), for both people."""
    base = names_layout.frames(np.full_like(base, names_layout.DARK), glyphs)
    labels = {who: names_layout.ui_block(tiles, *names_layout.UI_PEOPLE[who]) for who in PEOPLE}
    out = []
    for who in PEOPLE:
        canvas = Canvas(base)
        canvas.ui(labels[who], 0, 0)
        out.append(canvas.slots)
    left, top, right, bottom = names_layout.POPUP
    frame = names_layout.UI_FRAME
    for who in PEOPLE:
        canvas = Canvas(base)
        for column in range(left, right + 1):
            for row in range(top, bottom + 1):
                edge = ('top' if row == top else 'bottom' if row == bottom else '',
                        'left' if column == left else 'right' if column == right else '')
                name = '_'.join(e for e in edge if e)
                if name:
                    canvas.ui(tiles[frame[name]], 8 * column, 8 * row)
        label = labels[who]
        canvas.ui(label, 8 * (left + (2 if who == 'heroine' else 1)), 8 * (top + 1))
        canvas.ui(names_layout.ui_block(tiles, *names_layout.UI_OF), 8 * (left + 7), 8 * (top + 1))
        canvas.ui(names_layout.ui_block(tiles, *names_layout.UI_OF_REST), 8 * (left + 9), 8 * (top + 1))
        canvas.ui(names_layout.ui_block(tiles, *names_layout.UI_DECIDE), 8 * (left + 4), 8 * (top + 4))
        out.append(canvas.slots)
    return out


def culprit_screen(base, tiles, glyphs):
    """The culprit's entry in the story: black, the name's and the buttons' frames (no tables' labels), and the
    source's "culprit" label at the top left."""
    canvas = Canvas(names_layout.frames(np.full_like(base, names_layout.DARK), glyphs, modes=False))
    canvas.ui(names_layout.ui_block(tiles, *names_layout.UI_PEOPLE['culprit']), 0, 0)
    return canvas.slots


def screens(rom, source):
    """The screens (SCREENS) as (slots (144, 160), cell palettes (18, 20)) and their two palette sets."""
    books = [picture.shrink(im) for im in source_data.bookmark_screens(rom, source)]
    book_words, book_fit = picture.fit(books, reserved={SLOT_TEXT: (15, 15, 15)}, smoothness=2.0)
    pension = picture.shrink(source_data.pension_screen(rom, source))
    reserved = {s: tuple(int(v) for v in video.quantize(np.array(c))) for s, c in TEXT_COLORS.items()}
    check_words, ((base, check_palette),) = picture.fit([pension], reserved=reserved, smoothness=2.0)
    strips = {k: strip_image(v) for k, v in source_data.strips(rom).items()}
    cursor = cursor_image(rom)
    result = list(book_fit) + [(base, check_palette)]
    for selected in ('start', 'rename'):
        for on in (True, False):
            result.append((name_check(base, strips, cursor, selected, on), check_palette))
    glyphs = glyphs_of(rom, source)
    result += [(slots, check_palette) for slots in entry_screens(base, names_layout.ui_tiles(rom), glyphs)]
    names = source_data.names(rom)
    result += [(names_layout.check_screen(slots, glyphs, strips, names, SLOT_NAME), check_palette)
               for slots, _ in result[CHECK_SCREENS.start:CHECK_SCREENS.stop]]
    result.append((culprit_screen(base, names_layout.ui_tiles(rom), glyphs), check_palette))
    for selected in ('continue', 'restart'):
        for on in (True, False):
            result.append((where(base, strips, cursor, selected, on), check_palette))
    return result, book_words, check_words


# The 5-bit SFC level that Mesen shows closest to every 4-bit Game Gear level.
FIVE_BIT = np.abs(video.sfc_8bit(np.arange(32))[None] - video.GG_LEVELS[:, None]).argmin(1)


def fade_in_accumulators():
    """The source's fade-in accumulator on every frame from P+44 until the colors are full."""
    delta, acc, out = gg_boot.fade_delta(FADE_IN_SELECTOR), FADE_IN_ACC, []
    while acc > 0:
        out.append(acc)
        acc -= delta
    return out


def fade_out_accumulators():
    """The source's fade-out accumulator on the frames Q+23 to Q+118."""
    delta = gg_boot.fade_delta(FADE_OUT_SELECTOR)
    first = FRAMES['fade_out']
    return [delta * (k - FADE_OUT_ZERO) for k in range(first, first + FRAMES['fade_out_frames'])]


def faded(words, acc, keep=()):
    """CRAM words faded like the source: every color taken to its 5-bit SFC level, lowered by
    gg_boot.fade_color and back to the nearest Game Gear level (slots in `keep` black)."""
    out = []
    for k, w in enumerate(words):
        if k % 16 in keep:
            out.append(0)
            continue
        c5 = FIVE_BIT[[w & 15, w >> 4 & 15, w >> 8 & 15]]
        color = gg_boot.fade_color(int(c5[0] | c5[1] << 5 | c5[2] << 10), acc)
        out.append(int(video.color_word(video.quantize([color & 31, color >> 5 & 31, color >> 10 & 31]))))
    return out


def color(rgb5):
    return int(video.color_word(video.quantize(np.array(rgb5))))


def entry_colors(check):
    """The name check's CRAM with the name entry's colors in 12-15 (12, the cursor, starts gray)."""
    out = list(check)
    for base in (0, 16):
        out[base + names_layout.GREEN] = color(names_layout.GRAY_RGB5)
        out[base + names_layout.GRAY] = color(names_layout.GRAY_RGB5)
        out[base + names_layout.DARK] = 0
        out[base + names_layout.WHITE] = color((31, 31, 31))
    return out


def pulse_words():
    """The cursor's CRAM word for every level of its pulse (gg_names.PULSE)."""
    return [color((0, level, 0)) for level, _ in names_layout.PULSE]


def palettes(book_words, check_words):
    """Every CRAM the screens use: bookmarks, the pension fade-in (text hidden), the name check, the fade-out,
    the name entry."""
    book = book_words[0] + book_words[1]
    check = check_words[0] + check_words[1]
    hidden = tuple(TEXT_COLORS)
    table = [book, [0] * 32]
    fade_in = [faded(check, acc, hidden) for acc in fade_in_accumulators()]
    fade_out = [faded(check, acc) for acc in fade_out_accumulators()]
    index = dict(bookmarks=0, black=1, fade_in=2, check=2 + len(fade_in), fade_out=3 + len(fade_in),
                 entry=3 + len(fade_in) + len(fade_out))
    return table + fade_in + [check] + fade_out + [entry_colors(check)], index


def strip_planes(image, shift=0):
    """A strip as its text rows, then its shadow rows (16 each, a byte per 8 pixels, bit 7 the left one),
    `shift` pixels right in its first byte (the runtime places strips on tile columns)."""
    tiles = -(-(shift + image.shape[1]) // 8)
    padded = np.zeros((image.shape[0], 8 * tiles), dtype=image.dtype)
    padded[:, shift:shift + image.shape[1]] = image
    out = bytearray()
    for value in (1, 2):
        for row in padded == value:
            out += bytes(int(''.join('1' if b else '0' for b in row[k:k + 8]), 2) for k in range(0, len(row), 8))
    return bytes(out), tiles


def planar_tile(values):
    """(8, 8) color slots as a Game Gear tile (a row: planes 0-3, bit 7 the left pixel)."""
    out = bytearray()
    for row in values:
        for plane in range(4):
            out.append(int(''.join(str(int(v) >> plane & 1) for v in row), 2))
    return bytes(out)


def arrow_tiles(tiles):
    """The up and down arrows (2 tiles each) as sprite tiles: the arrow alone, without the frame around it."""
    out = []
    for first in (names_layout.UI_UP, names_layout.UI_DOWN):
        block = names_layout.ui_block(tiles, first, 2, 1).copy()
        block[:, :3] = 0
        block[:, 12:] = 0
        slots = np.zeros(block.shape, dtype=np.int64)
        for value, slot in SPRITE_SLOTS.items():
            slots[block == value] = slot
        out += [planar_tile(slots[:, :8]), planar_tile(slots[:, 8:])]
    return out


def culprit_tables(check, index):
    """The culprit's check (profile_source.culprit) for the runtime's culprit.c, in font indices (codes the font
    lacks, which no typed name holds, as CULPRIT_UNTYPED): drop, suffixes, names (words, $FFFF ends) and the
    lists' results (bytes)."""
    word = lambda code: index.get(code, CULPRIT_UNTYPED)  # noqa: E731
    words = lambda values: b''.join(v.to_bytes(2, 'little') for v in values)  # noqa: E731
    end = [source_data.CULPRIT_END]
    drop = [word(c) for c in check['drop']] + end
    suffixes = [w for suffix in check['suffixes'] for w in [word(c) for c in suffix] + end] + end
    names = []
    for person, group in enumerate(check['people']):
        names += ([CULPRIT_SEPARATOR] if person else []) + [w for name in group for w in [word(c) for c in name] + end]
    if max(index.values()) >= CULPRIT_SEPARATOR:
        raise ValueError('Font indices reach the culprit check\'s marks')
    return dict(culprit_drop=words(drop), culprit_suffixes=words(suffixes), culprit_names=words(names + end),
                culprit_results=bytes(b for results in check['results'] for b in results))


def entry_data(rom, source, index):
    """The name entry's data for the runtime, as bytes with the offsets of its parts: the three tables
    (rows of 10 font indices), the kanji rows that start a reading (a byte each), the name check's strips
    (strip_planes), the arrows' sprite tiles and the culprit's check (culprit_tables)."""
    tables = names_layout.tables(rom)
    strips = {k: strip_image(v) for k, v in source_data.strips(rom).items()}
    blob, offsets = bytearray(), {}

    def add(name, data):
        offsets[name] = len(blob)
        blob.extend(data)

    for name in ('hiragana', 'katakana', 'kanji'):
        add(name, b''.join(index[c].to_bytes(2, 'little') for row in tables[name] for c in row))
    add('readings', bytes(int(r in tables['readings']) for r in range(len(tables['kanji']))))
    strip_tiles = {}
    for name in CHECK_STRIPS:
        # The strips before the names start at CHECK_LEFT, the ones after them on a tile column.
        planes, strip_tiles[name] = strip_planes(strips[name], names_layout.CHECK_LEFT % 8 if name in ('guest', 'companion') else 0)
        add(name, planes)
    add('arrows', b''.join(arrow_tiles(names_layout.ui_tiles(rom))))
    check = source_data.culprit(rom)
    # The text prints each group's first name on a match; unlike untypable aliases it needs real glyphs.
    missing = {c for group in check['people'] for c in group[0]} - index.keys()
    if missing:
        raise ValueError(f'The font lacks stored culprit name glyphs: {sorted(missing)}')
    for name, data in culprit_tables(check, index).items():
        add(name, data)
    ink = {name: int(np.nonzero(strips[name].any(axis=0))[0][-1]) + 1 for name in CHECK_STRIPS}
    return dict(blob=bytes(blob), offsets=offsets, kanji_rows=len(tables['kanji']), strip_tiles=strip_tiles,
                strip_widths={name: strips[name].shape[1] for name in CHECK_STRIPS}, strip_ink=ink,
                culprit_results=len(check['people']) + 1)


def pack(rom, source, font_codes):
    """The screens for the runtime: a tile pool, cells per screen, the palettes and the name entry's data.
    font_codes: the font's codes in index order (gg_text's report)."""
    shown, book_words, check_words = screens(rom, source)
    pool, cells_of = {video.BLANK: 0}, []
    for slots, palette in shown:
        tiles = video.ring_tiles(slots)
        cells = []
        for row in range(video.HEIGHT // 8):
            for column in range(video.WIDTH // 8):
                tile = tiles[row, column].tobytes()
                cells.append(pool.setdefault(tile, len(pool)) | int(palette[row, column]) << 15)
        cells_of.append(cells)
    cram, cram_index = palettes(book_words, check_words)
    index = {c: k for k, c in enumerate(font_codes)}
    entry = entry_data(rom, source, index)
    # The labels filled (the table shown gray, the label under the cursor green): their tile rows' cells.
    glyphs = glyphs_of(rom, source)
    base, palette = shown[SCREENS.index('entry_hero')]
    variants = bytearray()
    for group, count in (('modes', 3), ('buttons', 4)):
        top = (names_layout.MODE_Y if group == 'modes' else names_layout.BUTTON_Y) // 8
        for k in range(count):
            for fill in (names_layout.GRAY, names_layout.GREEN):
                tiles = video.ring_tiles(names_layout.label_variant(base, glyphs, group, k, fill))
                for row in (top, top + 1):
                    for column in range(video.WIDTH // 8):
                        word = pool.setdefault(tiles[row, column].tobytes(), len(pool)) | int(palette[row, column]) << 15
                        variants += word.to_bytes(2, 'little')
    entry['offsets']['labels'] = len(entry['blob'])
    entry['blob'] += bytes(variants)
    return dict(pool=list(pool), cells=cells_of, cram=cram, cram_index=cram_index, shown=shown,
                words=dict(bookmarks=book_words, check=check_words), entry=entry, index=index)


def glyphs_of(rom, source):
    return names_layout.glyphs_with_labels(rom, gg_text.bdf(source / 'out/gfx/font/kamaitachi_rom_font.bdf'))


def check_view(data, rom, source, screen, names=None):
    """Slots of a name check screen with the names placed (the default names unless given)."""
    strips = {k: strip_image(v) for k, v in source_data.strips(rom).items()}
    base, _ = data['shown'][screen]
    return names_layout.check_screen(base, glyphs_of(rom, source), strips, names or source_data.names(rom), SLOT_NAME)


def render(slots, palette, cram):
    """8-bit RGB (144, 160, 3) of slots with cell palettes and a CRAM (32 words)."""
    per_pixel = np.repeat(np.repeat(palette, 8, 0), 8, 1)
    return video.word_rgb(np.array(cram)[slots + 16 * per_pixel]).astype(np.uint8)


def expected(data, screen, cram, slots=None):
    """The picture of a screen with a CRAM (32 words), 8-bit RGB (144, 160, 3); slots: drawn over it."""
    base, palette = data['shown'][screen]
    return render(base if slots is None else slots, palette, cram)


def binary(data):
    """The pack as bytes and where its parts are: the CRAM table first, then the cells of every screen and
    the name entry's data (none across a bank), then the tile pool from a bank of its own.
    Places are (bank from the pack's first, address in slot 2)."""
    bank = 0x4000
    out = bytearray(b''.join(int(w).to_bytes(2, 'little') for row in data['cram'] for w in row))

    def place(blob):
        if len(out) % bank + len(blob) > bank:
            out.extend(bytes(-len(out) % bank))
        where = divmod(len(out), bank)
        out.extend(blob)
        return where[0], 0x8000 + where[1]

    screens_ = [place(b''.join(int(c).to_bytes(2, 'little') for c in cells)) for cells in data['cells']]
    entry = place(data['entry']['blob'])
    out.extend(bytes(-len(out) % bank))
    pool_bank = len(out) // bank
    if len(data['pool']) > 512 * (256 - pool_bank):
        raise ValueError('Too many profile tiles')
    out.extend(b''.join(data['pool']))
    return bytes(out), dict(screens=screens_, entry=entry, pool_bank=pool_bank)


def build(source, output, rom, font_codes):
    data = pack(rom, source, font_codes)
    blob, places = binary(data)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'profile.bin').write_bytes(blob)
    glyphs = glyphs_of(rom, source)
    labels = names_layout.layout({c: g[0] for c, g in glyphs.items()})
    index = data['index']
    entry = data['entry']
    report = dict(format='kamaitachi-gg-profile', version=2, screens=SCREENS, tiles=len(data['pool']),
                  palettes=len(data['cram']), cram_index=data['cram_index'], bytes=len(blob), frames=FRAMES,
                  blink_frames=BLINK_FRAMES, places=places,
                  entry=dict(offsets=entry['offsets'], kanji_rows=entry['kanji_rows'], strip_tiles=entry['strip_tiles'],
                             culprit_results=entry['culprit_results'],
                             strip_widths=entry['strip_widths'],
                             strip_ink=entry['strip_ink'], placeholder=index[source_data.table(rom)['placeholder']],
                             space=index[names_layout.SPACE], pulse=pulse_words(),
                             labels={k: [(x0, x1, [(index[c], x) for c, x in row]) for x0, x1, row in rows]
                                     for k, rows in labels.items()}))
    (output / 'profile.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def c_array(values):
    return '{' + ','.join(str(v) for v in values) + '}'


def defines(report, boot_last_frame):
    """layout.h values for profile.c."""
    frames, index, places, entry = report['frames'], report['cram_index'], report['places'], report['entry']
    rows = '{' + ','.join(str(cell // (video.WIDTH // 8)) for cell in range(360)) + '}'
    out = dict(PROFILE_CELL_ROWS=rows,
               PROFILE_BLINK_FRAMES=report['blink_frames'],
               PROFILE_BOOKMARKS=boot_last_frame + frames['bookmarks_after_black'], PROFILE_CUT=frames['cut'],
               PROFILE_FADE_IN=frames['fade_in'], PROFILE_FADE_IN_STEPS=index['check'] - index['fade_in'],
               PROFILE_TEXT=frames['text'], PROFILE_CLEAR=frames['clear'], PROFILE_FADE_OUT=frames['fade_out'],
               PROFILE_FADE_OUT_STEPS=frames['fade_out_frames'], PROFILE_STORY=frames['story'],
               PROFILE_ENTRY=frames['entry'], PROFILE_PROMPT=frames['prompt'], PROFILE_NEXT_PERSON=frames['next_person'],
               PROFILE_ENTRY_CLEAR=frames['entry_clear'], PROFILE_CHECK_AGAIN=frames['check_again'],
               PROFILE_CRAM_BOOKMARKS=index['bookmarks'], PROFILE_CRAM_BLACK=index['black'],
               PROFILE_CRAM_FADE_IN=index['fade_in'], PROFILE_CRAM_CHECK=index['check'],
               PROFILE_CRAM_FADE_OUT=index['fade_out'], PROFILE_CRAM_ENTRY=index['entry'],
               PROFILE_SCREEN_BANKS=c_array(b for b, _ in places['screens']),
               PROFILE_SCREEN_ADDRESSES=c_array(a for _, a in places['screens']),
               PROFILE_POOL_BANK=places['pool_bank'], PROFILE_DATA_BANK=places['entry'][0],
               PROFILE_DATA=places['entry'][1], PROFILE_CULPRIT=frames['culprit'],
               PROFILE_CULPRIT_CURSORS=frames['culprit_cursors'], PROFILE_CULPRIT_BLACK=frames['culprit_black'],
               PROFILE_CULPRIT_RESUME=frames['culprit_resume'], CULPRIT_SEPARATOR=CULPRIT_SEPARATOR,
               PROFILE_WHERE=frames['where'], PROFILE_WHERE_CURSOR=frames['where_cursor'],
               PROFILE_RESUME_FADE_OUT=frames['resume_fade_out'], PROFILE_RESUME=frames['resume'],
               CULPRIT_RESULTS=entry['culprit_results'])
    for name, offset in entry['offsets'].items():
        out[f'PROFILE_DATA_{name.upper()}'] = offset
    out.update(ENTRY_KANJI_ROWS=entry['kanji_rows'], ENTRY_PLACEHOLDER=entry['placeholder'], ENTRY_SPACE=entry['space'],
               CHECK_STRIP_TILES=c_array(entry['strip_tiles'][n] for n in CHECK_STRIPS),
               CHECK_STRIP_WIDTHS=c_array(entry['strip_widths'][n] for n in CHECK_STRIPS),
               CHECK_STRIP_INK=c_array(entry['strip_ink'][n] for n in CHECK_STRIPS),
               ENTRY_PULSE_WORDS=c_array(entry['pulse']), ENTRY_PULSE_FRAMES=c_array(f for _, f in names_layout.PULSE),
               ENTRY_PULSE_STEPS=len(names_layout.PULSE), ENTRY_PULSE_DELAY=names_layout.PULSE_DELAY,
               ENTRY_QUADRANTS=c_array(names_layout.quadrant_masks(names_layout.GREEN) +
                                       names_layout.quadrant_masks(names_layout.GRAY)))
    for name, rows in entry['labels'].items():
        out[f'ENTRY_{name.upper()}_BOXES'] = c_array(v for x0, x1, _ in rows for v in (x0, x1))
        out[f'ENTRY_{name.upper()}_GLYPHS'] = c_array(i for _, _, glyphs in rows for i, _ in glyphs)
        out[f'ENTRY_{name.upper()}_X'] = c_array(x for _, _, glyphs in rows for _, x in glyphs)
    n = names_layout
    out.update(ENTRY_NAME_X=n.NAME_X, ENTRY_NAME_PLACES=n.NAME_PLACES, ENTRY_NAME_BOX_LEFT=n.NAME_BOX[0],
               ENTRY_NAME_BOX_RIGHT=n.NAME_BOX[1], ENTRY_MODE_Y=n.MODE_Y, ENTRY_TABLE_Y=n.TABLE_Y,
               ENTRY_BUTTON_Y=n.BUTTON_Y, ENTRY_ROWS_SHOWN=n.ROWS_SHOWN, ENTRY_ARROW_X=n.ARROW_X,
               ENTRY_ARROW_UP_Y=n.ARROW_UP_Y, ENTRY_ARROW_DOWN_Y=n.ARROW_DOWN_Y,
               ENTRY_POPUP_LEFT=n.POPUP[0], ENTRY_POPUP_TOP=n.POPUP[1], ENTRY_POPUP_RIGHT=n.POPUP[2],
               ENTRY_POPUP_BOTTOM=n.POPUP[3], CHECK_LEFT=n.CHECK_LEFT, CHECK_INDENT=n.INDENT_X, CHECK_TOP=n.CHECK_TOP,
               CHECK_BOTTOM=n.CHECK_BOTTOM, CHECK_PITCH=n.CHECK_PITCH, CHECK_RIGHT=n.CHECK_RIGHT,
               CHECK_STRIP_ROWS=n.STRIP_ROWS)
    return out


def timeline(boot_last_frame, cram_index, choose_after, start_after, where_after=None, restart=False):
    """What a build shows on every frame from the title's black frame to the story when a bookmark is
    chosen choose_after frames after the bookmarks show and the name check's "start" pressed start_after
    frames after its text (power-on frames the buttons went down): {frame: (screen index, CRAM index) or
    'black'}. Frames while the runtime still uploads a screen change are left to the check
    (profile_pending). where_after: the bookmark holds a save, and its question's answer is pressed that long
    after its cursor shows: "go on", or with `restart` "down" first (where_after // 2 after the cursor) and
    "from the beginning"."""
    f = FRAMES
    steps = cram_index['check'] - cram_index['fade_in']
    bookmarks = boot_last_frame + f['bookmarks_after_black']
    chosen = bookmarks + choose_after
    text = chosen + f['text']
    start = text + start_after
    marks = dict(bookmarks=bookmarks, chosen=chosen, text=text, start=start)
    out = {}
    fade_out, story = f['fade_out'], f['story']
    if where_after is not None:
        cursor = start + f['where_cursor']
        decided = cursor + where_after
        moved = cursor + where_after // 2 if restart else None
        marks.update(where=start + f['where'], cursor=cursor, decided=decided, moved=moved)
        for frame in range(start + f['clear'], decided + f['clear']):
            if frame < start + f['where']:
                out[frame] = (3, cram_index['check'])
            elif frame < cursor:
                out[frame] = (WHERE_SCREENS[1], cram_index['check'])
            else:
                since, item = (frame - cursor, 0) if moved is None or frame < moved + 2 else (frame - moved - 2, 1)
                out[frame] = (WHERE_SCREENS[2 * item + since // BLINK_FRAMES % 2], cram_index['check'])
        if not restart:
            fade_out, story = f['resume_fade_out'], f['resume']
        start = decided
    story = start + story
    marks['story'] = story
    first_frames = dict(out)
    for frame in range(boot_last_frame + 1, story):
        if frame in first_frames:
            continue
        if frame < bookmarks:
            out[frame] = 'black'
        elif frame < chosen + f['cut']:
            out[frame] = (0, cram_index['bookmarks'])
        elif frame < chosen + f['fade_in']:
            out[frame] = 'black'
        elif frame < text:
            out[frame] = (3, cram_index['fade_in'] + min(frame - chosen - f['fade_in'], steps - 1))
        elif frame == text:
            out[frame] = (3, cram_index['check'])
        elif frame < marks['start'] + f['clear']:
            out[frame] = (4 if (frame - text) // BLINK_FRAMES % 2 == 0 else 5, cram_index['check'])
        elif frame < start + fade_out:
            out[frame] = (3, cram_index['check'])
        elif frame < start + fade_out + f['fade_out_frames']:
            out[frame] = (3, cram_index['fade_out'] + frame - start - fade_out)
        else:
            out[frame] = 'black'
    return out, marks
