"""Picture effects $1E and $14: two blades close the picture, or open the next one (docs/runtime.md).

Measured on the source's screen (the Game Gear port, docs/gg.md): two opposite blades turn
counterclockwise from the ray up and right of the middle at a steady speed, half a turn in
FRAMES frames; closing starts CLOSE_DELAY frames after $1E, opening OPEN_DELAY frames after the
background command that follows $14. The text stays.

The runtime (main.c, PORT_BLADES) works in the doubled coordinates of pixel centres around the
screen's middle, Y up: X = 2x + 1 - 256, Y = 223 - 2y. A pixel is covered at frame f when it is
on the same side of the start line and of the line at frame f, with the directions of LINES
(START_LINE x Y - y X >= 0 and X dy - Y dx > 0, or neither).
"""
import math

FRAMES = 85
START = 45                  # degrees, the ray up and right of the middle
CLOSE_DELAY = 6
OPEN_DELAY = 30
SCALE = 256
POOL = 96                   # VRAM tiles for the cells a blade edge crosses (the snow's while it is off)
OPEN = 0x8000               # PORT_BLADES: opening the next picture, else closing; low bits: delay


def direction(degrees):
    return round(SCALE * math.cos(math.radians(degrees))), round(SCALE * math.sin(math.radians(degrees)))


START_LINE = direction(START)
LINES = [direction(START + 180 * (f + 1) / FRAMES) for f in range(FRAMES - 1)]


def covered(x, y, line):
    """Whether the pixel (x, y) of the 256x224 screen is covered once the moving edge is on line."""
    X, Y = 2 * x + 1 - 256, 223 - 2 * y
    s0 = START_LINE[0] * Y - START_LINE[1] * X
    st = X * line[1] - Y * line[0]
    return (s0 >= 0) == (st > 0)


def masks(np):
    """covered pixels per frame: (FRAMES - 1, 224, 256) booleans, the last frame all covered."""
    y, x = np.indices((224, 256))
    X, Y = 2 * x + 1 - 256, 223 - 2 * y
    s0 = START_LINE[0] * Y - START_LINE[1] * X
    out = []
    for dx, dy in LINES:
        st = X * dy - Y * dx
        out.append((s0 >= 0) == (st > 0))
    return np.array(out)


def most_partial(np):
    """The most cells that are partly covered at one frame (each takes a VRAM tile)."""
    m = masks(np).reshape(FRAMES - 1, 28, 8, 32, 8).sum(axis=(2, 4))
    return int(((m > 0) & (m < 64)).sum(axis=(1, 2)).max())


FULL = 0x8000                # table entry: the cell is covered whole (no mask follows)


def first_frames():
    """The first frame that covers each pixel of the 256x224 screen, row by row (FRAMES - 1 for the
    pixels only the end covers). Coverage only grows, so a search over the frames finds it."""
    out = []
    for y in range(224):
        row = []
        for x in range(256):
            lo, hi = 0, FRAMES - 1          # covered at hi (the end covers everything)
            while lo < hi:
                mid = (lo + hi) // 2
                if covered(x, y, LINES[mid]): hi = mid
                else: lo = mid + 1
            row.append(lo)
        out.append(row)
    return out


def nibbles(bits):
    """Eight pixels (bit 7 the left one) as the 4-bit pixels of a tile row: 0xF for each."""
    return sum(0xF << (4 * (7 - i)) for i in range(8) if bits & (0x80 >> i))


def table():
    """The cells whose covered pixels change at each frame, for the runtime (a mapper page):
    FRAMES u16 offsets in words (frame f's entries from offset[f] to offset[f + 1]; the last frame
    has none: the runtime covers everything), then entries: u16 cell | FULL, or the cell and its
    covered pixels as eight 32-bit tile rows (0xF for a covered pixel), ready to AND with the
    picture's tile. Big-endian; no picture under the blades has flipped cells (compile_port)."""
    first = first_frames()
    changes = [[] for _ in range(FRAMES - 1)]
    for cell in range(28 * 32):
        cy, cx = divmod(cell, 32)
        frames = [[first[cy * 8 + r][cx * 8 + i] for i in range(8)] for r in range(8)]
        for f in sorted({v for row in frames for v in row if v < FRAMES - 1}):
            rows = [sum(0x80 >> i for i in range(8) if row[i] <= f) for row in frames]
            changes[f].append((cell, rows))
    offsets, body = [], bytearray()
    for f in range(FRAMES - 1):
        offsets.append(FRAMES + len(body) // 2)
        for cell, rows in changes[f]:
            if all(r == 0xFF for r in rows):
                body += (cell | FULL).to_bytes(2, 'big')
            else:
                body += cell.to_bytes(2, 'big') + b''.join(nibbles(r).to_bytes(4, 'big') for r in rows)
    offsets.append(FRAMES + len(body) // 2)
    if offsets[-1] >= 1 << 16:
        raise ValueError('The blades table exceeds 128 KB')
    return b''.join(o.to_bytes(2, 'big') for o in offsets) + bytes(body)


def check_unflipped(maps):
    """The runtime takes the covered pixels as the tile's: no cell of a picture may be flipped."""
    for at in range(0, len(maps), 2):
        if int.from_bytes(maps[at:at + 2], 'big') & 0x1800:
            raise ValueError(f'Background {at // (2 * 28 * 32)} has flipped cells; the blades cannot cover them')


def header_lines():
    """script.h: the constants of the runtime (the table goes to the mapper pages, BANK_BLADES)."""
    return [f'#define PORT_BLADES 1', f'#define PORT_BLADE_FRAMES {FRAMES}', f'#define PORT_BLADE_POOL {POOL}',
            f'#define PORT_BLADE_OPEN 0x{OPEN:04X}', f'#define PORT_BLADE_FULL 0x{FULL:04X}']
