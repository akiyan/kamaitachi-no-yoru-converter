#!/usr/bin/env python3
"""The figures (silhouettes) over the MSX pictures (docs/msx.md).

The route's backgrounds and figures are replayed as the Game Gear's (gg_scene.plan: the source's
graphics slots, a figure loaded while the screen is black showing with the next background, an
animation stepping through its frames). A state is a background and the figures over it; the source
draws a figure by subtracting its colour from each 5-bit component of the picture under it
(gg_scene.render).

The runtime burns the figures into the picture in place: a pixel a state's mask covers takes the
entry the picture's burn map gives for its entry, and gets the picture's own pixel back when no mask
covers it. So that the figures keep the source's violet, a picture with figures is fitted to
FIGURE_PICTURE_COLORS entries and the rest of its 13 get the figures' inks: the median cut of the
distinct colours of the source's pixels under all its states' masks (black is left out: the text's
shadow entry, 14, is black and never fades, so figures use it). The burn map of an entry is the entry most of those pixels match
where the bare picture has that entry, matched by luminance and three times the colour difference
(as the Mega Drive's burn tables: purple figures turned grey by the plain distance).
On the route every figure has the same colour ($04E7), so a mask is one bit a pixel; a state of figures
of several colours or tinted figures are left to later stages, as are the lens and the curtains.

figures.bin: per part of a change 3 bytes of index (its bank from the stream's first, its address in the
window, | CONTINUED when the change goes on in the next part), then the parts, none across a bank. The
program is linear, so every change of the figures it makes is known: a change holds only the rows where
the pictures before and after differ, as the count of its entries (2 bytes), a table of PHASES x (the
offset of the entries whose row's y % 8 is that phase from the part's start, their count; 2 bytes each: a
blind's step makes those only, by_phase) and per row, those of phase 0 first, its runs of 8-pixel columns
that differ (explicit_record): the row (an MSX row), its first column | EXPLICIT, the columns, and the
after picture's SCREEN5 bytes of those columns (or | FILL and one byte that fills them). The runtime
writes them into page 1 straight from the ROM and lets the VDP copy them to the page shown (2026-11-25:
burning a mask's bits into the picture's bytes at run time took about 280 cycles a byte, and a big cel of
an animation, such as the cat's leap, about 40 frames where the source takes 4). A change over a bank
goes in parts by rows. The figures a picture loads with (and a resume finds) are a change from no
figures. A state with the flashback lens ($0B / $37) is a whole picture too (the source's overlay
subtracted, matched to the picture's entries and black).
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_scene  # noqa: E402
import msx_picture  # noqa: E402
import msx_snow  # noqa: E402

BANK = 0x4000
NONE = 0xFFFF
BLIND_STEP_FRAMES = 3                   # the source's blinds: 8 steps, rows y % 8 == step, 3 frames apart
INDEX_ENTRY = 3
CONTINUED = 0x4000                      # an index entry's address | CONTINUED: the change goes on in the next
JOIN = 6                                # columns between two runs of a row that join them (an entry costs the
                                        # runtime about as much as writing 6 columns more)
PHASES = 8                              # a blind's steps (rows y % 8)
PHASE_ENTRY = 4                         # per phase in a change: its entries' offset, their count (2 bytes each)
FIGURE_PICTURE_COLORS = 10
INKS = msx_picture.PICTURE_COLORS - FIGURE_PICTURE_COLORS
BLACK = msx_picture.TEXT_SHADOW
CHROMA = 3


def plan(tokens, source, rom):
    """gg_scene.plan for the route: (states, per 'bg' / 'bg_out' / 'figure' / 'effect' token its command,
    the pictures shown while it snows)."""
    return gg_scene.plan(tokens, source, rom)


def blinds(tokens, origins, events, rom):
    """{index of a 'figure' token: frames from the command to the blind's first step} of the figures the
    source draws as blinds (the pair commands $102B-$1030, $00:B0BC; the Mega Drive's port_route.blind_arg):
    2 to take one off, 1.5 + 7.6 a graphics block to show one (it loads first)."""
    out = {}
    for k, token in enumerate(tokens):
        if token[0] != 'figure':
            continue
        if 0x102B <= events[origins[k]]['event'].get('token', 0) <= 0x1030:
            out[k] = round(1.5 + 7.6 * gg_scene.allocation_blocks(rom, token[1])) if token[2] else 2
    return out


def figures_of(state):
    """The (figure, frame) pairs of a state that are figures (not a tint, the lens or an effect's picture)."""
    return [(f, frame) for f, frame in state[1] if f < gg_scene.TINT and f != gg_scene.LENS]


def mask(source, sets, state):
    """The pixels the state's figures cover, over the MSX rows (212, 256)."""
    from PIL import Image
    out = np.zeros((msx_picture.SOURCE_HEIGHT, msx_picture.WIDTH), dtype=bool)
    colours = set()
    marks = dict(state[1])
    for figure, frame in figures_of(state):
        entry = next(f for f in sets[figure]['frames'] if f['frame_id'] == frame)
        out |= np.asarray(Image.open(source / entry['output']).convert('RGBA'))[:msx_picture.SOURCE_HEIGHT, :, 3] > 0
        colours.add(marks.get(gg_scene.TINT | figure, sets[figure]['silhouette_color_bgr15']))
    if len(colours) > 1:
        raise ValueError(f'A state of figures of {len(colours)} colours: {state}')
    return out[msx_picture.CROP_TOP:msx_picture.CROP_TOP + msx_picture.HEIGHT]


def eight_bit(level3):
    return (np.asarray(level3) * 255 + 3) // 7


def weighted(rgb):
    """RGB as luminance and CHROMA times its red and blue differences."""
    rgb = np.asarray(rgb, dtype=float)
    y = rgb @ np.array([0.299, 0.587, 0.114])
    return np.stack([y, CHROMA * (rgb[..., 0] - y), CHROMA * (rgb[..., 2] - y)], -1)


def nearest(rgb8, candidates):
    """Per pixel of rgb8 (..., 3) the index in candidates (8-bit RGB) nearest by weighted()."""
    a = weighted(rgb8.reshape(-1, 3))
    b = weighted(candidates)
    return ((a[:, None, :] - b[None, :, :]) ** 2).sum(-1).argmin(1).reshape(rgb8.shape[:-1])


def inks(pixels, colors):
    """Up to INKS 3-bit colours for the figures: the median cut of the distinct 3-bit colours of their
    source pixels (8-bit RGB), without black and the picture's own colours. Distinct colours, so that a
    figure over a light wall gets its violet where most figure pixels are dark (a sofa)."""
    from PIL import Image
    if not len(pixels):
        return []
    distinct = np.unique((pixels.reshape(-1, 3).astype(np.int64) * 7 + 127) // 255, axis=0)
    cut = Image.fromarray(eight_bit(distinct).reshape(1, -1, 3).astype(np.uint8)).quantize(
        colors=INKS + 1, method=Image.Quantize.MEDIANCUT)
    raw = cut.getpalette()[:3 * (INKS + 1)]
    out = []
    for k in range(0, len(raw) - 2, 3):
        colour = tuple(msx_picture.level(v) for v in raw[k:k + 3])
        if max(colour) and colour not in out and colour not in colors:
            out.append(colour)
    return out[:INKS]


def fit_picture(bare_image, burned_images, masks, snow=False):
    """A picture and its states with figures: (indices (212, 256), its 13 entries, burn map (16), its first
    figure ink (13: none)). A picture shown while it snows keeps its last entry for the snow's colour."""
    last = msx_picture.PICTURE_COLORS - (1 if snow else 0)
    if not burned_images:
        indices, colors = msx_picture.fit(bare_image, last)
        return indices, with_snow(colors, snow), list(range(16)), msx_picture.PICTURE_COLORS
    count = last - INKS
    indices, colors = msx_picture.fit(bare_image, count)
    crops = [np.asarray(image.convert('RGB'))[msx_picture.CROP_TOP:msx_picture.CROP_TOP + msx_picture.HEIGHT]
             for image in burned_images]
    under = np.concatenate([crop[covered] for crop, covered in zip(crops, masks)])
    colors = colors + inks(under, colors)
    colors += [(0, 0, 0)] * (last - len(colors))
    colors = with_snow(colors, snow)
    candidates = list(range(msx_picture.PICTURE_COLORS)) + [BLACK]
    palette = [eight_bit(colors[c]) for c in range(msx_picture.PICTURE_COLORS)] + [eight_bit((0, 0, 0))]
    votes = np.zeros((16, len(candidates)), dtype=np.int64)
    for crop, covered in zip(crops, masks):
        matched = nearest(crop[covered], np.array(palette))
        np.add.at(votes, (indices[covered], matched), 1)
    burn = list(range(16))
    for entry in range(count):
        if votes[entry].any():
            burn[entry] = candidates[int(votes[entry].argmax())]
    return indices, colors, burn, count


def with_snow(colors, snow):
    """The entries with the snow's colour last when it snows (msx_snow.SNOW_COLOR, as 3-bit levels)."""
    if not snow:
        return colors
    return colors + [tuple(msx_picture.level(v * 255 // 31) for v in msx_snow.SNOW_COLOR)]


EXPLICIT = 0x80                         # an entry's first column | EXPLICIT: its bytes follow, not bits
FILL = 0x40                             # | EXPLICIT | FILL: one byte fills its columns


def explicit_record(before, after, join=1):
    """The change from picture indices `before` to `after` (212, 256): per row, each run of 8-pixel columns
    that differ (runs `join` columns apart or less joined) as an entry of the after picture's bytes, or of
    one byte that fills it (None for no change)."""
    differ = (before != after).reshape(msx_picture.HEIGHT, msx_picture.WIDTH // 8, 8).any(axis=2)
    packed = (after[:, 0::2] << 4 | after[:, 1::2]).astype(np.uint8)          # (212, 128)
    entries = bytearray()
    count = 0
    for y in np.where(differ.any(axis=1))[0]:
        columns_ = np.where(differ[y])[0]
        runs, start, last = [], columns_[0], columns_[0]
        for c in columns_[1:]:
            if c > last + 1 + join:
                runs.append((start, last + 1))
                start = c
            last = c
        runs.append((start, last + 1))
        for c0, c1 in runs:
            # within a run, a stretch of 4+ columns of one byte becomes a fill
            row = packed[y, 4 * c0:4 * c1]
            k = 0
            while k < c1 - c0:
                block = row[4 * k:4 * k + 4]
                same = k
                while same < c1 - c0 and (row[4 * same:4 * same + 4] == block[0]).all() and (block == block[0]).all():
                    same += 1
                if same - k >= 4:
                    entries += bytes([y, (c0 + k) | EXPLICIT | FILL, same - k, int(block[0])])
                    k = same
                else:
                    end_ = k + 1
                    while end_ < c1 - c0:
                        nxt = row[4 * end_:4 * end_ + 4]
                        ahead = end_
                        while ahead < c1 - c0 and (row[4 * ahead:4 * ahead + 4] == nxt[0]).all() and (nxt == nxt[0]).all():
                            ahead += 1
                        if ahead - end_ >= 4:
                            break
                        end_ += 1
                    entries += bytes([y, (c0 + k) | EXPLICIT, end_ - k]) + bytes(row[4 * k:4 * end_])
                    k = end_
                count += 1
    if not count:
        return None
    return count.to_bytes(2, 'little') + bytes(entries)


def lensed(source, found, sets, state, rom, indices, colors):
    """A state with the flashback lens as the source draws it (gg_scene.render: the lens's gray overlay
    subtracted from the picture, not from its figures), matched to the picture's entries and black (14)
    where the overlay takes something; elsewhere the picture's own indices."""
    crop = np.asarray(gg_scene.render(source, found, sets, state, rom).convert('RGB'))[
        msx_picture.CROP_TOP:msx_picture.CROP_TOP + msx_picture.HEIGHT]
    overlay = gg_scene.lens_overlay(source, rom, dict(state[1])[gg_scene.LENS])[
        msx_picture.CROP_TOP:msx_picture.CROP_TOP + msx_picture.HEIGHT]
    touched = (np.asarray(overlay) > 0).any(axis=2)
    candidates = list(range(msx_picture.PICTURE_COLORS)) + [BLACK]
    palette = np.array([eight_bit(c) for c in colors] + [eight_bit((0, 0, 0))])
    out = indices.copy()
    out[touched] = np.asarray(candidates, dtype=np.uint8)[nearest(crop[touched], palette)]
    return out


def burned(indices, covered, burn):
    """The picture's indices with the mask's pixels burned (as the changes carry them)."""
    out = indices.copy()
    out[covered] = np.asarray(burn, dtype=np.uint8)[indices[covered]]
    return out


def entry_bytes(record, at):
    """The bytes of the entry at `at` of a change: its row, column and count, then its bits, its bytes or
    its fill."""
    column, count = record[at + 1], record[at + 2]
    if column & EXPLICIT:
        return 4 if column & FILL else 3 + 4 * count
    return 3 + count


def by_phase(record):
    """A change record (count, entries) with its entries in the order of their rows' y % PHASES (stable),
    after a table of PHASES x (offset from the change's start, count), 2 bytes each."""
    count = int.from_bytes(record[:2], 'little')
    entries, at = [], 2
    for _ in range(count):
        size = entry_bytes(record, at)
        entries.append(bytes(record[at:at + size]))
        at += size
    groups = [[e for e in entries if e[0] % PHASES == k] for k in range(PHASES)]
    table, body, offset = bytearray(), bytearray(), 2 + PHASES * PHASE_ENTRY
    for group in groups:
        table += offset.to_bytes(2, 'little') + len(group).to_bytes(2, 'little')
        for entry in group:
            body += entry
            offset += len(entry)
    return bytes(record[:2]) + bytes(table) + bytes(body)


def parts(record, limit=BANK):
    """A change record as records of whole entries (in its order, so by rows) each of which fits `limit`
    bytes after by_phase."""
    count = int.from_bytes(record[:2], 'little')
    out, entries, size, at = [], [], 2 + PHASES * PHASE_ENTRY, 2
    for _ in range(count):
        entry = bytes(record[at:at + entry_bytes(record, at)])
        at += len(entry)
        if entries and size + len(entry) > limit:
            out.append(len(entries).to_bytes(2, 'little') + b''.join(entries))
            entries, size = [], 2 + PHASES * PHASE_ENTRY
        entries.append(entry)
        size += len(entry)
    out.append(len(entries).to_bytes(2, 'little') + b''.join(entries))
    return out


def stream(records, continued=()):
    """figures.bin from the change records (by_phase); the records numbered in `continued` go on in the
    next one (their index entry's address | CONTINUED)."""
    records = [by_phase(record) for record in records]
    first = len(records) * INDEX_ENTRY
    if first > BANK:
        raise ValueError('The index of the changes does not fit a bank')
    index, body, at = bytearray(), bytearray(), first
    for k, record in enumerate(records):
        if len(record) > BANK:
            raise ValueError('A change does not fit a bank')
        if at % BANK + len(record) > BANK:
            body += bytes(BANK - at % BANK)
            at += BANK - at % BANK
        index += bytes([at // BANK]) + (0x8000 + at % BANK | (CONTINUED if k in continued else 0)).to_bytes(2, 'little')
        body += record
        at += len(record)
    return bytes(index + body)


def build(source, rom, tokens, pictures_used, blind=None):
    """The route's figures: dict(pictures={picture: (indices, 13 entries, burn map, first ink)}, data=figures.bin,
    commands=per 'bg' / 'bg_out' / 'figure' / 'effect' token dict(steps=[(change or NONE, frames to stay,
    frames to a blind's first step or None (blind: blinds()))],
    state=the state of the picture in VRAM after it, None before the first) (a 'bg''s first step: the
    change its picture loads with),
    full={state: its change from no figures}, states, covered={state: its mask}, report)."""
    states, commands, snowy = plan(tokens, source, rom)
    found = gg_scene.resources(source)
    sets = gg_scene.figure_sets(source)
    with_figures = [n for n, state in enumerate(states) if figures_of(state)]
    covered = {n: mask(source, sets, states[n]) for n in with_figures}
    pictures, images = {}, {}
    curtained = [n for n, state in enumerate(states) if state[2] is not None]
    for picture in pictures_used:
        own = [n for n in with_figures if states[n][0] == picture]
        cels = [n for n in curtained if states[n][0] == picture]
        if cels:
            # the curtains ($30): the picture fitted with its cels, its last entry kept for the snow they blow
            # in (msx_particles); those states as whole pictures
            if own:
                raise ValueError(f'A picture with curtains and figures: {picture}')
            fitted, colors = fit_together([gg_scene.source_image(source, found[picture])]
                                          + [gg_scene.render(source, found, sets, states[n], rom) for n in cels],
                                          msx_picture.PICTURE_COLORS - 1)
            colors = with_snow(colors, True)
            pictures[picture] = (fitted[0], colors, list(range(16)), msx_picture.PICTURE_COLORS)
            images.update(zip(cels, fitted[1:]))
            continue
        pictures[picture] = fit_picture(gg_scene.source_image(source, found[picture]),
                                        [gg_scene.render(source, found, sets, states[n], rom) for n in own],
                                        [covered[n] for n in own], picture in snowy)
    # the lens ($0B / $37): those states as whole pictures (their figures, if any, drawn as the source)
    images.update({n: lensed(source, found, sets, state, rom, *pictures[state[0]][:2])
                   for n, state in enumerate(states) if dict(state[1]).get(gg_scene.LENS) is not None
                   and state[0] in pictures})
    numbers, records, continued = {}, [], set()

    def add(record):
        """The record's number (its first part's) after its parts are added."""
        first = len(records)
        pieces = parts(record)
        continued.update(range(first, first + len(pieces) - 1))
        records.extend(pieces)
        return first

    def image(n, picture):
        indices = pictures[picture][0]
        if n in images:
            return images[n]
        return burned(indices, covered[n], pictures[picture][2]) if n in covered else indices

    def change(before, after):
        key = (before, after)
        if key not in numbers:
            picture = states[after][0]
            record = explicit_record(image(before, picture) if before is not None else pictures[picture][0],
                                     image(after, picture), JOIN)
            numbers[key] = NONE if record is None else add(record)
        return numbers[key]
    out, full, shown = [], {}, None
    blind = blind or {}
    indexed = [(n, t) for n, t in enumerate(tokens) if t[0] in ('bg', 'bg_out', 'figure', 'effect')]
    for (index, token), command in zip(indexed, commands):
        steps = []
        for k, (state, frames) in enumerate(command.get('steps', [])):
            if token[0] == 'bg' and k == 0:
                shown = None                    # a new picture: no figures yet
            # a blind shows (or takes off) the figure; the frames of its animation follow at once
            steps.append((change(shown, state), frames, blind.get(index) if k == 0 else None))
            full.setdefault(state, change(None, state))
            shown = state
        out.append(dict(steps=steps, state=shown))   # after a fade-out the figures stay with the picture
    # the curtains' changes of one side (the two do not meet): [side][from cel][to cel], cels blank, 1, 2
    curtain = [[[NONE] * 3 for _ in range(3)] for _ in range(2)]
    if curtained:
        first = curtained[0]
        for side in range(2):
            for a in range(3):
                for b in range(3):
                    if a != b:
                        before, after = (first + 3 * a, first + 3 * b) if side == 0 else (first + a, first + b)
                        record = explicit_record(images[before], images[after])
                        if record is not None:
                            curtain[side][a][b] = add(record)
                            if curtain[side][a][b] in continued:
                                raise ValueError('A cel of the curtains over a bank (the runtime makes one part)')
    data = stream(records, continued)
    script = gg_scene.curtain_effect(source).load(rom)['script'] if curtained else []
    defines = dict(CURTAIN_CHANGES='{' + ','.join(str(v) for side in curtain for row in side for v in row) + '}',
                   CURTAIN_STEPS=max(1, len(script)),
                   CURTAIN_SCRIPT='{' + ','.join(f'{delay},{CURTAIN_CELS[cel]}' for delay, cel in script or [(0, 0)]) + '}')
    report = dict(states=len(states), figure_states=len(with_figures), changes=len(records), bytes=len(data),
                  pictures_with_figures=sorted({states[n][0] for n in with_figures}))
    return dict(pictures=pictures, data=data, commands=out, full=full, states=states, covered=covered,
                images=images, defines=defines, report=report)


# The curtains' script ($03:D575) names a side's cel: 0 / 1 the left's, 3 / 4 the right's; as side << 4 | cel
# (1 or 2; 0 is the blank) for the runtime.
CURTAIN_CELS = {0: 0x01, 1: 0x02, 3: 0x11, 4: 0x12}


def fit_together(images, count=msx_picture.PICTURE_COLORS):
    """256 x 224 pictures fitted together to `count` picture entries (median cut, no dither): (indices of
    each (212, 256), the entries as 3-bit levels)."""
    from PIL import Image
    crops = [image.convert('RGB').crop((0, msx_picture.CROP_TOP, msx_picture.WIDTH,
                                        msx_picture.CROP_TOP + msx_picture.HEIGHT)) for image in images]
    joined = Image.new('RGB', (msx_picture.WIDTH, msx_picture.HEIGHT * len(crops)))
    for k, crop in enumerate(crops):
        joined.paste(crop, (0, k * msx_picture.HEIGHT))
    fitted = joined.quantize(colors=count, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    raw = fitted.getpalette()[:3 * count]
    colors = [tuple(msx_picture.level(v) for v in raw[k:k + 3]) for k in range(0, len(raw) - 2, 3)]
    colors += [(0, 0, 0)] * (count - len(colors))
    pixels = np.asarray(fitted, dtype=np.uint8).reshape(len(crops), msx_picture.HEIGHT, msx_picture.WIDTH)
    return list(pixels), colors
