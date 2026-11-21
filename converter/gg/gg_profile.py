#!/usr/bin/env python3
"""The bookmark and name check screens for the Game Gear (docs/gg.md).

The source pictures come from profile_source.py (the same as the Mega Drive
version): the three bookmark screens with the selected card bright, and the
pension at night darkened by the morph. Each is reduced to 160x144 and fitted to
two palettes (gg_picture.fit). The bookmark screens are the whole source screen
reduced; the stereo/mono switch is left out. On the name check the source's
menu text strips (2bpp, bank $04) keep their size and are laid out again for
160 pixels: the welcome line in two, and a name that does not fit its line
moves to the next. Names use the source glyphs.

pack() turns the screens into a tile pool, 360 cells per screen and the palettes
of every frame of the fades, which the runtime (profile.c) shows on the
source's frames (FRAMES below, measured with MesenCE).
"""
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import profile_source as source_data  # noqa: E402
import gg_boot  # noqa: E402
import gg_picture as picture  # noqa: E402
import gg_text  # noqa: E402
import gg_video as video  # noqa: E402

# Frames measured on the source (power-on frames, MesenCE; P and Q are the frames
# the button went down): after the title's black frame the bookmarks appear 51
# frames later (the source shows them after a button on the title; without one it
# plays its demo, which this port leaves out like the Mega Drive's). A choice at P
# cuts the screen at P+4, the pension fades in from P+44 to P+62 and the text
# shows at P+74. "Start" at Q clears the text at Q+2, fades the pension out from
# Q+23 (black at Q+118) and the story begins at Q+329.
FRAMES = dict(bookmarks_after_black=51, cut=4, fade_in=44, text=74, clear=2, fade_out=23, fade_out_frames=96,
              story=329)
# Both fades subtract levels from every color (gg_boot.fade_color, as the copyright's). The
# accumulator of the fade-in is 19,120 at P+44 and falls by fade_delta(122) a frame; the
# fade-out's rises by fade_delta(100) a frame from 0 at Q+21 (fitted to the source's CGRAM).
FADE_IN_ACC, FADE_IN_SELECTOR = 19120, 122
FADE_OUT_ZERO, FADE_OUT_SELECTOR = 21, 100
AUTO_FRAMES = 120               # AUTO (--demo): each screen answers after this many frames, like the MD build
CELLS_PER_FRAME = 20            # screen cells the runtime uploads per frame (about 1,500 cycles each)
BLINK_FRAMES = 16               # the cursor blinks every 16 frames
SLOT_NAME, SLOT_SELECTED, SLOT_SHADOW, SLOT_TEXT = 12, 13, 14, 15
TEXT_COLORS = {SLOT_NAME: (16, 29, 28), SLOT_SELECTED: (27, 15, 19), SLOT_SHADOW: (0, 0, 0), SLOT_TEXT: (31, 31, 31)}
SCREENS = ['bookmark_0', 'bookmark_1', 'bookmark_2', 'pension', 'start_on', 'start_off', 'rename_on', 'rename_off']
LEFT, LINE = 4, 18
MENU = dict(start=(24, 104), rename=(24, 122))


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
    """Slots of the name check: the picture's slots with text drawn over them."""
    def __init__(self, slots, glyphs):
        self.slots, self.glyphs = slots.copy(), glyphs

    def strip(self, image, x, y, text=SLOT_TEXT):
        h, w = image.shape
        area = self.slots[y:y + h, x:x + w]
        part = image[:, :area.shape[1]]
        area[part == 1] = text
        area[part == 2] = SLOT_SHADOW
        return x + w

    def name(self, codes, x, y):
        for code in codes:
            width, rows = self.glyphs[code]
            for k, row in enumerate(rows[2:]):
                for bit in range(16):
                    if row >> (15 - bit) & 1:
                        if y + k + 1 < video.HEIGHT and x + bit + 1 < video.WIDTH and self.slots[y + k + 1, x + bit + 1] != SLOT_NAME:
                            self.slots[y + k + 1, x + bit + 1] = SLOT_SHADOW
                        self.slots[y + k, x + bit] = SLOT_NAME
            x += width + 2
        return x

    def width(self, codes):
        return sum(self.glyphs[c][0] + 2 for c in codes) - 2


