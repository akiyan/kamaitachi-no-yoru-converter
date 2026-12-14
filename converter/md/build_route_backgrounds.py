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
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from extract_route import picture_ids, route_paths  # noqa: E402
import snow_wind  # noqa: E402
import luma_tone  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import red_noise  # noqa: E402
import end_glyph  # noqa: E402
import blood_fall  # noqa: E402
import iris  # noqa: E402
import snow_flakes  # noqa: E402
import fade_steps  # noqa: E402
import television  # noqa: E402
import shake  # noqa: E402
import whiteout  # noqa: E402
import flashes  # noqa: E402
import swirl  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import background_lens  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'targets/md/engine'
# The quantizer: the module, so that the level scale and the colours it holds are one and the same
# for the pictures (process) and for what the people burn onto them (burn_tables).
_spec = importlib.util.spec_from_file_location('genback', ENGINE / 'scripts/genback.py')
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)
TILE_INDEX_MASK = 0x07FF
BACKGROUND_CELLS = 32 * 28
# Frames the source takes from a background command to its first palette step where the picture
# has no measurement of its own in data/config/background-transition-timing.json: the median of
# the pictures that do. The build reports every picture that falls back to it.
DEFAULT_LOAD_FRAMES = 14


def silhouette_backgrounds(route):
    """Reserve ink whenever a source load can draw onto a background on any way through the route,
    under a flashback lens or not. A picture has one conversion, so a new branch can change its
    colors."""
    required = set()
    for events in route_paths(route):
        required |= _silhouette_backgrounds(events)
    return required


SIL_COLOR_BASE = 1255     # BGR15 that the source's people subtract (rom_banks.SIL_COLOR_BASE)


