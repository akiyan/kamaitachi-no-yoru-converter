#!/usr/bin/env python3
"""The copyright picture and the title after the power-on logo, for the Game Gear.

Both come from the same source data as the Mega Drive version
(docs/boot-sequence.md, docs/sfc-title-sequence.md) and are shown on the
source's power-on frames. The Game Gear screen is smaller, so each picture is
reduced (docs/gg.md):

- Copyright (background $7D from the power-on launcher): 3/4 size around the
  text. The source fades it with its palette fade ($01:D2D8 / $D2EC), which
  fade_color() reproduces per channel.
- Title (gfx $00 snow and blood, $67 lettering): the whole picture at 160x144.
  The source changes only palettes and turns the lettering layer on with the
  second spray. The Game Gear has one layer, so each pixel gets a role that
  shows the snow under the letter until the letters appear and the letter's
  color after. Roles that look alike over the whole sequence are merged until
  every 8x8 cell fits one of the two 16-color palettes.

frames() gives gg_video.Frame objects for every power-on frame after the logo,
up to the black after the title.
"""
import json
from pathlib import Path
import random
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
import boot_logo  # noqa: E402
import title_source  # noqa: E402
import gg_video as video  # noqa: E402

# Power-on launcher (route['boot']) and copyright picture.
BGTRANS, BGTRANS_PARAM, SNDCMD01, SYNCWAIT = 0x1027, 0x1028, 0x104E, 0x1000
COPYRIGHT_GFX = 0x7D
COPYRIGHT_ROW = 1
COPYRIGHT_SCALE = 0.75
# Measured on the source (MesenCE palette timeline, power-on frames): the first
# fade-in step shows 16 frames after the launcher's first command (loading the
# picture takes 12), the first fade-out step 5 frames after the hold.
FADE_IN_LATENCY = 16
FADE_OUT_LATENCY = 5
# Accumulator starts fitted to every frame of the copyright's fades (the fade-in a
# little below the largest channel, the fade-out one level in); check them again
# against other backgrounds' fades.
FADE_IN_TRIM = 32
FADE_OUT_START = 1 << 10

# Title, in frames after the first lit frame B (= boot_logo.TITLE_FRAME).
BRIGHTNESS_FRAMES = 4             # brightness 1-15 every 4 frames from B, and down again
SPRAY_1, SPRAY_2 = 120, 122       # the lettering layer turns on with the second spray
BLEND_AT, BLEND_FRAMES = 142, 3   # 31 blend steps
FADE_OUT_AT = 1255                # first darker frame after the hold
ROLE_WEIGHT_CAP = 120             # frames that a long state counts for when merging roles
SWITCH_ROWS = 2                   # name table rows changed per black frame between two pictures
PALETTE_SLOTS = 16

# Nearest 4-bit level, except 5-bit 18 -> 9 and 16 -> 7: the title's snow is
# 20/19/18/17/16 and the lettering's outline 17/16, which the nearest levels
# (10/9/8/8/8) would make the same color as the most common snow (18).
TITLE_LEVELS = video.levels()
TITLE_LEVELS[18], TITLE_LEVELS[16] = 9, 7


def fade_delta(selector):
    """Accumulator step per frame ($01:8030 table)."""
    return 32768 // (1 + 6 * (127 - selector))


def fade_color(color, acc):
    """$01:D306: subtract the accumulator's whole levels from every channel. The
    fraction lowers red one level earlier from 2/8 and green from 5/8."""
    whole, eighths = acc >> 10, (acc >> 7) & 7
    red = max((color & 31) - whole - (eighths >= 2), 0)
    green = max((color >> 5 & 31) - whole - (eighths >= 5), 0)
    blue = max((color >> 10 & 31) - whole, 0)
    return blue << 10 | green << 5 | red


def fade_in_steps(maximum, selector):
    """Accumulators of the fade-in frames, from the palette's largest channel down. The
    source shows the full colors once fewer than two steps remain (fitted to the copyright)."""
    delta, acc, steps = fade_delta(selector), (maximum << 10) - FADE_IN_TRIM, []
    while True:
        acc -= delta
        if acc < 2 * delta:
            return steps + [0]
        steps.append(acc)


