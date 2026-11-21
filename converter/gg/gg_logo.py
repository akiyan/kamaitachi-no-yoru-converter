#!/usr/bin/env python3
"""Convert the SFC power-on logo to a Game Gear VDP stream.

converter/common/boot_logo.py runs the ROM's logo engine and gives the state of
every displayed frame. The Game Gear shows a 160x144 window of the 256x224
picture at the same size: the mark, the lettering and "PRESENTS". The bars at
the top and bottom of the source do not fit with them and are left out.

- Before the source rewrites its tile map (the mark being drawn), each frame
  is the composed picture (BG1 and the sprites of the yellow stroke) in Game
  Gear colors; every color of these frames fits one palette.
- After it, the picture's 20 colors are split over the two palettes, the
  palette follows the source's colors and brightness every frame, and the
  lettering slides in with a per-line horizontal scroll like the source's HDMA.
  The Game Gear plane wraps at 256 pixels, so letters that the source keeps
  off-screen are removed from the tiles while they would wrap into view.

gg_video.Encoder turns the frames into VRAM, CRAM and scroll writes that fit
in each VBlank. See docs/gg.md.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import boot_logo  # noqa: E402
import gg_video as video  # noqa: E402

# The window's top-left pixel on the source screen. Every visible pixel of the
# mark, the lettering and "PRESENTS" is inside it (checked in convert()).
CROP_X, CROP_Y = 48, 47
PALETTE_SLOTS = 15          # per palette; entry 0 of both is the background


def window_lines():
    """Source screen line of each window line."""
    return CROP_Y + np.arange(video.HEIGHT)


def split_palettes(cells, slots=PALETTE_SLOTS):
    """Two index sets so that every cell's index set fits one of them (pivot search)."""
    import itertools
    indices = sorted(set().union(*cells)) if cells else []
    for size in range(0, 6):
        for pivot in itertools.combinations(indices, size):
            chosen = set(pivot)
            first = set().union(*[c for c in cells if c & chosen]) if chosen else set()
            second = set().union(*[c for c in cells if not c & chosen])
            if len(first) <= slots and len(second) <= slots:
                return sorted(first), sorted(second)
    raise ValueError('The logo colors do not fit two Game Gear palettes')


def cell_sets(cells):
    """The distinct non-zero value sets of (..., 64) cells."""
    return {frozenset(np.unique(c).tolist()) - {0} for c in cells.reshape(-1, 64)} - {frozenset()}


