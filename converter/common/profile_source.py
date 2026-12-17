#!/usr/bin/env python3
"""The source profile screens read from the ROM (any target): bookmarks and the name check.

After the title the SFC game shows three bookmarks (gfx $66), then the
"welcome" screen with the names over the pension at night (gfx $02, darkened
by the 32-step morph $103F at step 20), its menus and the name entry. This
module reads the pictures, the menu text strips (2bpp tiles in bank $04), the
glyph tables in bank $01 and the default names, and composes the source's
screens (bookmark_screens, pension_screen). Screen positions were measured on
the source; see docs/profile.md.
"""
from PIL import Image

DEFAULT_NAMES = 0x01AC6D        # protagonist, $FFFF, heroine, $FFFF ($01:DD3C copies them)
DIGITS = 0x01AC29               # 0-9 and a single "10" glyph
CARD_GLYPHS = 0x01AC5B          # "to", "kai" (times), "dai", "shou" (chapter)
PLACEHOLDER = 0x01B12D          # unused name position in the name box
HIRAGANA = 0x01B13B             # 9 rows of 10; 0 is an empty cell
KATAKANA = 0x01B1EF
KANJI = 0x01B2A3                # rows of 10; a row that starts with kana begins a reading
KANJI_END = 0x01BBB3            # the line-layout class table follows
ROW = 10
NAME_MAX = 6

# Menu text strips: 2bpp tiles, a top row then a bottom row of the same width.
# (address, tiles, column, row); a column of None follows the name drawn before it.
STRIPS = {
    'welcome': (0x04A824, 29, 2, 3),
    'guest': (0x04ABC4, 14, 2, 6),
    'guest_suffix': (0x04AD84, 3, None, 6),
    'companion': (0x04ADE4, 9, 2, 9),
    'companion_suffix': (0x04AF04, 8, None, 9),
    'start': (0x04B004, 12, 8, 14),
    'rename': (0x04B184, 10, 8, 17),
    'erase': (0x04B2C4, 10, 8, 20),
    'where': (0x04B404, 19, 6, 6),
    'continue': (0x04B664, 7, 10, 12),
    'restart': (0x04B744, 8, 10, 15),
    'erase_notice': (0x04BA04, 14, 8, 6),
    'erase_confirm': (0x04BBC4, 14, 8, 9),
    'yes': (0x04BDC4, 4, 12, 15),
    'no': (0x04BE44, 6, 12, 18),
}
CURSOR = 0x04BD84               # 2x2 tiles, left of the selected option
# Frames and labels of the name entry: 2bpp tiles that $04:872D expands into
# BG2 planes 2-3 (and the green cursor sprites use with another palette).
UI_TILES, UI_TILE_BYTES = 0x01BDDB, 0xF10

BOOKMARK_GFX, PENSION_GFX = 0x66, 0x02
GFX_POINTERS = 0x128000         # 9-byte records: palette, tilemap, tileset
BLEND_TABLE = 0x5FE19A          # signed component table of the 32-step morph
PENSION_MORPH = 20              # $103F argument before the name screens
# BG2 shows the stack 1 pixel down; BG1 shows the bright card of the selected
# bookmark at these offsets (source BG1HOFS/BG1VOFS per selection).
STACK_OFFSET = (0, 1)
PENSION_OFFSET = (0, 1)         # BG1VOFS -1 on the name screens, like BG3 text
CARD_OFFSETS = [(-8, 1), (0, 57), (8, 113)]
BOOKMARK_BACKDROP = 0x0800      # CGRAM color 0 on the bookmark screen
# Rows 5 and 6 are the edges of the first and second card next to the card
# above them. They show the darker colors only for these selections (CGRAM
# measured on the source); otherwise they repeat row 2.
SHADOW_ROWS = [(5, 6), (6,), (6,)]
SHADOW_FIRST, SHADOW_STEP = 6, 6  # colors 6-15 of row 2, darker by 6 per component
# A bookmark's colour (SRAM +$05: plain, pink with bit 1, gold with bit 2) changes colours 6-15 of its
# rows: the bright card's (CGRAM row 1) from BOOKMARK_BRIGHT, 20 bytes a colour; the stack's (row 2, 3 or
# 4, and the edge rows 5 and 6 of the first and second bookmark) from BOOKMARK_DIM, 30 bytes each: the
# three colours, then their darker edges. Plain equals the picture's own palette.
BOOKMARK_BRIGHT, BOOKMARK_DIM = 0x01E83E, 0x01E78A
BOOKMARK_COLOURS = ('plain', 'pink', 'gold')

