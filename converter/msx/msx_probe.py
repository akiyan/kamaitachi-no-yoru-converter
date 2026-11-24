#!/usr/bin/env python3
"""The M0 probe screen (docs/msx.md): the route's first picture and its first glyphs.

It exercises every part the later stages build on: data banks through the page 2
window, the palette, a CPU write to VRAM page 1, HMMM to page 0 and LMMC with TIMP.
"""
import json

import msx_picture
import msx_text


def first_picture(tokens):
    return next(t[1] for t in tokens if t[0] == 'bg')


def picture_path(source, picture):
    manifest = json.loads((source / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    resource = next(r for r in manifest['resources'] if r['gfx_id'] == picture)
    primary = next(v for v in resource['variants'] if v['role'] == 'primary')
    return source / primary['output'][0]


def build(source, output, tokens, glyphs):
    """Write picture.bin and glyphs.bin into output; returns (streams, defines, report)."""
    from PIL import Image
    output.mkdir(parents=True, exist_ok=False)
    picture = first_picture(tokens)
    bitmap, colors = msx_picture.convert(Image.open(picture_path(source, picture)))
    after = tokens[next(k for k, t in enumerate(tokens) if t[0] == 'bg'):]
    records, count = msx_text.sample(after, glyphs)
    (output / 'picture.bin').write_bytes(bitmap)
    (output / 'glyphs.bin').write_bytes(records)
    report = dict(picture=picture, palette=colors, glyphs=count, picture_bytes=len(bitmap))
    (output / 'probe.json').write_text(json.dumps(report, indent=2) + '\n')
    streams = {'picture': bitmap, 'glyphs': records}
    defines = dict(PALETTE=msx_picture.palette_bytes(colors), PICTURE_BYTES=len(bitmap),
                   GLYPH_COUNT=count, GLYPH_W=msx_text.GLYPH_W, GLYPH_H=msx_text.GLYPH_H,
                   GLYPH_RECORD=msx_text.RECORD)
    return streams, defines, report
