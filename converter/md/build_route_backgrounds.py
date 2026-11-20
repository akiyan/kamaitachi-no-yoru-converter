#!/usr/bin/env python3
"""Convert only the resolved route's original backgrounds into MD tile resources."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'targets/md/engine'
TILE_INDEX_MASK = 0x07FF
BACKGROUND_CELLS = 32 * 28


def silhouette_backgrounds(route):
    """Reserve ink whenever a source load can draw onto a background."""
    required, current, black, pending = set(), 1, False, False
    for item in route['events']:
        e = item['event']; t = e.get('token', 0)
        if t in (0x1028, 0x102A): black = True
        elif t in (0x1027, 0x1029):
            current = e['arguments'][1]['value']
            if pending: required.add(current)
            pending, black = False, False
        elif 0x102B <= t <= 0x1036:
            load = t <= 0x1033 if t >= 0x1031 else t % 2 == 1
            if load:
                if black: pending = True
                else: required.add(current)
    return required


def conversion_settings(profile, raw_id, needs_silhouette):
    settings = dict(profile['defaults'], **profile['backgrounds'].get(str(raw_id), {}))
    settings['darken'] *= settings.pop('gain', 1.0)
    settings['silhouette_colors'] = 3 if needs_silhouette else 0
    settings.pop('dedup', None)
    return settings


def build(route_path, decode, output, background_art=None):
    if background_art is not None and not background_art.is_dir():
        raise ValueError(f"Background art directory does not exist: {background_art}")
    route = json.loads(route_path.read_text())
    transition_timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    tuning = json.loads((ROOT / 'data/config/background-tuning.json').read_text())
    needs_silhouette = silhouette_backgrounds(route)
    ids = sorted({e['event']['arguments'][1]['value'] for e in route['events']
                  if e['event'].get('token') in (0x1027, 0x1029)})
    spec = importlib.util.spec_from_file_location('genback', ENGINE / 'scripts/genback.py')
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    manifest = json.loads((decode / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    resources = {r['gfx_id']: r for r in manifest['resources']}
    rom = (decode / 'original.smc').read_bytes()
    if len(rom) % 32768 == 512: rom = rom[512:]
    def source_fade_max(resource, luma=False):
        offset = int(resource['palette_pointer']['file_offset'].replace('$', ''), 16)
        size = resource['palette']['color_count'] * 2
        data = rom[offset + 1:offset + 1 + size]
        colors = [int.from_bytes(data[i:i+2], 'little') for i in range(0, size, 2)]
        if luma:
            # $03:C321 luminance index, then $5F:E9DC output-color lookup.
            indices = [((5*(c&31) + 10*((c>>5)&31) + 2*((c>>10)&31)) >> 3) & ~1 for c in colors]
            colors = [int.from_bytes(rom[0x2FE9DC+i:0x2FE9DE+i], 'little') for i in indices]
        return max((c >> shift) & 31 for c in colors for shift in (0, 5, 10))

    output.mkdir(parents=True, exist_ok=True)
    previews = output / 'previews'
    previews.mkdir(exist_ok=True)
    blob, maps, pals, offsets, entries, counts, nsils = bytearray(), [], [], [], [], [], []
    for raw_id in ids:
        primary = next(v for v in resources[raw_id]['variants'] if v['role'] == 'primary')
        source = decode / primary['output'][0]
        settings = conversion_settings(tuning, raw_id, raw_id in needs_silhouette)
        source_kind = 'rom'
        name = settings.get('name')
        if background_art is not None and name:
            for prefix in ('blur_', 'hires_', ''):
                candidate = background_art / f'{prefix}{name}.png'
                if candidate.is_file():
                    source, source_kind = candidate, 'user-art'
                    break
        source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
        cache = output / f'cache-{raw_id:03d}.json'
        sil_colors = gen.SIL_PAL3 if settings['silhouette_colors'] else None
        params = dict(version=2, converter_sha256=hashlib.sha256((ENGINE / 'scripts/genback.py').read_bytes()).hexdigest(), source_sha256=source_sha, settings=settings, silhouette_rgb=sil_colors)
        cached = json.loads(cache.read_text()) if cache.exists() else None
        if cached and cached['params'] == json.loads(json.dumps(params)):
            tiles = bytes.fromhex(cached['tiles'])
            tilemap, palette = cached['tilemap'], cached['palette']
        else:
            candidates = []
            pal0 = settings['palette']
            for use_pal0 in ((False,) if pal0 == 'off' else (True,) if pal0 == 'on' else (False, True)):
                kwargs = {k: settings[k] for k in ('resampling', 'flatramp', 'flat_thr', 'ramp_lam', 'ramp_sat', 'neutralize') if k in settings}
                tb, tm, pal = gen.process(str(source), settings['darken'], sil_colors=sil_colors, use_pal0=use_pal0, **kwargs)
                unique, total = gen.bg_palette_unique(pal, len(sil_colors or []), use_pal0)
                candidates.append((unique, not use_pal0, tb, tm, pal))
            _, _, tiles, tilemap, palette = max(candidates, key=lambda c: c[:2])
            tilemap = [int(v) for v in tilemap]
            palette = [[int(v) for v in row] for row in palette]
            cache.write_text(json.dumps(dict(params=params, tiles=tiles.hex(), tilemap=tilemap, palette=palette)))
        # Keep all cell attributes, including flip bits, independent of the shared ROM pattern.
        indices = [word & TILE_INDEX_MASK for word in tilemap]
        tiles, indices = gen.dedup_tiles(tiles, indices)
        tilemap = [(word & ~TILE_INDEX_MASK) | index for word, index in zip(tilemap, indices)]
        tile_count = len(tiles)//32
        counts.append(tile_count)
        nsils.append(settings['silhouette_colors'])
        offsets.append(len(blob)//32)
        blob.extend(tiles)
        maps.append(tilemap)
        pals.append(palette)
        # Preview exactly the produced MD tile indices and 3-bit/channel palette.
        pixels = []
        for y in range(224):
            for x in range(256):
                cell = tilemap[(y//8)*32+x//8]
                pos = (cell & 0x7FF)*32+(y%8)*4+(x%8)//2
                color = (tiles[pos] >> (0 if x%2 else 4)) & 15
                word = palette[(cell>>13)&3][color]
                pixels.append(tuple(((word>>shift)&7)*255//7 for shift in (1,5,9)))
        preview = Image.new('RGB', (256,224));preview.putdata(pixels)
        preview.save(previews / f'background-{raw_id:03d}.png')
        vram_tiles = BACKGROUND_CELLS if settings['silhouette_colors'] else tile_count
        entries.append(dict(source_load_frames=transition_timing['backgrounds'].get(str(raw_id), 14), source_fade_max=source_fade_max(resources[raw_id]), source_fade_luma_max=source_fade_max(resources[raw_id], True), source_kind=source_kind, source_file=source.name, sfc_id=raw_id, md_id=len(entries), source_sha256=source_sha, tiles=tile_count, vram_tiles=vram_tiles, settings=settings))
        print(f'BG {raw_id:03d}: {len(tiles)} bytes', flush=True)
    if len(blob)//32 > 65535: raise ValueError('Tile offsets exceed u16; change resource ABI first')
    count = len(ids)
    max_vram_tiles = max(entry['vram_tiles'] for entry in entries)
    (output / 'back_tiles.bin').write_bytes(blob)
    (output / 'back_img.h').write_text('#ifndef _BACK_IMG_H_\n#define _BACK_IMG_H_\n#include <genesis.h>\n'
        f'#define BACK_W 32\n#define BACK_H 28\n#define BACK_IMAGES {count}\n#define BACK_MAXTILES {max_vram_tiles}\n'
        '#define BACK_PACKED_TILES 1\n'
        'extern const u16 back_map[BACK_IMAGES][BACK_W * BACK_H];\nextern const u16 back_pal[BACK_IMAGES][4][16];\n'
        'extern const u16 back_numtiles[BACK_IMAGES], back_tileoffset[BACK_IMAGES], back_nsil[BACK_IMAGES];\n'
        'extern const char *const back_name[BACK_IMAGES];\n#endif\n')
    def numbers(values): return '{'+','.join(str(v) for v in values)+'}'
    lines = ['#include "back_img.h"', f'const u16 back_numtiles[BACK_IMAGES] = {numbers(counts)};',
             f'const u16 back_tileoffset[BACK_IMAGES] = {numbers(offsets)};',
             f'const u16 back_nsil[BACK_IMAGES] = {numbers(nsils)};',
             'const char *const back_name[BACK_IMAGES] = {'+','.join(f'"SFC_{i:03d}"' for i in ids)+'};',
             'const u16 back_pal[BACK_IMAGES][4][16] = {'+','.join('{'+','.join(numbers(r) for r in p)+'}' for p in pals)+'};',
             'const u16 back_map[BACK_IMAGES][BACK_W * BACK_H] = {'+','.join(numbers(m) for m in maps)+'};']
    (output / 'back_img.c').write_text('\n'.join(lines)+'\n')
    (output / 'manifest.json').write_text(json.dumps(dict(format='kamaitachi-md-backgrounds', version=3,
        tuning=tuning, route=route['route'], tiles_bytes=len(blob), resources=entries), indent=2)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('route', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--decode', type=Path, default=ROOT / 'decoder')
    p.add_argument('--background-art', type=Path, help='Optional user-provided tuned images; blur_NAME, hires_NAME, NAME precedence')
    a = p.parse_args()
    build(a.route, a.decode, a.output, a.background_art)