def name_check(base, glyphs, strips, names, cursor, selected, cursor_on):
    """Slots of one name check screen."""
    canvas = Canvas(base, glyphs)
    first, second = split_welcome(strips['welcome'], video.WIDTH - 2 * LEFT)
    canvas.strip(first, LEFT, 4)
    canvas.strip(second, LEFT + 12, 4 + LINE)
    y = 4 + 2 * LINE + 6
    for prefix, name, suffix in (('guest', names[0], 'guest_suffix'), ('companion', names[1], 'companion_suffix')):
        x = canvas.strip(strips[prefix], LEFT, y) + 2
        if x + canvas.width(name) + 2 + strips[suffix].shape[1] > video.WIDTH - LEFT:
            y += LINE
            x = LEFT + 12
        x = canvas.name(name, x, y + 1) + 2
        canvas.strip(strips[suffix], x, y)
        y += LINE + 2
    for item, (x, y) in MENU.items():
        canvas.strip(strips[item], x, y, SLOT_SELECTED if item == selected else SLOT_TEXT)
    if cursor_on:
        x, y = MENU[selected]
        canvas.strip(cursor, x - 16, y, SLOT_SELECTED)
    return canvas.slots


def screens(rom, source):
    """The 7 screens as (slots (144, 160), cell palettes (18, 20)) and their two palette sets."""
    books = [picture.shrink(im) for im in source_data.bookmark_screens(rom, source)]
    book_words, book_fit = picture.fit(books, reserved={SLOT_TEXT: (15, 15, 15)}, smoothness=2.0)
    pension = picture.shrink(source_data.pension_screen(rom, source))
    reserved = {s: tuple(int(v) for v in video.quantize(np.array(c))) for s, c in TEXT_COLORS.items()}
    check_words, ((base, check_palette),) = picture.fit([pension], reserved=reserved, smoothness=2.0)
    glyphs = gg_text.bdf(source / 'out/gfx/font/kamaitachi_rom_font.bdf')
    strips = {k: strip_image(v) for k, v in source_data.strips(rom).items()}
    names = source_data.names(rom)
    cursor = cursor_image(rom)
    result = list(book_fit) + [(base, check_palette)]
    for selected in ('start', 'rename'):
        for on in (True, False):
            result.append((name_check(base, glyphs, strips, names, cursor, selected, on), check_palette))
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


def palettes(book_words, check_words):
    """Every CRAM the screens use: bookmarks, the pension fade-in (text hidden), the name check, the fade-out."""
    book = book_words[0] + book_words[1]
    check = check_words[0] + check_words[1]
    hidden = tuple(TEXT_COLORS)
    table = [book, [0] * 32]
    fade_in = [faded(check, acc, hidden) for acc in fade_in_accumulators()]
    fade_out = [faded(check, acc) for acc in fade_out_accumulators()]
    index = dict(bookmarks=0, black=1, fade_in=2, check=2 + len(fade_in), fade_out=3 + len(fade_in))
    return table + fade_in + [check] + fade_out, index


def pack(rom, source):
    """The screens for the runtime: a tile pool, cells per screen and the palettes."""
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
    cram, index = palettes(book_words, check_words)
    return dict(pool=list(pool), cells=cells_of, cram=cram, cram_index=index, shown=shown,
                words=dict(bookmarks=book_words, check=check_words))


def expected(data, screen, cram):
    """The picture of a screen with a CRAM (32 words), 8-bit RGB (144, 160, 3)."""
    slots, palette = data['shown'][screen]
    per_pixel = np.repeat(np.repeat(palette, 8, 0), 8, 1)
    return video.word_rgb(np.array(cram)[slots + 16 * per_pixel]).astype(np.uint8)


