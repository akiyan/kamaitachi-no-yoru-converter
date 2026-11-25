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


def entry(counter):
    """The table's entry for the counter $1CEC."""
    return (counter >> 6) & (ENTRIES - 1)


def start(cursor):
    """The counter at a snow's start by its $103A's source cursor (bank, address); 0 where not measured."""
    return STARTS.get((cursor['bank'], cursor['address']), 0)
