#!/usr/bin/env python3
"""The figures (silhouettes) over the MSX pictures (docs/msx.md).

The route's backgrounds and figures are replayed as the Game Gear's (gg_scene.plan: the source's
graphics slots, a figure loaded while the screen is black showing with the next background, an
animation stepping through its frames). A state is a background and the figures over it; the source
draws a figure by subtracting its colour from each 5-bit component of the picture under it
(gg_scene.render).

The converter burns the figures into the picture: a pixel a state's mask covers takes the
entry the picture's burn map gives for its entry, and gets the picture's own pixel back when no mask
covers it. So that the figures keep the source's violet, a picture with figures is fitted to
FIGURE_PICTURE_COLORS entries and the rest of its 13 get the figures' inks: the median cut of the
distinct colours of the source's pixels under all its states' masks (black is left out: the text's
shadow entry, 14, is black and never fades, so figures use it). The burn map of an entry is the entry most of those pixels match
where the bare picture has that entry, matched by luminance and three times the colour difference
(as the Mega Drive's burn tables: purple figures turned grey by the plain distance).
On the route every figure has the same colour ($04E7), so a mask is one bit a pixel. The ways that leave
the route (route_text.ways) have more: a figure in another colour ($103C-$103E, gg_scene.TINT) and the figures
squashed out of the screen ($4E) are states drawn as the source does
(gg_scene.render) and matched to their picture's entries, as the lens's (matched()); a tinted figure's
pixels count for the picture's inks. The red noise ($1D) and the blood ($0E) are pictures of their own
(gg_scene.RED_NOISE, BLOOD; PSEUDO): the noise is the source's texture with its colour numbers (msx_noise),
the blood's states are fitted together. Stamp the end's glyph ($4B) in text white even on a black picture;
the program tags the changes that erase the text with or without it ($51/$50), those showing the two reds
of the slanted wipe ($3A, both entries shown alike), and the white flash ($16) that needs no bitmap (scene_show and tones.c).

figures.bin: per part of a change 3 bytes of index (its bank from the stream's first, its address in the
window, | CONTINUED when the change goes on in the next part), then the parts, none across a bank. The
program's changes are known for each way: a change holds only the rows where
the pictures before and after differ, as the count of its entries (2 bytes), a table of PHASES x (the
offset of the entries whose row's y % 8 is that phase from the part's start, their count; 2 bytes each: a
blind's step makes those only, by_phase) and per row, those of phase 0 first, its runs of 8-pixel columns
that differ (explicit_record): the row (an MSX row), its first column | EXPLICIT, the columns, and the
after picture's SCREEN5 bytes of those columns as codes (msx_runs, since 2026-12-10: 4.18 MB of bytes took
2.95 as codes) (or | FILL and one byte that fills them). The runtime writes them into page 1 straight from the
ROM (figure.s's unpack_from_hl) and lets the VDP copy them to the page shown (2026-11-25:
burning a mask's bits into the picture's bytes at run time took about 280 cycles a byte, and a big cel of
an animation, such as the cat's leap, about 40 frames where the source takes 4). A change over a bank
goes in parts by rows. The figures a picture loads with (and a resume finds) are a change from no
figures. For a resume the index can also chain parts of several ordinary changes (pack below).
A state with the flashback lens ($0B / $37) is a whole picture too (the source's overlay
subtracted, matched to the picture's entries and black).
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_scene  # noqa: E402
import msx_noise  # noqa: E402
import msx_picture  # noqa: E402
import msx_runs  # noqa: E402
import msx_snow  # noqa: E402

BANK = 0x4000
NONE = 0xFFFF
BLIND_STEP_FRAMES = 3                   # the source's blinds: 8 steps, rows y % 8 == step, 3 frames apart
INDEX_ENTRY = 3
CONTINUED = 0x4000                      # an index entry's address | CONTINUED: the change goes on in the next
HIGH_BANK = 0x8000                      # an index entry's address | HIGH_BANK: its bank is its byte + 256
MAX_BANKS = 512
JOIN = 6                                # columns between two runs of a row that join them (an entry costs the
                                        # runtime about as much as writing 6 columns more)
PHASES = 8                              # a blind's steps (rows y % 8)
RESUME_LIMIT = 4                        # ordinary changes, not bank parts; longer: store one direct change
PHASE_ENTRY = 4                         # per phase in a change: its entries' offset, their count (2 bytes each)
FIGURE_PICTURE_COLORS = 10
INKS = msx_picture.PICTURE_COLORS - FIGURE_PICTURE_COLORS
BLACK = msx_picture.TEXT_SHADOW
CHROMA = 3


PSEUDO = (gg_scene.RED_NOISE, gg_scene.BLOOD)       # pictures an effect makes (no background of the ROM)
EFFECT_WHITE, EFFECT_WIPE, EFFECT_DISSOLVE_TEXT = 0x16, 0x3A, 0x50
# SHOW's top bits are free: even an index filling its bank has only 5461 entries.
SHOW_DISSOLVE, SHOW_WIPE, SHOW_WHITE = 0x2000, 0x4000, 0x8000
NO_CHANGE = 0x1FFF
WIPE_INK, WIPE_RED = 11, 12


def plan(tokens, source, rom, states=None):
    """gg_scene.plan for a way: (states, per 'bg' / 'bg_out' / 'figure' / 'effect' token its command,
    the pictures shown while it snows). states: those of the ways before, extended."""
    states, commands, snowy = gg_scene.plan(tokens, source, rom, states)
    shown = None
    for t, cmd in zip((t for t in tokens if t[0] in ('bg', 'bg_out', 'figure', 'effect')), commands):
        if t[0] == 'effect' and not cmd['steps'] and shown is not None and t[1] in (
                gg_scene.EFFECT_END_GLYPH, gg_scene.EFFECT_DISSOLVE):
            # Even after a fade to black the text palette, and thus the end mark, is visible.
            bg, figures, cels = states[shown]
            marks = dict(figures)
            schedule = []
            if t[1] == gg_scene.EFFECT_END_GLYPH:
                schedule = [(k, stay) for k, (_, stay) in enumerate(gg_scene.END_GLYPH_STEPS)]
            elif gg_scene.END_GLYPH in marks:
                schedule = [(len(gg_scene.END_GLYPH_STEPS) + k, gg_scene.DISSOLVE_STAY)
                            for k in range(gg_scene.DISSOLVE_STEPS - 1)] + [(None, gg_scene.DISSOLVE_STAY)]
            for k, stay in schedule:
                if k is None:
                    del marks[gg_scene.END_GLYPH]
                else:
                    marks[gg_scene.END_GLYPH] = k
                state = bg, tuple(sorted(marks.items())), cels
                if state not in states:
                    states.append(state)
                cmd['steps'].append((states.index(state), stay))
        if cmd.get('steps'):
            shown = cmd['steps'][-1][0]
        if t[0] == 'effect' and t[1] == EFFECT_WIPE:
            if shown is None:
                raise ValueError('A red wipe without a picture')
            cmd['wipe'] = shown
    return states, commands, snowy


def drawn(state):
    """Whether to draw a whole state from the source: squashed figures or a figure in another colour."""
    return any(f == gg_scene.COLLAPSE or (f & gg_scene.TINT and f > 0xFFFF) for f, _ in state[1])


def marked(indices, rom, step):
    """Use the text's white even on a black picture, leaving the fitted pixels below it alone."""
    x, y = gg_scene.END_GLYPH_AT
    y -= msx_picture.CROP_TOP
    out = indices.copy()
    out[y:y + 32, x:x + 32][gg_scene.end_glyph(rom, step)] = msx_picture.TEXT_INK
    return out