# The choice log: a byte per choice field (SRAM +$208 + field), kept across plays. After every choice
# ($00:A49F) state service $1F ($04:9D22) keeps the log's item bits and writes the option taken + 1 in
# bits 0-2, the taken item's bit ($01:8B67[option + 1]) and the bits of the items a choice of that many
# options does not have ($01:8B3F[count]). At an ending, $04:9AD2 first takes back an item only a scene
# seen before adds (CHOICE_UNSEEN: without persistent flag 45, field 3's item 3; without 44, field 7's),
# then $04:9B4B sets flag 54 and the gold bookmark when fields 1..$01:8B6D all have the five item bits.
CHOICE_ITEM_BITS, CHOICE_FILL, CHOICE_FIELDS = 0x018B67, 0x018B3F, 0x018B6D
CHOICE_GOLD_LOOP = 0x049B4B       # SEP #$30; LDX $8B6D; LDA $700208,X ...
CHOICE_UNSEEN = (0x049B28, 0x049B39)
# LDA #flag; BRK #$1C/$25 (flag clear?); BCS +9; LDX #field; LDA #item; JSR $9D41 (clear the item's bit)
UNSEEN_CODE = bytes.fromhex('a9 ff 00 00 1c 25 b0 09 a2 ff 00 a9 ff 00 20 41 9d')
UNSEEN_OPERANDS = (1, 9, 12)      # flag, field, item: the bytes 'ff' stands for above

# The welcome screen's menus are picture effects ($103A, handlers from the table $03:BB53): each draws
# a list in bank $04 of strips (position word: row << 8 | column * 8; upper and lower tiles; length)
# that the handler loads with LDX #list after JSR $83B5. The launcher shows the one for a bookmark
# without a save (start, rename), with one (start, rename, erase) and with persistent flag 52 or 54
# (start, erase: $05:FD4E-$05:FD7E).
EFFECT_HANDLERS = 0x03BB53
WELCOME_MENUS = dict(fresh=0x46, saved=0x41, looped=0x52)
WELCOME_OPTIONS = ('start', 'rename', 'erase')
LOOPED_MENU_FLAGS = (52, 54)      # $1010 52 at $05:FD5C and $1010 54 at $05:FD62 go to the looped menu


def bookmark_colours(rom):
    """(bright, dim, dark): for plain, pink and gold, the 10 BGR15 colours 6-15 of the selected
    card, of a card in the stack and of its darker edge."""
    def ten(address):
        return words(rom, address, 10)
    bright = [ten(BOOKMARK_BRIGHT + 20 * n) for n in range(3)]
    dim = [ten(BOOKMARK_DIM + 30 * n) for n in range(3)]
    dark = [ten(BOOKMARK_DIM + 30 * (3 + n)) for n in range(3)]
    rows = palette(rom, BOOKMARK_GFX)
    shadow = [sum(max(0, (color >> shift & 31) - SHADOW_STEP) << shift for shift in (0, 5, 10))
              for color in rows[2][SHADOW_FIRST:]]
    if bright[0] != rows[1][SHADOW_FIRST:] or dim[0] != rows[2][SHADOW_FIRST:] or dark[0] != shadow:
        raise ValueError('The bookmark colour tables do not start with the plain colours')
    return bright, dim, dark


def choice_log(rom):
    """What the choice log and the gold bookmark need: the number of fields the ending checks, the bit
    of each item (by option + 1) and of the items a choice of n options lacks (by n), and the items an
    ending takes back without the flag of the scene that adds them [(flag, field, item)]."""
    if rom[file_offset(CHOICE_GOLD_LOOP):file_offset(CHOICE_GOLD_LOOP) + 5] != bytes.fromhex('e2 30 ae 6d 8b'):
        raise ValueError('The gold check does not read the count of choice fields from $01:8B6D')
    unseen = []
    for address in CHOICE_UNSEEN:
        code = rom[file_offset(address):file_offset(address) + len(UNSEEN_CODE)]
        if any(a != b for n, (a, b) in enumerate(zip(code, UNSEEN_CODE)) if n not in UNSEEN_OPERANDS):
            raise ValueError(f'No item taken back at ${address >> 16:02X}:{address & 0xFFFF:04X}')
        unseen.append([code[n] for n in UNSEEN_OPERANDS])
    item_bits = list(rom[file_offset(CHOICE_ITEM_BITS):file_offset(CHOICE_ITEM_BITS) + 6])
    fill = list(rom[file_offset(CHOICE_FILL):file_offset(CHOICE_FILL) + 6])
    # Every count a choice command holds ((token & 3) + 2) and its items must cover the five bits.
    for count in range(2, 6):
        if fill[count] | sum(item_bits[1:count + 1]) != 0xF8 or fill[count] & sum(item_bits[1:count + 1]):
            raise ValueError(f'The items of a choice of {count} options do not make up its byte')
    return dict(fields=rom[file_offset(CHOICE_FIELDS)], item_bits=item_bits, fill=fill, unseen=unseen)