def figures_on(route, decode):
    """{picture: ({colour other than the people's: the area its figures cover}, the area the people
    cover)} from the figures loaded onto each picture on any way (loads on a black screen go to the
    next picture; $103C-$103E colour the next figure): the inks are chosen from the colours under
    them (people_inks), and each other colour (blood, the stock that leaves green) gets one (figure_ink)."""
    path = decode / 'out/silhouettes/silhouette_manifest_oam_v000.json'
    if not path.exists(): return {}
    sets = {s['control_input']: s for s in json.loads(path.read_text())['sets']}
    loaded = {}
    for events in route_paths(route):
        current, black, pending, tint = 1, False, set(), {}
        for item in events:
            e = item['event']; t = e.get('token', 0)
            if t in (0x1028, 0x102A): black = True
            elif t in (0x1027, 0x1029):
                current, black = e['arguments'][1]['value'], False
                loaded.setdefault(current, set()).update(pending)
                pending = set()
            elif 0x103C <= t <= 0x103E: tint[t] = min(e['arguments'][0]['value'], 31)
            elif 0x102B <= t <= 0x1036:
                args = [a['value'] for a in e['arguments']]
                raw, load = ((args[0] + (t - 0x1031) % 3 * 256, t <= 0x1033) if t >= 0x1031
                             else (args[1] + (t - 0x102B) // 2 * 256, t % 2 == 1))
                if load and raw in sets:
                    color = sets[raw]['silhouette_color_bgr15']
                    if tint:   # blue, green, red ($103C, $103D, $103E) over the figure's own
                        for token, shift in ((0x103C, 10), (0x103D, 5), (0x103E, 0)):
                            if token in tint: color = color & ~(31 << shift) | tint[token] << shift
                    (pending if black else loaded.setdefault(current, set())).add((raw, color))
                    tint = {}
    found = {}
    for picture, figures in loaded.items():
        others, people = {}, np.zeros((224, 256), bool)
        for raw, color in figures:
            area = people if color == SIL_COLOR_BASE else others.setdefault(color, np.zeros((224, 256), bool))
            for frame in sets[raw]['frames']:
                try: area |= np.asarray(Image.open(decode / frame['output']).convert('RGBA'))[:224, :, 3] != 0
                except OSError: continue
        found[picture] = (others, people)
    return found


def morph_steps(route):
    """{picture: the $103F steps it is shown at}: the step lasts until the next $103F; 0 for the
    full colours (30 and 31; main.c gMorph)."""
    steps = {}
    for events in route_paths(route):
        step = 0
        for item in events:
            e = item['event']; t = e.get('token', 0)
            if t == 0x103F:
                value = e['arguments'][0]['value'] & 31
                step = value if value < MORPH_FULL else 0
            elif t in (0x1027, 0x1029): steps.setdefault(e['arguments'][1]['value'], set()).add(step)
    return steps


DAC = (0, 49, 87, 119, 146, 174, 206, 255)    # BlastEM's levels of the MD's 3-bit components
MORPH_FULL = 30                               # port_route.MORPH_FULL
INKS = 3                                      # reserved at the end of each line (PAL0: before the text's 13)
# A picture keeps a table for each figure colour at each $103F step it burns through: (colour, morph
# step) pairs, as many as its way asks for. The tables follow one another for all the pictures
# (back_burn_first), so a picture without people costs none: room for the most any picture needed
# (12) left 63,168 of 75,264 bytes empty (2026-12-10). The runtime scans the picture's own.


def burn_tables(samples, palette, darken, keys):
    """{(colour, step): 4 lines of 16 indices}: each palette index -> the index that most of its source
    pixels become. The source shows the picture at the $103F step (colours times step/31) and subtracts
    the figure's colour; through the picture's own brightness (darken) like its conversion, each pixel
    takes the nearest candidate as the console shows it at that step (both sides in the DAC's values, as the
    picture is quantized) (the reserved inks and 0, the black
    backdrop), by brightness and colour with the colour weighted (CHROMA: by RGB distance, violet
    people went grey). samples[g][i]: the source colours of the pixels of line g
    and index i (those under the figures where it is used there), None for an unused index, which takes
    its MD colour. A mean over the pixels went wrong (the hallway door's index also holds brighter wood),
    and so did leaving out the step (the stab's hallway is at 23): 真理 came out dark red where the
    source is black."""
    tables = {}
    for color, step in keys:
        sub = np.array([(color >> 5 * c & 31) * 255 // 31 for c in range(3)], dtype=float)
        scale = (step or 31) / 31
        shown = [DAC[d] for d in morph_levels(step)]
        lines = []
        for g, row in enumerate(palette):
            md = np.array([[0, 0, 0] if j == 0 else [DAC[row[j] >> 1 + 4 * c & 7] for c in range(3)] for j in range(16)], dtype=float)
            # Black and the reserved inks only: they are the same in every line, so a person whose
            # cells use different lines stays smooth (with the lines' own colours it broke into blocks).
            choices = [0] + list(range(13 - INKS, 13) if g == 0 else range(16 - INKS, 16))
            candidates = np.array([[0, 0, 0] if j == 0 else [shown[row[j] >> 1 + 4 * c & 7] for c in range(3)]
                                   for j in choices], dtype=float)
            line = []
            for i in range(16):
                source = samples[g][i] if samples[g][i] is not None else (md[i] / max(darken, 1e-6))[None]
                target = np.clip(np.clip(source * scale - sub, 0, None) * darken, 0, 255)
                nearest = ((ycc(target)[:, None] - ycc(candidates)[None]) ** 2).sum(2).argmin(1)
                line.append(choices[int(np.bincount(nearest, minlength=len(candidates)).argmax())])
            lines.append(line)
        tables[(color, step)] = lines
    return tables


CHROMA = 3.0      # weight of the colour against the brightness in comparing colours (keeps the people violet)


def ycc(rgb):
    """(Y, Cb, Cr) of 8-bit RGB rows, the chroma scaled by CHROMA for colour_distance."""
    rgb = np.asarray(rgb, dtype=float)
    y = rgb @ np.array([0.299, 0.587, 0.114])
    return np.stack([y, (rgb[..., 2] - y) * 0.564 * CHROMA ** 0.5, (rgb[..., 0] - y) * 0.713 * CHROMA ** 0.5], -1)


def nearest_md(rgb):
    """The MD colour (as shown, 8-bit) nearest the colour by colour_distance."""
    levels = np.array([[DAC[r], DAC[g], DAC[b]] for r in range(8) for g in range(8) for b in range(8)], dtype=float)
    return tuple(int(v) for v in levels[((ycc(levels) - ycc(rgb)) ** 2).sum(1).argmin()])


def morph_levels(step):
    """MD level -> its level shown at the $103F step (port_route.morph_lut; 0: the full colours)."""
    if not step: return list(range(8))
    return [min(range(8), key=lambda d: abs(DAC[d] - DAC[c] * step / 31)) for c in range(8)]


def people_inks(source, darken, count, fallback, area=None):
    """Inks for the people on a picture: the centres of `count` clusters of the picture's colours under
    the people (area; the whole picture without one) less the people's colour (through its brightness),
    leaving out the near black that index 0 gives.
    The fallback inks (genback.SIL_PAL3, purple greys) when the picture cannot be read."""
    try: pixels = np.asarray(Image.open(source).convert('RGB').resize((256, 224), Image.LANCZOS), dtype=float).reshape(-1, 3)
    except OSError: return list(fallback[:count])
    sub = np.array([(SIL_COLOR_BASE >> 5 * c & 31) * 255 // 31 for c in range(3)], dtype=float)
    if area is not None and area.any(): pixels = pixels[area.reshape(-1)]
    result = np.clip(np.clip(pixels - sub, 0, None) * darken, 0, 255)
    result = result[result.max(1) >= 24]
    if len(result) < count: return list(fallback[:count])
    order = np.argsort(result.sum(1))
    centres = np.array([result[order[(2 * k + 1) * len(order) // (2 * count)]] for k in range(count)])
    for _ in range(12):
        nearest = ((result[:, None] - centres[None]) ** 2).sum(2).argmin(1)
        centres = np.array([result[nearest == k].mean(0) if (nearest == k).any() else centres[k] for k in range(count)])
    return [nearest_md(c) for c in sorted(centres.tolist(), key=sum)]


def figure_ink(source, color, area=None):
    """The median of the picture's colours under the figure (area; else all) less the figure's colour,
    as the nearest MD colour: the ink it burns to."""
    pixels = np.asarray(Image.open(source).convert('RGB').resize((256, 224), Image.LANCZOS)).reshape(-1, 3).astype(int)
    if area is not None and area.any(): pixels = pixels[area.reshape(-1)]
    sub = np.array([(color >> 5 * c & 31) * 255 // 31 for c in range(3)])
    return nearest_md(np.median(np.clip(pixels - sub, 0, None), axis=0))


def _silhouette_backgrounds(events):
    required, current, black, pending = set(), 1, False, False
    for item in events:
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


def check_one_conversion(entries):
    """A picture is converted once, whatever ways show it, whatever people are drawn on it and
    under a lens or not (both change at run time: PORT_SIL_COLOR, PORT_LENS). The same source
    picture is one by its ID, and by its bytes."""
    seen = {}
    for entry in entries:
        pictures = [('source', entry['source_sha256'])]
        if 'sfc_id' in entry: pictures.append(('sfc_id', entry['sfc_id']))
        for picture in pictures:
            first = seen.setdefault(picture, entry['md_id'])
            if first != entry['md_id']:
                raise ValueError(f"Backgrounds {first} and {entry['md_id']} convert the same picture")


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


def static_room(raw_id, overlay_cells, tiles):
    """The static needs a row of cells the overlay does not cover, whose VRAM tiles it can take
    (main.c staticCells): the picture is off the screen while it runs, so those cells show the
    noise themselves. Stop the build rather than let the runtime overwrite the casing's tiles."""
    free, best = 0, 0
    for cell in range(BACK_CELLS):
        free = 0 if cell in overlay_cells else free + 1
        best = max(best, free)
    if best < tiles:
        raise ValueError(f'Picture {raw_id} runs the television\'s static, but its overlay leaves '
                         f'only {best} cells in a row free of the {tiles} the noise needs')


def static_backgrounds(route):
    """Backgrounds shown while the television's static runs (picture effect $0F, television.py):
    the static's eight greys take PAL0 1-8 (main.c PORT_STATIC), so these pictures leave PAL0
    alone, as the snow's and the curtain's do."""
    shown = set()
    for events in route_paths(route):
        current = None
        for item in events:
            e = item['event']; t = e.get('token', 0)
            if t in (0x1027, 0x1029): current = e['arguments'][1]['value']
            elif (t == 0x103A and e['arguments'][0]['value'] == television.STATIC_EFFECT
                  and current is not None): shown.add(current)
    return shown


BACK_CELLS = 32 * 28      # the screen in cells (main.c BACK_W * BACK_H)
BLINK_EFFECT = 44         # picture effect $2C ($03:9051): BG2 off and on again every frame
# Engine services $12 ($00:909B) and $2D ($00:90D3): BG2 off, and the pictures that load stop
# coming up with it (port_route.OVERLAY_OFF, OVERLAY_DROP).
OVERLAY_OFF_SERVICES = (18, 45)
# Picture effect $35 ($03:8FF0) toggles the same layer for 21 frames of its own, but it asks for no
# pair: the ways that run it are the endings' last pages, where the picture is faded out and BG2
# holds nothing, so what is seen is the pause (port_route.BLINK_ONCE). A page that had a pair up
# would stutter it, which the runtime does with the pair the picture already has.


def overlay_pairs(route):
    """{picture: [overlay, ...]} for every picture a way puts an overlay on.

    OVERLAY ($1037, source $03:B240) puts a picture on BG2 and the BGTRANS that follows puts the
    page's picture on BG1. The ways show that layer in two ways: picture effect $2C alternates it
    with the picture every frame until $103A $00 (PORT_BLINK), and engine services $11 and $12 turn
    it on and off until the next picture (PORT_OVERLAY, the television of the 弟切草 way). The
    runtime keeps the cells where each pair differs (effect_img.h overlay_tiles), so every blinked
    picture needs its overlay.

    A picture may take more than one overlay - the epilogue's picture 85 takes eleven, one a way -
    so each pair is converted and the runtime is told which one the $1037 armed (`overlay_src`,
    PORT_OVERLAY bits 4 and up).

    Where BG1 is already up, $1037 is not an arming for the next picture but a showing: $00:B318
    turns BG2 on there and then, over the picture on screen, so that picture is the pair's. The
    layer stays armed in $0916 as well ($00:AB17 takes it at the next load), unless a service turns
    BG2 off first ($12, $2D), and then the next picture takes the pair too."""
    pairs, blinked = {}, set()
    for events in route_paths(route):
        overlay, picture, up = None, None, False
        for item in events:
            event = item['event']
            token = event.get('token')
            if token == 0x1037:
                overlay = event['arguments'][0]['value']
                if up: pairs.setdefault(picture, set()).add(overlay)
            elif token in (0x1027, 0x1029):
                picture = event['arguments'][1]['value']
                up = True
                if overlay is not None:
                    pairs.setdefault(picture, set()).add(overlay)
                    overlay = None
            elif token in (0x1028, 0x102A):
                up = False                      # the picture fades out; the arming stands
            elif token == 0x103B and event['arguments'][0]['value'] in OVERLAY_OFF_SERVICES:
                overlay = None                  # BG2 goes off before the picture that was armed
            elif token == 0x103A and event['arguments'][0]['value'] == BLINK_EFFECT:
                blinked.add(picture)
    if blinked - set(pairs):
        raise ValueError(f'The ways blink over {sorted(blinked - set(pairs))} with no overlay on it')
    return {picture: sorted(overlays) for picture, overlays in sorted(pairs.items())}


def overlay_source(decode, rom, picture, overlay, base_path, output):
    """The picture with the overlay's own pixels on it, and the cells where the two differ.

    BG2 shows through colour 0 of the overlay, so those pixels stay the picture's. The overlay's
    palette record is loaded before the picture's (OVERLAY runs before BGTRANS), so the rows the
    picture loads are the picture's and the rest the overlay's."""
    if str(decode / 'tools') not in sys.path: sys.path.insert(0, str(decode / 'tools'))
    import render_backgrounds as render
    resource = {r['gfx_id']: r for r in json.loads(
        (decode / 'out/backgrounds/background_manifest_rom_v000.json').read_text())['resources']}[overlay]
    primary = next(v for v in resource['variants'] if v['role'] == 'primary')
    tileset = (decode / resource['tileset_source']).read_bytes()
    tilemap = (decode / primary['tilemap_source']).read_bytes()
    colors = render.palette_cgram(rom, overlay)
    for row in render.palette_metadata(rom, picture)['rows']:
        colors[row * 16:row * 16 + 16] = render.palette_cgram(rom, picture)[row * 16:row * 16 + 16]
    base = np.asarray(Image.open(base_path).convert('RGB'), dtype=np.uint8)
    image = base.copy()
    for ty in range(28):
        for tx in range(32):
            entry = tilemap[(ty * 32 + tx) * 2] | tilemap[(ty * 32 + tx) * 2 + 1] << 8
            tile, row = entry & 0x03FF, (entry >> 10) & 7
            for py in range(8):
                y = 7 - py if entry & 0x8000 else py
                for px in range(8):
                    x = 7 - px if entry & 0x4000 else px
                    value = render.decode_tile_pixel(tileset, tile, x, y)
                    if value: image[ty * 8 + py, tx * 8 + px] = colors[row * 16 + value]
    output.mkdir(parents=True, exist_ok=True)
    path = output / f'overlay-{overlay:03d}.png'
    Image.fromarray(image).save(path)
    differs = (image != base).any(2).reshape(28, 8, 32, 8).any((1, 3)).reshape(-1)
    return path, [int(cell) for cell in np.nonzero(differs)[0]]


def snow_backgrounds(route):
    """Backgrounds shown while snow falls (picture effects $08 and $09 until $00): the snow's colors
    take PAL0 1-7 (main.c setSnowReservedColors), so these pictures must leave PAL0 alone."""
    shown = set()
    for events in route_paths(route):
        current, snowing = None, False
        for item in events:
            e = item['event']; t = e.get('token', 0)
            if t in (0x1027, 0x1029):
                current = e['arguments'][1]['value']
                if snowing: shown.add(current)
            elif t in (0x1028, 0x102A): current = None          # faded to black before the next load
            elif t == 0x103A:
                effect = e['arguments'][0]['value']
                if effect in (8, 9):
                    snowing = True
                    if current is not None: shown.add(current)
                elif effect == 0: snowing = False
    return shown


# Picture effect $0B (and $37) subtracts a round vignette from the picture until $103A 0
# (decoder/tools/picture_effect_0b.py). It starts and ends on a black screen before the
# transition that shows the picture, so the MD applies it while it loads the one conversion
# of that picture (background_lens.py, PORT_LENS).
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


def lens_data(decode, rom, lenses, entries, tiles, maps, palettes, sources):
    """The manifest's lens list (lens n is lenses[n - 1]) and their blocks (back_lens.bin).
    sources: {sfc_id: the picture that was converted}."""
    if not lenses:
        return [], b''
    if str(decode / 'tools') not in sys.path: sys.path.insert(0, str(decode / 'tools'))
    import numpy as np
    import picture_effect_0b as effect
    overlays = {variant: background_lens.states(effect.overlay(rom, variant))
                for variant in sorted({variant for _, variant in lenses})}
    pictures = {e['sfc_id']: e for e in entries if 'sfc_id' in e}
    listed, blocks = [], bytearray()
    for raw_id, variant in lenses:
        entry, (steps, state) = pictures[raw_id], overlays[variant]
        md, start = entry['md_id'], entry['tile_offset'] * 32
        picture = np.asarray(Image.open(sources[raw_id]).convert('RGB').resize((256, 224)), float)
        levels = np.minimum(picture * entry['settings']['darken'], 255) * 31 / 255
        colors = background_lens.picture_colors(tiles[start:start + entry['tiles'] * 32], maps[md], levels)
        tables = background_lens.remap(palettes[md], colors, steps)
        block = background_lens.block(state, tables)
        listed.append(dict(sfc_id=raw_id, variant=variant, md_id=md, offset=len(blocks), bytes=len(block)))
        blocks += block
    return listed, bytes(blocks)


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
    """The room of picture effect $30 and the overlay it draws over it.

    The picture itself stays the room with no overlay, because that is what the source shows
    wherever the effect does not run - the earthquake of the fifth later-play way is in this same
    room, with the curtains still and no snow on the sill. The overlay comes in as states of the
    cells it covers: each side's cels for the cells that move, and one state for the cells it
    covers without moving them (the rail and the snow the source draws with fixed sprites).

    Returns (picture path, [(state image path, cells)] in side-major, state order
    [blank, first cel, second cel] and last the still cells, {side: cells}, still cells,
    script)."""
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
    # The cells the overlay covers at all, less the ones a side moves: they hold the same pixels
    # in every cel, so one state carries them (checked here, since the runtime draws them once).
    moving = {cell for cells in sides.values() for cell in cells}
    covered = np.zeros((BACK_CELLS // 32, 32), bool)
    shots = [np.asarray(Image.open(path).convert('RGB')) for path, _ in variants] + \
            [np.asarray(Image.open(base).convert('RGB'))]
    for shot in shots:
        covered |= (shot != picture).any(2).reshape(covered.shape[0], 8, 32, 8).any((1, 3))
    still = sorted({int(r * 32 + c) for r, c in np.argwhere(covered)} - moving)
    for shot in shots:
        for cell in still:
            row, column = divmod(cell, 32)
            if not (shot[row * 8:row * 8 + 8, column * 8:column * 8+ 8]
                    == shots[-1][row * 8:row * 8 + 8, column * 8:column * 8 + 8]).all():
                raise ValueError(f'Cell {cell} of picture effect $30 changes with the cels, '
                                 'but it is not one of the cells a side moves')
    variants.append((base, still))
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
    return picture_path, variants, sides, still, (data['script'], particles)


def cell_runs(cells):
    """Neighbouring cells as (first, length), so the runtime loads each run in one go."""
    runs = []
    for cell in sorted(cells):
        if runs and runs[-1][0] + runs[-1][1] == cell: runs[-1][1] += 1
        else: runs.append([cell, 1])
    return runs


def overlay_pool(runs):
    """Keep a DMA source contiguous, but let short runs point inside longer ones in either state.

    Search on tile boundaries: one symbol stands for one pattern. Equal lengths keep the order in
    which the runs occur; even the choice between two identical substrings is deterministic.
    """
    ids, offsets, pool = {}, {}, ''
    for run in sorted(dict.fromkeys(runs), key=len, reverse=True):
        seq = ''.join(chr(ids.setdefault(tile, len(ids))) for tile in run)
        at = pool.find(seq)
        if at < 0:
            overlap = next(n for n in range(len(seq) - 1, -1, -1) if pool.endswith(seq[:n]))
            at = len(pool) - overlap
            pool += seq[overlap:]
        offsets[run] = at
    if len(pool) > 0x10000:
        raise ValueError('Overlay tiles exceed the u16 run offsets')
    tiles = list(ids)
    return b''.join(tiles[ord(c)] for c in pool), [offsets[run] for run in runs]


def overlay_tables(overlays):
    """The two states of the cells each pair covers [(picture, cells, [plain, overlay], overlay id)].

    The runtime loads a pair's cells run by run, so each pair says where its runs start and each
    run names two ranges of tiles. `overlay_bg` names the picture and `overlay_src` the overlay, which
    is what the $1037 arms (main.c overlayOf): a picture may take more than one."""
    if not overlays: return ['#define PORT_OVERLAYS 0'], []
    runs = [cell_runs(cells) for _, cells, _, _ in overlays]
    run_at = [0]
    for pair in runs:
        run_at.append(run_at[-1] + len(pair))
    flat = [run for pair in runs for run in pair]
    tiles, starts = overlay_pool([tuple(states[state][cell] for cell in range(first, first + n))
                                  for state in range(2) for pair, (_, _, states, _) in zip(runs, overlays)
                                  for first, n in pair])
    header = [f'#define PORT_OVERLAYS {len(overlays)}',
              f'#define OVERLAY_TILES {len(tiles) // 32}', f'#define OVERLAY_RUNS {len(flat)}',
              'extern const u16 overlay_bg[PORT_OVERLAYS], overlay_src[PORT_OVERLAYS];',
              'extern const u16 overlay_run_at[PORT_OVERLAYS + 1];',
              'extern const u16 overlay_run_first[OVERLAY_RUNS], overlay_run_len[OVERLAY_RUNS];',
              'extern const u16 overlay_run_tile[2][OVERLAY_RUNS];',
              'extern const u32 overlay_tiles[OVERLAY_TILES * 8];']
    offsets = ['{' + ','.join(map(str, row)) + '}' for row in (starts[:len(flat)], starts[len(flat):])]
    words = (str(int.from_bytes(tiles[i:i + 4], 'big')) for i in range(0, len(tiles), 4))
    body = ['const u16 overlay_bg[PORT_OVERLAYS] = {' + ','.join(str(md_id) for md_id, _, _, _ in overlays) + '};',
            'const u16 overlay_src[PORT_OVERLAYS] = {' + ','.join(str(src) for _, _, _, src in overlays) + '};',
            'const u16 overlay_run_at[PORT_OVERLAYS + 1] = {' + ','.join(map(str, run_at)) + '};',
            'const u16 overlay_run_first[OVERLAY_RUNS] = {' + ','.join(str(run[0]) for run in flat) + '};',
            'const u16 overlay_run_len[OVERLAY_RUNS] = {' + ','.join(str(run[1]) for run in flat) + '};',
            'const u16 overlay_run_tile[2][OVERLAY_RUNS] = {' + ','.join(offsets) + '};',
            'const u32 overlay_tiles[OVERLAY_TILES * 8] = {' + ','.join(words) + '};']
    return header, body


def effect_files(md_id, sides, still, variant_tiles, effect_data, overlays=()):
    """effect_img.h/.c for the runtime: the curtain's per-side runs of cells and their tiles, the
    cells its overlay covers without moving them, and the two states of the cells each overlay
    pair covers."""
    header = ['#ifndef _EFFECT_IMG_H_', '#define _EFFECT_IMG_H_', '#include <genesis.h>',
              f'#define PORT_CURTAIN_BG {md_id if md_id is not None else 0xFFFF}']
    overlay_header, overlay_body = overlay_tables(overlays)
    if md_id is None:
        return ('\n'.join(header + overlay_header + ['#endif']) + '\n',
                '\n'.join(['#include "effect_img.h"'] + overlay_body) + '\n')
    script, particles = effect_data
    runs = {side: cell_runs(cells) for side, cells in sides.items()}
    max_cells = max(len(c) for c in sides.values())
    max_runs = max(len(r) for r in runs.values())
    still_runs = cell_runs(still)
    # Every cell the overlay covers, to put the room's own patterns back when the effect ends.
    cover_runs = cell_runs({cell for cells in sides.values() for cell in cells} | set(still))
    header += [f'#define CURTAIN_MAX_CELLS {max_cells}', f'#define CURTAIN_MAX_RUNS {max_runs}',
               f'#define CURTAIN_SCRIPT_LEN {len(script)}',
               'extern const u16 curtain_run_count[2], curtain_run_first[2][CURTAIN_MAX_RUNS], curtain_run_len[2][CURTAIN_MAX_RUNS];',
               'extern const u32 curtain_tiles[2][3][CURTAIN_MAX_CELLS * 8];',
               'extern const u8 curtain_script[CURTAIN_SCRIPT_LEN][2];',
               f'#define CURTAIN_STILL_CELLS {len(still)}', f'#define CURTAIN_STILL_RUNS {len(still_runs)}',
               f'#define CURTAIN_COVER_RUNS {len(cover_runs)}',
               'extern const u16 curtain_still_first[CURTAIN_STILL_RUNS], curtain_still_len[CURTAIN_STILL_RUNS];',
               'extern const u32 curtain_still_tiles[CURTAIN_STILL_CELLS * 8];',
               'extern const u16 curtain_cover_first[CURTAIN_COVER_RUNS], curtain_cover_len[CURTAIN_COVER_RUNS];',
               f'#define SNOW_PARTICLE_TILES {len(particles["tiles"])}',
               f'#define SNOW_TILES_PER_CLASS {particles["tiles_per_class"]}',
               f'#define SNOW_HIDE_X {particles["hide_x"]}', f'#define SNOW_HIDE_Y {particles["hide_y"]}',
               f'#define SNOW_HIDE_WIDTH {particles["hide_width"]}', f'#define SNOW_HIDE_HEIGHT {len(particles["hide"][0])}',
               'extern const u16 snow_masks[192], snow_motion[], snow_motion_start[8];',
               'extern const u8 snow_tile_index[8];',
               'extern const u32 snow_tiles[SNOW_PARTICLE_TILES][8];',
               'extern const u8 snow_class[56][64];',
               'extern const u8 snow_hide[3][SNOW_HIDE_HEIGHT][SNOW_HIDE_WIDTH];'] + overlay_header + ['#endif']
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
            'const u8 curtain_script[CURTAIN_SCRIPT_LEN][2] = {' + ','.join(numbers(pair) for pair in script) + '};',
            f'const u16 curtain_still_first[CURTAIN_STILL_RUNS] = {numbers(r[0] for r in still_runs)};',
            f'const u16 curtain_still_len[CURTAIN_STILL_RUNS] = {numbers(r[1] for r in still_runs)};',
            'const u32 curtain_still_tiles[CURTAIN_STILL_CELLS * 8] = ' + numbers(
                int.from_bytes(variant_tiles[6][cell][i:i + 4], 'big')
                for cell in still for i in range(0, 32, 4)) + ';',
            f'const u16 curtain_cover_first[CURTAIN_COVER_RUNS] = {numbers(r[0] for r in cover_runs)};',
            f'const u16 curtain_cover_len[CURTAIN_COVER_RUNS] = {numbers(r[1] for r in cover_runs)};']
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
    return '\n'.join(header) + '\n', '\n'.join(body + overlay_body) + '\n'


def conversion_settings(profile, raw_id, needs_silhouette):
    settings = dict(profile['defaults'], **profile['backgrounds'].get(str(raw_id), {}))
    settings['darken'] *= settings.pop('gain', 1.0)
    # The level scale the picture is quantized on: the converter's own default unless the picture
    # names one. burn_tables works on the same scale, so it is read from here, never defaulted twice.
    settings.setdefault('levels', gen.DEFAULT_LEVELS)
    settings['silhouette_colors'] = 3 if needs_silhouette else 0
    settings.pop('dedup', None)
    return settings


# Pictures of the screens before the story (build_profile.py): shown with
# text on the reserved PAL0 colors, so they never use PAL0 themselves. They are dithered like the
# story's pictures (until 2026-12-11 they were not: the quantizer of then paired red with green on
# the night's dark sepia; the light-and-OKLab one halves the pension's error and keeps it warm).
EXTRA_SETTINGS = dict(palette='off')


def build(route_path, decode, output, background_art=None, extra=()):
    """Convert the route backgrounds, then the named extra pictures [(name, png path)]."""
    if background_art is not None and not background_art.is_dir():
        raise ValueError(f"Background art directory does not exist: {background_art}")
    route = json.loads(route_path.read_text())
    transition_timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
    unmeasured_load = []           # pictures with no measured load latency (reported below)
    tuning = json.loads((ROOT / 'data/config/background-tuning.json').read_text())
    needs_silhouette = silhouette_backgrounds(route)
    figures = figures_on(route, decode)
    steps = morph_steps(route)
    curtains = curtain_backgrounds(route)
    snowy = snow_backgrounds(route)
    statics = static_backgrounds(route)
    lenses = sorted(vignette_backgrounds(route))
    lens_pictures = {raw_id for raw_id, _ in lenses}
    if len(curtains) > 1: raise ValueError(f'Picture effect $30 shown on several backgrounds: {sorted(curtains)}')
    overlays = overlay_pairs(route)
    curtain_md_id, curtain_data, overlay_data = None, None, []
    ids = picture_ids(route)
    manifest = json.loads((decode / 'out/backgrounds/background_manifest_rom_v000.json').read_text())
    resources = {r['gfx_id']: r for r in manifest['resources']}
    rom = (decode / 'original.smc').read_bytes()
    if len(rom) % 32768 == 512: rom = rom[512:]
    static_tiles = television.extract_static(rom)['tiles'] if statics else 0
    tones = luma_tone.extract(rom)

    def source_colors(resource):
        offset = int(resource['palette_pointer']['file_offset'].replace('$', ''), 16)
        size = resource['palette']['color_count'] * 2
        data = rom[offset + 1:offset + 1 + size]
        return [int.from_bytes(data[i:i+2], 'little') for i in range(0, size, 2)]

    def source_fade_max(resource, luma=False):
        colors = source_colors(resource)
        if luma:
            # Picture effect $01 (luma_tone): each colour's tone.
            colors = [tones[luma_tone.entry(c)] for c in colors]
        return max((c >> shift) & 31 for c in colors for shift in (0, 5, 10))

    def source_luma_black(resource):
        """Whether a colour of the picture reaches the tone table's last entry, the black past it."""
        return any(luma_tone.entry(c) == luma_tone.ENTRIES - 1 for c in source_colors(resource))

    output.mkdir(parents=True, exist_ok=True)
    previews = output / 'previews'
    previews.mkdir(exist_ok=True)
    blob, maps, pals, offsets, entries, counts, nsils = bytearray(), [], [], [], [], [], []
    burns = []
    names = []
    lens_sources = {}
    for raw_id in list(ids) + [(name, Path(path)) for name, path in extra]:
        if isinstance(raw_id, tuple):
            # An extra picture: no silhouettes, no user art, never the PAL0 colors.
            names.append(raw_id[0])
            source, raw_id = raw_id[1], raw_id[0]
            settings = dict(tuning['defaults'], **EXTRA_SETTINGS, silhouette_colors=0)
            settings['darken'] *= settings.pop('gain', 1.0)
            settings.setdefault('levels', gen.DEFAULT_LEVELS)
            source_kind = 'profile'
        else:
            names.append(f'SFC_{raw_id:03d}')
            primary = next(v for v in resources[raw_id]['variants'] if v['role'] == 'primary')
            source = decode / primary['output'][0]
            settings = conversion_settings(tuning, raw_id, raw_id in needs_silhouette)
            # The snow's colors take PAL0 1-7 and the curtain's particles PAL0 1-12 (main.c
            # setSnowReservedColors, PORT_CURTAIN_BG), so those pictures are quantized into PAL1-3.
            # Without this the choice is the quantizer's, and a person on the picture can tip it:
            # silhouette 354 on the curtain room (picture 45) at ending 10 made it take PAL0.
            if raw_id in snowy or raw_id in curtains or raw_id in statics: settings['palette'] = 'off'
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
        if raw_id in lens_pictures: lens_sources[raw_id] = source
        overlay_cells = None
        if raw_id in curtains:
            # Picture effect $30: the room is converted with no overlay (the way of the fifth
            # later-play gate shows it so), and the overlay's cels with the same palettes.
            source, variants, sides, still, effect_data = curtain_sources(decode, rom, source,
                                                                           output / f'effect-{raw_id:03d}')
        elif raw_id in overlays:
            # OVERLAY ($1037): quantize the picture with each overlay on it with the same palettes,
            # so the runtime can swap the cells where the two differ (PORT_BLINK, PORT_OVERLAY).
            variants, overlay_cells = [], []
            for one in overlays[raw_id]:
                overlay_png, cells = overlay_source(decode, rom, raw_id, one, source,
                                                    output / f'effect-{raw_id:03d}-{one:03d}')
                variants.append((overlay_png, cells))
                overlay_cells.append(cells)
        source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
        cache = output / f'cache-{label}.json'
        sil_colors = None
        if settings['silhouette_colors']:
            # The people's results on this picture take the inks; a figure of another colour on it
            # (the stock) takes the last one.
            others, area = figures.get(raw_id, ({}, None))
            other = sorted(others)[:1]
            sil_colors = people_inks(source, settings['darken'], 3 - bool(other), gen.SIL_PAL3, area)
            if other: sil_colors.append(figure_ink(source, other[0], others[other[0]]))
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
                kwargs = {k: settings[k] for k in ('resampling', 'flatramp', 'flat_thr', 'levels', 'dither') if k in settings}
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
        if raw_id in curtains:
            curtain_md_id, curtain_data = len(entries), (sides, still, variant_tiles, effect_data)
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
        if overlay_cells:
            # The picture's own tiles are the first state, the ones with the overlay on them the
            # second - one entry per overlay the ways put on this picture, in the order of
            # `overlays[raw_id]`, which is the order the $1037 names them by (`overlay_src`).
            for index, cells in enumerate(overlay_cells):
                plain = {cell: tiles[(tilemap[cell] & TILE_INDEX_MASK) * 32:
                                     (tilemap[cell] & TILE_INDEX_MASK) * 32 + 32] for cell in cells}
                overlay_data.append((len(entries), cells, [plain, variant_tiles[index]],
                                     overlays[raw_id][index]))
            if raw_id in statics:
                static_room(raw_id, {cell for cells in overlay_cells for cell in cells}, static_tiles)
        tile_count = len(tiles)//32
        counts.append(tile_count)
        nsils.append(settings['silhouette_colors'])
        offsets.append(len(blob)//32)
        blob.extend(tiles)
        maps.append(tilemap)
        pals.append(palette)
        # Preview exactly the produced MD tile indices and palette, in the values the console's DAC puts
        # out (what a capture shows); for pictures with people, the source colours of each index (burn_tables).
        pixels = []
        original = None
        if settings['silhouette_colors']:
            try: original = np.asarray(Image.open(source).convert('RGB').resize((256, 224), Image.LANCZOS), dtype=float)
            except OSError: pass                 # (a test's stand-in) the MD colours stand for the source's
        others_here, under = figures.get(raw_id, ({}, None))   # pixels the figures cover: their colours count
        if under is not None:
            under = under.copy()
            for area in others_here.values(): under |= area
        where = np.zeros((224, 256), dtype=np.int16)        # line * 16 + index of each pixel
        for y in range(224):
            for x in range(256):
                cell = tilemap[(y//8)*32+x//8]
                pos = (cell & 0x7FF)*32+(y%8)*4+(x%8)//2
                color = (tiles[pos] >> (0 if x%2 else 4)) & 15
                word = palette[(cell>>13)&3][color]
                pixels.append(tuple(DAC[(word>>shift)&7] for shift in (1,5,9)))
                where[y, x] = ((cell>>13)&3) * 16 + color
        burn = None
        if settings['silhouette_colors']:
            samples = [[None] * 16 for _ in range(4)]
            if original is not None:
                for k in range(64):
                    mine = where == k
                    if under is not None and (mine & under).any(): mine &= under
                    if mine.any(): samples[k // 16][k % 16] = original[mine]
            figure = sorted(others_here)[:1]
            keys = [(color, step) for step in sorted(steps.get(raw_id, {0})) for color in [SIL_COLOR_BASE] + figure]
            burn = burn_tables(samples, palette, settings['darken'], keys)
        burns.append(burn)
        preview = Image.new('RGB', (256,224));preview.putdata(pixels)
        preview.save(previews / f'background-{label}.png')
        # Silhouette ink, the curtain animation and the lens change cells, so each cell gets its own VRAM tile.
        own_tiles = settings['silhouette_colors'] or variants or raw_id in lens_pictures
        vram_tiles = BACKGROUND_CELLS if own_tiles else tile_count
        if source_kind == 'profile':
            entries.append(dict(name=raw_id, source_load_frames=DEFAULT_LOAD_FRAMES, source_fade_max=31, source_fade_luma_max=31,
                                source_kind=source_kind, source_file=source.name, md_id=len(entries), source_sha256=source_sha,
                                tiles=tile_count, vram_tiles=vram_tiles, own_tiles=bool(own_tiles), settings=settings))
        else:
            # Under a lens the fade levels are still the picture's: the source subtracts after them.
            load_frames = transition_timing['backgrounds'].get(str(raw_id))
            if load_frames is None:
                # No measurement of this picture on the source yet: the default stands in, and the
                # build says so (AGENTS.md: a table must not pass over what it does not hold).
                unmeasured_load.append(raw_id)
                load_frames = DEFAULT_LOAD_FRAMES
            entries.append(dict(source_load_frames=load_frames, source_fade_max=source_fade_max(resources[raw_id]), source_fade_luma_max=source_fade_max(resources[raw_id], True), source_luma_black=source_luma_black(resources[raw_id]), source_kind=source_kind, source_file=source.name, sfc_id=raw_id, md_id=len(entries), source_sha256=source_sha, tiles=tile_count, vram_tiles=vram_tiles, own_tiles=bool(own_tiles), settings=settings))
        print(f'BG {label}: {len(tiles)} bytes', flush=True)
    if unmeasured_load:
        print(f'BG load latency: no measurement for {sorted(unmeasured_load)} ({DEFAULT_LOAD_FRAMES} frames each). Measure them with a run of their way (ops record_sfc.py --no-video --probe scripts/mesen/fade_timing_trace.lua --sram a bookmark of the page before the choice --choose FIELD=OPTION, then measure_fade_timing.py --backgrounds) and put them in data/config/background-transition-timing.json.', flush=True)
    if len(overlay_data) != sum(len(one) for one in overlays.values()):
        raise ValueError(f'{sum(len(one) for one in overlays.values()) - len(overlay_data)} of the '
                         f'picture-overlay pairs {overlays} were not converted')
    if len(blob)//32 > 65535: raise ValueError('Tile offsets exceed u16; change resource ABI first')
    check_one_conversion(entries)
    count = len(entries)
    max_vram_tiles = max(entry['vram_tiles'] for entry in entries)
    if any(len(m) != BACKGROUND_CELLS for m in maps): raise ValueError('Unexpected background map size')
    for entry, offset in zip(entries, offsets): entry['tile_offset'] = offset
    lens_list, lens_blocks = lens_data(decode, rom, lenses, entries, blob, maps, pals, lens_sources)
    lens_header, lens_body = background_lens.sources([lens['md_id'] for lens in lens_list])
    tables = max([0] + [len(burn) for burn in burns if burn])
    # Tiles and maps go to the mapper pages (targets/md/engine/scripts/rom_banks.py),
    # which also declares back_tile_data[] and back_map[]; the small tables stay here.
    (output / 'back_tiles.bin').write_bytes(blob)
    (output / 'back_lens.bin').write_bytes(lens_blocks)
    (output / 'back_maps.bin').write_bytes(b''.join(struct.pack(f'>{len(m)}H', *m) for m in maps))
    (output / 'back_img.h').write_text('#ifndef _BACK_IMG_H_\n#define _BACK_IMG_H_\n#include <genesis.h>\n'
        f'#define BACK_W 32\n#define BACK_H 28\n#define BACK_IMAGES {count}\n#define BACK_MAXTILES {max_vram_tiles}\n'
        '#define BACK_PACKED_TILES 1\n'
        'extern const u16 back_pal[BACK_IMAGES][4][16];\n'
        'extern const u16 back_numtiles[BACK_IMAGES], back_nsil[BACK_IMAGES];\n'
        f'#define BACK_BURN_COUNT {max(1, sum(len(burn) for burn in burns if burn))}\n'
        '// Burning people: the table of palette indices of each figure colour at each $103F step\n'
        '// (build_route_backgrounds.burn_tables). Picture i has back_burn_first[i] up to\n'
        '// back_burn_first[i + 1]; with none at all, one table of colour 0xFFFF (none) stands alone.\n'
        'extern const u16 back_burn_first[BACK_IMAGES + 1];\n'
        'extern const u16 back_burn_color[BACK_BURN_COUNT];\n'
        'extern const u8 back_burn_step[BACK_BURN_COUNT];\n'
        'extern const u8 back_burn[BACK_BURN_COUNT][4][16];\n'
        'extern const char *const back_name[BACK_IMAGES];\n' + '\n'.join(lens_header) + '\n#endif\n')
    def numbers(values): return '{'+','.join(str(v) for v in values)+'}'
    lines = ['#include "back_img.h"', f'const u16 back_numtiles[BACK_IMAGES] = {numbers(counts)};',
             f'const u16 back_nsil[BACK_IMAGES] = {numbers(nsils)};',
             'const char *const back_name[BACK_IMAGES] = {'+','.join(f'"{n}"' for n in names)+'};',
             'const u16 back_pal[BACK_IMAGES][4][16] = {'+','.join('{'+','.join(numbers(r) for r in p)+'}' for p in pals)+'};']
    if len(burns) != len(pals): raise ValueError('A burn table for each picture')
    keys = [(picture, key) for picture, burn in enumerate(burns) for key in (burn or {})]
    first = [0]
    for burn in burns: first.append(first[-1] + len(burn or {}))
    rows = [burns[picture][key] for picture, key in keys] or [[[0] * 16] * 4]
    keys = [key for _, key in keys] or [(0xFFFF, 0)]
    lines += [f'const u16 back_burn_first[BACK_IMAGES + 1] = {numbers(first)};',
              'const u16 back_burn_color[BACK_BURN_COUNT] = ' + numbers(c for c, _ in keys) + ';',
              'const u8 back_burn_step[BACK_BURN_COUNT] = ' + numbers(s for _, s in keys) + ';',
              'const u8 back_burn[BACK_BURN_COUNT][4][16] = {' + ','.join(
                  '{' + ','.join(numbers(row) for row in table) + '}' for table in rows) + '};']
    (output / 'back_img.c').write_text('\n'.join(lines + lens_body)+'\n')
    effect_h, effect_c = effect_files(curtain_md_id, *(curtain_data or ({}, (), None, None)), overlays=overlay_data)
    (output / 'effect_img.h').write_text(effect_h)
    (output / 'effect_img.c').write_text(effect_c)
    (output / 'manifest.json').write_text(json.dumps(dict(format='kamaitachi-md-backgrounds', version=5,
        tuning=tuning, route=route['route'], tiles_bytes=len(blob), resources=entries, lenses=lens_list, palettes=pals,
        burn_table_count=tables,
        burn_tables=[{f'{c}/{s}': rows for (c, s), rows in b.items()} if b else None for b in burns],
        overlays=[dict(picture=picture, overlay=src, md_id=md_id)
                  for md_id, _, _, src in overlay_data
                  for picture in [next(e['sfc_id'] for e in entries if e['md_id'] == md_id)]],
        unmeasured_load_frames=sorted(unmeasured_load),
        command_load_frames=transition_timing.get('commands', {}),
        from_input_frames=transition_timing.get('from_input', {}),
        effect_fade_frames=transition_timing.get('effect_fade_frames', {}),
        red_noise=red_noise.extract(rom) if any(red_noise.used(events) for events in route_paths(route)) else None,
        end_glyph=end_glyph.extract(rom) if any(end_glyph.used(events) for events in route_paths(route)) else None,
        blood_fall=blood_fall.extract(rom, decode)
        if any(blood_fall.used(events) for events in route_paths(route)) else None,
        iris=iris.extract(rom) if any(iris.used(events) for events in route_paths(route)) else None,
        fade_steps=fade_steps.extract(rom, {index for events in route_paths(route)
                                            for index in fade_steps.used(events)}) or None,
        snow_flakes=snow_flakes.extract(rom) if any(snow_flakes.used(events) for events in route_paths(route)) else None,
        television=(dict(television.extract(rom), static_backgrounds=sorted(statics))
                    if any(television.used(events) for events in route_paths(route)) else None),
        shake=shake.extract(rom, {effect for events in route_paths(route)
                                  for effect in shake.used(events)}) or None,
        snow_winds=snow_wind.extract(rom, {effect for events in route_paths(route)
                                           for effect in snow_wind.used(events)}),
        whiteout=whiteout.extract(rom, {effect for events in route_paths(route)
                                        for effect in whiteout.used(events)}) or None,
        flashes=flashes.extract(rom, {effect for events in route_paths(route)
                                      for effect in flashes.used(events)}) or None,
        swirl=swirl.extract(rom, {effect for events in route_paths(route)
                                  for effect in swirl.used(events)}) or None),
        indent=2)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('route', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--decode', type=Path, default=ROOT / 'decoder')
    p.add_argument('--background-art', type=Path, help='Optional user-provided tuned images; blur_NAME, hires_NAME, NAME precedence')
    a = p.parse_args()
    build(a.route, a.decode, a.output, a.background_art)
