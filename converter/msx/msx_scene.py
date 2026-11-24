#!/usr/bin/env python3
"""The route's pictures for the MSX runtime (docs/msx.md, stage M4 in progress).

Every background a 'bg' token of the route loads becomes a SCREEN5 bitmap
(msx_picture.convert, still the placeholder fit of M0) with its 13 palette entries.
The pictures stream holds one record per picture, two banks each:
  0      27136 bytes: the bitmap (128 bytes a line, 212 lines)
  27136  39 bytes: the 13 entries as 5-bit levels (red, green, blue), where the fades start
  27175  1 byte: their largest level (the fades' end)
  27176  16 bytes: the burn map, the entry a figure makes of each (msx_figures)
  27192  1 byte: the first entry of the figures' inks (13 when the picture has none)
The program's PICTURE takes the record's number. A picture some figure stands on is fitted with the
figures (msx_figures.fit_picture); effects come later.
"""
import json

import msx_figures
import msx_picture

RECORD = 0x8000                     # two 16 KiB banks
LEVELS_AT = msx_picture.WIDTH // 2 * msx_picture.HEIGHT
BURN_AT = LEVELS_AT + 40
INKS_AT = BURN_AT + 16


def level5(level3):
    """A 3-bit palette level as the 5-bit level the fades start from (msx_text's LUT maps it back)."""
    return (level3 * 31 + 3) // 7


def five_to_three():
    """The runtime's table from a faded 5-bit level to the 3-bit palette level."""
    return [(v * 7 + 15) // 31 for v in range(32)]


def pictures(tokens):
    """The backgrounds the tokens load, in order of first use."""
    seen = []
    for token in tokens:
        if token[0] == 'bg' and token[1] not in seen:
            seen.append(token[1])
    return seen


def picture_path(source, picture):
    manifest = json.loads((source / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    resource = next(r for r in manifest['resources'] if r['gfx_id'] == picture)
    primary = next(v for v in resource['variants'] if v['role'] == 'primary')
    return source / primary['output'][0]


def record(bitmap, colors, burn=None, inks=msx_picture.PICTURE_COLORS):
    levels = [level5(v) for c in colors[:msx_picture.PICTURE_COLORS] for v in c]
    data = bytearray(RECORD)
    data[:len(bitmap)] = bitmap
    data[LEVELS_AT:LEVELS_AT + len(levels)] = bytes(levels)
    data[LEVELS_AT + len(levels)] = max(levels) if levels else 0
    data[BURN_AT:BURN_AT + 16] = bytes(burn if burn is not None else range(16))
    data[INKS_AT] = inks
    return bytes(data)


def build(source, output, tokens, rom, blind=None):
    """Write pictures.bin and figures.bin into output; returns ({picture: record number}, data, report,
    figures (msx_figures.build; blind: msx_figures.blinds))."""
    output.mkdir(parents=True, exist_ok=False)
    used = pictures(tokens)
    figures = msx_figures.build(source, rom, tokens, used, blind)
    data = bytearray()
    for picture in used:
        indices, colors, burn = figures['pictures'][picture]
        inks = msx_figures.FIGURE_PICTURE_COLORS if burn != list(range(16)) else msx_picture.PICTURE_COLORS
        data += record(msx_picture.pack(indices.tolist()), colors, burn, inks)
    (output / 'pictures.bin').write_bytes(data)
    (output / 'figures.bin').write_bytes(figures['data'])
    report = dict(pictures=used, bytes=len(data), figures=figures['report'])
    (output / 'scene.json').write_text(json.dumps(report, indent=2, default=int) + '\n')
    return {p: k for k, p in enumerate(used)}, bytes(data), report, figures