def dissolve_rows():
    """Each 8x8 AND mask packed as SCREEN5 nibbles, high bit at the left."""
    bits = np.unpackbits(np.array(gg_scene.dissolve_masks(), np.uint8)).reshape(-1, 8, 8)
    return ((bits[:, :, ::2] * 240) | (bits[:, :, 1::2] * 15)).tobytes()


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
    return [(f, frame) for f, frame in state[1] if f <= 0xFFFF]


def mask(source, sets, state):
    """The pixels the state's figures cover, over the MSX rows (212, 256)."""
    from PIL import Image
    out = np.zeros((msx_picture.SOURCE_HEIGHT, msx_picture.WIDTH), dtype=bool)
    for figure, frame in figures_of(state):
        entry = next(f for f in sets[figure]['frames'] if f['frame_id'] == frame)
        out |= np.asarray(Image.open(source / entry['output']).convert('RGBA'))[:msx_picture.SOURCE_HEIGHT, :, 3] > 0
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


def fit_picture(bare_image, burned_images, masks, snow=False, wipe=False):
    """A picture and its states with figures: (indices (212, 256), its 13 entries, burn map (16), its first
    figure ink (13: none)). A picture shown while it snows keeps its last entry for the snow's colour."""
    last = WIPE_INK if wipe else msx_picture.PICTURE_COLORS - int(snow)
    # The wipe borrows the snow's slot (never active together) and one other.
    extra = [(0, 0, 0)] * (msx_picture.PICTURE_COLORS - int(snow) - last)
    if not burned_images:
        indices, colors = msx_picture.fit(bare_image, last)
        return indices, with_snow(colors + extra, snow), list(range(16)), msx_picture.PICTURE_COLORS
    count = last - INKS
    indices, colors = msx_picture.fit(bare_image, count)
    crops = [np.asarray(image.convert('RGB'))[msx_picture.CROP_TOP:msx_picture.CROP_TOP + msx_picture.HEIGHT]
             for image in burned_images]
    under = np.concatenate([crop[covered] for crop, covered in zip(crops, masks)])
    colors = colors + inks(under, colors)
    colors += [(0, 0, 0)] * (last - len(colors))
    colors = with_snow(colors + extra, snow)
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
                    entries += bytes([y, (c0 + k) | EXPLICIT, end_ - k]) + b''.join(
                        msx_runs.runs(bytes(row[4 * k:4 * end_])))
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
    return redrawn(indices, crop, touched, colors)


