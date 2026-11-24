#!/usr/bin/env python3
"""The MSX's screens before the story: the power-on logo, the copyright and the title as one frame
stream (msx_video), on the source's frames (docs/msx.md, docs/boot-sequence.md).

SCREEN5 is as wide as the source; a picture is the source's rows CROP_TOP.. (212 of 224), each colour
the source's 5-bit levels (times the screen brightness, as Mesen shows it: c x b / 15) at 3 bits
((v x 7 + 15) // 31, the runtime's FIVE_TO_THREE).

- Logo (boot_logo: the ROM's logo code run in the Python 65816): the first half (the mark drawn
  by brightening colours) on page 0; the second half on page 3. Its lettering and bands slide in
  by the source's HDMA (BG1's scroll a line); pages 1 and 2 hold those rows of BG1 unshifted (its
  512 columns side by side) and every frame copies each line's window with the VDP (HMMM).
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx')]
import boot_logo  # noqa: E402
import msx_picture  # noqa: E402
import msx_video as video  # noqa: E402
from msx_video import classes  # noqa: E402

TOP = msx_picture.CROP_TOP
THREE = np.array([(v * 7 + 15) // 31 for v in range(32)])
PREROLL = 32                        # stream frames before the logo's first (power-on 47): its first load
LOGO_SPLIT = 118                    # first logo frame of the second half (its BG1 map and colours)
BG_WIDTH = 512
FIRST_KEEP = 10                     # entries for the first half's largest colour classes (the rest: the mark's passing colours)
SECOND_KEEP = 16                    # classes of the second half from its hold to the end (merged)


def to_codes(rgb5, brightness=15):
    """5-bit RGB (..., 3) at a brightness as 9-bit MSX codes."""
    return video.codes(THREE[np.asarray(rgb5, dtype=np.int64) * brightness // 15])


def logo_source(rom):
    """The logo's displayed states, their pictures (CGRAM indices, 224 x 256) and BG1 layers."""
    states = boot_logo.display(boot_logo.run(rom))
    layers, pictures = {}, []
    for s in states:
        key = id(s['vram'])
        if key not in layers:
            layers[key] = boot_logo.bg1_layers(s['vram'])
        pictures.append(boot_logo.compose(s, layers[key])[0])
    return states, pictures, layers


def slide_rows(states):
    """Screen rows (source) whose BG1 scroll is set by the HDMA in some frame."""
    rows = set()
    for s in states:
        if s['hofs']:
            rows |= {y for y, h in enumerate(s['hofs']) if h}
    return sorted(y for y in rows if TOP <= y < TOP + video.HEIGHT)


def runs(values):
    """[(first, last)] of consecutive integers."""
    out = []
    for v in values:
        if out and v == out[-1][1] + 1:
            out[-1][1] = v
        else:
            out.append([v, v])
    return [tuple(r) for r in out]


def window_pieces(h, x0, x1):
    """[(source page, source x, destination x, width)] for the screen columns x0..x1-1 of a row that
    shows BG1 from column h: column c of BG1 is in page 1 (c < 256) or 2 (c >= 256)."""
    pieces, x = [], x0
    while x < x1:
        c = (h + x) % BG_WIDTH
        width = min(x1 - x, video.WIDTH - c % video.WIDTH)
        pieces.append((1 if c < video.WIDTH else 2, c % video.WIDTH, x, width))
        x += width
    return pieces