def binary(data):
    """The pack as bytes: header, CRAM table, cells, tile pool (tiles start at a 32-byte boundary).

    Header (little-endian words): screens, palettes, offset of the CRAM table, of the cells, of the pool."""
    header_words = 5
    cram = b''.join(int(w).to_bytes(2, 'little') for row in data['cram'] for w in row)
    cells = b''.join(int(c).to_bytes(2, 'little') for screen in data['cells'] for c in screen)
    start = 2 * header_words
    cram_at, cells_at = start, start + len(cram)
    pool_at = cells_at + len(cells)
    pool_at += -pool_at % 32
    if pool_at > 0x4000:
        raise ValueError('The profile screens and palettes must fit the first bank of the pack')
    header = [len(data['cells']), len(data['cram']), cram_at, cells_at, pool_at]
    out = b''.join(v.to_bytes(2, 'little') for v in header) + cram + cells
    out += bytes(pool_at - len(out)) + b''.join(data['pool'])
    return out


def build(source, output, rom):
    data = pack(rom, source)
    blob = binary(data)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'profile.bin').write_bytes(blob)
    pension, start = (data['cells'][SCREENS.index(name)] for name in ('pension', 'start_on'))
    report = dict(format='kamaitachi-gg-profile', version=1, screens=SCREENS, tiles=len(data['pool']),
                  palettes=len(data['cram']), cram_index=data['cram_index'], bytes=len(blob), frames=FRAMES,
                  auto_frames=AUTO_FRAMES, blink_frames=BLINK_FRAMES,
                  reveal_cells=sum(a != b for a, b in zip(pension, start)))
    (output / 'profile.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def defines(report, boot_last_frame):
    """layout.h values for profile.c."""
    frames, index = report['frames'], report['cram_index']
    rows = '{' + ','.join(str(cell // (video.WIDTH // 8)) for cell in range(360)) + '}'
    return dict(PROFILE_CELL_ROWS=rows, PROFILE_CELLS_PER_FRAME=CELLS_PER_FRAME, PROFILE_AUTO_FRAMES=report['auto_frames'],
                PROFILE_BLINK_FRAMES=report['blink_frames'],
                PROFILE_BOOKMARKS=boot_last_frame + frames['bookmarks_after_black'], PROFILE_CUT=frames['cut'],
                PROFILE_FADE_IN=frames['fade_in'], PROFILE_FADE_IN_STEPS=index['check'] - index['fade_in'],
                PROFILE_TEXT=frames['text'], PROFILE_CLEAR=frames['clear'], PROFILE_FADE_OUT=frames['fade_out'], PROFILE_FADE_OUT_STEPS=frames['fade_out_frames'],
                PROFILE_STORY=frames['story'], PROFILE_CRAM_BOOKMARKS=index['bookmarks'],
                PROFILE_CRAM_BLACK=index['black'], PROFILE_CRAM_FADE_IN=index['fade_in'],
                PROFILE_CRAM_CHECK=index['check'], PROFILE_CRAM_FADE_OUT=index['fade_out'])


def auto_timeline(boot_last_frame, cram_index, reveal_cells):
    """What an AUTO build shows on every frame from the title's black frame to the story:
    {frame: (screen index, CRAM index), 'black', or None while a large screen change is uploading}.

    reveal_cells: the cells the text adds to the pension (the build report's reveal_cells). The runtime
    uploads them from the text's frame on, CELLS_PER_FRAME a frame, and takes them away from Q+2."""
    f = FRAMES
    steps = cram_index['check'] - cram_index['fade_in']
    bookmarks = boot_last_frame + f['bookmarks_after_black']
    chosen = bookmarks + AUTO_FRAMES
    text = chosen + f['text']
    start = text + AUTO_FRAMES
    story = start + f['story']
    reveal = -(-reveal_cells // CELLS_PER_FRAME) + 1
    out = {}
    for frame in range(boot_last_frame + 1, story):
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
        elif frame <= text + reveal:
            out[frame] = None
        elif frame < start + f['clear']:
            out[frame] = (4 if (frame - text) // BLINK_FRAMES % 2 == 0 else 5, cram_index['check'])
        elif frame < start + f['clear'] + reveal - 1:
            out[frame] = None
        elif frame < start + f['fade_out']:
            out[frame] = (3, cram_index['check'])
        elif frame < start + f['fade_out'] + f['fade_out_frames']:
            out[frame] = (3, cram_index['fade_out'] + frame - start - f['fade_out'])
        else:
            out[frame] = 'black'
    return out, dict(bookmarks=bookmarks, chosen=chosen, text=text, start=start, story=story)
