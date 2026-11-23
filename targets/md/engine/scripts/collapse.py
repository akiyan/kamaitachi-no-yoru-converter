"""Picture effect $4E (after $4C): the person on the screen sinks out at the bottom (docs/runtime.md).

The source ($03:8701) moves the person to BG2 and squashes that layer down line by line in 112
frames. The MD keeps it simple (2026-11-23, the user's choice): the person becomes black sprites
over the picture, the picture under them is restored, and the sprites slide down as fast as the
source's head falls, gone by frame 101. The sprites cover the person's cells in bands of four
tile rows, at most four tiles wide; a sprite whose cells are all covered whole shares a filled
block (main.c, PORT_COLLAPSE).
"""
FRAMES = 112
# The top of the person on the source per frame (MesenCE, 2026-11-23): 91, 118, 146, 174, 199, 222.
TOP_AT = ((0, 0), (20, 27), (40, 55), (60, 83), (80, 108), (100, 131))
HIDDEN = 101
COLOR = 14                  # PAL0 14, the text's black shadow
REGIONS = (64, 32, 124)     # VRAM tiles the sprites may take: the snow's window and tail, the text's 9th line


def drop(n):
    """Pixels the person has gone down at frame n (1-112), interpolated between TOP_AT."""
    for (a, ya), (b, yb) in zip(TOP_AT, TOP_AT[1:]):
        if n <= b: return round(ya + (yb - ya) * (n - a) / (b - a))
    return TOP_AT[-1][1]


def sprites(figure):
    """[(x, y, w, h, rows of each tile column-major or None for a filled block)] for a 224x256 figure."""
    covered = {}
    for cy in range(28):
        for cx in range(32):
            count = sum(figure[cy * 8 + r][cx * 8 + p] for r in range(8) for p in range(8))
            if count: covered[(cy, cx)] = count
    if not covered: return []
    out, top = [], min(cy for cy, _ in covered)
    for band in range(top, 28, 4):
        rows = range(band, min(band + 4, 28))
        cols = sorted({cx for cy, cx in covered if cy in rows})
        x = cols[0] if cols else 32
        while cols:
            run = [c for c in cols if c - cols[0] < 4 and all(k in cols for k in range(cols[0], c + 1))]
            x, w = run[0], len(run)
            cells = [cy for cy, cx in covered if cy in rows and x <= cx < x + w]
            y0, h = min(cells), max(cells) - min(cells) + 1
            filled = all(covered.get((cy, cx)) == 64 for cy in range(y0, y0 + h) for cx in range(x, x + w))
            tiles = None if filled else [
                [sum(0xF << (28 - 4 * p) for p in range(8) if figure[cy * 8 + r][cx * 8 + p]) for r in range(8)]
                for cx in range(x, x + w) for cy in range(y0, y0 + h)]
            out.append((x * 8, y0 * 8, w, h, tiles))
            cols = cols[w:]
    return out


def place(sprites):
    """First fit of the sprites' tiles into REGIONS, in the order given (the runtime's); the filled
    sprites of one size share their tiles."""
    free, filled = list(REGIONS), set()
    for _, _, w, h, data in sprites:
        size = w * h
        if data is None:
            if size in filled: continue
            filled.add(size)
        k = next((i for i, n in enumerate(free) if n >= size), None)
        if k is None: raise ValueError('The collapsing person needs more VRAM tiles than are free')
        free[k] -= size


def header_lines(people):
    """script.h for each collapsing person [(sprites)]: PORT_COLLAPSE n shows person n, 0 runs."""
    entries, tiles, first = [], [], [0]
    for spr in people:
        spr = sorted(spr, key=lambda s: -s[2] * s[3])
        place(spr)
        for x, y, w, h, data in spr:
            at = -1
            if data is not None:
                at = len(tiles) // 8
                for rows in data: tiles += [r & 0x11111111 * COLOR for r in rows]   # 0xF -> COLOR
            entries.append(f'{{{x},{y},{w},{h},{at}}}')
        first.append(len(entries))
    if len(entries) > 64: raise ValueError('Too many sprites for the collapsing people')
    return ['#define PORT_COLLAPSES 1', f'#define PORT_COLLAPSE_FRAMES {FRAMES}', f'#define PORT_COLLAPSE_HIDDEN {HIDDEN}',
            f'#define PORT_COLLAPSE_COLOR {COLOR}',
            'typedef struct { short x, y; unsigned char w, h; short tile; } PortCollapseSprite;',
            'static const PortCollapseSprite port_collapse_sprites[] = {' + ','.join(entries) + '};',
            'static const unsigned short port_collapse_first[] = {' + ','.join(map(str, first)) + '};',
            'static const unsigned long port_collapse_tiles[] = {' + (','.join(f'0x{t:08X}' for t in tiles) or '0') + '};',
            'static const unsigned char port_collapse_drop[] = {' + ','.join(str(drop(n)) for n in range(1, FRAMES + 1)) + '};']
