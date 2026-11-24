"""Picture effects $0C ($03:B1C8) and $0D ($03:B261): the round iris closes on the picture, then opens on
the next one (docs/runtime.md).

The source shows the picture through a window that HDMA sets line by line: the circle of radius r
around (128, 112) ($5E, $60), as the routine $03:B94F draws it from the table of squares at $5F:BC92.
$0C starts at r = 255 and takes 4 off each frame while r >= 0 (64 frames), then hides the picture;
$0D starts at r = 0 and adds 4 each frame while r < 255 (64 frames), then shows it whole.

The converter runs the routine itself (converter/common/cpu65816.py) for each radius, so the circles
are the source's to the pixel. Each frame is 224 (left, right) pairs: the pixels left <= x <= right
of the line show the picture (none when left > right).
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from cpu65816 import CPU, Stop  # noqa: E402
from sfc_bus import Bus  # noqa: E402

CLOSE, OPEN = 12, 13
ROUTINE = (0x03, 0xB94F)
DIRECT_PAGE = 0x1C00               # the handlers' TCD
CENTRE = (0x80, 0x70)              # $5E, $60 ($03:B1F1, $B1F6)
TABLE = 0x2600                     # a line table of the handlers ($03:B931)
LINES = 224
CLOSE_RADII = list(range(0xFF, -1, -4))       # $03:B1FB, $B229
OPEN_RADII = list(range(0, 0xFF, 4))          # $03:B298, $B2C6


def windows(rom, radius):
    """The 224 (left, right) pairs of the circle of the radius, by the ROM's routine."""
    bus = Bus(rom)
    cpu = CPU(bus)

    def stop(_):
        raise Stop
    cpu.hooks[ROUTINE[0] << 16] = stop
    cpu.d, cpu.dbr, cpu.p = DIRECT_PAGE, 0x7E, 0x00
    for offset, value in ((0x5C, radius), (0x5E, CENTRE[0]), (0x60, CENTRE[1]), (0x6A, TABLE)):
        bus.write(0x7E0000 + DIRECT_PAGE + offset, value & 0xFF)
        bus.write(0x7E0000 + DIRECT_PAGE + offset + 1, value >> 8)
    cpu.s = 0x1FFF
    cpu.push16(0xFFFF)                        # its RTS returns to $03:0000, the hook
    cpu.pbr, cpu.pc = ROUTINE
    cpu.run(2_000_000)
    words = [bus.read(0x7E0000 + TABLE + 2 * y) | bus.read(0x7E0000 + TABLE + 2 * y + 1) << 8 for y in range(LINES)]
    return [(w & 0xFF, w >> 8) for w in words]


def extract(rom):
    """The windows of every frame of both effects, for the manifest: one hex string per frame
    (224 left, right byte pairs)."""
    def frames(radii):
        return [bytes(v for pair in windows(rom, r) for v in pair).hex() for r in radii]
    return dict(close=frames(CLOSE_RADII), open=frames(OPEN_RADII))


def used(events):
    """Whether a route's events run the effects."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] in (CLOSE, OPEN)
               for e in (item['event'] for item in events))
