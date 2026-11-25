#!/usr/bin/env python3
"""Frame streams for the MSX's SCREEN5: a sequence of intended pictures as palette writes, VRAM
writes and VDP copies, played one frame at a time by targets/msx/engine/src/front.c (docs/msx.md).

A picture is 212 x 256 MSX colours (9-bit codes r << 6 | g << 3 | b, 3 bits each). The encoder
keeps a model of the VRAM (4 pages of 256 x 256 colour indices), the 16 palette entries and the
page shown, and turns every frame into operations that make the shown page equal the picture:

- keyframe(): a picture's colours get entries (at most 16), and its indices are loaded into a
  hidden page over earlier frames (LOAD, a few KiB a frame) and shown (DISPLAY) at its frame;
- copies (hints from the stage, as a slide): VDP HMMM copies, done before the rest;
- then every entry shows the colour most of its pixels need (a palette write when it changes);
  pixels that need another colour move to an entry showing it, a free entry taking a new colour,
  and are written in blocks of 8 x 4 pixels (WRITE). A frame that needs more than 16 colours keeps
  the nearest (counted as lossy).

Stream (bytes; no operation crosses a 16 KiB bank):
  0x01 n, n x (entry, 0RRR0BBB, 00000GGG)        palette entries
  0x02 x/2, y (2), bytes, rows, data              write rows of a rectangle (y: 256 x page + row)
  0x03 sx/2, sy (2), dx/2, dy (2), bytes, rows    HMMM copy (y: 256 x page + row)
  0x04 page                                       show the page
  0x05 address (3), count (2), data               LOAD: count bytes from VRAM address on
  0x06 song, frames (2)                           start a song (music_play)
  0x07 level, frames (2), stop                    the song's volume to level (music_fade)
  0x80 | n                                        the next operations run n frames later (1-125)
  0xFE                                            continue at the start of the next bank
  0xFF                                            end of the stream
"""
from dataclasses import dataclass, field

import numpy as np

WIDTH, HEIGHT, PAGES, PAGE_ROWS = 256, 212, 4, 256
BANK = 0x4000
PALETTE, WRITE, COPY, DISPLAY, LOAD, MUSIC, MUSIC_FADE = 1, 2, 3, 4, 5, 6, 7
WAIT, WAIT_MAX, NEXT_BANK, END = 0x80, 125, 0xFE, 0xFF
LOAD_CHUNK = 320                    # a load's pieces: as many as the frame's time leaves
# Fitted to openMSX runs (C-BIOS_MSX2, the frame interrupt's music running): bytes a frame the CPU
# writes to VRAM (OTIR) and the VDP copies (HMMM, display on, sprites off), and the part of a frame
# one copy command costs beyond its bytes (setting it up and waiting for the one before). The VDP's
# were 650 and 0.06 until 2026-11-25, when an HMMM of 4 KB timed alone in openMSX took 1.1 frames
# (3.7 KB a frame; an HMMV of 8 KB 1.4) and front.c's copies went to assembly (about 500 cycles a copy
# from 1500): the slide had gone to the CPU's writes and fallen behind.
CPU_BYTES_PER_FRAME = 1000
VDP_BYTES_PER_FRAME = 2400
COPY_OP_FRAMES = 0.016
WRITE_OP_FRAMES = 0.012             # decoding a write and setting its rows' addresses
CONTENTION = 0.3                    # the smaller of the two loads slows the other this much
BLOCK_BYTES, BLOCK_ROWS = 4, 4      # changed pixels are written in blocks of 8 x 4 pixels
EXPOSED_PIXELS = 200                # an entry keeps its colour a frame when more of its pixels than this are written away


def codes(rgb3):
    """(..., 3) 3-bit RGB as 9-bit codes."""
    rgb3 = np.asarray(rgb3, dtype=np.int64)
    return rgb3[..., 0] << 6 | rgb3[..., 1] << 3 | rgb3[..., 2]


def rgb(code):
    return np.array([code >> 6 & 7, code >> 3 & 7, code & 7])


def palette_bytes(code):
    """The two bytes of an MSX palette entry."""
    return bytes([(code >> 6 & 7) << 4 | (code & 7), code >> 3 & 7])


