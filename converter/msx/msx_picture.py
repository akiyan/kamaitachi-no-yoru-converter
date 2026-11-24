#!/usr/bin/env python3
"""SFC pictures as MSX SCREEN5 bitmaps (256x212, 4 bits per pixel, 16 of 512 colours).

Stage M0 (docs/msx.md): a placeholder fit to check the runtime and the tooling. The
source's 256x224 picture loses 6 lines at the top and 6 at the bottom, and its colours
go to PICTURE_COLORS palette entries of the V9958's 3-bit levels; entries 13-15 stay
for the text. The real fit (palette, dither, figures) is decided in issue M0b.
"""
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


def fit(image, count=PICTURE_COLORS):
    """A 256x224 PIL image cropped to the MSX rows and fitted to `count` entries (median cut, no dither):
    (indices (212, 256) uint8, the entries as 3-bit levels, padded with black to `count`)."""
    import numpy as np
    from PIL import Image
    if image.size != (WIDTH, SOURCE_HEIGHT):
        raise ValueError(f'Expected a {WIDTH}x{SOURCE_HEIGHT} picture, got {image.size}')
    cropped = image.convert('RGB').crop((0, CROP_TOP, WIDTH, CROP_TOP + HEIGHT))
    fitted = cropped.quantize(colors=count, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    raw = fitted.getpalette()[:3 * count]      # shorter when the picture has fewer colours
    colors = [tuple(level(v) for v in raw[k:k + 3]) for k in range(0, len(raw) - 2, 3)]
    colors += [(0, 0, 0)] * (count - len(colors))
    return np.asarray(fitted, dtype=np.uint8).reshape(HEIGHT, WIDTH), colors


def convert(image):
    """A 256x224 PIL image as (packed bitmap, 16 palette entries). Placeholder fit (M0)."""
    indices, colors = fit(image)
    return pack(indices.tolist()), colors + [TEXT_COLORS[k] for k in (13, TEXT_SHADOW, TEXT_INK)]
