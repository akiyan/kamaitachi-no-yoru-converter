"""Picture effects $0C and $0D (converter/md/iris.py): the round iris's table for the runtime (main.c PORT_IRIS,
src/iris_a.s portIrisRows).

On the source the iris shows the pixels of each line between the window's left and right (the circle of
radius r around (128, 112)) and hides the rest. The circle is the same whatever the picture, so the ROM
keeps only its lines, and the runtime makes each frame from them and the picture on the screen: plane
B's map, where a cell wholly inside shows its picture tile, one wholly outside the blank tile 0, and one
the circle crosses a tile of its own (a pool slot, SLOT_RUNS) holding the picture's pixels inside it.

Until 2026-12-09 the converter made every frame here, for the picture and people of each scene: plane B's
whole map and the edge tiles of 65 frames, about 182 KB a scene and 3.46 MB for the 19 scenes of the
later plays. Two thirds of that was the map, which the lines alone decide, and the tiles were the
picture's own with the outside cleared.

The table (fixed ROM): port_iris_lines, per frame: u8 the first row of cells the circle crosses, u8 the
rows n, the n rows' ranges (a, f, g, b: row_ranges), then each edge cell's 8 lines in the frame's order
(rows down, cells left to right) as 4 pairs of lines, a byte each: the pair's index in port_iris_masks
(u32[2]: the pixels of a tile row inside the circle, for the two lines). A row outside the n is outside.
port_iris_at[2][FRAMES]: each frame's offset, closing then opening; a frame the same as one before
(the end frames, and the circles wider than the screen) shares its bytes. The last frame (FRAMES - 1)
is the end: closing hides the picture (no rows), opening shows it whole.

2026-12-10: a byte per line and no sharing took 44,244 bytes; the circle's lines have 143 pairs of masks
and 86 frames of their own, which take 22,996 with the pairs (1,144 bytes).

How the runtime makes a frame (make() is the same in Python, for the tests): cells [0, a) and [b, 32) of
a row are outside, [f, g) inside, the rest edges; an edge cell's tile is the picture's tile with each
row ANDed with its line's mask. The ranges and the masks are the circle's alone, the same whatever the
picture, so the converter works them out and the runtime only copies (2026-12-09: working them out from
the lines on the MD took about 1.2 frames at the widest circles; the old ROM's per-scene frames took
one). The ranges: from each row's 8 lines (left, right), the cells wholly inside (every line covers the
cell: from (max left + 7) / 8 up to (min right + 1) / 8) and the cells any line reaches (min left / 8 to
max right / 8); the ones between are the edge cells. That they are the cells the circle crosses rests
on its lines overlapping one another (each holds the centre), which check_lines() checks.
"""
from rom_banks import TILE_BYTES

