"""Picture effect $1D ($03:98DA): a dark red texture that eight random walkers draw (docs/runtime.md).

The source draws a 128x128 bitmap at run time and shows it through a tilemap that mirrors it four
ways around the middle of the screen; a 14-colour ramp turns through palette 1 every 8 frames. The
Mega Drive needs from the ROM: the tilemap (`$5F:C292`, 32x28 words: tile, h-flip bit 14, v-flip
bit 15), the ground colour (colour 1, `$03:9E0F`) and the ramp (`$03:9E11`, BGR15).
"""
EFFECT = 29
TILEMAP = (0x5F, 0xC292)
GROUND = (0x03, 0x9E0F)
RAMP = (0x03, 0x9E11)
RAMP_COLORS = 14


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def words(rom, at, count):
    offset = lorom(*at)
    return [int.from_bytes(rom[offset + 2 * i:offset + 2 * i + 2], 'little') for i in range(count)]


def extract(rom):
    """The ROM data of the effect, for the manifest (unheadered ROM)."""
    return dict(tilemap=words(rom, TILEMAP, 32 * 28), ground=words(rom, GROUND, 1)[0],
                ramp=words(rom, RAMP, RAMP_COLORS))


def used(events):
    """Whether a route's events run the effect."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] == EFFECT
               for e in (item['event'] for item in events))
