#!/usr/bin/env python3
"""SFC pictures as MSX SCREEN5 bitmaps (256x212, 4 bits per pixel, 16 of 512 colours; docs/msx.md).

The source's 256x224 picture loses 6 lines at the top and 6 at the bottom, and its colours go to
PICTURE_COLORS palette entries of the V9958's 3-bit levels; entries 13-15 stay for the text.

Since 2026-12-13 the fit is the Mega Drive's of 2026-12-11 (targets/md/engine/scripts/genback.py,
docs/backgrounds.md), on the one palette a screen has here (the user: "背景の変換のクオリティ向上、メガドライブ
側でゼロベースで行って改善したのでMSXでもトライしてほしい"):
- the colours are what the screen shows for the 512 colours: the 3-bit levels as openMSX draws them
  ((v x 255 + 3) / 7, the recordings' scripts/msx_capture.py), mixed as light and measured in OKLab;
- each pixel is the mix of a pair of the palette's entries nearest the source with the least grain
  (genback.Mixer), its share thresholded by an 8x8 Bayer matrix over the whole screen;
- the entries are chosen on the 512 colours by genback's local search (optimise_palette), seeded by
  weighted k-means++ in OKLab: no rounding of centres, so no two entries collapse into one.
Until then it was a median cut without dither (the placeholder of stage M0): the dark pictures lost their
gradations and the faint tints went to steps of flat colour.
"""
import importlib.util
from pathlib import Path

WIDTH, HEIGHT = 256, 212
SOURCE_HEIGHT = 224
CROP_TOP = (SOURCE_HEIGHT - HEIGHT) // 2
PICTURE_COLORS = 13
TEXT_SHADOW, TEXT_INK = 14, 15
# 3-bit levels of the text's entries (red, green, blue)
TEXT_SELECTED = 13
# the selected alternative's pink is the source's (27, 15, 19) in 5 bits
TEXT_COLORS = {TEXT_SELECTED: (6, 3, 4), TEXT_SHADOW: (0, 0, 0), TEXT_INK: (7, 7, 7)}
# the palette while no picture is shown: black, and the text's entries
TEXT_PALETTE = [(0, 0, 0)] * 13 + [TEXT_COLORS[k] for k in (TEXT_SELECTED, TEXT_SHADOW, TEXT_INK)]


