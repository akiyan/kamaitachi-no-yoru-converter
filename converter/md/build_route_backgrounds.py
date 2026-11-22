#!/usr/bin/env python3
"""Convert the resolved route's original backgrounds (and the power-on launcher's) into MD tile resources."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from extract_route import branch_prefix, picture_ids, route_paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'targets/md/engine'
TILE_INDEX_MASK = 0x07FF
BACKGROUND_CELLS = 32 * 28


def silhouette_backgrounds(route):
    """Reserve ink whenever a source load can draw onto a background; ('vignette', id, variant) is
    the copy shown while that flashback vignette is on (vignette_backgrounds)."""
    required = set()
    for events in route_paths(route):
        required |= _silhouette_backgrounds(events)
    return required


def _silhouette_backgrounds(events):
    return {picture for picture, _, people, _ in _pictures(events) if people}


def _pictures(events):
    """Each showing of a picture and each person drawn on one: (picture, index of the transition
    that showed it, whether people are on it, their BGR15 color of $103C-$103E or None)."""
    current, at, black, pending, vignette = 1, -1, False, False, None
    tint = pending_tint = None              # $103C blue, $103D green, $103E red: for the next person loaded
    for index, item in enumerate(events):
        e = item['event']; t = e.get('token', 0)
        if t == 0x103A and e['arguments'][0]['value'] in VIGNETTE_EFFECTS: vignette = VIGNETTE_EFFECTS[e['arguments'][0]['value']]
        elif t == 0x103A and e['arguments'][0]['value'] == 0: vignette = None
        elif t in (0x1028, 0x102A): black = True
        elif t in (0x1027, 0x1029):
            current = e['arguments'][1]['value']
            if vignette is not None: current = ('vignette', current, vignette)
            at = index
            yield current, at, pending, pending_tint
            pending, black, pending_tint = False, False, None
        elif 0x103C <= t <= 0x103E:
            shift = 10 - 5 * (t - 0x103C)
            tint = (tint or 0) & ~(31 << shift) | min(e['arguments'][0]['value'], 31) << shift
        elif 0x102B <= t <= 0x1036:
            load = t <= 0x1033 if t >= 0x1031 else t % 2 == 1
            if load:
                if black:
                    pending = True
                    if pending_tint is None: pending_tint = tint
                else: yield current, at, True, tint
                tint = None


def silhouette_copies(route):
    """(pictures that reserve ink in place, pictures with a second copy that does).

    The ink takes three colors of a picture. So a picture that the route, or a branch that rejoins
    it, shows without people keeps all its colors when only a branch with an ending of its own puts
    people on it: that branch shows a copy with the ink (port_route.py, "ink_of")."""
    shared, endings = [route['events']], []
    for branch in route.get('branches', []):
        before = branch_prefix(route, branch)
        if branch.get('merge'):
            shared.append(before + branch['events'] + route['events'][branch['merge']['index']:])
        else:
            endings.append((len(before), before + branch['events']))
    plain, required = set(), set()
    for events in shared:
        for picture, _, people, _ in _pictures(events):
            plain.add(picture)
            if people: required.add(picture)
    plain -= required
    copies = set()
    for start, events in endings:
        for picture, at, people, _ in _pictures(events):
            if not people or picture in required: continue
            if picture not in plain:
                required.add(picture)
            elif at < start:
                # The copy comes with a transition of the branch; this picture was up before it.
                raise ValueError(f'An ending puts people on a picture shown before its choice: {picture}')
            else:
                copies.add(picture)
    return required, copies


def silhouette_tints(route):
    """{(picture, BGR15 subtracted): cursors of the transitions that show it} for the people that
    $103C-$103E color on the ways to endings of branches' own. Each is a copy with ink of that
    color (port_route.py, "tint"); the route and the branches that rejoin it are left as they are."""
    tints = {}
    for branch in route.get('branches', []):
        if branch.get('merge'): continue
        before = branch_prefix(route, branch)
        events = before + branch['events']
        shown = {}                          # transition -> the tint of its showing
        for picture, at, people, tint in _pictures(events):
            if people and tint is not None and at >= len(before) and at not in shown:
                shown[at] = tint
                tints.setdefault((picture, tint), set()).add(events[at]['event']['source_ready_cursor']['lorom'])
    return tints


def tint_inks(tint):
    """The three inks (dark to light) of people that subtract this color from the picture: the
    component subtracted least leads, the others fade as more of them is subtracted."""
    subtract = [tint >> shift & 31 for shift in (0, 5, 10)]
    least = min(subtract)
    return [tuple(int(lead if s == least else rest * (31 - max(10, s)) / 21) for s in subtract)
            for rest, lead in ((0, 73), (36, 109), (73, 146))]


def curtain_backgrounds(route):
    """Backgrounds shown while picture effect $30 (flapping curtains) runs."""
    shown = set()
    for events in route_paths(route):
        current = None
        for item in events:
            e = item['event']; t = e.get('token', 0)
            if t in (0x1027, 0x1029): current = e['arguments'][1]['value']
            elif t == 0x103A and e['arguments'][0]['value'] == 48 and current is not None: shown.add(current)
    return shown


# Picture effect $0B (and $37) subtracts a round vignette from the picture until $103A 0
# (decoder/tools/picture_effect_0b.py). It starts and ends on a black screen before the
# transition that shows the picture, so the MD shows a copy of that picture with the
# vignette already subtracted.
VIGNETTE_EFFECTS = {11: 0, 55: 1}


def vignette_backgrounds(route):
    """{(background, overlay variant)} for the transitions made while a vignette is on: one picture
    can be shown with both vignettes."""
    shown = set()
    for events in route_paths(route):
        variant = None
        for item in events:
            e = item['event']; t = e.get('token', 0)
            if t == 0x103A:
                effect = e['arguments'][0]['value']
                if effect in VIGNETTE_EFFECTS: variant = VIGNETTE_EFFECTS[effect]
                elif effect == 0: variant = None
            elif t in (0x1027, 0x1029) and variant is not None:
                raw = e['arguments'][1]['value']
                shown.add((raw, variant))
    return shown


def vignette_source(decode, rom, picture_path, variant, output):
    """The picture with the overlay subtracted, as the source shows it."""
    if str(decode / 'tools') not in sys.path: sys.path.insert(0, str(decode / 'tools'))
    import numpy as np
    import picture_effect_0b as effect
    picture = np.asarray(Image.open(picture_path).convert('RGB'))
    if picture.shape != (224, 256, 3):
        raise ValueError(f'The vignette needs a 256x224 picture: {picture_path}')
    output.mkdir(parents=True, exist_ok=True)
    path = output / f'{picture_path.stem}-vignette{variant}.png'
    Image.fromarray(effect.apply(picture, effect.overlay(rom, variant))).save(path)
    return path


# The particles of picture effect $30 are added to the screen on the SFC (OBJ palette 4,
# gray 32..131 out of 255). The MD gives them colors of their own in the PAL0 slots the
# room picture leaves free (1-12), which fade with the picture: for each of SNOW_CLASSES
# clusters of the room's colors (4x4-pixel cells), the cluster color plus each gray.
SNOW_CLASSES = 3
SNOW_COLORS = 12
SNOW_REGION = (0x60, 0xE0, 0x00, 0xF0)            # rows and columns the particles cross
SNOW_HIDE_SPRITES = 0x03D49C                      # 28 8x8 sprites: the right curtain in front
SNOW_HIDE_COUNT = 28
MD_DAC = (0, 49, 87, 119, 146, 174, 206, 255)


def snow_colors(np, image, adds):
    """Cluster the 4x4 cells of the room, then the color of each cluster plus each gray, as
    at most SNOW_COLORS MD colors. Returns (cell classes 56x64, MD words, [class][add] index)."""
    cells = image.reshape(56, 4, 64, 4, 3).mean(axis=(1, 3))
    top, bottom, left, right = SNOW_REGION
    region = cells[top // 4:bottom // 4, left // 4:right // 4].reshape(-1, 3)
    # Deterministic k-means: start from the darkest, the median and the brightest cell.
    order = np.argsort(region.sum(axis=1))
    centers = region[order[[0, len(order) // 2, -1]]].astype(float)
    for _ in range(50):
        labels = ((region[:, None] - centers[None]) ** 2).sum(-1).argmin(1)
        centers = np.array([region[labels == k].mean(0) if (labels == k).any() else centers[k]
                            for k in range(SNOW_CLASSES)])
    centers = centers[np.argsort(centers.sum(axis=1))]
    classes = ((cells[:, :, None] - centers[None, None]) ** 2).sum(-1).argmin(-1)
    targets = [[np.clip(c + a, 0, 255) for a in adds] for c in centers]
    # Merge the closest colors until they fit.
    groups = [[(k, i)] for k in range(SNOW_CLASSES) for i in range(len(adds))]
    color = lambda g: np.mean([targets[k][i] for k, i in g], axis=0)
    level = lambda v: tuple(int(np.abs(np.array(MD_DAC) - c).argmin()) for c in v)
    while True:
        merged = {}
        for g in groups: merged.setdefault(level(color(g)), []).extend(g)
        groups = list(merged.values())
        if len(groups) <= SNOW_COLORS: break
        a, b = min(((a, b) for a in range(len(groups)) for b in range(a + 1, len(groups))),
                   key=lambda ab: ((color(groups[ab[0]]) - color(groups[ab[1]])) ** 2).sum())
        groups[a] += groups.pop(b)
    words, index = [], [[0] * len(adds) for _ in range(SNOW_CLASSES)]
    for n, g in enumerate(groups):
        r, gr, b = level(color(g))
        words.append(b << 9 | gr << 5 | r << 1)
        for k, i in g: index[k][i] = 1 + n
    return classes.astype(int).tolist(), words, index


def snow_hide_masks(np, effect, rom, data):
    """Pixels of the sprites that draw the right curtain over the particles ($03:D49C), for
    the right side blank, first and second cel: (x, y, bytes per row, [rows of bytes] per state)."""
    table = rom[effect.lorom(SNOW_HIDE_SPRITES):effect.lorom(SNOW_HIDE_SPRITES) + 4 * SNOW_HIDE_COUNT]
    sprites = [tuple(table[i:i + 4]) for i in range(0, len(table), 4)]
    masks = []
    for cel in (None, 3, 4):
        vram = bytearray(data['tiles'][:0x800]) + bytearray(0xD4 * 32 - 0x800)
        if cel is not None:
            tiles, size = effect.SIDES['right']
            vram[tiles.start * 32:tiles.stop * 32] = data['tiles'][effect.CELS[cel]:effect.CELS[cel] + size]
        mask = np.zeros((224, 256), bool)
        for x, y, tile, attribute in sprites:
            pixels = effect._tile(vram[tile * 32:tile * 32 + 32])
            if attribute & 0x40: pixels = pixels[:, ::-1]
            if attribute & 0x80: pixels = pixels[::-1]
            top = y + 1                                  # SNES sprites show one line lower
            mask[top:top + 8, x:x + 8] |= (pixels > 0)[:max(0, min(8, 224 - top)), :max(0, min(8, 256 - x))]
        masks.append(mask)
    union = np.logical_or.reduce(masks)
    ys, xs = np.nonzero(union)
    x0, y0 = int(xs.min()) & ~7, int(ys.min())
    width, height = (int(xs.max()) - x0) // 8 + 1, int(ys.max()) - y0 + 1
    rows = [[[int(np.packbits(m[y0 + r, x0 + 8 * c:x0 + 8 * c + 8])[0]) for c in range(width)] for r in range(height)]
            for m in masks]
    return x0, y0, width, rows


def curtain_sources(decode, rom, picture_path, output):
    """Room picture with the $30 overlay: the base image and one image per cel state.

    Returns (base path, [(state image path, cells)] in side-major, state order
    [blank, first cel, second cel], {side: cells}, script)."""
    if str(decode / 'tools') not in sys.path: sys.path.insert(0, str(decode / 'tools'))
    import numpy as np
    import picture_effect_30 as effect
    data = effect.load(rom)
    picture = np.asarray(Image.open(picture_path).convert('RGB'))
    fixed = effect.fixed_sprites(data, rom)   # snow on the sill and the bed never moves
    output.mkdir(parents=True, exist_ok=True)
    def save(name, left, right):
        path = output / f'{name}.png'
        Image.fromarray(effect.composite(picture, data, left, right, fixed)).save(path)
        return path
    base = save('base', 0, 3)
    sides = {side: effect.cells(data, side) for side in ('left', 'right')}
    states = {'left': [(None, 3), (0, 3), (1, 3)], 'right': [(0, None), (0, 3), (0, 4)]}
    variants = [(save(f'{side}-{index}', *cels), sides[side])
                for side in ('left', 'right') for index, cels in enumerate(states[side])]
    info = effect.snow(rom)
    tiles = sorted({entry & 0xFF for entry in info['tiles']})
    gray = info['palettes'][4]
    used = sorted({int(v) for t in tiles for v in effect.particle_tile(data, t).flat if v})
    if any(gray[v][0] != gray[v][1] or gray[v][1] != gray[v][2] for v in used):
        raise ValueError('Curtain snow particles are not gray')
    adds = [gray[v][0] for v in used]
    classes, colors, index = snow_colors(np, effect.composite(picture, data, 0, 3, fixed).astype(float), adds)
    hide_x, hide_y, hide_width, hide = snow_hide_masks(np, effect, rom, data)
    particles = dict(masks=info['masks'], motion=info['motion'],
                     tile_index=[tiles.index(entry & 0xFF) for entry in info['tiles']],
                     # One set of tiles per color cluster of the room (snow_colors).
                     tiles=[[[index[k][used.index(v)] if v else 0 for v in row] for row in effect.particle_tile(data, t)]
                            for k in range(SNOW_CLASSES) for t in tiles],
                     tiles_per_class=len(tiles), classes=classes, colors=colors,
                     hide_x=hide_x, hide_y=hide_y, hide_width=hide_width, hide=hide)
    return base, variants, sides, (data['script'], particles)


def curtain_files(md_id, sides, variant_tiles, effect_data):
    """effect_img.h/.c for the runtime: per-side runs of cells and their tiles."""
    header = ['#ifndef _EFFECT_IMG_H_', '#define _EFFECT_IMG_H_', '#include <genesis.h>',
              f'#define PORT_CURTAIN_BG {md_id if md_id is not None else 0xFFFF}']
    if md_id is None:
        return '\n'.join(header + ['#endif']) + '\n', '#include "effect_img.h"\n'
    script, particles = effect_data
    runs = {}
    for side, cells in sides.items():
        side_runs = []
        for cell in sorted(cells):
            if side_runs and side_runs[-1][0] + side_runs[-1][1] == cell: side_runs[-1][1] += 1
            else: side_runs.append([cell, 1])
        runs[side] = side_runs
    max_cells = max(len(c) for c in sides.values())
    max_runs = max(len(r) for r in runs.values())
    header += [f'#define CURTAIN_MAX_CELLS {max_cells}', f'#define CURTAIN_MAX_RUNS {max_runs}',
               f'#define CURTAIN_SCRIPT_LEN {len(script)}',
               'extern const u16 curtain_run_count[2], curtain_run_first[2][CURTAIN_MAX_RUNS], curtain_run_len[2][CURTAIN_MAX_RUNS];',
               'extern const u32 curtain_tiles[2][3][CURTAIN_MAX_CELLS * 8];',
               'extern const u8 curtain_script[CURTAIN_SCRIPT_LEN][2];',
               f'#define SNOW_PARTICLE_TILES {len(particles["tiles"])}',
               f'#define SNOW_TILES_PER_CLASS {particles["tiles_per_class"]}',
               f'#define SNOW_HIDE_X {particles["hide_x"]}', f'#define SNOW_HIDE_Y {particles["hide_y"]}',
               f'#define SNOW_HIDE_WIDTH {particles["hide_width"]}', f'#define SNOW_HIDE_HEIGHT {len(particles["hide"][0])}',
               'extern const u16 snow_masks[192], snow_motion[], snow_motion_start[8];',
               'extern const u8 snow_tile_index[8];',
               'extern const u32 snow_tiles[SNOW_PARTICLE_TILES][8];',
               'extern const u8 snow_class[56][64];',
               'extern const u8 snow_hide[3][SNOW_HIDE_HEIGHT][SNOW_HIDE_WIDTH];', '#endif']
    def numbers(values): return '{' + ','.join(str(v) for v in values) + '}'
    def padded(values, size):
        values = list(values)
        return numbers(values + [0] * (size - len(values)))
    order = ('left', 'right')
    tiles = []
    for side_index, side in enumerate(order):
        states = []
        for state in range(3):
            words = []
            for cell in sorted(sides[side]):
                data = variant_tiles[side_index * 3 + state][cell]
                words += [int.from_bytes(data[i:i + 4], 'big') for i in range(0, 32, 4)]
            states.append(padded(words, max_cells * 8))
        tiles.append('{' + ','.join(states) + '}')
    body = ['#include "effect_img.h"',
            f'const u16 curtain_run_count[2] = {numbers(len(runs[s]) for s in order)};',
            'const u16 curtain_run_first[2][CURTAIN_MAX_RUNS] = {' + ','.join(padded((r[0] for r in runs[s]), max_runs) for s in order) + '};',
            'const u16 curtain_run_len[2][CURTAIN_MAX_RUNS] = {' + ','.join(padded((r[1] for r in runs[s]), max_runs) for s in order) + '};',
            'const u32 curtain_tiles[2][3][CURTAIN_MAX_CELLS * 8] = {' + ','.join(tiles) + '};',
            'const u8 curtain_script[CURTAIN_SCRIPT_LEN][2] = {' + ','.join(numbers(pair) for pair in script) + '};']
    motion, starts = [], []
    for words in particles['motion']:
        starts.append(len(motion)); motion += words + [0x8000]
    def tile_words(pixels):
        return [int(''.join(format(v, 'x') for v in row), 16) for row in pixels]
    body += ['const u16 snow_masks[192] = ' + numbers(particles['masks']) + ';',
             'const u16 snow_motion[] = ' + numbers(motion) + ';',
             'const u16 snow_motion_start[8] = ' + numbers(starts) + ';',
             'const u8 snow_tile_index[8] = ' + numbers(particles['tile_index']) + ';',
             'const u32 snow_tiles[SNOW_PARTICLE_TILES][8] = {' + ','.join(numbers(tile_words(t)) for t in particles['tiles']) + '};',
             'const u8 snow_class[56][64] = {' + ','.join(numbers(row) for row in particles['classes']) + '};',
             'const u8 snow_hide[3][SNOW_HIDE_HEIGHT][SNOW_HIDE_WIDTH] = {' +
             ','.join('{' + ','.join(numbers(row) for row in state) + '}' for state in particles['hide']) + '};']
    return '\n'.join(header) + '\n', '\n'.join(body) + '\n'


def conversion_settings(profile, raw_id, needs_silhouette):
    settings = dict(profile['defaults'], **profile['backgrounds'].get(str(raw_id), {}))
    settings['darken'] *= settings.pop('gain', 1.0)
    settings['silhouette_colors'] = 3 if needs_silhouette else 0
    settings.pop('dedup', None)
    return settings


# Pictures of the screens before the story (build_profile.py): shown with
# text on the reserved PAL0 colors, so they never use PAL0 themselves.
EXTRA_SETTINGS = dict(resampling='nearest', palette='off')


def build(route_path, decode, output, background_art=None, extra=()):
    """Convert the route backgrounds, then the named extra pictures [(name, png path)]."""
    if background_art is not None and not background_art.is_dir():
        raise ValueError(f"Background art directory does not exist: {background_art}")
    route = json.loads(route_path.read_text())
    transition_timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    tuning = json.loads((ROOT / 'data/config/background-tuning.json').read_text())
    needs_silhouette, ink_copies = silhouette_copies(route)
    curtains = curtain_backgrounds(route)
    vignettes = vignette_backgrounds(route)
    if len(curtains) > 1: raise ValueError(f'Picture effect $30 shown on several backgrounds: {sorted(curtains)}')
    curtain_md_id, curtain_data = None, None
    ids = picture_ids(route)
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
    names = []
    items = [(raw_id, None, False, None) for raw_id in ids] + [(*key, False, None) for key in sorted(vignettes)]
    copied = sorted(((key, None) if isinstance(key, int) else key[1:] for key in ink_copies),
                    key=lambda key: (key[0], -1 if key[1] is None else key[1]))
    items += [(*key, True, None) for key in copied]
    tints = silhouette_tints(route)
    for picture, color in sorted(tints, key=str):
        key = (picture, None) if isinstance(picture, int) else picture[1:]
        items.append((*key, True, color))
    for raw_id, vignette, ink, tint in items + [((name, Path(path)), None, False, None) for name, path in extra]:
        if isinstance(raw_id, tuple):
            # An extra picture: no silhouettes, no user art, never the PAL0 colors.
            names.append(raw_id[0])
            source, raw_id = raw_id[1], raw_id[0]
            settings = dict(tuning['defaults'], **EXTRA_SETTINGS, silhouette_colors=0)
            settings['darken'] *= settings.pop('gain', 1.0)
            source_kind = 'profile'
        else:
            names.append(f'SFC_{raw_id:03d}' + (f'_V{vignette}' if vignette is not None else '') + ('_INK' if ink else '') + (f'{tint:04X}' if tint is not None else ''))
            primary = next(v for v in resources[raw_id]['variants'] if v['role'] == 'primary')
            source = decode / primary['output'][0]
            needs = ink or (raw_id if vignette is None else ('vignette', raw_id, vignette)) in needs_silhouette
            settings = conversion_settings(tuning, raw_id, needs)
            source_kind = 'rom'
        name = settings.get('name')
        if source_kind == 'rom' and background_art is not None and name:
            for prefix in ('blur_', 'hires_', ''):
                candidate = background_art / f'{prefix}{name}.png'
                if candidate.is_file():
                    source, source_kind = candidate, 'user-art'
                    break
        variants = None
        label = raw_id.lower() if source_kind == 'profile' else f'{raw_id:03d}'
        if vignette is not None:
            source = vignette_source(decode, rom, source, vignette, output / 'effect-0b')
            label += f'-vignette{vignette}'
        elif raw_id in curtains:
            if ink: raise ValueError('The curtain room has no copy with ink')
            # Picture effect $30: quantize the curtain overlay with the room and
            # every cel state of the moving cells with the same palettes.
            source, variants, sides, effect_data = curtain_sources(decode, rom, source, output / f'effect-{raw_id:03d}')
        if ink: label += '-ink' + (f'{tint:04x}' if tint is not None else '')
        source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
        cache = output / f'cache-{label}.json'
        sil_colors = (tint_inks(tint) if tint is not None else gen.SIL_PAL3) if settings['silhouette_colors'] else None
        params = dict(version=2, converter_sha256=hashlib.sha256((ENGINE / 'scripts/genback.py').read_bytes()).hexdigest(), source_sha256=source_sha, settings=settings, silhouette_rgb=sil_colors)
        if variants:
            params['variants'] = [hashlib.sha256(path.read_bytes()).hexdigest() for path, _ in variants]
        cached = json.loads(cache.read_text()) if cache.exists() else None
        variant_tiles = None
        if cached and cached['params'] == json.loads(json.dumps(params)):
            tiles = bytes.fromhex(cached['tiles'])
            tilemap, palette = cached['tilemap'], cached['palette']
            if variants:
                variant_tiles = [{int(k): bytes.fromhex(v) for k, v in item.items()} for item in cached['variant_tiles']]
        else:
            candidates = []
            pal0 = settings['palette']
            for use_pal0 in ((False,) if pal0 == 'off' else (True,) if pal0 == 'on' else (False, True)):
                kwargs = {k: settings[k] for k in ('resampling', 'flatramp', 'flat_thr', 'ramp_lam', 'ramp_sat', 'neutralize', 'levels') if k in settings}
                if variants:
                    tb, tm, pal, vt = gen.process(str(source), settings['darken'], sil_colors=sil_colors, use_pal0=use_pal0,
                                                  variants=[(str(path), cells) for path, cells in variants], **kwargs)
                else:
                    tb, tm, pal = gen.process(str(source), settings['darken'], sil_colors=sil_colors, use_pal0=use_pal0, **kwargs)
                    vt = None
                unique, total = gen.bg_palette_unique(pal, len(sil_colors or []), use_pal0)
                candidates.append((unique, not use_pal0, tb, tm, pal, vt))
            _, _, tiles, tilemap, palette, variant_tiles = max(candidates, key=lambda c: c[:2])
            tilemap = [int(v) for v in tilemap]
            palette = [[int(v) for v in row] for row in palette]
            record = dict(params=params, tiles=tiles.hex(), tilemap=tilemap, palette=palette)
            if variant_tiles: record['variant_tiles'] = [{str(k): v.hex() for k, v in item.items()} for item in variant_tiles]
            cache.write_text(json.dumps(record))
        if variants:
            curtain_md_id, curtain_data = len(entries), (sides, variant_tiles, effect_data)
            # The curtain snow takes PAL0 1-12, which this picture must leave unused.
            colors = effect_data[1]['colors']
            if any(cell >> 13 & 3 == 0 for cell in tilemap) or any(palette[0][1:13]):
                raise ValueError('The curtain room uses PAL0; its snow colors need PAL0 1-12')
            palette = [list(row) for row in palette]
            palette[0][1:1 + len(colors)] = colors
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
        preview.save(previews / f'background-{label}.png')
        # Silhouette ink and the curtain animation rewrite cells in place, so each cell gets its own VRAM tile.
        vram_tiles = BACKGROUND_CELLS if settings['silhouette_colors'] or variants else tile_count
        if source_kind == 'profile':
            entries.append(dict(name=raw_id, source_load_frames=14, source_fade_max=31, source_fade_luma_max=31,
                                source_kind=source_kind, source_file=source.name, md_id=len(entries), source_sha256=source_sha,
                                tiles=tile_count, vram_tiles=vram_tiles, settings=settings))
        else:
            # A vignette copy keeps the source picture's fade levels; the overlay is subtracted after them.
            if tint is not None:
                picture = raw_id if vignette is None else ('vignette', raw_id, vignette)
                key = dict(ink_of=raw_id, vignette=vignette, tint=tint, shown_at=sorted(tints[picture, tint]))
            elif ink: key = dict(ink_of=raw_id, vignette=vignette)
            elif vignette is None: key = dict(sfc_id=raw_id)
            else: key = dict(vignette_of=raw_id, vignette=vignette)
            entries.append(dict(source_load_frames=transition_timing['backgrounds'].get(str(raw_id), 14), source_fade_max=source_fade_max(resources[raw_id]), source_fade_luma_max=source_fade_max(resources[raw_id], True), source_kind=source_kind, source_file=source.name, **key, md_id=len(entries), source_sha256=source_sha, tiles=tile_count, vram_tiles=vram_tiles, settings=settings))
        print(f'BG {label}: {len(tiles)} bytes', flush=True)
    if len(blob)//32 > 65535: raise ValueError('Tile offsets exceed u16; change resource ABI first')
    count = len(entries)
    max_vram_tiles = max(entry['vram_tiles'] for entry in entries)
    if any(len(m) != BACKGROUND_CELLS for m in maps): raise ValueError('Unexpected background map size')
    for entry, offset in zip(entries, offsets): entry['tile_offset'] = offset
    # Tiles and maps go to the mapper pages (targets/md/engine/scripts/rom_banks.py),
    # which also declares back_tile_data[] and back_map[]; the small tables stay here.
    (output / 'back_tiles.bin').write_bytes(blob)
    (output / 'back_maps.bin').write_bytes(b''.join(struct.pack(f'>{len(m)}H', *m) for m in maps))
    (output / 'back_img.h').write_text('#ifndef _BACK_IMG_H_\n#define _BACK_IMG_H_\n#include <genesis.h>\n'
        f'#define BACK_W 32\n#define BACK_H 28\n#define BACK_IMAGES {count}\n#define BACK_MAXTILES {max_vram_tiles}\n'
        '#define BACK_PACKED_TILES 1\n'
        'extern const u16 back_pal[BACK_IMAGES][4][16];\n'
        'extern const u16 back_numtiles[BACK_IMAGES], back_nsil[BACK_IMAGES];\n'
        'extern const char *const back_name[BACK_IMAGES];\n#endif\n')
    def numbers(values): return '{'+','.join(str(v) for v in values)+'}'
    lines = ['#include "back_img.h"', f'const u16 back_numtiles[BACK_IMAGES] = {numbers(counts)};',
             f'const u16 back_nsil[BACK_IMAGES] = {numbers(nsils)};',
             'const char *const back_name[BACK_IMAGES] = {'+','.join(f'"{n}"' for n in names)+'};',
             'const u16 back_pal[BACK_IMAGES][4][16] = {'+','.join('{'+','.join(numbers(r) for r in p)+'}' for p in pals)+'};']
    (output / 'back_img.c').write_text('\n'.join(lines)+'\n')
    effect_h, effect_c = curtain_files(curtain_md_id, *(curtain_data or ({}, None, None)))
    (output / 'effect_img.h').write_text(effect_h)
    (output / 'effect_img.c').write_text(effect_c)
    (output / 'manifest.json').write_text(json.dumps(dict(format='kamaitachi-md-backgrounds', version=4,
        tuning=tuning, route=route['route'], tiles_bytes=len(blob), resources=entries, palettes=pals,
        command_load_frames=transition_timing.get('commands', {}),
        from_input_frames=transition_timing.get('from_input', {}),
        effect_fade_frames=transition_timing.get('effect_fade_frames', {})), indent=2)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('route', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--decode', type=Path, default=ROOT / 'decoder')
    p.add_argument('--background-art', type=Path, help='Optional user-provided tuned images; blur_NAME, hires_NAME, NAME precedence')
    a = p.parse_args()
    build(a.route, a.decode, a.output, a.background_art)
