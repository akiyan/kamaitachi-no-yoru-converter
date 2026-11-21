#!/usr/bin/env python3
"""Game Gear video data: colors, tiles and the VDP command stream.

The runtime (targets/gg/engine) plays a stream of VDP writes, one frame's
commands per VBlank. The converter decides every write: which tiles go to which
VRAM slot, the name table entries, the palette and the per-line horizontal
scroll. See docs/gg.md.

Screen layout: mode 4 with the name table at $3800 and vertical scroll 0. The
Game Gear shows the 160x144 window at (48, 24) of the 256x192 screen, which is
name table rows 3-20. Horizontal scroll s shows name table column (x - s) mod
256 at screen x, so each line can show any 160 of its 256 pixels.
"""
from bisect import bisect_right

import numpy as np

WIDTH, HEIGHT = 160, 144
WINDOW_X, WINDOW_Y = 48, 24
NAME_TABLE = 0x3800
ROWS = range(WINDOW_Y // 8, (WINDOW_Y + HEIGHT) // 8)   # name table rows of the window
COLUMNS = 32
TILE_SLOTS = 448                                         # $0000-$37FF; slot 0 stays blank
BLANK = bytes(32)

# Stream commands. A command starts with a VDP control word (little-endian):
# code 1 (VRAM write) and code 3 (CRAM write) are followed by a length byte
# (1-255) and the data, code 2 (register write) has no data, and code 0 marks
# the runtime's own commands below.
END_FRAME = 0x0000
LINE_SCROLL = 0x0001        # 144 bytes: horizontal scroll of each window line
UNIFORM_SCROLL = 0x0002     # 1 byte: horizontal scroll of the whole screen
NEXT_BANK = 0x0003          # the stream continues at the start of the next ROM bank

REG0, REG0_LINE_IRQ = 0x06, 0x10        # mode 4; line interrupts for the per-line scroll
REG10_EVERY_LINE, REG10_OFF = 0x00, 0xFF

# Cost model of the runtime's player in Z80 cycles (targets/gg/engine/src/player.s).
CYCLES_PER_BYTE = 21        # OTIR / LDIR
CYCLES_PER_COMMAND = 120
VBLANK_BUDGET = 13000       # of about 15,900 cycles between the frame interrupt and line 0


def sfc_8bit(c5):
    """5-bit SFC level as Mesen shows it."""
    c5 = np.asarray(c5)
    return (c5 << 3) + (c5 >> 2)


def gg_8bit(v4):
    """4-bit Game Gear level as Mesen shows it (through 5 bits)."""
    v4 = np.asarray(v4)
    return sfc_8bit((v4 << 1) | (v4 >> 3))


GG_LEVELS = gg_8bit(np.arange(16))


def levels():
    """The nearest 4-bit level of every 5-bit SFC value as Mesen shows them, as a list to adjust."""
    return [int(np.abs(v - GG_LEVELS).argmin()) for v in sfc_8bit(np.arange(32))]


NEAREST = np.array(levels())


def quantize(rgb5, brightness=15, table=None):
    """SFC 5-bit RGB (..., 3) at a screen brightness (0-15, Mesen's c * b / 15) as 4-bit Game Gear RGB,
    by default the nearest level."""
    scaled = np.asarray(rgb5, dtype=np.int64) * brightness // 15
    return (NEAREST if table is None else np.asarray(table))[scaled]


def color_word(rgb4):
    """4-bit RGB (..., 3) as CRAM words: ----BBBBGGGGRRRR."""
    rgb4 = np.asarray(rgb4, dtype=np.int64)
    return rgb4[..., 2] << 8 | rgb4[..., 1] << 4 | rgb4[..., 0]


def word_rgb(words):
    """CRAM words (...) as 8-bit RGB (..., 3), as Mesen displays them."""
    words = np.asarray(words, dtype=np.int64)
    return gg_8bit(np.stack([words & 15, (words >> 4) & 15, (words >> 8) & 15], axis=-1))


def tile_bytes(pixels):
    """An 8x8 array of 4-bit values as mode-4 tile data: per row, bit planes 0-3."""
    pixels = np.asarray(pixels, dtype=np.uint8)
    out = bytearray()
    for row in pixels:
        for plane in range(4):
            out.append(int(np.packbits((row >> plane) & 1)[0]))
    return bytes(out)


def ring_tiles(values):
    """A (8n, 8m) array of 4-bit values as an (n, m, 32) array of mode-4 tile data."""
    values = np.asarray(values, dtype=np.uint8)
    rows, columns = values.shape[0] // 8, values.shape[1] // 8
    cells = values.reshape(rows, 8, columns, 8).transpose(0, 2, 1, 3)
    planes = [np.packbits((cells >> plane) & 1, axis=-1)[..., 0] for plane in range(4)]
    return np.stack(planes, axis=-1).reshape(rows, columns, 32)


def tile_pixels(data):
    """Inverse of tile_bytes."""
    rows = np.frombuffer(data, dtype=np.uint8).reshape(8, 4)
    bits = np.unpackbits(rows, axis=1).reshape(8, 4, 8)
    return (bits * (1 << np.arange(4))[None, :, None]).sum(axis=1)


_CELLS = {}     # normalized cell maps by the caller's map, so frames built from one map share it


class Frame:
    """What one frame shows: name table cells, 32 CRAM words and per-line scroll.

    cells maps (row, column) to (tile data, palette) for the window rows; cells
    left out are blank. scroll is 144 values (one per window line) or one value.
    """
    def __init__(self, cells, cram, scroll=0):
        self.cells = _CELLS.get(id(cells))
        if self.cells is None or self.cells[0] is not cells:
            self.cells = _CELLS[id(cells)] = (cells, {k: v for k, v in cells.items() if v[0] != BLANK or v[1]})
        self.cells = self.cells[1]
        self.cram = tuple(int(w) for w in cram)
        if len(self.cram) != 32:
            raise ValueError('A frame needs 32 CRAM words')
        if not isinstance(scroll, int):
            scroll = tuple(int(v) & 255 for v in scroll)
            if len(scroll) != HEIGHT:
                raise ValueError('Per-line scroll needs one value per window line')
            if len(set(scroll)) == 1:
                scroll = scroll[0]
        self.scroll = scroll

    def tiles(self):
        cached = _TILES.get(id(self.cells))
        if cached is None or cached[0] is not self.cells:
            cached = _TILES[id(self.cells)] = (self.cells, frozenset(t for t, _ in self.cells.values() if t != BLANK))
        return cached[1]


_TILES = {}     # tile sets of shared cell maps (frames that only change the palette share them)


def _runs(items, gap=2):
    """Group sorted (address, bytes) items into contiguous runs, bridging small gaps with filler."""
    runs = []
    for address, data in items:
        if runs and address - runs[-1][1] <= gap and runs[-1][1] - runs[-1][0] + len(data) <= 255:
            runs[-1][2].append((address, data))
            runs[-1][1] = address + len(data)
        else:
            runs.append([address, address + len(data), [(address, data)]])
    return runs


def _cost(nbytes, commands):
    return nbytes * CYCLES_PER_BYTE + commands * CYCLES_PER_COMMAND


class Encoder:
    """Turns a list of Frames into per-frame command lists within the VBlank budget.

    Tiles are kept in VRAM while they are still needed. A frame uploads the
    tiles it shows that are not in VRAM yet, and spends the rest of its budget
    uploading tiles of the coming frames (into slots whose tiles are needed
    later than those, or never again), so that no frame exceeds the budget.
    """
    def __init__(self, budget=VBLANK_BUDGET, lookahead=240):
        self.budget = budget
        self.lookahead = lookahead

    def encode(self, frames):
        uses = {}
        for i, f in enumerate(frames):
            for t in f.tiles():
                uses.setdefault(t, []).append(i)

        def next_use(tile, after):
            u = uses.get(tile, ())
            k = bisect_right(u, after)
            return u[k] if k < len(u) else None

        slots = [BLANK] + [None] * (TILE_SLOTS - 1)       # None: blank (cleared) but unassigned
        where = {}
        names = {}                                        # (row, column) -> name table entry
        cram = (0,) * 32
        scroll, raster = 0, False
        out, costs = [], []
        for i, f in enumerate(frames):
            commands, spent = [], 0
            needed = f.tiles()
            protected = {where[t] for t in needed if t in where}

            def victim(after):
                """A slot to overwrite now: empty, or the tile whose next use is latest and after frame `after`."""
                best, best_use = None, after
                for slot in range(1, TILE_SLOTS):
                    if slot in protected:
                        continue
                    if slots[slot] is None:
                        return slot
                    use = next_use(slots[slot], i - 1)
                    if use is None:
                        return slot
                    if use > best_use:
                        best, best_use = slot, use
                return best

            def place(tile, slot):
                if slots[slot] is not None:
                    where.pop(slots[slot], None)
                slots[slot], where[tile] = tile, slot
                protected.add(slot)
                uploads[slot] = tile

            uploads = {}
            for t in sorted(needed - where.keys()):
                slot = victim(i)
                if slot is None:
                    raise ValueError(f'Frame {i} needs more than {TILE_SLOTS - 1} tiles')
                place(t, slot)

            # Palette, name table and scroll.
            if f.cram != cram:
                changed = [k for k in range(32) if f.cram[k] != cram[k]]
                for start, end, _ in _runs([(2 * k, b'..') for k in changed], gap=4):
                    data = b''.join(int(w).to_bytes(2, 'little') for w in f.cram[start // 2:end // 2])
                    commands.append((0xC000 | start, data))
                cram = f.cram
            entries = []
            for row in ROWS:
                for column in range(COLUMNS):
                    tile, palette = f.cells.get((row, column), (BLANK, 0))
                    entry = (0 if tile == BLANK else where[tile]) | palette << 11
                    if names.get((row, column), 0) != entry:
                        entries.append((NAME_TABLE + 2 * (row * COLUMNS + column), entry))
                        names[(row, column)] = entry
            for start, end, items in _runs([(a, b'..') for a, _ in entries]):
                data = bytearray()
                for address in range(start, end, 2):
                    data += names.get(divmod((address - NAME_TABLE) // 2, COLUMNS), 0).to_bytes(2, 'little')
                commands.append((0x4000 | start, bytes(data)))
            if f.scroll != scroll:
                if isinstance(f.scroll, int):
                    commands.append(('uniform', bytes([f.scroll])))
                    if raster:
                        commands += [('reg', 0, REG0), ('reg', 10, REG10_OFF)]
                        raster = False
                else:
                    commands.append(('lines', bytes(f.scroll)))
                    if not raster:
                        commands += [('reg', 10, REG10_EVERY_LINE), ('reg', 0, REG0 | REG0_LINE_IRQ)]
                        raster = True
                scroll = f.scroll

            data = sum(len(c[1]) for c in commands if c[0] != 'reg')
            tile_runs = len(_runs([(32 * s, BLANK) for s in sorted(uploads)], gap=0))
            spent = _cost(data, len(commands)) + _cost(32 * len(uploads), tile_runs)
            if spent > self.budget:
                raise ValueError(f'Frame {i} needs {spent} cycles of VBlank (budget {self.budget})')

            # Upload tiles of the coming frames with the rest of the budget.
            ahead, seen, previous = [], set(), None
            for g in range(i + 1, min(len(frames), i + 1 + self.lookahead)):
                tiles = frames[g].tiles()
                if tiles is previous:
                    continue
                previous = tiles
                for t in sorted(tiles - where.keys() - seen):
                    ahead.append((g, t))
                    seen.add(t)
            for g, t in ahead:
                extra = _cost(32, 1)
                if spent + extra > self.budget:
                    break
                slot = victim(g)
                if slot is None:
                    break
                place(t, slot)
                spent += extra

            tile_commands = []
            for start, end, items in _runs(sorted((32 * s, t) for s, t in uploads.items()), gap=0):
                tile_commands.append((0x4000 | start, b''.join(t for _, t in items)))
            out.append(tile_commands + commands)
            costs.append(spent)
        return out, costs


def serialize(frames_commands, bank_size=0x4000):
    """Command lists as stream bytes, frames kept within one bank. Returns (bytes, frame offsets)."""
    stream, offsets = bytearray(), []
    for commands in frames_commands:
        body = bytearray()
        for c in commands:
            if c[0] == 'reg':
                body += bytes([c[2], 0x80 | c[1]])
            elif c[0] == 'lines':
                body += LINE_SCROLL.to_bytes(2, 'little') + c[1]
            elif c[0] == 'uniform':
                body += UNIFORM_SCROLL.to_bytes(2, 'little') + c[1]
            else:
                control, data = c
                if not 1 <= len(data) <= 255:
                    raise ValueError('A VDP write command carries 1-255 bytes')
                body += control.to_bytes(2, 'little') + bytes([len(data)]) + data
        body += END_FRAME.to_bytes(2, 'little')
        room = bank_size - len(stream) % bank_size
        if len(body) + 2 > room:
            stream += NEXT_BANK.to_bytes(2, 'little')
            stream += bytes(room - 2)
        offsets.append(len(stream))
        stream += body
    return bytes(stream), offsets


def replay(frames_commands):
    """Run the command lists on a model of the VDP; yields (vram, cram, scroll per window line)."""
    vram, cram = bytearray(0x4000), bytearray(64)
    scroll = [0] * HEIGHT
    for commands in frames_commands:
        for c in commands:
            if c[0] == 'lines':
                scroll = list(c[1])
            elif c[0] == 'uniform':
                scroll = [c[1][0]] * HEIGHT
            elif c[0] == 'reg':
                pass
            else:
                control, data = c
                address = control & 0x3FFF
                if control >> 14 == 3:
                    cram[address:address + len(data)] = data
                else:
                    vram[address:address + len(data)] = data
        yield bytes(vram), bytes(cram), list(scroll)


def render(vram, cram, scroll):
    """The 160x144 window as CRAM indices (0-31) from VRAM, CRAM and the line scroll."""
    plane = np.zeros((HEIGHT, 256), dtype=np.int64)
    cache = {}
    for row in ROWS:
        for column in range(COLUMNS):
            address = NAME_TABLE + 2 * (row * COLUMNS + column)
            entry = vram[address] | vram[address + 1] << 8
            slot, palette = entry & 0x1FF, (entry >> 11) & 1
            if slot not in cache:
                cache[slot] = tile_pixels(vram[slot * 32:slot * 32 + 32])
            pixels = cache[slot]
            if entry & 0x200:
                pixels = pixels[:, ::-1]
            if entry & 0x400:
                pixels = pixels[::-1, :]
            y = row * 8 - WINDOW_Y
            plane[y:y + 8, column * 8:column * 8 + 8] = pixels + 16 * palette
    x = np.arange(WINDOW_X, WINDOW_X + WIDTH)
    columns = (x[None, :] - np.array(scroll)[:, None]) & 255
    return plane[np.arange(HEIGHT)[:, None], columns]
