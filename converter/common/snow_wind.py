#!/usr/bin/env python3
"""The wind of the source's snow ($103A $08 the pension, $09 the forest): a table in the ROM, not chance.

Every frame the forest's snow routine ($03:DEB2, $5D42 = 0) advances the counter $1CEC by 2 and, with
X = ($1CEC >> 5) & $FE, reads the wind now ($1CE8, the word at
$03:E324 + X) and the wind before it ($1CEA, $03:E322 + X): words y << 8 | x, a signed displacement a frame
(+256 one line down, snow_flakes.displacement). The big flakes (128 sprites, $03:E0CD) move by their motion
lists and the wind now; the fine grains of the BG snow ($03:DF75) by theirs and the wind before, so they
turn an entry (32 frames in the forest) after the flakes. The table's 128 entries last 4,096 frames (68 s) in
the forest, from (+7, +3) to the right through (-1, +1) to (-9, +1) to the left and back.

Other routines write the counter too, so it starts by the scene: on the fixed route the first forest
($06:C080) starts at 1888 (entry 29, the wind now (+7, +3)) and the second ($06:C6DA) goes on from where the
first ended, 6270 (entry 97). The pension's snow ($08) advances the counter by 1 a frame from 0, but its wind
($01FF, (-1, +2), at its start) is not this table's: not known yet. Found by the Game Gear's session on
2026-11-25 (MesenCE traces and disassembly with the route's comparison input).
"""
TABLE = (0x03, 0xE322)          # the wind before entry k is word k, the wind now word k + 1
ENTRIES = 128
STEP = 2                        # the counter's advance a frame in the forest
STARTS = {(0x06, 0xC080): 1888, (0x06, 0xC6DA): 6270}   # the counter at the snow's start, by its effect's cursor

# The wind has four tables, and $5D42 says which one the routine reads ($03:DE6B: 0 is the forest's
# above, and 1, 2 and 3 three others). Picture effects $47, $48, $49 and $4A write that number and
# nothing else ($03:DE3F-$03:DE60), so they turn the snow of the picture that follows; the shakes of
# the picture write 1 while they shake ($03:8B0C, $03:8C02). The variants' prologue takes an entry
# every 64 frames of a counter that advances by one, where the forest's takes one every 32 of a
# counter that advances by two, and their tables are half as long. The layout is the forest's: the
# word before the pair is the wind the fine grains follow, an entry behind the flakes'.
VARIANT_SETTERS = {0x47: (0x03, 0xDE43), 0x48: (0x03, 0xDE4E),   # LDA #number in each handler
                   0x49: (0x03, 0xDE59), 0x4A: (0x03, 0xDE64)}
VARIANT_READS = {1: (0x03, 0xDEA3), 2: (0x03, 0xDE94), 3: (0x03, 0xDE85)}  # LDA long,X of the wind now
VARIANT_MASK_AT = (0x03, 0xDE76)        # AND #mask: how many entries a variant's table has
VARIANT_STEP = 1                        # the counter's advance a frame under a variant
WIND_NOW, WIND_BEFORE = 0x1CE8, 0x1CEA  # where the pair goes, as the snow's routines read it


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def displacement(value):
    """(dx, dy) of a signed 16-bit displacement, +256 one line down (as converter/md/snow_flakes')."""
    signed = value - 0x10000 if value & 0x8000 else value
    dy = (signed + 128) >> 8
    return signed - 256 * dy, dy


def table(rom):
    """[(dx, dy)] of the ENTRIES + 1 words from $03:E322: entry k's wind before is item k, its wind now k + 1."""
    at = lorom(*TABLE)
    return [displacement(rom[at + 2 * k] | rom[at + 2 * k + 1] << 8) for k in range(ENTRIES + 1)]


def entry(counter, entries=ENTRIES):
    """The table's entry for the counter $1CEC."""
    return (counter >> 6) & (entries - 1)


def operand(rom, at, opcode, length):
    """The operand of the instruction at `at`, which must have this opcode."""
    offset = lorom(*at)
    if rom[offset] != opcode:
        raise ValueError(f'The snow\'s code at ${at[0]:02X}:{at[1]:04X} is not ${opcode:02X}')
    return sum(rom[offset + 1 + i] << (8 * i) for i in range(length))


def variant_of(rom, effect):
    """The table picture effect $47-$4A chooses, as its own handler writes it into $5D42."""
    if effect not in VARIANT_SETTERS:
        raise ValueError(f'Picture effect ${effect:02X} does not choose a wind')
    return operand(rom, VARIANT_SETTERS[effect], 0xA9, 2)                 # LDA #number


def variant_entries(rom):
    """How many entries a variant's table has, from the mask its prologue takes the index with."""
    return (operand(rom, VARIANT_MASK_AT, 0x29, 2) >> 1) + 1              # AND #mask


def variant_table(rom, number):
    """[(dx, dy)] of a variant's table, laid out as the forest's: item k + 1 is entry k's wind now."""
    if number not in VARIANT_READS:
        raise ValueError(f'The wind has no table {number}')
    at = VARIANT_READS[number]
    now = operand(rom, at, 0xBF, 3)                                       # LDA long,X (the wind now)
    stores = (lorom(at[0], at[1]) + 4, lorom(at[0], at[1]) + 11)
    if (rom[stores[0]], rom[stores[1]]) != (0x8D, 0x8D):
        raise ValueError(f'The wind\'s table {number} is not read the way the forest\'s is')
    goes = tuple(rom[s + 1] | rom[s + 2] << 8 for s in stores)
    if goes != (WIND_NOW, WIND_BEFORE):
        raise ValueError(f'The wind\'s table {number} goes elsewhere than the snow reads: '
                         + ', '.join(f'${g:04X}' for g in goes))
    before = operand(rom, (at[0], at[1] + 7), 0xBF, 3)                    # LDA long,X (the wind before)
    if before != now - 2:
        raise ValueError(f'The wind\'s table {number} does not keep its pair in one place')
    offset = lorom(before >> 16, before & 0xFFFF)
    return [displacement(rom[offset + 2 * k] | rom[offset + 2 * k + 1] << 8)
            for k in range(variant_entries(rom) + 1)]


def variants(rom):
    """{$5D42's number: its table} of the winds the picture effects can choose, the forest's aside."""
    return {number: variant_table(rom, number) for number in sorted(VARIANT_READS)}


def start(cursor):
    """The counter at a snow's start by its $103A's source cursor (bank, address); 0 where not measured."""
    return STARTS.get((cursor['bank'], cursor['address']), 0)


def used(events):
    """The wind variants a route's events choose ($103A $47-$4A), in the order they first appear."""
    out = []
    for event in (item['event'] for item in events):
        if (event.get('token') == 0x103A and event.get('arguments')
                and event['arguments'][0]['value'] in VARIANT_SETTERS
                and event['arguments'][0]['value'] not in out):
            out.append(event['arguments'][0]['value'])
    return out


def extract(rom, effects):
    """The winds these picture effects choose: which number each one writes, and the tables."""
    if not effects:
        return None
    numbers = {effect: variant_of(rom, effect) for effect in sorted(effects)}
    return dict(entries=variant_entries(rom), step=VARIANT_STEP,
                effects={str(effect): number for effect, number in numbers.items()},
                tables={str(number): [list(pair) for pair in variant_table(rom, number)]
                        for number in sorted(set(numbers.values()) - {0})})
