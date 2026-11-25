#!/usr/bin/env python3
"""The route's pictures for the MSX runtime (docs/msx.md, stage M4 in progress).

Every background a 'bg' token of the route loads becomes a SCREEN5 bitmap
(msx_picture.convert, still the placeholder fit of M0) with its 13 palette entries.
The pictures stream holds one record per picture, two banks each:
  0      27136 bytes: the bitmap (128 bytes a line, 212 lines)
  27136  39 bytes: the 13 entries as 5-bit levels (red, green, blue), where the fades start
  27175  1 byte: the level the fades run from or to: the largest 5-bit component of the source's palette
         (gg_scene.largest, as the source's fades: a dark picture with a bright colour stays black at a
         fade's start), at least the largest of the 13
  27176  16 bytes: the burn map, the entry a figure makes of each (msx_figures)
  27192  1 byte: the first entry of the figures' inks (13 when the picture has none)
  27193  1 byte: the largest of the 13 (the runtime scales a fade's loss by it over the fade's level, so
         the picture shows through the source's whole fade)
  27194  the guest room's curtains (msx_figures.curtain_fit): per side its first entry and count, then per side
         and cel (1, 2) the 5-bit levels of its entries (CURTAIN_MOST entries' room each); both largest
         levels above count them too
The program's PICTURE takes the record's number. A picture some figure stands on is fitted with the
figures (msx_figures.fit_picture); effects come later.
"""
import json

import msx_figures
import msx_picture
import gg_scene  # noqa: E402  (msx_figures puts converter/gg on the path)

RECORD = 0x8000                     # two 16 KiB banks
LEVELS_AT = msx_picture.WIDTH // 2 * msx_picture.HEIGHT
BURN_AT = LEVELS_AT + 40
INKS_AT = BURN_AT + 16
FITTED_AT = INKS_AT + 1
CURTAIN_AT = FITTED_AT + 1


def level5(level3):
    """A 3-bit palette level as the 5-bit level the fades start from (msx_text's LUT maps it back)."""
    return (level3 * 31 + 3) // 7


def five_to_three():
    """The runtime's table from a faded 5-bit level to the 3-bit palette level."""
    return [(v * 7 + 15) // 31 for v in range(32)]


EFFECT_PICTURES = {gg_scene.EFFECT_RED_NOISE: gg_scene.RED_NOISE, gg_scene.EFFECT_BLOOD: gg_scene.BLOOD}


def pictures(tokens, seen=None):
    """The backgrounds the tokens load, in order of first use, and the pictures their effects make (the red
    noise, the blood: msx_figures.PSEUDO). seen: those of the ways before, extended."""
    seen = [] if seen is None else seen
    for token in tokens:
        picture = token[1] if token[0] == 'bg' else EFFECT_PICTURES.get(token[1]) if token[0] == 'effect' else None
        if picture is not None and picture not in seen:
            seen.append(picture)
    return seen


def picture_path(source, picture):
    manifest = json.loads((source / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    resource = next(r for r in manifest['resources'] if r['gfx_id'] == picture)
    primary = next(v for v in resource['variants'] if v['role'] == 'primary')
    return source / primary['output'][0]


def record(bitmap, colors, burn=None, inks=msx_picture.PICTURE_COLORS, maximum=0, curtains=None):
    """curtains: msx_figures.curtain_fit's sides (the guest room's): CURTAIN_AT gets each side's first entry and
    count, then per side and cel (1, 2) its entries' 5-bit levels, msx_figures.CURTAIN_SPLIT's most each."""
    levels = [level5(v) for c in colors[:msx_picture.PICTURE_COLORS] for v in c]
    data = bytearray(RECORD)
    data[:len(bitmap)] = bitmap
    data[LEVELS_AT:LEVELS_AT + len(levels)] = bytes(levels)
    swapped = []
    if curtains:
        most = max(msx_figures.CURTAIN_SPLIT[1:])
        table = bytearray()
        for first, cels in curtains:
            table += bytes([first, len(cels[0])])
        for first, cels in curtains:
            for colours in cels:
                part = [level5(v) for c in colours for v in c]
                swapped += part
                table += bytes(part) + bytes(3 * most - len(part))
        data[CURTAIN_AT:CURTAIN_AT + len(table)] = table
    data[LEVELS_AT + len(levels)] = max([maximum] + levels + swapped)
    data[BURN_AT:BURN_AT + 16] = bytes(burn if burn is not None else range(16))
    data[INKS_AT] = inks
    data[FITTED_AT] = max(levels + swapped) if levels else 0
    return bytes(data)


def build(source, output, ways, rom, blinds=None):
    """Write pictures.bin and figures.bin into output; returns ({picture: record number}, data, report,
    figures (msx_figures.build; ways: the token lists of route_text.ways(), or the route's alone; blinds:
    msx_figures.blinds of each))."""
    output.mkdir(parents=True, exist_ok=False)
    if ways and isinstance(ways[0], tuple):
        ways, blinds = [ways], [blinds or {}]
    used = []
    for tokens in ways:
        pictures(tokens, used)
    figures = msx_figures.build(source, rom, ways, used, blinds)
    found = gg_scene.resources(source)
    data = bytearray()
    for picture in used:
        indices, colors, burn, inks = figures['pictures'][picture]
        data += record(msx_picture.pack(indices.tolist()), colors, burn, inks,
                       gg_scene.largest(picture, rom, found), figures['curtains'].get(picture))
    (output / 'pictures.bin').write_bytes(data)
    (output / 'figures.bin').write_bytes(figures['data'])
    report = dict(pictures=used, bytes=len(data), figures=figures['report'])
    (output / 'scene.json').write_text(json.dumps(report, indent=2, default=int) + '\n')
    return {p: k for k, p in enumerate(used)}, bytes(data), report, figures