def welcome_menus(rom):
    """{menu: [(option strip, row)]} of the welcome screen's three menus, top to bottom."""
    by_address = {address: name for name, (address, _tiles, _column, _row) in STRIPS.items()}
    out = {}
    for menu, effect in WELCOME_MENUS.items():
        handler = file_offset(0x030000 | words(rom, EFFECT_HANDLERS + 2 * effect, 1)[0])
        at = rom.find(bytes.fromhex('20 b5 83 a2'), handler, handler + 0x20)
        if at < 0:
            raise ValueError(f'Picture effect ${effect:02X} loads no strip list')
        position = file_offset(0x040000 | int.from_bytes(rom[at + 4:at + 6], 'little'))
        options = []
        while not rom[position + 1] & 0x80:
            place, upper = (int.from_bytes(rom[position + 2 * i:position + 2 * i + 2], 'little') for i in range(2))
            name = by_address.get(0x040000 | upper)
            if name is None:
                raise ValueError(f'Picture effect ${effect:02X} draws an unknown strip ${upper:04X}')
            if (place & 0xFF) // 8 != STRIPS[name][2]:
                raise ValueError(f'Picture effect ${effect:02X} draws {name} in another column')
            if name in WELCOME_OPTIONS:
                options.append((name, place >> 8))
            position += 8
        out[menu] = sorted(options, key=lambda option: option[1])
    return out


# The culprit's name check $04:9629 (engine services $20-$22 with list 0-2). It drops the
# placeholder, cuts the name at the first honorific from its second place, finds the person
# whose names hold it and maps the person through the list's bytes. The tables are its
# operands, checked against these instruction bytes first.
CULPRIT_CODE = {0x049634: 'adffac', 0x049671: 'b9cdac', 0x0496AB: 'b9d1ac', 0x04977A: 'bd888a'}
CULPRIT_DROP = 0x01ACCD          # codes removed from the name (the placeholder), then $FFFF
CULPRIT_SUFFIXES = 0x01ACD1      # honorifics, each ending with $FFFF; another $FFFF ends them
CULPRIT_NAMES = 0x01ACFF         # a separator, then names ending with $FFFF; the separator starts the next person
CULPRIT_RESULTS = 0x018A88       # per list, a pointer in bank $01: the branch for no match, then one per person
CULPRIT_LISTS = 3


def file_offset(address):
    return (address >> 16 & 0x7F) * 0x8000 + (address & 0x7FFF)


def words(rom, address, count):
    offset = file_offset(address)
    return [int.from_bytes(rom[offset + 2 * i:offset + 2 * i + 2], 'little') for i in range(count)]


def word_lists(rom, address, count):
    """Read count lists terminated by $FFFF."""
    result, current = [], []
    while len(result) < count:
        value = words(rom, address, 1)[0]
        address += 2
        if value == 0xFFFF:
            result.append(current)
            current = []
        else:
            current.append(value)
    return result


def names(rom):
    result = word_lists(rom, DEFAULT_NAMES, 2)
    if not all(1 <= len(name) <= NAME_MAX for name in result):
        raise ValueError('Unexpected default names')
    return result


