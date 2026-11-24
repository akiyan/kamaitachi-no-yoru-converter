#!/usr/bin/env python3
"""The route's pictures for the MSX runtime (docs/msx.md, stage M4 in progress).

Every background a 'bg' token of the route loads becomes a SCREEN5 bitmap
(msx_picture.convert, still the placeholder fit of M0) with its 13 palette entries.
The pictures stream holds one record per picture, two banks each:
  0      27136 bytes: the bitmap (128 bytes a line, 212 lines)
  27136  39 bytes: the 13 entries as 5-bit levels (red, green, blue), where the fades start
  27175  1 byte: their largest level (the fades' end)
The program's PICTURE takes the record's number. Figures and effects come later.
"""
import json

import msx_picture

RECORD = 0x8000                     # two 16 KiB banks
LEVELS_AT = msx_picture.WIDTH // 2 * msx_picture.HEIGHT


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


def record(bitmap, colors):
    levels = [level5(v) for c in colors[:msx_picture.PICTURE_COLORS] for v in c]
    data = bytearray(RECORD)
    data[:len(bitmap)] = bitmap
    data[LEVELS_AT:LEVELS_AT + len(levels)] = bytes(levels)
    data[LEVELS_AT + len(levels)] = max(levels) if levels else 0
    return bytes(data)


def build(source, output, tokens):
    """Write pictures.bin into output; returns ({picture: record number}, data, report)."""
    from PIL import Image
    output.mkdir(parents=True, exist_ok=False)
    used = pictures(tokens)
    data = bytearray()
    for picture in used:
        bitmap, colors = msx_picture.convert(Image.open(picture_path(source, picture)))
        data += record(bitmap, colors)
    (output / 'pictures.bin').write_bytes(data)
    report = dict(pictures=used, bytes=len(data))
    (output / 'scene.json').write_text(json.dumps(report, indent=2) + '\n')
    return {p: k for k, p in enumerate(used)}, bytes(data), report