def fade_out_steps(maximum, selector):
    delta, acc, steps = fade_delta(selector), FADE_OUT_START, []
    while acc >> 10 < maximum:
        acc += delta
        steps.append(acc)
    return steps


def background_colors(source, rom, gfx):
    """Palette row of a decoded background: 16 BGR15 words (index 0 unused)."""
    manifest = json.loads((source / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    resource = next(r for r in manifest['resources'] if r['gfx_id'] == gfx)
    offset = int(resource['palette_pointer']['file_offset'].replace('$', ''), 16)
    count = resource['palette']['color_count']
    data = rom[offset + 1:offset + 1 + 2 * count]
    return [0] + [int.from_bytes(data[i:i + 2], 'little') & 0x7FFF for i in range(0, 2 * count, 2)]


def box_weights(source_size, size, scale, start):
    """Box-filter weights (size x source_size): output pixel d covers [start + d/scale, start + (d+1)/scale)."""
    weights = np.zeros((size, source_size))
    for d in range(size):
        a, b = start + d / scale, start + (d + 1) / scale
        for s in range(int(np.floor(a)), int(np.ceil(b))):
            if 0 <= s < source_size:
                weights[d, s] = max(0.0, min(b, s + 1) - max(a, s))
    return weights


def coverage(image, values, wy, wx):
    """Area of each value under every output pixel: (len(values), H, W)."""
    return np.stack([wy @ (image == v).astype(float) @ wx.T for v in values])


def nearest_to_average(image, rgb, candidates, wy, wx, mask=None):
    """For every output pixel, the candidate index whose color is nearest to the area average of `image`
    (restricted to the source pixels in `mask`)."""
    keep = np.ones(image.shape, dtype=bool) if mask is None else mask
    weights = [wy @ ((image == v) & keep).astype(float) @ wx.T for v in candidates]
    total = sum(weights)
    average = sum(w[..., None] * rgb[v] for w, v in zip(weights, candidates)) / np.maximum(total, 1e-9)[..., None]
    distance = np.stack([((average - rgb[v]) ** 2).sum(axis=-1) for v in candidates])
    return np.array(candidates)[distance.argmin(axis=0)], total


def rgb8(colors):
    words = np.asarray(colors, dtype=np.int64)
    return video.sfc_8bit(np.stack([words & 31, words >> 5 & 31, words >> 10 & 31], axis=-1)).astype(float)


def bgr(color):
    return np.array([color & 31, color >> 5 & 31, color >> 10 & 31])


# Copyright -----------------------------------------------------------------------
def copyright_program(boot):
    """BGTRANS / SNDCMD01 / BGTRANS_PARAM / SYNCWAIT of the launcher up to the title."""
    program = {}
    for event in boot['events']:
        args = [a['value'] for a in event.get('arguments', [])]
        token = event.get('token')
        if token == BGTRANS:
            program.update(fade_in=args[0], gfx=args[1])
        elif token == SNDCMD01 and 'fade_in' in program and 'hold' not in program:
            program['hold'] = args[0]
        elif token == BGTRANS_PARAM:
            program['fade_out'] = args[0]
    if program.get('gfx') != COPYRIGHT_GFX or {'fade_in', 'hold', 'fade_out'} - program.keys():
        raise ValueError('Unexpected power-on launcher')
    return program


def copyright_screen(source, rom):
    """The picture as palette indices (144, 160) and its 16 colors."""
    tileset, tilemap = title_source.decoded(source, COPYRIGHT_GFX)
    index = np.array(title_source.indices(tileset, tilemap, COPYRIGHT_ROW))
    colors = background_colors(source, rom, COPYRIGHT_GFX)
    ys, xs = np.nonzero(index)
    cx, cy = (xs.min() + xs.max() + 1) / 2, (ys.min() + ys.max() + 1) / 2
    scale = COPYRIGHT_SCALE
    if (xs.max() + 1 - xs.min()) * scale > video.WIDTH or (ys.max() + 1 - ys.min()) * scale > video.HEIGHT:
        raise ValueError('The copyright does not fit the Game Gear screen')
    wx = box_weights(title_source.WIDTH, video.WIDTH, scale, cx - video.WIDTH / 2 / scale)
    wy = box_weights(title_source.HEIGHT, video.HEIGHT, scale, cy - video.HEIGHT / 2 / scale)
    used = sorted(set(np.unique(index).tolist()))
    picture, _ = nearest_to_average(index, rgb8(colors), used, wy, wx)
    return picture, colors


def copyright_frames(program, colors, first, last):
    """CRAM color of every source index (BGR15, faded) per power-on frame in [first, last]."""
    maximum = max(int(c) >> shift & 31 for c in colors for shift in (0, 5, 10))
    start = boot_logo.LAUNCHER_FRAME + FADE_IN_LATENCY
    fade_in = fade_in_steps(maximum, program['fade_in'])
    fade_out = fade_out_steps(maximum, program['fade_out'])
    out_start = start + len(fade_in) - 1 + program['hold'] + FADE_OUT_LATENCY
    black = [0] * len(colors)
    result = {}
    for frame in range(first, last + 1):
        if frame < start:
            result[frame] = black
        elif frame < start + len(fade_in):
            acc = fade_in[frame - start]
            result[frame] = [fade_color(c, acc) for c in colors]
        elif frame < out_start:
            result[frame] = list(colors)
        elif frame < out_start + len(fade_out):
            result[frame] = [fade_color(c, fade_out[frame - out_start]) for c in colors]
        else:
            result[frame] = black
    return result, dict(fade_in=start, fade_in_frames=len(fade_in), fade_out=out_start,
                        fade_out_frames=len(fade_out), black=out_start + len(fade_out))


# Title -----------------------------------------------------------------------------
def title_states(snow_steps, logo_steps):
    """Per frame after B: (snow step, lettering step, brightness, lettering shown)."""
    states, snow, logo, shown = [], 0, 0, False
    for f in range(FADE_OUT_AT + 14 * BRIGHTNESS_FRAMES + 1):
        brightness = min(f // BRIGHTNESS_FRAMES + 1, 15)
        if f >= FADE_OUT_AT:
            brightness = max(15 - ((f - FADE_OUT_AT) // BRIGHTNESS_FRAMES + 1), 0)
        if f >= SPRAY_1:
            snow = 1
        if f >= SPRAY_2:
            snow, shown = 2, True
        if f >= BLEND_AT:
            logo = min((f - BLEND_AT) // BLEND_FRAMES + 1, len(logo_steps) - 1)
            snow = 2 + logo
        states.append((snow, logo, brightness, shown))
    return states


def title_pixels(source):
    """The title at 160x144: per pixel the lettering index (0: none) and the snow index under it."""
    snow = np.array(title_source.indices(*title_source.decoded(source, title_source.SNOW_GFX), title_source.SNOW_ROW))
    logo = np.array(title_source.indices(*title_source.decoded(source, title_source.LOGO_GFX), title_source.LOGO_ROW))
    wx = box_weights(title_source.WIDTH, video.WIDTH, video.WIDTH / title_source.WIDTH, 0)
    wy = box_weights(title_source.HEIGHT, video.HEIGHT, video.HEIGHT / title_source.HEIGHT, 0)
    return snow, logo, wx, wy


def title_screen(source, rom):
    """The title at 160x144 as two pictures of palette slots.

    Palette 0 holds the 15 snow colors as the source has them. Cells without
    lettering use it throughout. Cells with lettering show, until the lettering
    appears with the second spray, a copy of the snow cell that looks most like
    their own snow (no VRAM for them), and from then on their own pixels with
    palette 1: the lettering and the snow around it, with the colors that differ
    least after the second spray merged until they fit 16 entries."""
    snow_steps, logo_steps = title_source.source_steps(rom)
    snow, logo, wx, wy = title_pixels(source)
    area = wy.sum(axis=1)[:, None] * wx.sum(axis=1)[None, :]
    # Lettering where it covers at least half of the pixel; the index nearest to the average of
    # the lettering under the pixel in its final colors.
    letters = [v for v in range(1, 16) if (logo == v).any()]
    letter, letter_area = nearest_to_average(logo, rgb8(logo_steps[-1]), letters, wy, wx, mask=logo > 0)
    letter = np.where(letter_area >= area / 2, letter, 0)
    # Snow: the spray group (1-5, 6-10, 11-15) covering most of the pixel, then the level nearest to
    # the average of that group's pixels in the hidden gray.
    groups = coverage((snow - 1) // 5, range(3), wy, wx).argmax(axis=0)
    under = np.zeros_like(groups)
    for g in range(3):
        members = list(range(g * 5 + 1, g * 5 + 6))
        chosen, _ = nearest_to_average(snow, rgb8(snow_steps[0]), members, wy, wx, mask=(snow - 1) // 5 == g)
        under = np.where(groups == g, chosen, under)
    states = title_states(snow_steps, logo_steps)
    rows, columns = video.HEIGHT // 8, video.WIDTH // 8

    def cells_of(image):
        return image.reshape(rows, 8, columns, 8).transpose(0, 2, 1, 3).reshape(rows, columns, 64)

    lettered = cells_of(letter).any(axis=-1)

    def snow_color(index, state):
        return video.quantize(bgr(snow_steps[state[0]][index]), state[2], TITLE_LEVELS)

    def letter_color(index, state):
        return video.quantize(bgr(logo_steps[state[1]][index]), state[2], TITLE_LEVELS)

    # Before the lettering: lettered cells borrow the snow cell nearest in color over those frames.
    # The first spray lasts two frames; it counts as much as the hidden snow so that the borrowed
    # cell also has the spray's shape.
    early = sorted(set(s for s in states if not s[3]))
    weight = np.array([min(states.count(s), ROLE_WEIGHT_CAP) for s in early], dtype=float)
    weight[[k for k, s in enumerate(early) if s[0]]] = weight.max()
    shades = np.array([[video.gg_8bit(snow_color(i, s)) for s in early] for i in range(16)], dtype=float)
    snow_cells = cells_of(under)
    donors = [(r, c) for r in range(rows) for c in range(columns) if not lettered[r, c]]
    donor_shades = np.stack([shades[snow_cells[r, c]] for r, c in donors])      # (donors, 64, states, 3)
    before = under.copy()
    borrowed = {}
    for r in range(rows):
        for c in range(columns):
            if lettered[r, c]:
                own = shades[snow_cells[r, c]]
                difference = (((donor_shades - own[None]) ** 2).sum(axis=-1) @ weight).sum(axis=1)
                dr, dc = donors[int(difference.argmin())]
                before[r * 8:r * 8 + 8, c * 8:c * 8 + 8] = under[dr * 8:dr * 8 + 8, dc * 8:dc * 8 + 8]
                borrowed[(r, c)] = (dr, dc)

    # After: palette 1 for the lettered cells.
    late = sorted(set(s for s in states if s[3]))
    weight = np.array([min(states.count(s), ROLE_WEIGHT_CAP) for s in late], dtype=float)
    pixels = np.where(letter > 0, 100 + letter, under)
    inside = cells_of(pixels)[lettered]
    classes, counts = np.unique(inside, return_counts=True)

    def trajectory(cls):
        color = (lambda s: letter_color(cls - 100, s)) if cls >= 100 else (lambda s: snow_color(cls, s))
        return np.array([video.gg_8bit(color(s)) for s in late], dtype=float)

    kept, merges = merge_classes(list(classes.tolist()), counts.astype(float), [trajectory(c) for c in classes],
                                 weight, PALETTE_SLOTS)
    return dict(before=before, after=np.where(np.repeat(np.repeat(lettered, 8, 0), 8, 1), pixels, under),
                lettered=lettered, kept=kept, merges=merges, borrowed=borrowed, states=states,
                snow_color=snow_color, letter_color=letter_color)


def merge_classes(classes, counts, trajectories, weight, slots):
    """Merge the pair of classes whose colors differ least (weighted by frames and by the smaller pixel
    count) until `slots` remain; the class with more pixels keeps its colors. Returns (kept, {merged: kept})."""
    alive = list(range(len(classes)))
    traj = np.array(trajectories)
    count = np.array(counts, dtype=float)
    merges = {}
    while len(alive) > slots:
        a = np.array(alive)
        difference = ((traj[a][:, None] - traj[a][None, :]) ** 2).sum(axis=-1) @ weight
        cost = np.minimum(count[a][:, None], count[a][None, :]) * difference
        np.fill_diagonal(cost, np.inf)
        i, j = np.unravel_index(cost.argmin(), cost.shape)
        keep, gone = (a[i], a[j]) if count[a[i]] >= count[a[j]] else (a[j], a[i])
        count[keep] += count[gone]
        merges = {k: (classes[keep] if v == classes[gone] else v) for k, v in merges.items()}
        merges[classes[gone]] = classes[keep]
        alive.remove(gone)
    return [classes[k] for k in alive], merges


# Frames ----------------------------------------------------------------------------
def cells_from(slots, palette):
    """Name table cells from a (144, 160) picture of palette slots and a per-cell palette (18, 20)."""
    tiles = video.ring_tiles(slots)
    return {(row + video.ROWS.start, column + video.WINDOW_X // 8): (tiles[row, column].tobytes(), int(palette[row, column]))
            for row in range(video.HEIGHT // 8) for column in range(video.WIDTH // 8)}


_MIXED = {}


def mixed_cells(old, new, rows):
    """`new` in the first `rows` window rows, `old` below (one shared map per row count)."""
    key = (id(old), id(new), min(rows, video.HEIGHT // 8))
    if key not in _MIXED:
        _MIXED[key] = {k: (new if k[0] - video.ROWS.start < key[2] else old)[k] for k in new}
    return _MIXED[key]


def frames(source, rom, first):
    """Frames from power-on frame `first` (after the logo) to the black after the title,
    with a report of the choices made."""
    route = json.loads((source / 'route/route.json').read_text())
    program = copyright_program(route['boot'])
    title_frame = boot_logo.TITLE_FRAME
    rows, columns = video.HEIGHT // 8, video.WIDTH // 8

    copyright, copyright_colors = copyright_screen(source, rom)
    used = sorted(set(np.unique(copyright).tolist()))
    if len(used) > PALETTE_SLOTS:
        raise ValueError('The copyright needs more than one palette')
    slot = np.zeros(16, dtype=np.int64)
    slot[used] = np.arange(len(used))
    copyright_cells = cells_from(slot[copyright], np.zeros((rows, columns), dtype=np.int64))
    fades, copyright_report = copyright_frames(program, copyright_colors, first, title_frame - 1)

    title = title_screen(source, rom)
    kept = title['kept']
    position = {c: k for k, c in enumerate(kept)}
    merged = {c: title['merges'].get(c, c) for c in np.unique(title['after']).tolist()}
    after = np.vectorize(lambda v: position[merged[v]] if v in merged and merged[v] in position else v)(title['after'])
    lettered = np.repeat(np.repeat(title['lettered'], 8, 0), 8, 1)
    after = np.where(lettered, after, title['after'])
    before_cells = cells_from(title['before'], np.zeros((rows, columns), dtype=np.int64))
    after_cells = cells_from(after, title['lettered'].astype(np.int64))

    def title_cram(state):
        cram = [0] + [int(video.color_word(title['snow_color'](i, state))) for i in range(1, 16)]
        for c in kept:
            color = title['letter_color'](c - 100, state) if c >= 100 else title['snow_color'](c, state)
            cram.append(int(video.color_word(color)))
        return cram + [0] * (32 - len(cram))

    out = []
    states = title['states']
    for frame in range(first, title_frame + len(states)):
        if frame < copyright_report['black']:
            words = [int(video.color_word(video.quantize(bgr(fades[frame][v])))) for v in used]
            out.append(video.Frame(copyright_cells, words + [0] * (32 - len(words))))
        elif frame < title_frame:
            # Black: replace the copyright's name table rows with the title's, a few rows per frame
            # so that every frame's writes fit its VBlank.
            switched = (frame - copyright_report['black'] + 1) * SWITCH_ROWS
            out.append(video.Frame(mixed_cells(copyright_cells, before_cells, switched), [0] * 32))
        else:
            state = states[frame - title_frame]
            out.append(video.Frame(after_cells if state[3] else before_cells, title_cram(state)))
    palette1 = [[('lettering' if c >= 100 else 'snow'), int(c - 100 if c >= 100 else c)] for c in kept]
    report = dict(copyright=dict(copyright_report, indices=used, scale=COPYRIGHT_SCALE),
                  title=dict(first=title_frame, black=title_frame + len(states) - 1,
                             ready=title_frame + states.index(states[FADE_OUT_AT - 1]),
                             fade=title_frame + FADE_OUT_AT,
                             lettered_cells=int(title['lettered'].sum()), palette1=palette1,
                             palette1_merges={f'{"lettering" if k >= 100 else "snow"} {k % 100}':
                                              f'{"lettering" if v >= 100 else "snow"} {v % 100}'
                                              for k, v in title['merges'].items()}))
    return out, report


def picture(frame):
    """What a Frame shows in the window, as 8-bit RGB (144, 160, 3)."""
    image = np.zeros((video.HEIGHT, 256), dtype=np.int64)
    for (row, column), (tile, palette) in frame.cells.items():
        y = row * 8 - video.WINDOW_Y
        image[y:y + 8, column * 8:column * 8 + 8] = video.tile_pixels(tile) + 16 * palette
    if not isinstance(frame.scroll, int) or frame.scroll:
        raise ValueError('picture() expects frames without scroll')
    return video.word_rgb(np.array(frame.cram)[image[:, video.WINDOW_X:video.WINDOW_X + video.WIDTH]]).astype(np.uint8)


def expected(source, rom, logo_merges):
    """The pictures the Game Gear should show from the first logo frame on: the logo as the source
    shows it in Game Gear colors (gg_logo.expected), then the copyright and title frames."""
    import gg_logo
    logo = gg_logo.expected(rom, logo_merges)
    later, _ = frames(source, rom, boot_logo.FIRST_DISPLAY_FRAME + len(logo))
    return logo, later


def check(commands, logo, later):
    """The stream, replayed on a VDP model, shows every expected picture."""
    count = 0
    for i, (vram, cram, scroll) in enumerate(video.replay(commands)):
        words = np.frombuffer(cram, dtype='<u2').astype(np.int64)
        shown = video.word_rgb(words[video.render(vram, cram, scroll)])
        wanted = logo[i] if i < len(logo) else picture(later[i - len(logo)])
        if not np.array_equal(shown, wanted):
            bad = np.argwhere((shown != wanted).any(axis=2))
            raise ValueError(f'Power-on frame {boot_logo.FIRST_DISPLAY_FRAME + i} differs at {len(bad)} pixels')
        count += 1
    return count


def build(source, output):
    """The power-on stream: logo, copyright and title (boot.stream, boot.json)."""
    import gg_logo
    rom = (source / 'original.smc').read_bytes()
    logo = gg_logo.convert(rom)
    first = logo['first_frame'] + len(logo['frames'])
    later, report = frames(source, rom, first)
    commands, costs = video.Encoder().encode(logo['frames'] + later)
    check(commands, gg_logo.expected(rom, logo['mark_merges']), later)
    stream, offsets = video.serialize(commands)
    report['title']['fade_offset'] = offsets[report['title']['fade'] - logo['first_frame']]
    output.mkdir(parents=True, exist_ok=True)
    (output / 'boot.stream').write_bytes(stream)
    uploads = [sum(len(c[1]) // 32 for c in cmds if not isinstance(c[0], str) and c[0] >> 14 == 1
                   and (c[0] & 0x3FFF) < video.NAME_TABLE) for cmds in commands]
    result = dict(format='kamaitachi-gg-boot', version=1, first_frame=logo['first_frame'], frames=len(commands),
                  last_frame=logo['first_frame'] + len(commands) - 1, stream_bytes=len(stream),
                  max_vblank_cycles=max(costs), budget=video.VBLANK_BUDGET, tile_uploads=sum(uploads),
                  max_tile_uploads=max(uploads),
                  logo=dict(frames=len(logo['frames']), split=logo['split'], hold=logo['hold'],
                            fade_start=logo['fade_start'], crop=[gg_logo.CROP_X, gg_logo.CROP_Y],
                            mark_palettes=logo['mark_palettes'],
                            mark_merges={f'{k:03X}': f'{v:03X}' for k, v in logo['mark_merges'].items()},
                            picture_palettes=logo['picture_palettes']),
                  **report)
    (output / 'boot.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepared source directory (original.smc, route, backgrounds)')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))