def matched(source, found, sets, state, rom, indices, colors):
    """A state drawn whole (drawn()): the source's rendering where it differs from the bare picture's, matched
    to the picture's entries and black (14); elsewhere the picture's own indices."""
    def crop(s):
        return np.asarray(gg_scene.render(source, found, sets, s, rom).convert('RGB'))[
            msx_picture.CROP_TOP:msx_picture.CROP_TOP + msx_picture.HEIGHT]
    shown = crop(state)
    touched = (shown != crop((state[0], (), None))).any(axis=2)
    return redrawn(indices, shown, touched, colors)


def redrawn(indices, rgb, touched, colors):
    """The picture's indices with the pixels `touched` drawn from `rgb` with its entries and black (14), as
    the picture is (msx_picture.render: pairs and the Bayer matrix)."""
    candidates = np.asarray(list(range(msx_picture.PICTURE_COLORS)) + [BLACK], dtype=np.uint8)
    out = indices.copy()
    if touched.any():
        drawn_ = msx_picture.render(rgb, list(colors[:msx_picture.PICTURE_COLORS]) + [(0, 0, 0)], touched)
        out[touched] = candidates[drawn_[touched]]
    return out


def pseudo_base(source, found, sets, picture, rom):
    """What an effect's picture loads as, before its states: black for the blood, the noise's ground."""
    from PIL import Image
    if picture == gg_scene.BLOOD:
        return Image.new('RGB', (msx_picture.WIDTH, msx_picture.SOURCE_HEIGHT))
    return gg_scene.render(source, found, sets, (picture, (), None), rom)


def burned(indices, covered, burn):
    """The picture's indices with the mask's pixels burned (as the changes carry them)."""
    out = indices.copy()
    out[covered] = np.asarray(burn, dtype=np.uint8)[indices[covered]]
    return out


def entry_bytes(record, at):
    """The bytes of the entry at `at` of a change: its row, column and count, then its bytes' codes or its
    fill."""
    column, count = record[at + 1], record[at + 2]
    if not column & EXPLICIT:
        raise ValueError('A change entry without EXPLICIT')
    return 4 if column & FILL else 3 + msx_runs.read(record, at + 3, 4 * count)[1]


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


def split(record, room):
    """A change record (explicit_record's) as (the most of its first entries, in its order, so by rows, that
    fit `room` bytes after by_phase, the rest): the first None when not even one fits, the rest None when all
    do."""
    count = int.from_bytes(record[:2], 'little')
    entries, size, at = [], 2 + PHASES * PHASE_ENTRY, 2
    for _ in range(count):
        length = entry_bytes(record, at)
        if size + length > room:
            break
        entries.append(bytes(record[at:at + length]))
        size, at = size + length, at + length
    if not entries:
        return None, record
    head = len(entries).to_bytes(2, 'little') + b''.join(entries)
    return head, None if len(entries) == count else (count - len(entries)).to_bytes(2, 'little') + bytes(record[at:])


