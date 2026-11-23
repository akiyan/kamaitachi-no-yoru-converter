#!/usr/bin/env python3
"""Build tile-aligned masks from source OAM images, preserving placement and steps."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from extract_route import route_paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def control(token, args):
    if 0x1031 <= token <= 0x1036:
        return args[0] + ((token-0x1031) % 3)*256, token <= 0x1033
    if 0x102B <= token <= 0x1030:
        return args[1] + ((token-0x102B)//2)*256, token % 2 == 1
    return None


def allocation_slots(rom, control_id):
    # $02:82FA resolves the construction's base frame, then $4B:B306 selects
    # its graphics allocation size. $02:8310/$01:8448 round to 128-unit blocks.
    ptr = int.from_bytes(rom[0x258000+control_id*3:0x258003+control_id*3], 'little')
    offset = (ptr >> 16)*0x8000 + (ptr & 0xFFFF) - 0x8000
    frame = int.from_bytes(rom[offset:offset+2], 'little') & 0x1FFF
    owner = int.from_bytes(rom[0x25B306+frame*2:0x25B308+frame*2], 'little')
    size = int.from_bytes(rom[0x25C340+owner*2:0x25C342+owner*2], 'little')
    slots = min(4, (size + 127)//128)
    if not 1 <= size <= 1024:
        raise ValueError(f'Invalid source silhouette allocation: {control_id}: {size}')
    return slots


# The source draws the figures translucent; the MD burns every other pixel of them (a
# checkerboard over the screen, (x + y) even) and keeps the picture in between.
CHECKER = np.indices((256, 256)).sum(0) % 2 == 0


def solid(color):
    """Blood: what its colour subtracts leaves red (it takes less red than green and blue). The MD
    burns blood whole, and people (the default colour) on every other pixel, as a shadow."""
    red, green, blue = color & 31, color >> 5 & 31, color >> 10 & 31
    return red < green and red < blue


def cells(alpha, whole=False):
    """Cells with burned pixels: [cell, 8 rows of 8 bits, bit 7 = left pixel]."""
    if alpha.shape != (256, 256): raise ValueError('Expected original 256x256 OAM image')
    burn = (alpha != 0) & (True if whole else CHECKER)
    result = []
    for y in range(28):
        for x in range(32):
            tile = burn[y*8:y*8+8, x*8:x*8+8]
            if tile.any():
                rows = [sum(int(tile[r,p]) << (7-p) for p in range(8)) for r in range(8)]
                result.append([y*32+x, rows])
    return result


def build(route_path, decode, output):
    route = json.loads(route_path.read_text())
    rom = (decode / 'original.smc').read_bytes()
    ids = set()
    for events in route_paths(route):
        hidden = False
        for item in events:
            event = item['event']; token = event.get('token', 0)
            if token == 0x1024: hidden = True
            if token == 0x1025: hidden = False
            ref = control(token, [a['value'] for a in event.get('arguments', [])])
            if not hidden and ref: ids.add(ref[0])
    manifest = json.loads((decode / 'out/silhouettes/silhouette_manifest_oam_v000.json').read_text())
    sets = {s['control_input']: s for s in manifest['sets']}
    masks, hashes, resources = [], {}, []
    for raw_id in sorted(ids):
        source = sets[raw_id]; frames = {}
        for frame in source['frames']:
            if frame.get('render_path') != 'direct_oam_selected_bitplane':
                raise ValueError('Stale silhouette masks: regenerate with the OAM bitplane selection fix')
            path = decode / frame['output']
            mask = cells(np.asarray(Image.open(path).convert('RGBA'))[:,:,3], solid(source['silhouette_color_bgr15']))
            digest = hashlib.sha256(json.dumps(mask).encode()).hexdigest()
            if digest not in hashes:
                hashes[digest] = len(masks); masks.append(mask)
            frames[frame['frame_id']] = hashes[digest]
        resources.append(dict(sfc_id=raw_id, allocation_slots=allocation_slots(rom, raw_id), color_bgr15=source['silhouette_color_bgr15'],
            steps=[dict(md_id=frames[s['frame_id']], duration=s['duration_frames']) for s in source['animation']]))
    output.mkdir(parents=True, exist_ok=True)
    count = len(masks)
    # The masks go to the mapper pages with the background they are drawn on
    # (targets/md/engine/scripts/rom_banks.py), so they are written as data here:
    # one big-endian SilCell {u16 cell; u8 rows[8]} after another.
    blob = b''.join(struct.pack('>H8B', cell, *rows) for mask in masks for cell, rows in mask)
    header = '#ifndef _SILHOUETTE_IMG_H_\n#define _SILHOUETTE_IMG_H_\n#include <genesis.h>\n'
    header += f'typedef struct {{ u16 cell; u8 rows[8]; }} SilCell;\n#define SIL_COUNT {count}\n'
    header += 'extern const u16 sil_ncells[SIL_COUNT];\nextern const char* const sil_name[SIL_COUNT];\n'
    header += '#endif\n'
    lines = ['#include "silhouette_img.h"',
             'const u16 sil_ncells[SIL_COUNT] = {'+','.join(str(len(m)) for m in masks)+'};',
             'const char* const sil_name[SIL_COUNT] = {'+','.join(f'"OAM_{i}"' for i in range(count))+'};']
    (output/'silhouette_img.h').write_text(header)
    (output/'silhouette_img.c').write_text('\n'.join(lines)+'\n')
    (output/'silhouette_masks.bin').write_bytes(blob)
    result = dict(format='kamaitachi-md-silhouettes', version=4, resources=resources,
                  masks=count, mask_bytes=len(blob), mask_cells=[len(m) for m in masks],
                  limitations=['224-line viewport clips lower 32 OAM lines', 'MD blue palette approximates SFC color subtraction'])
    (output/'silhouettes.json').write_text(json.dumps(result, indent=2)+'\n')
    print(f'{len(ids)} controls, {count} unique masks, {result["mask_bytes"]} bytes')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('route', type=Path); p.add_argument('output', type=Path)
    p.add_argument('--decode', type=Path, default=ROOT/'decoder')
    a=p.parse_args(); build(a.route, a.decode, a.output)