def level(value):
    """An 8-bit component as a 3-bit V9958 palette level."""
    return min(7, max(0, (value * 7 + 127) // 255))


def pack(indices, width=WIDTH):
    """Rows of palette indices (0-15) as SCREEN5 bytes: the left pixel in the high nibble."""
    if width % 2:
        raise ValueError('SCREEN5 rows hold pixel pairs')
    out = bytearray()
    for row in indices:
        if len(row) != width:
            raise ValueError(f'Row of {len(row)} pixels, expected {width}')
        for x in range(0, width, 2):
            a, b = row[x], row[x + 1]
            if not (0 <= a < 16 and 0 <= b < 16):
                raise ValueError('Palette index out of range')
            out.append(a << 4 | b)
    return bytes(out)


def palette_bytes(colors):
    """16 (red, green, blue) 3-bit entries as 48 bytes for the runtime's PALETTE."""
    if len(colors) != 16:
        raise ValueError('SCREEN5 has 16 palette entries')
    return [v for c in colors for v in c]


_GENBACK = None
SEED = 1
# The grain's weights in the pair error (genback.Mixer). The Mega Drive's (0.1, 1.0) mixed many greys of
# 13 entries out of a pink and a cyan, and their dots showed as a cyan cast over the bathroom's warm grey
# wall and the snow; twice the weight of the dots' colour difference halves that colour grain over ten
# pictures (2026-12-13) for a little of the blurred error (dE2.5 median 0.66 -> 0.73; the median cut's 2.03).
NOISE, CHROMA_NOISE = 0.1, 2.0


def genback():
    """The Mega Drive's background quantizer (its colour model, pair mixer and palette search)."""
    global _GENBACK
    if _GENBACK is None:
        path = Path(__file__).resolve().parents[2] / 'targets/md/engine/scripts/genback.py'
        spec = importlib.util.spec_from_file_location('genback_for_msx', path)
        _GENBACK = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_GENBACK)
    return _GENBACK


def shown(level3):
    """3-bit levels as the 8-bit values the screen shows (openMSX)."""
    import numpy as np
    return (np.asarray(level3) * 255 + 3) // 7


def colours():
    """The 512 colours: (levels (512, 3), shown 8-bit (512, 3), light, OKLab, neighbours)."""
    gb = genback()
    import numpy as np
    steps = np.array([(r, g, b) for r in range(8) for g in range(8) for b in range(8)])
    rgb = shown(steps).astype(np.float64)
    light = gb.light(rgb)
    return steps, rgb, light, gb.oklab(light), gb._neighbours(steps)


def bayer():
    """The 8x8 Bayer thresholds over the MSX rows (212, 256)."""
    import numpy as np
    m = genback().bayer(8)
    return np.tile(m, (HEIGHT // 8 + 1, WIDTH // 8))[:HEIGHT, :WIDTH]


def crop(image):
    import numpy as np
    if image.size != (WIDTH, SOURCE_HEIGHT):
        raise ValueError(f'Expected a {WIDTH}x{SOURCE_HEIGHT} picture, got {image.size}')
    return np.asarray(image.convert('RGB'))[CROP_TOP:CROP_TOP + HEIGHT]


def render(rgb, candidates, where=None, thresholds=None):
    """Indices (212, 256) of `rgb` (212, 256, 3) drawn with the colours `candidates` (3-bit levels, their
    index each): every pixel the pair nearest it (genback.Mixer, dark entry first) thresholded by the
    Bayer matrix. where: only these pixels (the rest 0)."""
    import numpy as np
    gb = genback()
    rgb = np.asarray(rgb)
    where = np.ones(rgb.shape[:2], bool) if where is None else where
    thresholds = bayer() if thresholds is None else thresholds
    out = np.zeros(rgb.shape[:2], np.uint8)
    if not where.any():
        return out
    keys = rgb[where].astype(np.int64)
    keys = keys[:, 0] << 16 | keys[:, 1] << 8 | keys[:, 2]
    unique, inverse = np.unique(keys, return_inverse=True)
    pixels = np.stack([unique >> 16, unique >> 8 & 255, unique & 255], 1).astype(np.float64)
    light = gb.light(shown(candidates).astype(np.float64))
    lab = gb.oklab(light)
    mixer = gb.Mixer(pixels, light, lab, NOISE, CHROMA_NOISE)
    _, i, j, t = mixer.best(np.arange(len(candidates)))
    swap = lab[i, 0] > lab[j, 0]
    lo, hi, share = np.where(swap, j, i), np.where(swap, i, j), np.where(swap, 1 - t, t)
    pick = np.where(share[inverse.ravel()] > thresholds[where], hi[inverse.ravel()], lo[inverse.ravel()])
    out[where] = pick
    return out


def palette(rgbs, count, weights=None):
    """`count` 3-bit colours for the pixels of the images `rgbs` ((n, 3) each, 8-bit), by genback's local
    search on the 512 colours (the error of the best pair of entries for each colour, weighed by its
    pixels), seeded by weighted k-means++ in OKLab."""
    import numpy as np
    gb = genback()
    steps, rgb, light, lab, neighbours = colours()
    pixels = np.concatenate([np.asarray(p).reshape(-1, 3) for p in rgbs]).astype(np.int64)
    keys = pixels[:, 0] << 16 | pixels[:, 1] << 8 | pixels[:, 2]
    unique, counts = np.unique(keys, return_counts=True)
    source = np.stack([unique >> 16, unique >> 8 & 255, unique & 255], 1).astype(np.float64)
    mixer = gb.Mixer(source, light, lab, NOISE, CHROMA_NOISE)
    weight = counts.astype(np.float64)
    nearest = ((mixer.lab[:, None] - lab[None]) ** 2).sum(2).argmin(1)
    pool = list(dict.fromkeys(nearest[np.argsort(-weight, kind='stable')[:48]].tolist()))
    seed = gb._seed_palette(mixer.lab, weight, count, lab, np.random.RandomState(SEED))
    chosen = gb.optimise_palette(mixer, weight, seed, neighbours=neighbours, pool=pool)
    return [tuple(int(v) for v in steps[c]) for c in chosen]


def fit(image, count=PICTURE_COLORS):
    """A 256x224 PIL image cropped to the MSX rows and fitted to `count` entries: (indices (212, 256) uint8,
    the entries as 3-bit levels, padded with black to `count`)."""
    rgb = crop(image)
    colors = palette([rgb], count)
    colors += [(0, 0, 0)] * (count - len(colors))
    return render(rgb, colors), colors


def convert(image):
    """A 256x224 PIL image as (packed bitmap, 16 palette entries)."""
    indices, colors = fit(image)
    return pack(indices.tolist()), colors + [TEXT_COLORS[k] for k in (13, TEXT_SHADOW, TEXT_INK)]
