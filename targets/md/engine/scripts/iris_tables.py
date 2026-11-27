"""Picture effects $0C and $0D (converter/md/iris.py): the iris's frames for the runtime (main.c, PORT_IRIS).

On the source the iris shows the pixels of each line between the window's left and right (the
circle) and hides the rest. Updating the cells along the circle every frame (about 98 cells partly
inside, 142 cells changing) takes the Mega Drive's CPU three frames, so each frame is made here for
the picture it is drawn on, with the people shown on it burned in (rom_banks.burn_tiles): plane B's
map, where a cell wholly inside shows its picture tile, one wholly outside the blank tile 0, and one
the circle crosses a tile of its own (a pool slot) holding the picture's pixels inside it. The
runtime copies a frame's map and tiles to SGDK's DMA buffer, and the next VBlank sends them.

The source's 64 frames are followed by the end: closing hides the picture (all blank), opening
shows it whole.

The table (a mapper page; compile_port.py makes one of each scene, BANK_IRISn; big-endian): u16 scenes, then the u32 byte offset of each
scene; a scene: u32 byte offsets of its FRAMES frames (from the scene's start), then the frames: u16
the number of tiles n, the 896 map words of the 32x28 cells, n tiles (32 bytes each) for the slots
0..n-1 (SLOT_RUNS gives their VRAM tiles).
"""
from rom_banks import burn_tiles, TILE_BYTES, CELL_BYTES, SIL_COLOR_BASE