FRAMES = 65
LINES = 224
COLS, ROWS = 32, 28
EMPTY = (255, 0)                # a line the circle misses: no cell is inside it or reaches it
FULL = (0, 255)
# The source's first frame (r = 255) comes 6 frames after the input of $0C, and opening's (r = 0) 2 after
# the next picture's first fade step (MesenCE, 2026-11-24). A frame the runtime sends shows a frame later.
CLOSE_DELAY = 4             # $0C: frames from the command to sending its first frame
OPEN_DELAY = 1              # $0D: frames from the picture's first fade step to sending its first frame
OPEN = 0x8000               # PORT_IRIS: the next picture opens, else the picture closes
TILE_USER_INDEX = 16        # SGDK's first user tile (main.c checks it; iris_a.s adds it)
# The pool's VRAM tiles: the snow's window and tail tiles, then 8 above the sprite table (H32 reads
# 64 entries, to 0xE9FF). main.c checks them against its own.
SLOT_RUNS = ((0xC800 // 32, 64), (1920 + 93, 32), (0xEA00 // 32, 8))
POOL = sum(n for _, n in SLOT_RUNS)


def slot_tile(slot):
    for first, n in SLOT_RUNS:
        if slot < n: return first + slot
        slot -= n
    raise ValueError('The iris needs more tiles than the pool has')


def lines_of(pairs):
    """224 (left, right) pairs of the source (a hex string of the manifest or pairs), a line it misses as
    EMPTY."""
    if isinstance(pairs, str):
        raw = bytes.fromhex(pairs)
        pairs = [(raw[2 * y], raw[2 * y + 1]) for y in range(LINES)]
    return [(l, r) if l <= r else EMPTY for l, r in pairs]


def band(lines):
    """(first row, rows): the rows of cells from the first the circle crosses to the last."""
    on = [y // 8 for y, line in enumerate(lines) if line != EMPTY]
    if not on: return 0, 0
    return on[0], on[-1] + 1 - on[0]


def frames(iris):
    """Every frame's 224 lines, closing then opening, each ending in its end frame."""
    out = []
    for name, end in (('close', EMPTY), ('open', FULL)):
        out.append([lines_of(pairs) for pairs in iris[name]] + [[end] * LINES])
        if len(out[-1]) != FRAMES:
            raise ValueError(f'The iris {name}s in {len(out[-1]) - 1} frames, not {FRAMES - 1}')
    return out


def check_lines(lines):
    """The frame's lines overlap one another where the circle crosses them (main.c finds the edge cells
    from the extremes of 8 lines; a gap between two lines would leave cells it calls edges blank)."""
    on = [line for line in lines if line != EMPTY]
    if on and max(l for l, _ in on) > min(r for _, r in on):
        raise ValueError('The iris has lines that do not overlap: the runtime would take them wrongly')


def row_ranges(lines, cy):
    """The row's (first cell any line reaches, first wholly inside, first after those inside, first after
    any): edge cells are [a, f) and [g, b) when f < g, else [a, b)."""
    eight = lines[8 * cy:8 * cy + 8]
    min_l, max_l = min(l for l, _ in eight), max(l for l, _ in eight)
    min_r, max_r = min(r for _, r in eight), max(r for _, r in eight)
    if min_l > max_r: return 0, 0, 0, 0
    a, b = min_l >> 3, (max_r >> 3) + 1
    f, g = (max_l + 7) >> 3, (min_r + 1) >> 3
    if g <= f: f = g = b
    return a, f, g, b


LEFT = [0xFFFFFFFF >> 4 * k for k in range(8)]                        # pixels k..7 of a tile row
RIGHT = [(0xFFFFFFFF << 4 * (7 - k)) & 0xFFFFFFFF for k in range(8)]  # pixels 0..k


def line_mask(line, cx):
    """The pixels of the line inside the circle in cell column cx, as a tile row's nibbles."""
    l, r = line
    if line == EMPTY or l >> 3 > cx or r >> 3 < cx: return 0
    m = 0xFFFFFFFF
    if l >> 3 == cx: m &= LEFT[l & 7]
    if r >> 3 == cx: m &= RIGHT[r & 7]
    return m


def check_unflipped(maps):
    """The runtime keeps a tile row's pixels by the line's mask as they are: no cell of a picture may be
    flipped (none is; blades.check_unflipped asks the same)."""
    for at in range(0, len(maps), 2):
        if int.from_bytes(maps[at:at + 2], 'big') & 0x1800:
            raise ValueError(f'Background {at // (2 * 28 * 32)} has flipped cells; the iris cannot cut them')


def edge_tile(tile, lines, cy, cx):
    """The picture's tile with the pixels outside the circle cleared."""
    return b''.join((int.from_bytes(tile[4 * s:4 * s + 4], 'big') & line_mask(lines[8 * cy + s], cx)).to_bytes(4, 'big')
                    for s in range(8))


def frame(lines, words, own, shown):
    """A frame from its lines: the 896 map entries and the edge tiles in slot order (make() makes the same
    from the table, as the runtime does). words: the picture's map words (none flipped: check_unflipped); own: it has a tile per cell (the
    people are burned in them); shown(cell): the cell's tile as the screen shows it."""
    cells, tiles = [0] * (COLS * ROWS), []
    for cy in range(ROWS):
        a, f, g, b = row_ranges(lines, cy)
        for cx in range(a, b):
            c = cy * COLS + cx
            word = words[c]
            if f <= cx < g:
                cells[c] = ((word & 0xF800) | (c if own else word & 0x07FF)) + TILE_USER_INDEX
            else:
                cells[c] = (word & 0xF800) | slot_tile(len(tiles))
                tiles.append(edge_tile(shown(c), lines, cy, cx))
    return cells, tiles


def edges(lines, cy):
    """The row's edge cells, left to right."""
    a, f, g, b = row_ranges(lines, cy)
    return list(range(a, f)) + list(range(g, b)) if f < g else list(range(a, b))


def make(data, at, masks, words, own, shown):
    """What the runtime makes of a frame of the table (iris_a.s), as frame() does from the lines."""
    first, rows = data[at], data[at + 1]
    ranges, stream = at + 2, at + 2 + 4 * rows
    cells, tiles = [0] * (COLS * ROWS), []
    for cy in range(first, first + rows):
        a, f, g, b = data[ranges:ranges + 4]
        ranges += 4
        for cx in range(a, b):
            c = cy * COLS + cx
            word = words[c]
            if f <= cx < g:
                cells[c] = ((word & 0xF800) | (c if own else word & 0x07FF)) + TILE_USER_INDEX
                continue
            cells[c] = (word & 0xF800) | slot_tile(len(tiles))
            tile = shown(c)
            tiles.append(b''.join((int.from_bytes(tile[4 * s:4 * s + 4], 'big') & masks[data[stream + s // 2]][s % 2])
                                  .to_bytes(4, 'big') for s in range(8)))
            stream += 4
    return cells, tiles


def edge_counts(iris):
    """The edge cells of each frame (the pool must hold the most)."""
    return [sum(len(edges(lines, cy)) for cy in range(ROWS)) for direction in frames(iris) for lines in direction]


def table(iris):
    """(port_iris_at, port_iris_lines, port_iris_masks): port_iris_masks is the pairs of masks."""
    at, data, pairs, made = [], bytearray(), {}, {}
    def pair(lines, cy, s, cx):
        masks = (line_mask(lines[8 * cy + s], cx), line_mask(lines[8 * cy + s + 1], cx))
        if masks not in pairs:
            if len(pairs) == 256: raise ValueError('The iris needs more than 256 pairs of masks; their indexes are bytes')
            pairs[masks] = len(pairs)
        return pairs[masks]
    for direction in frames(iris):
        row = []
        for lines in direction:
            check_lines(lines)
            first, rows = band(lines)
            frame = bytes([first, rows])
            frame += bytes(v for cy in range(first, first + rows) for v in row_ranges(lines, cy))
            frame += bytes(pair(lines, cy, s, cx)
                           for cy in range(first, first + rows) for cx in edges(lines, cy) for s in range(0, 8, 2))
            if frame not in made:
                made[frame] = len(data)
                data += frame
            row.append(made[frame])
        at.append(row)
    if len(data) > 0xFFFF: raise ValueError('The iris\'s table exceeds its 16-bit offsets')
    most = max(edge_counts(iris))
    if most > POOL: raise ValueError(f'The iris crosses {most} cells at once; the pool has {POOL}')
    return at, bytes(data), list(pairs)


def flash_levels(t):
    """The MD level each of the 8 levels becomes at the flash's blend t (0 to 31) towards white: the source
    blends its 5-bit components linearly ($03:C97D), so the voltage is blended linearly here and the level
    of the DAC (title_fade.DAC) nearest in lightness taken."""
    import title_fade
    out = []
    for level in range(8):
        volt = title_fade.DAC[level] + (255 - title_fade.DAC[level]) * t / 31
        out.append(min(range(8), key=lambda k: abs(title_fade.lightness(title_fade.DAC[k]) - title_fade.lightness(volt))))
    return out


def flash_lines(flash):
    """$11, the camera's flash (converter/md/iris.py flash()): each step's iris frame (the opening table's frame of
    its radius), frames and its 8 levels' blended levels, packed a nibble each."""
    rows = []
    for step in flash['steps']:
        frame = step['frame']
        if not 0 <= frame < FRAMES - 1:
            raise ValueError(f"The flash's step of radius {step['radius']} names iris frame {frame}")
        levels = flash_levels(step['t'])
        packed = sum(level << (4 * k) for k, level in enumerate(levels))
        rows.append(f"{{{frame},{step['frames']},0x{packed:08X}}}")
    return [f"#define PORT_CAMERA_FLASH_STEPS {len(flash['steps'])}", f"#define PORT_CAMERA_FLASH_DELAY {flash['delay']}",
            'typedef struct { u16 frame, frames; u32 levels; } PortCameraFlashStep;',
            'static const PortCameraFlashStep port_camera_flash_steps[PORT_CAMERA_FLASH_STEPS] = {' + ','.join(rows) + '};']


def header_lines(iris):
    at, data, masks = table(iris)
    slots = [slot_tile(s) for s in range(POOL)]
    return ['#define PORT_IRIS 1', f'#define PORT_IRIS_FRAMES {FRAMES}', f'#define PORT_IRIS_OPEN 0x{OPEN:04X}',
            f'#define PORT_IRIS_CLOSE_DELAY {CLOSE_DELAY}', f'#define PORT_IRIS_OPEN_DELAY {OPEN_DELAY}',
            f'#define PORT_IRIS_USER_INDEX {TILE_USER_INDEX}', f'#define PORT_IRIS_WINDOW_TILE {SLOT_RUNS[0][0]}',
            f'#define PORT_IRIS_TAIL_TILE {SLOT_RUNS[1][0]}', f'#define PORT_IRIS_TAIL_TILES {SLOT_RUNS[1][1]}',
            f'#define PORT_IRIS_POOL {POOL}',
            'static const u16 port_iris_runs[3][2] = {' + ','.join(f'{{{a},{n}}}' for a, n in SLOT_RUNS) + '};',
            'static const u16 port_iris_slot[PORT_IRIS_POOL] = {' + ','.join(map(str, slots)) + '};',
            'static const u16 port_iris_at[2][PORT_IRIS_FRAMES] = {'
            + ','.join('{' + ','.join(map(str, row)) + '}' for row in at) + '};',
            f'static const u8 port_iris_lines[{len(data)}] = {{' + ','.join(map(str, data)) + '};',
            'static const u32 port_iris_masks[][2] = {'
            + ','.join(f'{{0x{a:08X},0x{b:08X}}}' for a, b in masks) + '};'] + \
        (flash_lines(iris['flash']) if iris.get('flash') else [])