def distance(a, b):
    """Squared distance of two 9-bit codes (green counts most)."""
    d = rgb(a) - rgb(b)
    return int(3 * d[0] ** 2 + 4 * d[1] ** 2 + 2 * d[2] ** 2)


def packed(indices):
    """Rows of indices (even width) as SCREEN5 bytes (left pixel in the high nibble)."""
    indices = np.asarray(indices, dtype=np.uint8)
    return (indices[:, 0::2] << 4 | indices[:, 1::2]).astype(np.uint8).tobytes()


def entries(pictures, fixed=None):
    """{code: entry} for the colours of `pictures` (the most used first), at most 16; a colour beyond
    16 takes the nearest kept colour's entry. `fixed` gives some colours their entries."""
    values, counts = np.unique(np.concatenate([np.asarray(p).ravel() for p in pictures]), return_counts=True)
    order = [int(v) for v in values[np.argsort(-counts, kind='stable')]]
    mapping = dict(fixed or {})
    free = [e for e in range(16) if e not in mapping.values()]
    for c in order:
        if c not in mapping and free:
            mapping[c] = free.pop(0)
    kept = dict(mapping)
    for c in order:
        if c not in mapping:
            mapping[c] = kept[min(kept, key=lambda k: distance(k, c))]
    return mapping


def classes(index_frames, color_frames, keep=16, merge=False):
    """Palette entries for a stage whose pictures are source colour indices: indices whose colours
    (codes) run the same way over the stage's frames are one class. With `merge`, the two classes
    whose colours differ least (summed over the frames, weighted by the smaller one's pixels) become
    one until `keep` are left; without, the `keep` classes with the most pixels get entries and the
    others None (left to the frames' writes). index_frames: (n, rows, WIDTH) source indices;
    color_frames: (n, colours) codes. Returns {source index: entry or None} (entries by pixels)."""
    index_frames = np.asarray(index_frames)
    color_frames = np.asarray(color_frames)
    counts = np.bincount(index_frames.ravel(), minlength=color_frames.shape[1])
    groups = {}
    for i in (int(v) for v in np.unique(index_frames)):
        groups.setdefault(tuple(color_frames[:, i].tolist()), []).append(i)
    members = list(groups.values())
    weight = [sum(int(counts[m]) for m in g) for g in members]
    if merge:
        rgb3 = np.stack([color_frames >> 6 & 7, color_frames >> 3 & 7, color_frames & 7], axis=-1)

        def cost(a, b):
            d = rgb3[:, members[a][0]] - rgb3[:, members[b][0]]
            return float((3 * d[:, 0] ** 2 + 4 * d[:, 1] ** 2 + 2 * d[:, 2] ** 2).sum()) * min(weight[a], weight[b])
        while len(members) > keep:
            a, b = min(((a, b) for a in range(len(members)) for b in range(a + 1, len(members))),
                       key=lambda pair: cost(*pair))
            if weight[a] < weight[b]:
                a, b = b, a
            members[a] += members[b]
            weight[a] += weight[b]
            del members[b], weight[b]
    order = sorted(range(len(members)), key=lambda k: -weight[k])
    out = {}
    for rank, k in enumerate(order):
        for m in members[k]:
            out[m] = rank if rank < keep else None
    return out


def music(song, frames=0):
    """Start a song (msx_music's index), its volume rising over `frames`."""
    return bytes([MUSIC, song]) + frames.to_bytes(2, 'little')


def music_fade(level, frames, stop):
    return bytes([MUSIC_FADE, level]) + frames.to_bytes(2, 'little') + bytes([1 if stop else 0])


def lookup(mapping):
    table = np.zeros(512, dtype=np.uint8)
    for c, e in mapping.items():
        table[c] = e
    return table


@dataclass
class Stats:
    frames: int = 0
    write_bytes: int = 0
    copy_bytes: int = 0
    load_bytes: int = 0
    palette_writes: int = 0
    lossy_pixels: int = 0
    max_frame_write: int = 0
    max_frame_copy: int = 0
    per_frame: list = field(default_factory=list)