def mark_colors(rgb):
    """CRAM words of the mark frames, with the rarest colors merged into their nearest
    color until the cells fit two palettes. Returns (words, {merged word: kept word}).

    The mark's yellow stroke and blue body have 23 Game Gear colors in all, and
    cells where they meet need both in one palette. The merged colors are
    transitional shades one level away from a kept one, shown in a few frames."""
    words = video.color_word(rgb)
    merges = {}
    while True:
        cells = words.reshape(len(words), video.HEIGHT // 8, 8, video.WIDTH // 8, 8).transpose(0, 1, 3, 2, 4)
        try:
            split_palettes(cell_sets(cells.reshape(-1, 64)))
            return words, merges
        except ValueError:
            pass
        used, counts = np.unique(words, return_counts=True)
        rare = min((c, w) for w, c in zip(used.tolist(), counts.tolist()) if w)[1]
        shown = video.word_rgb(used)
        distance = ((shown - video.word_rgb(rare)) ** 2).sum(axis=1)
        distance[(used == rare) | (used == 0)] = 1 << 30
        kept = int(used[distance.argmin()])
        merges = {w: (kept if k == rare else k) for w, k in merges.items()}
        merges[rare] = kept
        words = np.where(words == rare, kept, words)


def mark_frames(frames, split):
    """Mark phase: the composed window of each frame as 4-bit RGB (frames, 144, 160, 3)."""
    layers, out = {}, []
    for f in frames[:split]:
        key = id(f['vram'])
        if key not in layers:
            layers[key] = boot_logo.bg1_layers(f['vram'])
        picture, _ = boot_logo.compose(f, layers[key])
        rgb = video.quantize(boot_logo.colors(f['cgram'])[picture], f['brightness'])
        out.append(rgb[CROP_Y:CROP_Y + video.HEIGHT, CROP_X:CROP_X + video.WIDTH])
    return np.array(out)


def picture_rings(frames, split):
    """Picture phase: per frame and window line, a 256-pixel ring of CGRAM indices (-1: not shown)
    and the horizontal scroll that shows it.

    The composed screen line (BG1 with the source's line scroll, and the sprites
    that uncover "PRESENTS") goes into the ring at the source's scroll offset,
    so the lettering stays at fixed ring positions while it slides."""
    lines = window_lines()
    x = np.arange(video.WINDOW_X, video.WINDOW_X + video.WIDTH)
    layers = boot_logo.bg1_layers(frames[-1]['vram'])
    rings, scrolls = [], []
    for f in frames[split:]:
        if f['vram'] is not frames[-1]['vram']:
            raise ValueError('The logo picture changes its tiles after the switch')
        picture, _ = boot_logo.compose(f, layers)
        hofs = np.array(f['hofs'])[lines] if f['hofs'] else np.zeros(video.HEIGHT, dtype=np.int64)
        ring = np.full((video.HEIGHT, 256), -1, dtype=np.int64)
        ring[np.arange(video.HEIGHT)[:, None], (x[None, :] + hofs[:, None]) & 255] = \
            picture[lines][:, CROP_X:CROP_X + video.WIDTH]
        rings.append(ring)
        scrolls.append(tuple(int(v) for v in (-hofs) & 255))
    return rings, scrolls


def convert(rom):
    raw = boot_logo.run(rom)
    frames = boot_logo.display(raw)
    final = frames[-1]['vram']
    split = next(i for i, f in enumerate(frames) if f['vram'] is final)

    # The bars are the rows whose pixels reach past the window's sides; every
    # other visible pixel must be inside the window.
    picture, _ = boot_logo.compose(frames[-1])
    rgb = boot_logo.colors(frames[-1]['cgram'])[picture]
    shown = (rgb != rgb[0, 0]).any(axis=2)
    outside = np.ones(256, dtype=bool)
    outside[CROP_X:CROP_X + video.WIDTH] = False
    content = shown.any(axis=1) & ~(shown & outside).any(axis=1)
    rows = np.nonzero(content)[0]
    if rows.min() < CROP_Y or rows.max() >= CROP_Y + video.HEIGHT:
        raise ValueError('The logo does not fit the Game Gear window')

    # Mark phase: the colors that occur, over two palettes with black in both.
    words, merges = mark_colors(mark_frames(frames, split))
    cells = words.reshape(split, video.HEIGHT // 8, 8, video.WIDTH // 8, 8).transpose(0, 1, 3, 2, 4)
    cells = cells.reshape(split, video.HEIGHT // 8, video.WIDTH // 8, 64)
    mark_first, mark_second = split_palettes(cell_sets(cells))
    mark_groups = [[0] + mark_first, [0] + mark_second]
    mark_cram = [c for g in mark_groups for c in g + [0] * (16 - len(g))]
    lut = np.full((2, 1 << 12), -1, dtype=np.int64)
    for p, group in enumerate(mark_groups):
        lut[p, group] = np.arange(len(group))

    out = []
    ring_previous = np.zeros((video.HEIGHT, 256), dtype=np.int64)
    palette_previous = np.zeros((video.HEIGHT // 8, 32), dtype=np.int64)
    for frame_cells in cells:
        palette = (lut[0][frame_cells] < 0).any(axis=-1).astype(np.int64)
        mapped = np.take_along_axis(lut[palette], frame_cells, axis=-1)
        if (mapped < 0).any():
            raise ValueError('A logo mark cell mixes the two palettes')
        mapped = mapped.reshape(video.HEIGHT // 8, video.WIDTH // 8, 8, 8).transpose(0, 2, 1, 3)
        ring = ring_previous.copy()
        ring[:, video.WINDOW_X:video.WINDOW_X + video.WIDTH] = mapped.reshape(video.HEIGHT, video.WIDTH)
        cell_palette = palette_previous.copy()
        cell_palette[:, video.WINDOW_X // 8:(video.WINDOW_X + video.WIDTH) // 8] = palette
        out.append(dict(ring=ring, palette=cell_palette, cram=mark_cram, scroll=0))
        ring_previous, palette_previous = ring, cell_palette

    # Picture phase: indices over two palettes with the background (index 0) in both.
    rings, scrolls = picture_rings(frames, split)
    filled, previous = [], np.zeros((video.HEIGHT, 256), dtype=np.int64)
    for ring in rings:
        ring = np.where(ring >= 0, ring, previous)
        filled.append(ring)
        previous = ring
    cells = set()
    for ring in filled:
        for row in range(video.HEIGHT // 8):
            for column in range(32):
                used = frozenset(np.unique(ring[row * 8:row * 8 + 8, column * 8:column * 8 + 8]).tolist()) - {0}
                if used:
                    cells.add(used)
    first, second = split_palettes(cells)
    groups = [[0] + first, [0] + second]
    lut = np.full((2, 256), -1, dtype=np.int64)
    for p, group in enumerate(groups):
        lut[p, group] = np.arange(len(group))
    for ring, scroll, f in zip(filled, scrolls, frames[split:]):
        cells_of = ring.reshape(video.HEIGHT // 8, 8, 32, 8).transpose(0, 2, 1, 3).reshape(video.HEIGHT // 8, 32, 64)
        palette = (lut[0][cells_of] < 0).any(axis=-1).astype(np.int64)
        mapped = np.take_along_axis(lut[palette], cells_of, axis=-1)
        if (mapped < 0).any():
            raise ValueError('A logo cell mixes the two palettes')
        mapped = mapped.reshape(video.HEIGHT // 8, 32, 8, 8).transpose(0, 2, 1, 3).reshape(video.HEIGHT, 256)
        colors = video.color_word(video.quantize(boot_logo.colors(f['cgram']), f['brightness']))
        cram = [int(colors[v]) for v in groups[0]] + [0] * (16 - len(groups[0]))
        cram += [int(colors[v]) for v in groups[1]] + [0] * (16 - len(groups[1]))
        out.append(dict(ring=mapped, palette=palette, cram=cram, scroll=scroll))

    video_frames = []
    for f in out:
        tiles = video.ring_tiles(f['ring'])
        cells = {}
        for row in range(video.HEIGHT // 8):
            for column in range(32):
                tile = tiles[row, column].tobytes()
                palette = int(f['palette'][row, column]) if tile != video.BLANK else 0
                cells[(row + video.ROWS.start, column)] = (tile, palette)
        video_frames.append(video.Frame(cells, f['cram'], f['scroll']))
    return dict(frames=video_frames, split=split, first_frame=frames[0]['frame'],
                hold=boot_logo.hold_frames(rom), fade_start=boot_logo.fade_out_start(frames),
                mark_palettes=[len(mark_first), len(mark_second)], mark_merges=merges, picture_palettes=[first, second])


def expected(rom, merges=None):
    """The source logo as the Game Gear shows it: (frames, 144, 160, 3) of 8-bit RGB.

    Each window pixel is the source pixel in Game Gear colors (brightness applied),
    with the mark-phase colors merged as given (convert()'s mark_merges)."""
    frames = boot_logo.display(boot_logo.run(rom))
    split = next(i for i, f in enumerate(frames) if f['vram'] is frames[-1]['vram'])
    layers, out = {}, []
    for i, f in enumerate(frames):
        key = id(f['vram'])
        if key not in layers:
            layers[key] = boot_logo.bg1_layers(f['vram'])
        picture, _ = boot_logo.compose(f, layers[key])
        rgb = video.quantize(boot_logo.colors(f['cgram'])[picture], f['brightness'])
        window = video.color_word(rgb[CROP_Y:CROP_Y + video.HEIGHT, CROP_X:CROP_X + video.WIDTH])
        if i < split:
            for merged, kept in (merges or {}).items():
                window = np.where(window == merged, kept, window)
        out.append(video.word_rgb(window))
    return np.array(out, dtype=np.uint8)


def check(commands, wanted):
    """Every frame of the stream, replayed on a VDP model, equals the expected picture."""
    for i, (state, picture) in enumerate(zip(video.replay(commands), wanted)):
        vram, cram, scroll = state
        words = np.frombuffer(cram, dtype='<u2').astype(np.int64)
        shown = video.word_rgb(words[video.render(vram, cram, scroll)])
        if not np.array_equal(shown, picture):
            bad = np.argwhere((shown != picture).any(axis=2))
            raise ValueError(f'Logo frame {i} differs from the source at {len(bad)} pixels, first {bad[0].tolist()}')
    return len(wanted)


def build(source, output):
    rom = (source / 'original.smc').read_bytes()
    logo = convert(rom)
    commands, costs = video.Encoder().encode(logo['frames'])
    check(commands, expected(rom, logo['mark_merges']))
    stream, offsets = video.serialize(commands)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'logo.stream').write_bytes(stream)
    uploads = [sum(len(c[1]) // 32 for c in cmds if not isinstance(c[0], str) and c[0] >> 14 == 1
                   and (c[0] & 0x3FFF) < video.NAME_TABLE) for cmds in commands]
    report = dict(format='kamaitachi-gg-logo', version=1, frames=len(commands), first_frame=logo['first_frame'],
                  split=logo['split'], hold=logo['hold'], fade_start=logo['fade_start'], crop=[CROP_X, CROP_Y],
                  stream_bytes=len(stream), max_vblank_cycles=max(costs), budget=video.VBLANK_BUDGET,
                  tile_uploads=sum(uploads), max_tile_uploads=max(uploads), mark_palettes=logo['mark_palettes'],
                  picture_palettes=logo['picture_palettes'],
                  mark_merges={f'{k:03X}': f'{v:03X}' for k, v in logo['mark_merges'].items()})
    (output / 'logo.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory with original.smc')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))