def table(rom):
    hiragana, katakana = words(rom, HIRAGANA, 9 * ROW), words(rom, KATAKANA, 9 * ROW)
    kanji = words(rom, KANJI, (KANJI_END - KANJI) // 2)
    if len(kanji) % ROW:
        raise ValueError('Kanji table is not made of whole rows')
    glyphs = hiragana + katakana + kanji
    if any(code > 0x74E for code in glyphs):
        raise ValueError('Name-entry table contains a non-glyph value')
    kana = {code for code in hiragana if code}
    readings = [row for row in range(len(kanji) // ROW) if kanji[row * ROW] in kana]
    if not readings or readings[0] != 0:
        raise ValueError('Kanji table must start with a reading')
    return dict(placeholder=words(rom, PLACEHOLDER, 1)[0], hiragana=hiragana, katakana=katakana,
                kanji=kanji, kanji_readings=readings)


def culprit(rom):
    """Tables of the culprit's name check, as the source reads them."""
    for address, code in CULPRIT_CODE.items():
        if rom[file_offset(address):file_offset(address) + 3].hex() != code:
            raise ValueError(f'Unexpected name check code at ${address:06X}')

    def run(address):
        """Words before the next negative word, and the address after it."""
        values = []
        while (value := words(rom, address, 1)[0]) < 0x8000:
            values.append(value)
            address += 2
        if value != 0xFFFF:
            raise ValueError(f'Unexpected end ${value:04X} in the name check tables')
        return values, address + 2

    drop, _ = run(CULPRIT_DROP)
    suffixes, address = [], CULPRIT_SUFFIXES
    while words(rom, address, 1)[0] < 0x8000:
        suffix, address = run(address)
        suffixes.append(suffix)
    separator = words(rom, CULPRIT_NAMES, 1)[0]
    people, address = [[]], CULPRIT_NAMES + 2
    while (value := words(rom, address, 1)[0]) < 0x8000:
        if value == separator:
            people.append([])
            address += 2
            continue
        name, address = run(address)
        people[-1].append(name)
    results = []
    for index in range(CULPRIT_LISTS):
        pointer = 0x010000 | words(rom, CULPRIT_RESULTS + 2 * index, 1)[0]
        results.append(list(rom[file_offset(pointer):file_offset(pointer) + len(people) + 1]))
    if not drop or not suffixes or not all(people) or len(people) < 2:
        raise ValueError('Unexpected name check tables')
    return dict(drop=drop, suffixes=suffixes, separator=separator, people=people, results=results)


CULPRIT_NAME_MAX, CULPRIT_END = 6, 0xFFFF


def culprit_check(check, list_index, typed):
    """The branch the source takes for a typed name (codes, CULPRIT_END for an empty place), and the name
    the check leaves in the list's name slot, which the text reads back as $101D-$101F: the matched
    group's first name ($9726), or the name as typed when none matched ($976A). Step by step as
    $04:9629 (and the Mega Drive's culprit.c) does it."""
    n = list(typed) + [CULPRIT_END] * (CULPRIT_NAME_MAX - len(typed))
    # $965B: remove each listed code, from the last place to the first; the last place then takes the
    # list's first code.
    for code in check['drop']:
        for x in range(CULPRIT_NAME_MAX - 1, -1, -1):
            if n[x] == code:
                n[x:-1] = n[x + 1:]
                n[-1] = check['drop'][0]
    # $9691: the first honorific (in list order) found from the second place on ends the name there; one
    # that would run past the sixth place does not count.
    cut = False
    for suffix in check['suffixes']:
        for x in range(1, CULPRIT_NAME_MAX):
            if suffix == n[x:x + len(suffix)]:
                n[x] = CULPRIT_END
                cut = True
                break
        if cut:
            break
    # $96DF/$9708: a listed name matches through its end mark, or through six places.
    results = check['results'][list_index]
    for person, names in enumerate(check['people']):
        for name in names:
            marked = name + [CULPRIT_END]
            if marked[:CULPRIT_NAME_MAX] == n[:len(marked)][:CULPRIT_NAME_MAX]:
                # $9726: the group's first name, through its end mark or six places.
                stored = (check['people'][person][0] + [CULPRIT_END])[:CULPRIT_NAME_MAX]
                return results[person + 1], stored + [CULPRIT_END] * (CULPRIT_NAME_MAX - len(stored))
    # $9778: no match reads the byte before the first person's, and $976A puts the name as typed
    # in the slot (the copy $9639 kept, before the places were dropped and the honorific cut).
    return results[0], list(typed) + [CULPRIT_END] * (CULPRIT_NAME_MAX - len(typed))


def culprit_branch(check, list_index, typed):
    """The branch alone."""
    return culprit_check(check, list_index, typed)[0]


def card_glyphs(rom):
    digits = word_lists(rom, DIGITS, 1)[0]
    to, times, ordinal, chapter = word_lists(rom, CARD_GLYPHS, 1)[0][:4]
    if len(digits) != 11:
        raise ValueError('Unexpected digit glyphs')
    return dict(digits=digits, to=to, times=times, ordinal=ordinal, chapter=chapter)


def strips(rom):
    """Validate the contiguous strip area and return the raw 2bpp tiles."""
    result, end = {}, None
    for name, (address, tiles, column, row) in sorted(STRIPS.items(), key=lambda item: item[1][0]):
        if end is not None and address < end:
            raise ValueError(f'Overlapping strip {name}')
        data = rom[file_offset(address):file_offset(address) + 32 * tiles]
        if not any(data):
            raise ValueError(f'Empty strip {name}')
        result[name] = dict(tiles=tiles, column=column, row=row, data=data.hex())
        end = address + 32 * tiles
    return result


def gfx_record(rom, gfx):
    offset = GFX_POINTERS + gfx * 9
    return [int.from_bytes(rom[offset + 3 * i:offset + 3 * i + 3], 'little') for i in range(3)]


def palette(rom, gfx):
    """CGRAM rows of a background record: {row: 16 BGR15 colors}."""
    pointer = file_offset(gfx_record(rom, gfx)[0])
    mask, rows = rom[pointer], {}
    position = pointer + 1
    for row in range(8):
        if mask & (0x80 >> row):
            rows[row] = [0] + [int.from_bytes(rom[position + 2 * i:position + 2 * i + 2], 'little') for i in range(15)]
            position += 30
    return rows


def blend(start, end, step, blend_table):
    """The $03:C97D morph of one color at step/31 (see build_title.py)."""
    if start == end:
        return start
    color = 0
    for shift in (0, 5, 10):
        a, b = start >> shift & 31, end >> shift & 31
        delta = blend_table[step << 6 | (b - a + 32)]
        color |= (a + (delta - 256 if delta > 127 else delta)) << shift
    return color


def rgb(color):
    return tuple(((color >> shift) & 31) * 255 // 31 for shift in (0, 5, 10))


def decoded(source, gfx, index=0):
    root = source / 'out/backgrounds/rom_decompressed_v000'
    tileset = sorted((root / 'tilesets').glob(f'{gfx:02X}_*.bin'))
    tilemap = sorted((root / 'tilemaps').glob(f'{gfx:02X}_{index:02d}_*.bin'))
    if not tileset or not tilemap:
        raise ValueError(f'Missing decompressed background {gfx:02X}/{index}')
    return tileset[0].read_bytes(), tilemap[0].read_bytes()


def draw(image, tileset, tilemap, colors, offset):
    """Draw one 32x28 SNES 4bpp layer over image (color 0 is transparent)."""
    pixels = image.load()
    for cell in range(len(tilemap) // 2):
        entry = int.from_bytes(tilemap[2 * cell:2 * cell + 2], 'little')
        tile, row = entry & 0x3FF, entry >> 10 & 7
        if not tile:
            continue
        base = tile * 32
        for y in range(8):
            planes = [tileset[base + 2 * y], tileset[base + 2 * y + 1], tileset[base + 16 + 2 * y], tileset[base + 17 + 2 * y]]
            for x in range(8):
                bit = 7 - x
                value = sum(((planes[p] >> bit) & 1) << p for p in range(4))
                if not value:
                    continue
                sx = (7 - x if entry & 0x4000 else x) + (cell % 32) * 8 + offset[0]
                sy = (7 - y if entry & 0x8000 else y) + (cell // 32) * 8 + offset[1]
                if 0 <= sx < 256 and 0 <= sy < 224:
                    pixels[sx, sy] = rgb(colors[row][value])


def bookmark_screens(rom, source):
    """The whole source screen for each selected bookmark (256x224 RGB images)."""
    source_rows = palette(rom, BOOKMARK_GFX)
    base = source_rows[2]
    shadow = base[:SHADOW_FIRST] + [
        sum(max(0, (color >> shift & 31) - SHADOW_STEP) << shift for shift in (0, 5, 10))
        for color in base[SHADOW_FIRST:]]
    tileset, card = decoded(source, BOOKMARK_GFX, 0)
    _, stack = decoded(source, BOOKMARK_GFX, 1)
    images = []
    for index, offset in enumerate(CARD_OFFSETS):
        rows = dict(source_rows)
        for row in (5, 6):
            rows[row] = shadow if row in SHADOW_ROWS[index] else base
        image = Image.new('RGB', (256, 224), rgb(BOOKMARK_BACKDROP))
        draw(image, tileset, stack, rows, STACK_OFFSET)
        draw(image, tileset, card, rows, offset)
        images.append(image)
    return images


def pension_screen(rom, source, step=None):
    """The pension at night as the name screens show it: morph step `step` of 31 from black
    (PENSION_MORPH by default), 256x224 RGB."""
    table_ = rom[file_offset(BLEND_TABLE):file_offset(BLEND_TABLE) + 32 * 64]
    step = PENSION_MORPH if step is None else step
    rows = {row: [blend(0, color, step, table_) for color in colors]
            for row, colors in palette(rom, PENSION_GFX).items()}
    tileset, tilemap = decoded(source, PENSION_GFX)
    image = Image.new('RGB', (256, 224), (0, 0, 0))
    draw(image, tileset, tilemap, rows, PENSION_OFFSET)
    return image