class Encoder:
    """The VRAM model and the stream's operations, frame by frame."""

    def __init__(self):
        self.vram = np.zeros((PAGES, PAGE_ROWS, WIDTH), dtype=np.uint8)
        self.palette = [0] * 16
        self.shown = 0
        self.frames = []            # per frame: its operations
        self.queue = []             # loads: (first frame, deadline, page, row, indices, operation)
        self.displays = {}          # frame -> page shown from then
        self.deferred = {}          # frame -> palette writes of a picture made in a hidden page, with its showing
        self.coming = {}            # frame -> that picture
        self.targets = []           # per frame: the intended picture
        self.stats = Stats()

    def keyframe(self, page, indices, at, load_from):
        """Load `indices` (rows x WIDTH palette entries, from row 0) into `page` from frame load_from
        and show the page from frame `at`."""
        self.load(page, 0, np.asarray(indices, dtype=np.uint8), load_from, at)
        self.displays[at] = page

    def load(self, page, row, indices, first, deadline):
        """Queue rows of indices for the page from `row`: loaded in LOAD_CHUNK pieces (all queued loads
        in order, in the time each frame leaves, at least one piece a frame) from frame `first`, done
        before frame `deadline`."""
        data = packed(indices)
        line = WIDTH // 2
        for start in range(0, len(data), LOAD_CHUNK):
            piece = data[start:start + LOAD_CHUNK]
            first_row, last_row = row + start // line, row + (start + len(piece) - 1) // line
            address = page * 0x8000 + row * line + start
            op = bytes([LOAD]) + address.to_bytes(3, 'little') + len(piece).to_bytes(2, 'little') + piece
            self.queue.append((first, deadline, page, first_row, indices[first_row - row:last_row - row + 1], op))

    def copy(self, sx, sy, dx, dy, nx, ny):
        """An HMMM copy in the model (pixels; y = 256 x page + row); returns its operation."""
        sp, sr = divmod(sy, PAGE_ROWS)
        dp, dr = divmod(dy, PAGE_ROWS)
        self.vram[dp, dr:dr + ny, dx:dx + nx] = self.vram[sp, sr:sr + ny, sx:sx + nx].copy()
        return (bytes([COPY, sx // 2]) + sy.to_bytes(2, 'little') + bytes([dx // 2]) + dy.to_bytes(2, 'little')
                + bytes([nx // 2, ny]))

    def frame(self, n, picture, copies=(), extra=(), locked=(), block_rows=BLOCK_ROWS, into=None, show_at=None,
              keep=False, load=True):
        """Frame n (in order, from 0): make the shown page equal `picture` (HEIGHT x WIDTH codes).
        Pixels in the `locked` rows only take palette changes (one their entry cannot show stays,
        counted lossy): rows that copies write again every frame. With `into` (a page not shown) the
        picture is made there instead and shown from frame show_at (n + 1), its palette writes with
        the DISPLAY: no frame shows a picture half made (double buffering); frame n still shows the
        last one. keep: no change (a frame while a page is being made). load: False leaves the queued loads
        to later frames unless a deadline is near (a page being made: 2026-11-25, loads in the logo's slide
        took up to 60% of its frames and it fell behind)."""
        if n < len(self.frames):
            raise ValueError('Frames must come in order')
        while len(self.frames) < n:
            self._still(len(self.frames))
        before, display = [], []
        showing = self.coming.pop(n, None)          # a picture made in a hidden page shows from now
        if n in self.displays:
            self.shown = self.displays.pop(n)
            display = [bytes([DISPLAY, self.shown])] + self.deferred.pop(n, [])
        copy_bytes = 0
        for c in copies:
            before.append(self.copy(*c))
            copy_bytes += c[4] // 2 * c[5]
        last = showing if showing is not None else (self.targets[-1] if self.targets else None)
        if keep:
            self.targets.append(last)
            palette_ops, write_ops, lossy = [], [], 0
        else:
            drawn = self.shown if into is None else into
            palette_ops, write_ops, lossy = self._diff(np.asarray(picture), locked, block_rows, drawn,
                                                       exposed=into is None)
            if into is None:
                self.targets.append(np.asarray(picture))
            else:
                at = n + 1 if show_at is None else show_at
                self.displays[at] = into
                self.deferred[at] = palette_ops
                self.coming[at] = self.page_picture(into)     # as made (its lossy pixels counted now)
                palette_ops = []
                self.targets.append(last if last is not None else np.asarray(picture))
        written = sum(len(op) for op in write_ops)
        loaded = 0
        while True:
            due = [k for k, item in enumerate(self.queue) if item[0] <= n and (load or n + 2 >= item[1])]
            if not due:
                break
            k = min(due, key=lambda k: (self.queue[k][1], k))     # the earliest deadline first
            first, deadline, page, row, indices, op = self.queue[k]
            if loaded and (written + loaded + len(op)) / CPU_BYTES_PER_FRAME > 1:
                break
            if n >= deadline:
                raise ValueError(f'A load for page {page} is not done before frame {deadline}')
            self.queue.pop(k)
            self.vram[page, row:row + len(indices)] = indices
            before.append(op)
            loaded += len(op)
        late = [item for item in self.queue if item[0] <= n and n + 1 >= item[1]]
        if late:
            raise ValueError(f'A load for page {late[0][2]} is not done before frame {late[0][1]}')
        # a page shown first (front.c may wait for the VDP and the next blank there), then its colours; the
        # shown page's writes before copies and loads (a copy waits for the VDP's last one, which put the
        # writes past the blank: 2026-11-25, page 2 copied for the slide); a hidden page's copies first, so
        # that the VDP copies while the CPU writes
        rest = before + write_ops if into is not None else write_ops + before
        self.frames.append(display + palette_ops + list(extra) + rest)
        st = self.stats
        st.frames += 1
        st.write_bytes += written
        st.copy_bytes += copy_bytes
        st.load_bytes += loaded
        st.lossy_pixels += lossy
        st.max_frame_write = max(st.max_frame_write, written)
        st.max_frame_copy = max(st.max_frame_copy, copy_bytes)
        cpu = (written + loaded) / CPU_BYTES_PER_FRAME + WRITE_OP_FRAMES * len(write_ops)
        vdp = copy_bytes / VDP_BYTES_PER_FRAME + COPY_OP_FRAMES * len(copies)
        cost = max(cpu, vdp) + CONTENTION * min(cpu, vdp)
        st.per_frame.append(dict(write=written, copy=copy_bytes, lossy=lossy, cost=round(cost, 2)))
        return cost

    def _still(self, n):
        """A frame that keeps the shown picture (loads due then still happen); a page shown from it shows."""
        if any(at > n for at in self.deferred):
            self.frame(n, None, keep=True, load=False)  # a page is being made: the last picture stays
        else:
            self.frame(n, self.page_picture(self.displays.get(n, self.shown)))

    def _diff(self, target, locked=(), block_rows=BLOCK_ROWS, drawn=None, exposed=False):
        """Palette writes and pixel writes that make page `drawn` (the shown one) equal `target`.
        exposed: the page shows while it is written (the palette first, at the frame's start): an entry
        with more than EXPOSED_PIXELS of its pixels written away from it keeps its colour for this frame
        (they would show the new one until written: 2026-11-25, the logo's frame 64 showed 1070 hidden
        pixels yellow) and the next frame decides again; its pixels that want the new colour stay and
        are counted lossy for this frame."""
        drawn = self.shown if drawn is None else drawn
        page = self.vram[drawn, :HEIGHT]
        before = page.copy()
        palette = list(self.palette)
        keep = {}
        for e in range(16):
            mask = page == e
            if not mask.any():
                continue
            values, counts = np.unique(target[mask], return_counts=True)
            best = int(values[np.argmax(counts)])
            if palette[e] in values and counts[list(values).index(palette[e])] >= counts.max():
                best = palette[e]   # no write when the colour it has is as much needed
            keep[e] = best
        for e, c in keep.items():
            palette[e] = c
        free = [e for e in range(16) if e not in keep]
        showing = {}
        for e, c in keep.items():
            showing.setdefault(c, e)
        wrong = np.zeros(page.shape, dtype=bool)
        for e in keep:
            wrong |= (page == e) & (target != palette[e])
        lossy = 0
        moved = np.zeros(page.shape, dtype=bool)
        fixed = None
        if len(locked):
            fixed = np.zeros(page.shape, dtype=bool)
            fixed[list(locked)] = True
            lossy = int((wrong & fixed).sum())
            wrong &= ~fixed
        if wrong.any():
            new_page = page.copy()
            for c in (int(v) for v in np.unique(target[wrong])):
                pixels = (target == c) & wrong
                if c not in showing and not free:
                    # Two entries showing one colour: the smaller one's pixels join the other and its
                    # entry is free (unless it has pixels in locked rows).
                    by_colour = {}
                    for e in keep:
                        by_colour.setdefault(palette[e], []).append(e)
                    for same in by_colour.values():
                        if len(same) < 2:
                            continue
                        same.sort(key=lambda e: (new_page == e).sum())
                        small, large = same[0], same[-1]
                        mask = new_page == small
                        if fixed is not None and (mask & fixed).any():
                            continue
                        new_page[mask] = large
                        free.append(small)
                        keep.pop(small)
                        showing[palette[large]] = large
                        break
                if c not in showing:
                    if not free:
                        # No entry for it: the nearest colour, where that is nearer than the pixel's own.
                        lossy += int(pixels.sum())
                        near = min(set(showing.values()), key=lambda k: distance(palette[k], c))
                        own = page[pixels]
                        better = np.array([distance(palette[near], c) < distance(palette[e], c) for e in own])
                        where = np.argwhere(pixels)[better]
                        new_page[where[:, 0], where[:, 1]] = near
                        continue
                    e = free.pop(0)
                    palette[e] = c
                    showing[c] = e
                new_page[pixels] = showing[c]
            moved = new_page != page
            self.vram[drawn, :HEIGHT] = new_page
        palette_ops = []
        changed = [e for e in range(16) if palette[e] != self.palette[e]]
        later = []
        if exposed:
            for e in changed:
                if int(((before == e) & moved).sum()) > EXPOSED_PIXELS:
                    later.append(e)
                    lossy += int(((self.vram[drawn, :HEIGHT] == e) & (target != self.palette[e])).sum())
        for e in later:
            palette[e] = self.palette[e]        # the next frame decides again
        changed = [e for e in changed if e not in later]
        if changed:
            op = bytearray([PALETTE, len(changed)])
            for e in changed:
                op += bytes([e]) + palette_bytes(palette[e])
            palette_ops.append(bytes(op))
            self.stats.palette_writes += len(changed)
        self.palette = palette
        return palette_ops, self._writes(moved, block_rows, drawn) if moved.any() else [], lossy

    def _writes(self, changed, block_rows=BLOCK_ROWS, drawn=None):
        """WRITE operations covering the changed pixels of page `drawn` (the shown one), in blocks."""
        drawn = self.shown if drawn is None else drawn
        by = -(-HEIGHT // block_rows)
        bx = WIDTH // (2 * BLOCK_BYTES)
        grid = np.zeros((by, bx), dtype=bool)
        ys, xs = np.nonzero(changed)
        grid[ys // block_rows, xs // (2 * BLOCK_BYTES)] = True
        ops = []
        for gy in range(by):
            gx = 0
            while gx < bx:
                if not grid[gy, gx]:
                    gx += 1
                    continue
                start = gx
                while gx < bx and grid[gy, gx]:
                    gx += 1
                y, x = gy * block_rows, start * 2 * BLOCK_BYTES
                rows, nbytes = min(block_rows, HEIGHT - y), (gx - start) * BLOCK_BYTES
                data = packed(self.vram[drawn, y:y + rows, x:x + 2 * nbytes])
                ops.append(bytes([WRITE, x // 2]) + (PAGE_ROWS * drawn + y).to_bytes(2, 'little')
                           + bytes([nbytes, rows]) + data)
        return ops

    def shown_picture(self):
        return np.asarray(self.palette)[self.vram[self.shown, :HEIGHT]]

    def page_picture(self, page):
        return np.asarray(self.palette)[self.vram[page, :HEIGHT]]


def pack(frames, marks=None):
    """The stream's bytes from per-frame operations (frame k runs k frames after the start). marks: a dict
    whose keys are frames with operations; it gets each one's offset in the stream (its first operation)."""
    items, last, firsts = [], 0, {}
    for k, ops in enumerate(frames):
        if not ops:
            continue
        items += split_wait(k - last)
        firsts[len(items)] = k
        items += ops
        last = k
    items += split_wait(len(frames) - last)
    items.append(bytes([END]))
    data = bytearray()
    for n, item in enumerate(items):
        if len(item) + 1 > BANK:
            raise ValueError('A stream operation does not fit a bank')
        if len(data) % BANK + len(item) + 1 > BANK:
            data.append(NEXT_BANK)
            data += bytes(-len(data) % BANK)
        if marks is not None and firsts.get(n) in marks:
            marks[firsts[n]] = len(data)
        data += item
    if marks is not None and None in marks.values():
        raise ValueError(f'No operations at frames {[k for k, v in marks.items() if v is None]}')
    return bytes(data)


def split_wait(wait):
    out = []
    while wait > WAIT_MAX:
        out.append(bytes([WAIT | WAIT_MAX]))
        wait -= WAIT_MAX
    if wait:
        out.append(bytes([WAIT | wait]))
    return out


def replay(data, frames):
    """The pictures a stream shows, frame by frame (a model of front.c), for checking."""
    vram = np.zeros((PAGES, PAGE_ROWS, WIDTH), dtype=np.uint8)
    palette = [0] * 16
    shown, pos, frame, out = 0, 0, 0, []

    def nibbles(raw, nbytes, rows):
        b = np.frombuffer(raw, dtype=np.uint8).reshape(rows, nbytes)
        px = np.empty((rows, 2 * nbytes), dtype=np.uint8)
        px[:, 0::2], px[:, 1::2] = b >> 4, b & 15
        return px

    while frame < frames:
        b = data[pos]
        if b == END:
            break
        if b == NEXT_BANK:
            pos = (pos // BANK + 1) * BANK
            continue
        if b & WAIT:
            for _ in range(b & 0x7F):
                if len(out) < frames:
                    out.append(np.asarray(palette)[vram[shown, :HEIGHT]])
            frame += b & 0x7F
            pos += 1
            continue
        if b == PALETTE:
            n = data[pos + 1]
            for k in range(n):
                e, b0, b1 = data[pos + 2 + 3 * k:pos + 5 + 3 * k]
                palette[e] = (b0 >> 4 & 7) << 6 | (b1 & 7) << 3 | (b0 & 7)
            pos += 2 + 3 * n
        elif b == WRITE:
            x, y = 2 * data[pos + 1], int.from_bytes(data[pos + 2:pos + 4], 'little')
            nbytes, rows = data[pos + 4], data[pos + 5]
            page, row = divmod(y, PAGE_ROWS)
            vram[page, row:row + rows, x:x + 2 * nbytes] = nibbles(data[pos + 6:pos + 6 + nbytes * rows], nbytes, rows)
            pos += 6 + nbytes * rows
        elif b == COPY:
            sx, sy = 2 * data[pos + 1], int.from_bytes(data[pos + 2:pos + 4], 'little')
            dx, dy = 2 * data[pos + 4], int.from_bytes(data[pos + 5:pos + 7], 'little')
            nx, ny = 2 * data[pos + 7], data[pos + 8]
            sp, sr = divmod(sy, PAGE_ROWS)
            dp, dr = divmod(dy, PAGE_ROWS)
            vram[dp, dr:dr + ny, dx:dx + nx] = vram[sp, sr:sr + ny, sx:sx + nx].copy()
            pos += 9
        elif b == DISPLAY:
            shown = data[pos + 1]
            pos += 2
        elif b == LOAD:
            address = int.from_bytes(data[pos + 1:pos + 4], 'little')
            count = int.from_bytes(data[pos + 4:pos + 6], 'little')
            flat = vram.reshape(-1)
            raw = np.frombuffer(data[pos + 6:pos + 6 + count], dtype=np.uint8)
            flat[2 * address:2 * address + 2 * count:2] = raw >> 4
            flat[2 * address + 1:2 * address + 2 * count:2] = raw & 15
            pos += 6 + count
        elif b == MUSIC:
            pos += 4
        elif b == MUSIC_FADE:
            pos += 5
        else:
            raise ValueError(f'Unknown stream operation {b:#x} at {pos}')
    return out
