"""Picture effects $0C ($03:B1C8) and $0D ($03:B261): the round iris closes on the picture, then opens on
the next one (docs/runtime.md). And $11 ($03:B82E), the camera's flash, which draws its shutter with the same
circle (flash()).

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
    (224 left, right byte pairs), and the flash's steps."""
    def frames(radii):
        return [bytes(v for pair in windows(rom, r) for v in pair).hex() for r in radii]
    return dict(close=frames(CLOSE_RADII), open=frames(OPEN_RADII), flash=flash(rom))


# $11, the camera's flash ($03:B82E): after a wait of 12 frames ($03:B84A, LDA #$000C; JSL $03BEBC; FLASH_DELAY) it sets the
# target palette ($7E:5704) to white ($7FFF) for all 256 colours, then for each step draws the circle of the
# step's radius about (128, 112) ($5E, $60, the iris's centre) with the iris's routine ($03:B94F, window
# outside it) and blends every colour from the scene's towards white by the step's t, by the title's
# interpolation ($03:C97D, t in $1CA8's top 5 bits). The radii are the words at $03:B8A5, the blends the
# words at $03:B8BF (byte-swapped into $1CA8: $00FF is t 31), ended by a negative word; at the end it puts
# the scene's palette back and the window off ($03:B907). The window hides what is outside the circle, so
# the backdrop shows there, and the backdrop (colour 0) blends with the rest: black, then white, then a gray
# that darkens as the circle opens.
FLASH = 0x11
FLASH_RADII = (0x03, 0xB8A5)
FLASH_BLENDS = (0x03, 0xB8BF)
# The wait: the ROM's 12 frames and the handler's setup before the first circle shows (its HDMA tables, the first
# window and palette going out at the next frames), measured with the MD beside the source from the photo scene's
# bookmark (page 30, MesenCE and BlastEM in lockstep, 2026-12-15): the source's first circle at 2743, the MD's at
# 2741 with 16 frames from its command, at 2743 with 18. The steps' frames matched the source's then.
FLASH_DELAY = 18
# Frames each step shows. The handler waits for the next frame after each step, and drawing a wide circle's
# window and its palette takes the 65816 past it, so the steps take 1 to 3 frames by its timing, which no
# table holds: measured on the source frame by frame (the photo scene, MesenCE, 2026-11-24 and 25; docs/msx.md
# 「フラッシュ」): radius 104, 80, 56 two frames each, the white two (32 and 8 one each), 0 and 16 one each,
# 32 three, 48 to 96 two each, 112 one.
FLASH_HOLDS = (2, 2, 2, 1, 1, 1, 1, 3, 2, 2, 2, 2, 1)


def _word(rom, bank, address):
    at = bank * 0x8000 + (address - 0x8000)
    return rom[at] | rom[at + 1] << 8


def flash(rom):
    """The flash from the ROM: its wait and steps, each its radius, the frame of the iris's opening table that
    draws it, t 0 (the scene's colours) to 31 (white) and the frames it shows."""
    steps = []
    while True:
        blend = _word(rom, FLASH_BLENDS[0], FLASH_BLENDS[1] + 2 * len(steps))
        if blend & 0x8000:
            break
        radius = _word(rom, FLASH_RADII[0], FLASH_RADII[1] + 2 * len(steps))
        swapped = (blend >> 8 | blend << 8) & 0xFFFF            # XBA; STA $1CA8
        steps.append((radius, swapped >> 11))                    # t: its top 5 bits
    if len(steps) != len(FLASH_HOLDS):
        raise ValueError(f'The flash has {len(steps)} steps in the ROM and {len(FLASH_HOLDS)} measured frame counts')
    for radius, _ in steps:
        if radius not in OPEN_RADII:
            raise ValueError(f"The flash's radius {radius} is none of the iris's frames")
    return dict(delay=FLASH_DELAY, steps=[dict(radius=r, frame=OPEN_RADII.index(r), t=t, frames=n)
                                          for (r, t), n in zip(steps, FLASH_HOLDS)])


def used(events):
    """Whether a route's events run the effects (the flash draws with the iris's circle)."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] in (CLOSE, OPEN, FLASH)
               for e in (item['event'] for item in events))
