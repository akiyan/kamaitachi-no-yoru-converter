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
- Copyright (the power-on launcher's background $7D and its fades, as gg_boot reads them): page 0,
  palette writes only.
- Title (title_source: snow and blood under the lettering, palettes only): page 1 until the second
  spray, page 2 with the lettering after (its 16 colour classes up to the closing fade; the fade is
  palette writes only). The snow's grays 16-20 at 3 bits would all but merge
  (and the lettering's outline, 16/17, with the snow's 18): the title maps 19 to 5 and 16-17 to 3.
  Its song starts 6 frames after its first lit frame and fades out after its black, as the source.
  A press while the title is held (from its ready frame, nothing changing until its closing fade) goes on
  to the fade 3 frames later, as the source's; the stream's offset of the fade's first frame is in the
  report (title: ready, fade, fade_bank, fade_address) for front.c.

Stream frame f shows power-on frame f - PREROLL + 47 (boot_logo.FIRST_DISPLAY_FRAME).
"""
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx'), str(ROOT / 'converter/gg')]
import boot_logo  # noqa: E402
import msx_picture  # noqa: E402
import title_source  # noqa: E402
import msx_video as video  # noqa: E402
from msx_video import classes  # noqa: E402
import gg_boot  # noqa: E402

TOP = msx_picture.CROP_TOP
THREE = np.array([(v * 7 + 15) // 31 for v in range(32)])
TITLE_THREE = THREE.copy()
TITLE_THREE[[19, 17, 16]] = (5, 3, 3)
PREROLL = 32                        # stream frames before the logo's first (power-on 47): its first load
LOGO_SPLIT = 118                    # first logo frame of the second half (its BG1 map and colours)
BG_WIDTH = 512
FIRST_KEEP = 10                     # entries for the first half's largest colour classes (the rest: the mark's passing colours)
SECOND_KEEP = 16                    # classes of the second half from its hold to the end (merged)
TITLE_MUSIC_AT, TITLE_MUSIC_FADE = 6, 49    # as the source (gg_music): after the first lit frame; after the black


def to_codes(rgb5, brightness=15, table=THREE):
    """5-bit RGB (..., 3) at a brightness as 9-bit MSX codes."""
    return video.codes(table[np.asarray(rgb5, dtype=np.int64) * brightness // 15])


def bgr(word):
    return np.array([word & 31, word >> 5 & 31, word >> 10 & 31])


def stream_frame(power_on):
    return power_on - boot_logo.FIRST_DISPLAY_FRAME + PREROLL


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
    """[(half, source x, destination x, width)] for the screen columns x0..x1-1 of a row that shows BG1
    from column h: column c of BG1 is in its left half (0, c < 256) or its right (1)."""
    pieces, x = [], x0
    while x < x1:
        c = (h + x) % BG_WIDTH
        width = min(x1 - x, video.WIDTH - c % video.WIDTH)
        pieces.append((0 if c < video.WIDTH else 1, c % video.WIDTH, x, width))
        x += width
    return pieces


SLID_PAGE = 1                           # BG1's slid rows: the left halves from row 0, the right after them
COPY_ROWS = 3                           # rows of page 3 the VDP copies to page 2 a frame before the slide


def slid_row(rows, y, half):
    """The VDP row (y = 256 x page + row) of half `half` of BG1's slid row for screen row y + TOP."""
    return video.PAGE_ROWS * SLID_PAGE + half * len(rows) + rows.index(y + TOP)


def slide_copies(encoder, page, hofs, rows, target):
    # target: the frame's entries (the classes its source indices belong to), not its colours: a
    # frame that only changes colours needs the palette, not the rows.
    """The slid rows of one frame on `page`: screen row y (MSX row y - TOP) shows BG1 row y + 1 from
    column hofs[y], which page SLID_PAGE holds (slid_row: its halves, columns 0-255 and 256-511). Consecutive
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
        for half, sx, dx, width in pieces:
            copies.append((sx, slid_row(rows, first, half), dx, page * video.PAGE_ROWS + first, width,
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
    """Queue the logo's pages for stream frame `start` (its first frame); returns the function that
    encodes its frames (which returns how many). Its first half shows on page 0 and its second on
    page 3, its slide made in turns in pages 3 and 2; page 1 holds the slid rows."""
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
    base = entry_picture(indices[LOGO_SPLIT], second, full[reference])
    encoder.keyframe(3, base, start + LOGO_SPLIT, start)
    bg_index, _ = layers[id(states[LOGO_SPLIT]['vram'])]
    rows = slide_rows(states)
    bg = np.array([bg_index[(y + 1) & 511, half * 256:half * 256 + 256] for half in (0, 1) for y in rows])
    encoder.load(SLID_PAGE, 0, entry_picture(bg, {**{i: second.get(i) for i in np.unique(bg)}, **second},
                                             full[reference]), start, start + LOGO_SPLIT)
    return lambda: encode_logo(encoder, start, states, indices, targets, rows, second, full, reference, fade)


def encode_logo(encoder, start, states, indices, targets, rows, second, full, reference, fade):
    """Encode the logo's frames (after build_logo queued its pages). The slide is double-buffered
    (2026-11-25, the user's wish: rows copied while they showed made the lettering flicker): a later
    frame's picture is made in the page not shown (3 or 2) and shown at its frame with its colours. A
    picture that takes longer than a frame to make leaves the next frames out, so that the stream keeps
    the source's time (the slide shows fewer steps)."""
    last_slide = max(k for k, s in enumerate(states) if s['hofs'] and k >= LOGO_SPLIT)
    slide_entries = entry_picture(np.arange(256)[None, :], second, full[reference])[0]

    def made(k, page):
        if not states[k]['hofs']:
            return [], ()
        return slide_copies(encoder, page, states[k]['hofs'], rows, slide_entries[indices[k]])

    # the first half (page 0): the VDP copies page 3 to page 2 as page 3's rows load (the slide is made in
    # turns in both), COPY_ROWS rows a frame after the frame's own operations (8 rows a frame kept the VDP
    # busy past its frames and the logo fell 30 frames behind); the split (page 3)
    copied = 0
    for k in range(LOGO_SPLIT - 1):
        encoder.frame(start + k, targets[k])
        loaded = min([item[3] for item in encoder.queue if item[2] == 3], default=video.HEIGHT)   # page 3's rows so far
        if copied < loaded:
            n = min(COPY_ROWS, loaded - copied)
            encoder.frames[-1].append(encoder.copy(0, 3 * video.PAGE_ROWS + copied, 0, 2 * video.PAGE_ROWS + copied,
                                                   video.WIDTH, n))
            encoder.stats.copy_bytes += video.WIDTH // 2 * n
            copied += n
    if copied < video.HEIGHT:
        raise ValueError(f'Page 2 is not ready for the slide ({copied} rows)')
    # the split's picture made in page 3 before it shows (page 0 keeps the frame before for a frame), as
    # the slide's: its writes ran past the frame on the shown page
    encoder.frame(start + LOGO_SPLIT - 1, targets[LOGO_SPLIT], into=3, show_at=start + LOGO_SPLIT)
    shown, hidden, slot, step = 3, 2, LOGO_SPLIT, 1
    k = LOGO_SPLIT
    while True:
        nxt = min(k + step, len(states) - 1)
        copies, locked = made(nxt, hidden)
        cost = encoder.frame(start + slot, targets[nxt], copies, locked=locked, block_rows=1, into=hidden,
                             show_at=start + nxt)
        shown, hidden = hidden, shown
        slot = k = nxt
        step = max(1, int(np.ceil(cost - 0.05)))
        if k > last_slide and shown == 3:
            break                                       # held, on page 3 (pages 1 and 2 take the title)
    for k in range(k, len(states)):
        locked = range(video.HEIGHT) if k >= fade else ()   # the closing fade: palette writes only
        encoder.frame(start + k, targets[k], locked=locked)
    return len(states)


def phase(encoder, page, indices, colors, frames, keep=16, merge=False, flip=None, load_from=0):
    """A stage on one page whose picture is fixed source indices (rows x WIDTH) and whose colours change:
    colors[k] (codes by index) at stream frames frames[k]. Its classes get entries (classes()); the
    picture is queued for `page` from load_from to show from `flip` (default frames[0]). Returns the
    function that encodes its frames."""
    entry_of = classes(np.asarray(indices)[None], colors, keep=keep, merge=merge)
    picture = entry_picture(indices, entry_of, np.asarray(colors)[-1])
    encoder.keyframe(page, picture, frames[0] if flip is None else flip, load_from)

    def encode():
        for k, n in enumerate(frames):
            encoder.frame(n, np.asarray(colors[k])[indices])
    return encode


def copyright_colors(source, rom, first, last):
    """The copyright's picture (source indices, MSX rows) and its colours (codes) per power-on frame."""
    route = json.loads((source / 'route/route.json').read_text())
    program = gg_boot.copyright_program(route['boot'])
    tileset, tilemap = title_source.decoded(source, gg_boot.COPYRIGHT_GFX)
    index = np.array(title_source.indices(tileset, tilemap, gg_boot.COPYRIGHT_ROW))[TOP:TOP + video.HEIGHT]
    words = gg_boot.background_colors(source, rom, gg_boot.COPYRIGHT_GFX)
    fades, report = gg_boot.copyright_frames(program, words, first, last)
    colors = [np.array([to_codes(bgr(int(c))) for c in fades[f]]) for f in range(first, last + 1)]
    return index, colors, report


def title_colors(source, rom):
    """The title's pictures before and after the lettering (indices: snow 0-15, lettering 16 + j), its
    colours (codes, 32 by index) per frame from TITLE_FRAME, and the first frame with the lettering."""
    snow_steps, logo_steps = title_source.source_steps(rom)
    snow = np.array(title_source.indices(*title_source.decoded(source, title_source.SNOW_GFX),
                                         title_source.SNOW_ROW))[TOP:TOP + video.HEIGHT]
    logo = np.array(title_source.indices(*title_source.decoded(source, title_source.LOGO_GFX),
                                         title_source.LOGO_ROW))[TOP:TOP + video.HEIGHT]
    states = gg_boot.title_states(snow_steps, logo_steps)
    colors = []
    for snow_step, logo_step, brightness, _ in states:
        table = np.zeros(32, dtype=np.int64)
        table[:16] = [to_codes(bgr(c), brightness, TITLE_THREE) for c in snow_steps[snow_step]]
        table[16:] = [to_codes(bgr(c), brightness, TITLE_THREE) for c in logo_steps[logo_step]]
        colors.append(table)
    shown = next(k for k, s in enumerate(states) if s[3])
    return snow, np.where(logo > 0, 16 + logo, snow), colors, shown


def build_title(encoder, source, rom, music, logo_end):
    """Queue the copyright and the title after the logo (which ends before stream frame logo_end);
    returns the function that encodes their frames and the report."""
    first = logo_end - PREROLL + boot_logo.FIRST_DISPLAY_FRAME
    index, colors, report = copyright_colors(source, rom, first, boot_logo.TITLE_FRAME - 1)
    frames = [stream_frame(f) for f in range(first, boot_logo.TITLE_FRAME)]
    # Page 0, free once the logo's second half shows.
    copyright = phase(encoder, 0, index, colors, frames, load_from=stream_frame(boot_logo.FIRST_DISPLAY_FRAME + LOGO_SPLIT + 1))
    before, after, title, shown = title_colors(source, rom)
    title_frame = stream_frame(boot_logo.TITLE_FRAME)
    # A press from the frame after the held title shows to its closing fade goes on to the fade (front.c), as
    # the source does: nothing changes in between, so the stream can skip it.
    fade = gg_boot.FADE_OUT_AT
    held = fade - 1
    while held > shown and np.array_equal(title[held - 1], title[fade - 1]):
        held -= 1
    ready = held + 1            # the held title's colours are written on its first frame
    title_frames = [title_frame + k for k in range(len(title))]
    extra = {}
    if music is not None:
        song = music['bgm'][str(title_source.TITLE_MUSIC)]
        extra[title_frame + TITLE_MUSIC_AT] = [video.music(song)]
        extra[title_frames[-1] + 1] = [video.music_fade(0, TITLE_MUSIC_FADE, True)]
    # Pages 1 and 2 (free once the logo's slide is over): the snow alone, then with the lettering.
    slide_over = stream_frame(boot_logo.FIRST_DISPLAY_FRAME + 182)
    entry_a = classes(before[None], title[:shown])
    entry_b = classes(after[None], title[shown:gg_boot.FADE_OUT_AT])        # 16 until the closing fade
    encoder.keyframe(1, entry_picture(before, entry_a, title[shown - 1]), title_frame, slide_over)
    encoder.keyframe(2, entry_picture(after, entry_b, title[-200]), title_frame + shown, slide_over)

    def encode():
        copyright()
        for k, n in enumerate(title_frames):
            locked = range(video.HEIGHT) if k >= gg_boot.FADE_OUT_AT else ()    # the closing fade: palette only
            encoder.frame(n, title[k][after if k >= shown else before], extra=extra.get(n, ()), locked=locked)
        for n in sorted(extra):
            if n >= len(encoder.frames):
                encoder.frame(n, encoder.shown_picture(), extra=extra[n])
    return encode, dict(copyright=report, title=dict(first=boot_logo.TITLE_FRAME, frames=len(title), lettering=shown,
                                                     ready=title_frame + ready, fade=title_frame + fade))


def build(source, output, music=None):
    """The front stream: write front.bin and front.json; returns (bytes, report). music: msx_music's
    report (the title's song), or None. Replays the packed stream (msx_video.replay) and checks
    every frame against the intended picture (the pixels the encoder counted lossy may differ)."""
    rom = (source / 'original.smc').read_bytes()
    encoder = video.Encoder()
    states = boot_logo.display(boot_logo.run(rom))
    logo = build_logo(encoder, rom, PREROLL)
    title, later = build_title(encoder, source, rom, music, PREROLL + len(states))
    logo_frames = logo()
    title()
    press = later['title']
    if any(encoder.frames[press['ready']:press['fade']]):
        busy = {k: [op[0] for op in encoder.frames[k]] for k in range(press['ready'], press['fade']) if encoder.frames[k]}
        raise ValueError(f'The title changes between its ready frame {press["ready"]} and its fade {press["fade"]}: '
                         f'a press cannot skip that ({busy})')
    marks = {press['fade']: None}
    data = video.pack(encoder.frames, marks)
    press.update(fade_bank=marks[press['fade']] // video.BANK, fade_address=marks[press['fade']] % video.BANK)
    shown = video.replay(data, len(encoder.frames))
    differ = [int((s != t).sum()) for s, t in zip(shown, encoder.targets)]
    st = encoder.stats
    if len(shown) != len(encoder.frames) or sum(differ) > st.lossy_pixels:
        raise ValueError(f'The front stream does not replay its pictures ({sum(differ)} pixels differ, '
                         f'{st.lossy_pixels} lossy)')
    report = dict(format='kamaitachi-msx-front', version=1, bytes=len(data), frames=len(encoder.frames),
                  preroll=PREROLL, logo_frames=logo_frames, write_bytes=st.write_bytes, copy_bytes=st.copy_bytes,
                  load_bytes=st.load_bytes, palette_writes=st.palette_writes, lossy_pixels=st.lossy_pixels,
                  max_frame_write=st.max_frame_write, max_frame_copy=st.max_frame_copy,
                  overruns=[k for k, f in enumerate(st.per_frame) if f['cost'] > 1.1], **later)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'front.bin').write_bytes(data)
    (output / 'front.json').write_text(json.dumps(report, indent=2) + '\n')
    return data, report