def slide_copies(encoder, page, hofs, rows, target):
    # target: the frame's entries (the classes its source indices belong to), not its colours: a
    # frame that only changes colours needs the palette, not the rows.
    """The slid rows of one frame on `page`: screen row y (MSX row y - TOP) shows BG1 row y + 1 from
    column hofs[y], which pages 1 (columns 0-255) and 2 (256-511) hold at row y - TOP. Consecutive
    rows of one scroll make a group. Every group starts as the frame's writes (row by row, 8 pixels a
    block: a band of flat colour moves only at its edges); groups then go to the VDP (HMMM over the
    columns where they differ), the most saving first, while that lowers the larger of the CPU's and
    the VDP's work (the two run at once). Returns (copies, rows the copies own)."""
    shown = encoder.vram[page, :video.HEIGHT]
    groups = {}
    for y in rows:
        r = y - TOP
        if not np.array_equal(shown[r], target[r]):
            groups.setdefault(hofs[y], []).append(r)
    candidates = []
    for h, members in groups.items():
        for first, last in runs(members):
            differ = shown[first:last + 1] != target[first:last + 1]
            columns = np.flatnonzero(differ.any(axis=0))
            x0, x1 = int(columns[0]) & ~1, (int(columns[-1]) + 2) & ~1
            pieces = window_pieces(h, x0, x1)
            n = last - first + 1
            write = sum(np.unique(np.nonzero(row)[0] // (2 * video.BLOCK_BYTES)).size for row in differ) \
                * video.BLOCK_BYTES / video.CPU_BYTES_PER_FRAME
            copy = (x1 - x0) // 2 * n / video.VDP_BYTES_PER_FRAME + video.COPY_OP_FRAMES * len(pieces)
            candidates.append((write - copy, write, copy, first, last, pieces))
    cpu = sum(c[1] for c in candidates)
    vdp = 0.0
    copies, locked = [], []
    for _, write, copy, first, last, pieces in sorted(candidates, key=lambda c: -c[0]):
        if max(cpu - write, vdp + copy) >= max(cpu, vdp):
            continue
        cpu, vdp = cpu - write, vdp + copy
        locked += list(range(first, last + 1))
        for source, sx, dx, width in pieces:
            copies.append((sx, source * video.PAGE_ROWS + first, dx, page * video.PAGE_ROWS + first, width,
                           last - first + 1))
    return copies, locked


def entry_picture(indices, entry_of, colors):
    """Entries for a picture of source indices; an index without an entry takes the entry whose
    colour (in `colors`, codes by index) is nearest."""
    kept = {i: e for i, e in entry_of.items() if e is not None}
    table = np.zeros(256, dtype=np.uint8)
    for i, e in entry_of.items():
        if e is None:
            near = min(kept, key=lambda k: video.distance(int(colors[k]), int(colors[i])))
            e = kept[near]
        table[i] = e
    return table[np.asarray(indices)]


def build_logo(encoder, rom, start):
    """Encode the logo from stream frame `start` (its first frame); returns the frames it takes.
    Its first half shows on page 0 and its second on page 3; pages 1 and 2 hold the slid rows."""
    states, pictures, layers = logo_source(rom)
    indices = np.array([p[TOP:TOP + video.HEIGHT] for p in pictures])
    colors = np.array([to_codes(boot_logo.colors(s['cgram']), s['brightness']) for s in states])
    targets = [c[i] for c, i in zip(colors, indices)]
    full = np.array([to_codes(boot_logo.colors(s['cgram'])) for s in states])
    # First half: the 12 largest classes keep entries, 4 are left for the mark's passing colours.
    first = classes(indices[:LOGO_SPLIT], colors[:LOGO_SPLIT], keep=FIRST_KEEP)
    encoder.keyframe(0, entry_picture(indices[LOGO_SPLIT - 1], first, full[LOGO_SPLIT - 1]), start, 0)
    # Second half on page 3 (loaded while the first half shows), BG1's slid rows in pages 1 and 2.
    fade = boot_logo.fade_out_start(states)
    held = max(k for k, s in enumerate(states) if s['hofs']) + 1        # after the slide
    second = classes(indices[held:], colors[held:], keep=SECOND_KEEP, merge=True)
    reference = LOGO_SPLIT + 70
    encoder.keyframe(3, entry_picture(indices[LOGO_SPLIT], second, full[reference]), start + LOGO_SPLIT, start + 20)
    bg_index, _ = layers[id(states[LOGO_SPLIT]['vram'])]
    rows = slide_rows(states)
    for page, columns in ((1, slice(0, 256)), (2, slice(256, 512))):
        bg = np.zeros((video.HEIGHT, video.WIDTH), dtype=np.int64)
        for y in rows:
            bg[y - TOP] = bg_index[(y + 1) & 511, columns]
        part = entry_picture(bg, {**{i: second.get(i) for i in np.unique(bg)}, **second}, full[reference])
        for first_row, last_row in runs([y - TOP for y in rows]):
            encoder.load(page, first_row, part[first_row:last_row + 1], start, start + LOGO_SPLIT)
    sliding_frames = [k for k, s in enumerate(states) if s['hofs'] and k >= LOGO_SPLIT]
    slide_entries = entry_picture(np.arange(256)[None, :], second, full[reference])[0]
    k = 0
    while k < len(states):
        s, target = states[k], targets[k]
        page = 3 if k >= LOGO_SPLIT else 0
        sliding = k in sliding_frames
        copies, locked = (slide_copies(encoder, page, s['hofs'], rows, slide_entries[indices[k]])
                          if sliding else ([], ()))
        if k >= fade:
            locked = range(video.HEIGHT)    # the closing fade: palette writes only
        cost = encoder.frame(start + k, target, copies, locked=locked, block_rows=1 if sliding else video.BLOCK_ROWS)
        # A slide frame that takes longer than a frame: the next ones are left out, so that the
        # stream keeps the source's time (the slide shows fewer steps).
        step = max(1, int(np.ceil(cost - 0.05))) if sliding else 1
        k += min(step, max(1, len(states) - k)) if k + step <= sliding_frames[-1] + 1 or not sliding else 1
    return len(states)


def build(source, output):
    """The front stream: write front.bin and front.json; returns (bytes, report). Replays the packed
    stream (msx_video.replay) and checks every frame against the intended picture (the pixels the
    encoder counted lossy may differ)."""
    import json
    rom = (source / 'original.smc').read_bytes()
    encoder = video.Encoder()
    logo = build_logo(encoder, rom, PREROLL)
    data = video.pack(encoder.frames)
    shown = video.replay(data, len(encoder.frames))
    differ = [int((s != t).sum()) for s, t in zip(shown, encoder.targets)]
    st = encoder.stats
    if len(shown) != len(encoder.frames) or sum(differ) > st.lossy_pixels:
        raise ValueError(f'The front stream does not replay its pictures ({sum(differ)} pixels differ, '
                         f'{st.lossy_pixels} lossy)')
    report = dict(format='kamaitachi-msx-front', version=1, bytes=len(data), frames=len(encoder.frames),
                  preroll=PREROLL, logo_frames=logo, write_bytes=st.write_bytes, copy_bytes=st.copy_bytes,
                  load_bytes=st.load_bytes, palette_writes=st.palette_writes, lossy_pixels=st.lossy_pixels,
                  max_frame_write=st.max_frame_write, max_frame_copy=st.max_frame_copy)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'front.bin').write_bytes(data)
    (output / 'front.json').write_text(json.dumps(report, indent=2) + '\n')
    return data, report
