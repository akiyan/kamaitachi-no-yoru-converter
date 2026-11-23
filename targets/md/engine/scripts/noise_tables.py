"""Picture effect $1D (converter/md/red_noise.py): the tables of the runtime (main.c, PORT_NOISE).

The source's bitmap of 128x128 pixels is 256 tiles, shown through a tilemap that mirrors it four ways.
The MD keeps the bitmap in VRAM (TILE_USER_INDEX + 0..255) and the walkers write its pixels there. The
people stand on it as black: a cell they cover whole shows tile 0 (the black backdrop); a cell an edge
crosses shows a private copy of its bitmap tile (TILE_USER_INDEX + 256 + slot) without their pixels.

The table (a mapper page, BANK_NOISE; big-endian words):
  scenes, offset of each scene (words), the base map (896 MD tile attributes without TILE_USER_INDEX)
  each scene: full cells (count, cells), edge cells (count, then cell and 8 mask rows in the tile's own
  orientation, bit 7 the left pixel), then for each of the 256 bitmap tiles the range of its edge slots
  (257 offsets from the scene's start) and the slots.
"""
PAL = 1
BITMAP_TILES = 256


def md_attribute(word):
    """SFC tilemap word -> MD tile attribute (palette PAL, low priority)."""
    tile = word & 0x3FF
    if tile >= BITMAP_TILES:
        raise ValueError(f'Noise tile {tile} outside the bitmap')
    return PAL << 13 | (word >> 15 & 1) << 12 | (word >> 14 & 1) << 11 | tile


def solid(masks):
    """The people's pixels (224 rows of 256 booleans) from the burn masks, which keep every other pixel
    (a checkerboard): a pixel between two kept pixels across or down is the figure's too."""
    kept = [[False] * 256 for _ in range(224)]
    for cell, rows in masks:
        cy, cx = divmod(cell, 32)
        for r, bits in enumerate(rows):
            for p in range(8):
                if bits & (0x80 >> p):
                    kept[cy * 8 + r][cx * 8 + p] = True
    def at(x, y): return 0 <= x < 256 and 0 <= y < 224 and kept[y][x]
    return [[kept[y][x] or sum((at(x - 1, y), at(x + 1, y), at(x, y - 1), at(x, y + 1))) >= 2
             for x in range(256)] for y in range(224)]


def scene(base, figures):
    """One scene's block (words) for the cells of the people (solid())."""
    full, edges = [], []
    for cell in range(32 * 28):
        cy, cx = divmod(cell, 32)
        rows = [[figures[cy * 8 + r][cx * 8 + p] for p in range(8)] for r in range(8)]
        count = sum(map(sum, rows))
        if count == 64: full.append(cell)
        elif count:
            h, v = base[cell] >> 11 & 1, base[cell] >> 12 & 1
            own = [rows[7 - r if v else r] for r in range(8)]                 # the tile's orientation
            own = [row[::-1] if h else row for row in own]
            edges.append((cell, [sum(0x80 >> p for p in range(8) if row[p]) for row in own]))
    words = [len(full)] + full + [len(edges)]
    for cell, mask in edges:
        words += [cell] + [mask[2 * i] << 8 | mask[2 * i + 1] for i in range(4)]
    by_tile = [[] for _ in range(BITMAP_TILES)]
    for slot, (cell, _) in enumerate(edges):
        by_tile[base[cell] & 0x7FF].append(slot)
    index_at = len(words)
    words += [0] * (BITMAP_TILES + 1)
    for tile, slots in enumerate(by_tile):
        words[index_at + tile] = len(words)
        words += slots
    words[index_at + BITMAP_TILES] = len(words)
    return words, len(edges)


def masks_of(blob, mask_cells, md_id):
    at = sum(mask_cells[:md_id]) * 10
    return [(int.from_bytes(blob[at + 10 * i:at + 10 * i + 2], 'big'), list(blob[at + 10 * i + 2:at + 10 * i + 10]))
            for i in range(mask_cells[md_id])]


def table(noise, scenes, blob, mask_cells, private_tiles):
    """The table and its edge counts. scenes: [md ids of the people standing on it]."""
    base = [md_attribute(w) for w in noise['tilemap']]
    blocks, counts = [], []
    for people in scenes:
        figures = solid([m for md_id in people for m in masks_of(blob, mask_cells, md_id)])
        words, count = scene(base, figures)
        if count > private_tiles:
            raise ValueError(f'{count} edge cells of the red noise exceed {private_tiles} tiles')
        blocks.append(words); counts.append(count)
    head = 1 + len(scenes)
    offsets, at = [], head + len(base)
    for words in blocks:
        offsets.append(at); at += len(words)
    if at >= 1 << 16:
        raise ValueError('The red noise table exceeds 128 KB')
    out = [len(scenes)] + offsets + base + [w for words in blocks for w in words]
    return b''.join(w.to_bytes(2, 'big') for w in out), counts


def md_level(c5):
    """A 5-bit component as the MD level shown nearest (BlastEM's DAC levels)."""
    levels = (0, 49, 87, 119, 146, 174, 206, 255)
    return min(range(8), key=lambda d: abs(levels[d] - c5 * 255 / 31))


def header_lines(noise, delay):
    """script.h: the colours at each brightness (0-15) as MD colours, the delay and the sizes."""
    def md(color, b):
        return sum(md_level((color >> (5 * c) & 31) * b // 15) << (1 + 4 * c) for c in range(3))
    colors = [noise['ground']] + noise['ramp']
    rows = ['{' + ','.join(str(md(color, b)) for color in colors) + '}' for b in range(16)]
    return ['#define PORT_NOISES 1', f'#define PORT_NOISE_DELAY {delay}', f'#define PORT_NOISE_RAMP {len(noise["ramp"])}',
            f'static const u16 port_noise_colors[16][{len(colors)}] = {{' + ','.join(rows) + '};']