FRAMES = 65
# The source's first frame (r = 255) comes 6 frames after the input of $0C, and opening's (r = 0) 2 after
# the next picture's first fade step (MesenCE, 2026-11-24). A frame the runtime sends shows a frame later.
CLOSE_DELAY = 4             # $0C: frames from the command to sending its first frame
OPEN_DELAY = 1              # $0D: frames from the picture's first fade step to sending its first frame
OPEN = 0x8000               # PORT_IRIS: the next picture opens, else the picture closes; low bits: the scene
TILE_USER_INDEX = 16        # SGDK's first user tile (main.c checks it)
# The pool's VRAM tiles: the snow's window and tail tiles, then 8 above the sprite table (H32 reads
# 64 entries, to 0xE9FF). main.c checks them against its own.
SLOT_RUNS = ((0xC800 // 32, 64), (1920 + 93, 32), (0xEA00 // 32, 8))
POOL = sum(n for _, n in SLOT_RUNS)


def slot_tile(slot):
    for first, n in SLOT_RUNS:
        if slot < n: return first + slot
        slot -= n
    raise ValueError('The iris needs more tiles than the pool has')


def masks_of(blob, mask_cells, md_id):
    at = sum(mask_cells[:md_id]) * CELL_BYTES
    return blob[at:at + mask_cells[md_id] * CELL_BYTES]


def merged_mask(blob, mask_cells, people):
    """The people's masks as one (rows OR'ed per cell, cells in order), in the masks' format."""
    rows = {}
    for md_id in people:
        mask = masks_of(blob, mask_cells, md_id)
        for i in range(0, len(mask), CELL_BYTES):
            cell = int.from_bytes(mask[i:i + 2], 'big')
            have = rows.setdefault(cell, [0] * 8)
            for r in range(8): have[r] |= mask[i + 2 + r]
    return b''.join(cell.to_bytes(2, 'big') + bytes(rows[cell]) for cell in sorted(rows))


def picture_tiles(scene, assets):
    """{cell: its 32 tile bytes as the picture shows them with the scene's people}, and the map words."""
    entry, tiles, maps, palette, nsil, made, blob, mask_cells, colors = (
        assets[k] for k in ('entry', 'tiles', 'maps', 'palette', 'nsil', 'made', 'masks', 'mask_cells', 'colors'))
    words = [int.from_bytes(maps[2 * c:2 * c + 2], 'big') for c in range(32 * 28)]
    shown = {c: tiles[(w & 0x07FF) * TILE_BYTES:(w & 0x07FF) * TILE_BYTES + TILE_BYTES] for c, w in enumerate(words)}
    if scene['people'] and nsil:
        mask = merged_mask(blob, mask_cells, scene['people'])
        color = colors.get(scene['people'][0], SIL_COLOR_BASE)
        burned = burn_tiles(tiles, maps, palette, nsil, mask, color, made)
        for i in range(0, len(mask), CELL_BYTES):
            cell = int.from_bytes(mask[i:i + 2], 'big')
            n = i // CELL_BYTES
            shown[cell] = burned[n * TILE_BYTES:(n + 1) * TILE_BYTES]
    return shown, words


def inside_tile(tile, rows):
    """The tile with its pixels outside the circle cleared: rows = 8 bytes, bit 7 the left pixel inside."""
    out = bytearray(tile)
    for r in range(8):
        for k in range(4):
            keep = (0xF0 if rows[r] & (0x80 >> 2 * k) else 0) | (0x0F if rows[r] & (0x40 >> 2 * k) else 0)
            out[4 * r + k] &= keep
    return bytes(out)


def frames_of(windows, scene, assets):
    """The scene's FRAMES frames (bytes each)."""
    shown, words = picture_tiles(scene, assets)
    own = assets['nsil'] != 0                   # pictures with people get a tile per cell (main.c)
    picture = [TILE_USER_INDEX + ((w & 0xF800) | (c if own else w & 0x07FF)) for c, w in enumerate(words)]
    out = []
    for f in range(FRAMES):
        if f == FRAMES - 1:
            out.append((0).to_bytes(2, 'big') + b''.join(
                (picture[c] if scene['open'] else 0).to_bytes(2, 'big') for c in range(32 * 28)))
            continue
        pairs = bytes.fromhex(windows[f])
        cells, tiles = [], bytearray()
        for c in range(32 * 28):
            cy, cx = divmod(c, 32)
            rows = []
            for r in range(8):
                left, right = pairs[2 * (cy * 8 + r)], pairs[2 * (cy * 8 + r) + 1]
                rows.append(sum(0x80 >> i for i in range(8) if left <= cx * 8 + i <= right))
            if all(v == 0xFF for v in rows): cells.append(picture[c])
            elif not any(rows): cells.append(0)
            else:
                slot = len(tiles) // TILE_BYTES
                cells.append((words[c] & 0xF800) | slot_tile(slot))
                tiles += inside_tile(shown[c], rows)
        out.append((len(tiles) // TILE_BYTES).to_bytes(2, 'big') + b''.join(v.to_bytes(2, 'big') for v in cells) + bytes(tiles))
    return out


def table(iris, scenes, assets_of):
    """The mapper page. scenes: [{'open', 'bg', 'people'}] in PORT_IRIS order; assets_of(bg) gives the
    picture's data for picture_tiles."""
    blocks = []
    for scene in scenes:
        frames = frames_of(iris['open' if scene['open'] else 'close'], scene, assets_of(scene['bg']))
        head, at = [], 4 * FRAMES
        for data in frames:
            head.append(at); at += len(data)
        blocks.append(b''.join(v.to_bytes(4, 'big') for v in head) + b''.join(frames))
    out, at = bytearray(), 2 + 4 * len(scenes)
    offsets = []
    for block in blocks:
        offsets.append(at); at += len(block)
    out += len(scenes).to_bytes(2, 'big') + b''.join(v.to_bytes(4, 'big') for v in offsets)
    for block in blocks: out += block
    return bytes(out)


def header_lines():
    return ['#define PORT_IRIS 1', f'#define PORT_IRIS_FRAMES {FRAMES}', f'#define PORT_IRIS_OPEN 0x{OPEN:04X}',
            f'#define PORT_IRIS_CLOSE_DELAY {CLOSE_DELAY}', f'#define PORT_IRIS_OPEN_DELAY {OPEN_DELAY}',
            f'#define PORT_IRIS_USER_INDEX {TILE_USER_INDEX}', f'#define PORT_IRIS_WINDOW_TILE {SLOT_RUNS[0][0]}',
            f'#define PORT_IRIS_TAIL_TILE {SLOT_RUNS[1][0]}', f'#define PORT_IRIS_TAIL_TILES {SLOT_RUNS[1][1]}',
            'static const u16 port_iris_runs[3][2] = {' + ','.join(f'{{{a},{n}}}' for a, n in SLOT_RUNS) + '};']