def stream(records, chains=(), report=None):
    """(figures.bin, first index per record then per chain). Each chain is a sequence of record numbers.

    The records follow the index one after another. Where a bank ends inside one, it goes on in parts by rows
    (split(): the part that fills the bank's rest, then the next bank's), each a change of its own (by_phase)
    whose index entry has CONTINUED but the record's last; a bank's rest stays empty only where not even a
    row fits it. (Until 2026-12-10 a record started a new bank whenever it did not fit the rest: with the
    ways of the first play, 1.7 MB of the 6.5 MB was that padding.) An index entry's bank is its byte | 256
    when its address has HIGH_BANK, which the window's addresses ($8000-$BFFF) leave to spare."""
    entries = len(records) + sum(map(len, chains))
    while True:
        # the parts depend on where the body starts, and that on how many parts the index names: grow it
        # until it names them all (an entry it does not use is left zero)
        at = entries * INDEX_ENTRY
        if at > BANK:
            raise ValueError('The index of the changes does not fit a bank')
        placed = []
        for record in records:
            pieces, rest = [], record
            while rest is not None:
                head, tail = split(rest, BANK - at % BANK)
                if head is None:
                    if at % BANK == 0:
                        raise ValueError('A row of a change does not fit a bank')
                    at += BANK - at % BANK
                    continue
                phased = by_phase(head)
                pieces.append((at, phased))
                at += len(phased)
                rest = tail
            placed.append(pieces)
        # References only: a resume may point at the same parts in a different order. A part of a
        # split record needs its own entry even when it isn't the last change in the chain.
        for chain in chains:
            placed.append([piece for n in chain for piece in placed[n]])
        if sum(map(len, placed)) <= entries:
            break
        entries = sum(map(len, placed))
    if at > MAX_BANKS * BANK:
        raise ValueError(f'The changes take more than {MAX_BANKS} banks')
    data = bytearray(at)
    index, firsts = bytearray(), []
    for number, pieces in enumerate(placed):
        firsts.append(len(index) // INDEX_ENTRY)
        for k, (start, phased) in enumerate(pieces):
            if number < len(records):
                data[start:start + len(phased)] = phased
            address = start % BANK | (CONTINUED if k < len(pieces) - 1 else 0) | (HIGH_BANK if start >= 256 * BANK else 0)
            index += bytes([start // BANK & 0xFF]) + address.to_bytes(2, 'little')
    data[:len(index)] = index
    if report is not None:
        report.update(index_entries=len(index) // INDEX_ENTRY, bytes=len(data), changes=len(records))
    return bytes(data), firsts


def writes(record, base):
    """SCREEN5 bytes after a change and which it writes, including unchanged columns in joined runs."""
    out, written = base.copy(), np.zeros(base.size, dtype=bool)
    at = 2
    for _ in range(int.from_bytes(record[:2], 'little')):
        y, column, count = record[at:at + 3]
        start = y * (msx_picture.WIDTH // 2) + 4 * (column & 0x3F)
        run = slice(start, start + 4 * count)
        written[run] = True
        at += 3
        if column & FILL:
            out[run] = record[at]
            at += 1
        else:
            data, size = msx_runs.read(record, at, 4 * count)
            out[run] = np.frombuffer(data, dtype=np.uint8)
            at += size
    return out, written


def resume_chain(indices, target, candidates):
    """Shortest sequence of ordinary changes from the bare picture, or None for a dedicated record.
    Work backwards: a last writer must get every byte right except where a later writer covers it.
    The only state needed is the set of bytes still exposed. Use bit sets and prefer fewer VRAM
    writes (including the per-run overhead) among equally short sequences."""
    def bits(mask):
        return int.from_bytes(np.packbits(mask), 'little')

    base = (indices[:, ::2] << 4 | indices[:, 1::2]).ravel()
    want, _ = writes(target, base)
    need = bits(want != base)
    choices = []
    for n, record in candidates.items():
        result, written = writes(record, base)
        cost = int(written.sum()) + 4 * JOIN * int.from_bytes(record[:2], 'little')
        choices.append((n, bits(written), bits(written & (result != want)), cost))
    paths = {0: (0, ())}
    for _ in range(RESUME_LIMIT):
        further, best = {}, None
        for covered, (cost, suffix) in paths.items():
            for n, mask, wrong, work in choices:
                # An eraser can be indispensable even if all it writes is the bare background.
                if wrong & ~covered or not mask & ~covered:
                    continue
                added = covered | mask
                step = cost + work, (n,) + suffix
                if not need & ~added:
                    if best is None or step < best:
                        best = step
                elif added not in further or step < further[added]:
                    further[added] = step
        if best is not None:
            return best[1]
        paths = further
    return None


def pack(figures, ways, pages, pictures):
    """Bind the program and pages to the final index, once the branches' own ranges and actual
    bookmarks are known. Only ordinary changes and the few expensive resumes need a body."""
    records = figures['records']
    commands = [cmd for way, own in zip(ways, figures['commands']) for cmd in own
                if way.start <= cmd['token'] and (way.merge is None or cmd['token'] < way.merge)]
    normal = {n for cmd in commands for n, *_ in cmd['steps'] if n != NONE}
    saved = {(picture, n) for _, _, picture, _, n, *_ in pages if picture is not None and n != NONE}
    # Canonical numbers are local to this packing, not source state numbers. Prefer ordinary records.
    unique, candidates = {}, {}
    for n in sorted(normal):
        k = unique.setdefault(records[n], len(unique))
        candidates.setdefault(figures['record_pictures'][n], {})[k] = records[n]
    ordinary = len(unique)
    resumes, chains = {}, {}
    for picture, n in sorted(saved):
        record = records[n]
        if record in unique:
            resumes[picture, n] = (unique[record],)
            continue
        bg = pictures[picture]
        chain = resume_chain(figures['pictures'][bg][0], record, candidates.get(bg, {}))
        if chain is None:
            chain = (unique.setdefault(record, len(unique)),)
        elif len(chain) > 1:
            chains.setdefault(chain, len(chains))
        resumes[picture, n] = chain
    data, firsts = stream(list(unique), list(chains), figures['report'])
    for cmd in commands:
        tag = cmd.get('show', 0)
        missing = NO_CHANGE if tag else NONE
        cmd['steps'] = [(tag | (missing if n == NONE else firsts[unique[records[n]]]), *rest)
                        for n, *rest in cmd['steps']]
    for i, (token, key, picture, song, n, *rest) in enumerate(pages):
        change = NONE
        if picture is not None and n != NONE:
            chain = resumes[picture, n]
            change = firsts[chain[0] if len(chain) == 1 else len(unique) + chains[chain]]
        pages[i] = (token, key, picture, song, change, *rest)
    used = normal | {n for _, n in saved}
    figures['report'].update(ordinary=ordinary,
                             unused=len(records) - len(used), duplicates=len(used) - len({records[n] for n in used}),
                             resume_only=len(unique) - ordinary, resume_steps=sorted(map(len, chains)))
    return data


def joins_blind(indexed, steps_of, blind, place):
    """Whether the command at `place` is a figure changed at once (one state, no frames, no blind) whose very
    next token is a figure changed as a blind: build() leaves it to that blind. indexed: [(token index,
    token)] of the commands; steps_of: gg_scene's per command; blind: blinds()."""
    index, token = indexed[place]
    steps = steps_of[place].get('steps', [])
    return (token[0] == 'figure' and index not in blind and len(steps) == 1 and not steps[0][1]
            and place + 1 < len(indexed) and indexed[place + 1][0] == index + 1 and index + 1 in blind
            and bool(steps_of[place + 1].get('steps')))


def build(source, rom, ways, pictures_used, blinds=None):
    """The figures of the ways (ways: the token lists of route_text.ways(), the route's first; a single token
    list is the route alone): dict(pictures={picture: (indices, 13 entries, burn map, first ink)},
    records=changes before pack(), commands=per way, per 'bg' / 'bg_out' / 'figure' / 'effect' token dict(steps=[(change or
    NONE, frames to stay, frames to a blind's first step or None (blinds: per way blinds()))],
    state=the state of the picture in VRAM after it, None before the first; picture=the effect's picture it
    loads (PSEUDO: its first step is the change that picture loads with, as a 'bg''s)),
    full={state: its change from no figures}, states, covered={state: its mask}, report)."""
    if ways and isinstance(ways[0], tuple):
        ways, blinds = [ways], [blinds or {}]
    blinds = blinds or [{} for _ in ways]
    states, commands, snowy = [], [], set()
    for tokens in ways:
        _, steps, snow = plan(tokens, source, rom, states)
        commands.append(steps)
        snowy |= snow
    wipes = {cmd['wipe'] for way in commands for cmd in way if 'wipe' in cmd}
    wipe_pictures = {states[n][0] for n in wipes}
    found = gg_scene.resources(source)
    sets = gg_scene.figure_sets(source)
    # the states whose figures stand as they are: their masks, and their pixels for the picture's inks
    with_figures = [n for n, state in enumerate(states) if figures_of(state) and state[0] not in PSEUDO
                    and gg_scene.COLLAPSE not in dict(state[1])]
    covered = {n: mask(source, sets, states[n]) for n in with_figures}
    pictures, images, curtains = {}, {}, {}
    curtained = [n for n, state in enumerate(states) if state[2] is not None]
    for picture in pictures_used:
        if picture == gg_scene.RED_NOISE:
            # $1D: the source's texture by its own walk, its colours turned by the runtime (msx_noise); the
            # figures on it the text's black
            own = [n for n, state in enumerate(states) if state[0] == picture]
            base = msx_noise.indices(rom)
            pictures[picture] = (base, msx_noise.entries(rom), list(range(16)), msx_picture.PICTURE_COLORS)
            images.update({n: msx_noise.with_figures(base, mask(source, sets, states[n])) for n in own})
            continue
        if picture in PSEUDO:
            own = [n for n, state in enumerate(states) if state[0] == picture]
            fitted, colors = fit_together([pseudo_base(source, found, sets, picture, rom)]
                                          + [gg_scene.render(source, found, sets, states[n], rom) for n in own])
            pictures[picture] = (fitted[0], colors, list(range(16)), msx_picture.PICTURE_COLORS)
            images.update(zip(own, fitted[1:]))
            continue
        own = [n for n in with_figures if states[n][0] == picture]
        cels = [n for n in curtained if states[n][0] == picture]
        if cels:
            # the curtains ($30): a palette animation (curtain_fit), its last entry kept for the snow they blow
            # in (msx_particles); every state of theirs is the same bitmap
            if any(figures_of(states[n]) for n in cels) or len(cels) != 9:
                raise ValueError(f'Figures during curtains, or not their 9 states: {picture}')
            indices, colors, sides = curtain_fit([gg_scene.render(source, found, sets, states[n], rom) for n in cels])
            pictures[picture] = (indices, with_snow(colors, True), list(range(16)), msx_picture.PICTURE_COLORS)
            images.update({n: indices for n in cels})
            # When the curtains aren't moving, fit any people to the room's palette.
            for n in own:
                images[n] = matched(source, found, sets, states[n], rom, indices, pictures[picture][1])
            curtains[picture] = sides
            continue
        pictures[picture] = fit_picture(gg_scene.source_image(source, found[picture]),
                                        [gg_scene.render(source, found, sets, states[n], rom) for n in own],
                                        [covered[n] for n in own], picture in snowy, picture in wipe_pictures)
    # the states drawn whole: the figures squashed, a figure in another colour; then the lens
    # ($0B / $37: its figures, if any, drawn as the source)
    images.update({n: matched(source, found, sets, state, rom, *pictures[state[0]][:2])
                   for n, state in enumerate(states) if state[0] in pictures and state[0] not in PSEUDO
                   and state[2] is None and drawn(state) and n not in images})
    images.update({n: lensed(source, found, sets, state, rom, *pictures[state[0]][:2])
                   for n, state in enumerate(states) if dict(state[1]).get(gg_scene.LENS) is not None
                   and state[0] in pictures})
    numbers, records, record_pictures = {}, [], []

    def image(n, picture):
        indices = pictures[picture][0]
        if n in images:
            return images[n]
        return burned(indices, covered[n], pictures[picture][2]) if n in covered else indices

    for n, (picture, marks, _) in enumerate(states):
        if gg_scene.END_GLYPH in dict(marks):
            images[n] = marked(image(n, picture), rom, dict(marks)[gg_scene.END_GLYPH])

    red = {}
    for n in sorted(wipes):
        picture = states[n][0]
        before = image(n, picture)
        after = np.full_like(before, WIPE_RED)
        if n in covered:
            after[covered[n]] = WIPE_INK
        red[n] = len(records)
        records.append(explicit_record(before, after, JOIN))
        record_pictures.append(picture)

    def change(before, after):
        picture = states[after][0]
        if before is not None and states[before][0] != picture:
            before = None                       # another picture's state: from this one bare
        key = (before, after)
        if key not in numbers:
            record = explicit_record(image(before, picture) if before is not None else pictures[picture][0],
                                     image(after, picture), JOIN)
            numbers[key] = NONE if record is None else len(records)
            if record is not None:
                records.append(record)
                record_pictures.append(picture)
        return numbers[key]
    out, full = [], {}
    for tokens, steps_of, blind in zip(ways, commands, blinds):
        own, shown = [], None
        indexed = [(n, t) for n, t in enumerate(tokens) if t[0] in ('bg', 'bg_out', 'figure', 'effect')]
        for place, ((index, token), command) in enumerate(zip(indexed, steps_of)):
            steps = []
            loads = token[0] == 'bg'
            # A figure changed at once and, by the very next command, another as a blind (an animation of two
            # figures, each cel: one off at once, one off as a blind, the next two on likewise): one change,
            # the blind's. The source's first takes no time; the MSX's took 16 to 24 frames each, 160 over the
            # eight of the stabbing (2026-11-26, the whole-route comparison). Its timing over its look: the
            # first figure goes with the blind too.
            if shown is not None and joins_blind(indexed, steps_of, blind, place):
                own.append(dict(token=index, steps=[], state=shown, joined=True))
                continue
            entry = {}
            if token[0] == 'effect' and command.get('steps') and states[command['steps'][0][0]][0] in PSEUDO \
                    and (shown is None or states[shown][0] != states[command['steps'][0][0]][0]):
                loads, entry = True, dict(picture=states[command['steps'][0][0]][0])
            for k, (state, frames) in enumerate(command.get('steps', [])):
                if loads and k == 0:
                    shown = None                    # a new picture: no figures yet
                # a blind shows (or takes off) the figure; the frames of its animation follow at once
                steps.append((change(shown, state), frames, blind.get(index) if k == 0 else None))
                full.setdefault(state, change(None, state))
                shown = state
            if token[0] == 'effect':
                effect = token[1]
                if effect in (EFFECT_DISSOLVE_TEXT, gg_scene.EFFECT_DISSOLVE):
                    entry['show'] = SHOW_DISSOLVE
                    if not steps:       # $50, or $51 with no end mark
                        steps = [(NONE, gg_scene.DISSOLVE_STAY, None)] * gg_scene.DISSOLVE_STEPS
                elif effect == EFFECT_WHITE:
                    entry['show'], steps = SHOW_WHITE, [(NONE, 0, None)]
                elif effect == EFFECT_WIPE:
                    entry['show'], steps = SHOW_WIPE, [(red[command['wipe']], 0, None)]
            own.append(dict(entry, token=index, steps=steps, state=shown))   # the figures stay after a fade-out
        out.append(own)
    script = gg_scene.curtain_effect(source).load(rom)['script'] if curtained else []
    defines = dict(DISSOLVE_ROWS=list(dissolve_rows()),
                   CURTAIN_MOST=max(CURTAIN_SPLIT[1:]), CURTAIN_STEPS=max(1, len(script)),
                   CURTAIN_SCRIPT='{' + ','.join(f'{delay},{CURTAIN_CELS[cel]}' for delay, cel in script or [(0, 0)]) + '}')
    report = dict(states=len(states), figure_states=len(with_figures),
                  pictures_with_figures=sorted({states[n][0] for n in with_figures}))
    return dict(pictures=pictures, records=records, record_pictures=record_pictures, commands=out, full=full,
                states=states, covered=covered, snowy=snowy,
                images=images, curtains=curtains, defines=defines, report=report)


# The curtains' script ($03:D575) names a side's cel: 0 / 1 the left's, 3 / 4 the right's; as side << 4 | cel
# (1 or 2; 0 is the blank) for the runtime.
CURTAIN_CELS = {0: 0x01, 1: 0x02, 3: 0x11, 4: 0x12}


def fit_together(images, count=msx_picture.PICTURE_COLORS):
    """256 x 224 pictures fitted together to `count` picture entries (msx_picture.palette over all their pixels,
    each drawn by msx_picture.render): (indices of each (212, 256), the entries as 3-bit levels)."""
    crops = [msx_picture.crop(image) for image in images]
    colors = msx_picture.palette(crops, count)
    colors += [(0, 0, 0)] * (count - len(colors))
    return [msx_picture.render(c, colors) for c in crops], colors


# The guest room's curtains ($30) as a palette animation: entries for the room, the left curtain and the right
# curtain (the blown snow's entry after them).
CURTAIN_SPLIT = (6, 3, 3)
CURTAIN_CHANGE = 3                      # the weight of a side's change between its cels in its fitting


def curtain_fit(images, split=CURTAIN_SPLIT, seed=0):
    """The guest room with its curtains as a palette animation (2026-11-25, the user's wish: their motion over
    the room's colours). The source's script only swaps each side between its cels 1 and 2 (it starts from the
    blank for a few frames), so a pixel that differs between a side's two cels takes one of that side's
    entries, whose colours the runtime swaps with the cel, and every other pixel one of the room's. Each group
    is fitted by weighted k-means in weighted() space (pairs of colours for a side) and each entry snapped to
    the 3-bit colour nearest its pixels. images: the 9 state pictures (RGB, 256 x 224; 3 x left cel + right
    cel, cels blank, 1, 2). Returns (indices (212, 256), the entries' 3-bit colours with both sides at cel 1,
    [(first entry, [colours at cel 1, colours at cel 2]) for the left side and the right]). The room is fitted as
    every other picture since 2026-12-13 (msx_picture.palette and render); the sides keep the k-means of their pairs."""
    crop = slice(msx_picture.CROP_TOP, msx_picture.CROP_TOP + msx_picture.HEIGHT)
    rgb = np.stack([np.asarray(image.convert('RGB'))[crop] for image in images]).astype(np.int64)
    cels = rgb.reshape(3, 3, msx_picture.HEIGHT, msx_picture.WIDTH, 3)[1:, 1:]      # cels 1-2 x 1-2
    left = (cels != cels[:1]).any(axis=(0, 1, 4)) & (cels == cels[:, :1]).all(axis=(0, 1, 4))
    right = (cels != cels[:, :1]).any(axis=(0, 1, 4)) & (cels == cels[:1]).all(axis=(0, 1, 4))
    if ((cels != cels[:1]).any(axis=(0, 1, 4)) & (cels != cels[:, :1]).any(axis=(0, 1, 4))).any():
        raise ValueError('The curtains overlap')
    room = ~(left | right)
    rng = np.random.RandomState(seed)
    indices = np.zeros((msx_picture.HEIGHT, msx_picture.WIDTH), dtype=np.uint8)
    groups = [(room, [cels[0, 0]]), (left, [cels[0, 0], cels[1, 0]]), (right, [cels[0, 0], cels[0, 1]])]
    first, fitted = 0, []
    for (where, states), k in zip(groups, split):
        vectors = np.concatenate([s[where] for s in states], axis=1)                # (n, 3 x states)
        unique, inverse, counts = np.unique(vectors, axis=0, return_inverse=True, return_counts=True)
        space = np.concatenate([weighted(unique[:, 3 * j:3 * j + 3]) for j in range(len(states))], axis=1)
        if len(states) == 2:
            # a side: its pairs as their mean and their change, the change weighed CURTAIN_CHANGE times, so
            # that the entries keep the cels apart (fitted as plain pairs, the left curtain's largest entry
            # was nearly the same in both cels and the curtain hardly moved)
            mean, change = space[:, :3] + space[:, 3:], space[:, :3] - space[:, 3:]
            space = np.concatenate([mean, CURTAIN_CHANGE * change], axis=1)
        labels = kmeans(space, counts.astype(float), min(k, len(unique)), rng)
        colours = []
        for c in range(k):
            members = labels == c
            colours.append([snap3(unique[members, 3 * j:3 * j + 3], counts[members]) if members.any()
                            else (0, 0, 0) for j in range(len(states))])
        if len(states) == 1:
            # the room: its entries and pixels as every other picture's (msx_picture.palette, render; 2026-12-13)
            room_colours = msx_picture.palette([states[0][where]], k)
            room_colours += [(0, 0, 0)] * (k - len(room_colours))
            colours = [[c] for c in room_colours]
            indices[where] = first + msx_picture.render(states[0], room_colours, where)[where]
        else:
            indices[where] = first + labels[inverse.ravel()]
        fitted.append((first, colours))
        first += k
    room_colours = [c[0] for c in fitted[0][1]]
    sides = [(start, [[c[j] for c in colours] for j in range(2)]) for start, colours in fitted[1:]]
    return indices, room_colours + sides[0][1][0] + sides[1][1][0], sides


def kmeans(points, weights, k, rng, rounds=40):
    """Labels of `points` (n, d) in k weighted clusters (k-means++ seeding from `rng`, then Lloyd)."""
    centres = [points[np.argmax(weights)]]
    for _ in range(1, k):
        d = ((points[:, None, :] - np.array(centres)[None]) ** 2).sum(-1).min(1) * weights
        centres.append(points[rng.choice(len(points), p=d / d.sum())] if d.sum() > 0 else points[0])
    centres = np.array(centres, dtype=float)
    for _ in range(rounds):
        labels = ((points[:, None, :] - centres[None]) ** 2).sum(-1).argmin(1)
        for c in range(k):
            members = labels == c
            if members.any():
                centres[c] = (points[members] * weights[members, None]).sum(0) / weights[members].sum()
    return ((points[:, None, :] - centres[None]) ** 2).sum(-1).argmin(1)


def snap3(rgb8, counts):
    """The 3-bit colour (levels) nearest by weighted() to the pixels `rgb8` (n, 3) with `counts`: of the
    levels below and above their mean in each channel."""
    mean = (rgb8 * counts[:, None]).sum(0) / counts.sum() * 7 / 255
    low = np.clip(np.floor(mean), 0, 7).astype(int)
    options = np.array([[low[0] + a, low[1] + b, low[2] + c] for a in (0, 1) for b in (0, 1) for c in (0, 1)])
    options = np.clip(options, 0, 7)
    error = counts @ ((weighted(rgb8)[:, None, :] - weighted(eight_bit(options))[None]) ** 2).sum(-1)
    return tuple(int(v) for v in options[np.argmin(error)])
