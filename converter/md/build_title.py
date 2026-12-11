#!/usr/bin/env python3
"""Convert the source title's snow, blood and lettering into MD palette steps.

The SFC title changes only palettes (see docs/sfc-title-sequence.md). This keeps
the original color indices of background gfx $00 and $67 and precomputes every
palette the source writes: the hidden snow, two sprays and 31 blend steps.

A still palette takes, for each component, the 3-bit level whose DAC output is
nearest by lightness (`nearest`). The blend from the blood back to the snow goes
through the MD's levels in a way that follows the source on the screen
(`blend_paths`): the blend moves every component by 5-bit values, while the MD
has 4-5 levels on the way, so each color alone would hold for several steps and
then jump.
"""
import argparse
import importlib.util
import itertools
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from title_source import (  # noqa: E402,F401
    WIDTH, HEIGHT, COLUMNS, ROWS, SNOW_GFX, LOGO_GFX, SNOW_ROW, LOGO_ROW, SNOW_HIDDEN, BLOOD, SPRAY_STARTS,
    SPRAY_COLORS, LOGO_START, LOGO_END, BLEND_TABLE, BLEND_STEPS, TITLE_MUSIC, file_offset, words, blend,
    source_steps, decoded, indices)

_spec = importlib.util.spec_from_file_location(
    'genback', Path(__file__).resolve().parents[2] / 'targets/md/engine/scripts/genback.py')
genback = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(genback)

DAC = genback.DAC_LEVELS.astype(float)          # what each 3-bit level puts out (0 49 87 ... 255)

def source_rgb8(color):
    """The SFC's 15-bit color as the 8-bit values the screen shows (5 bits spread to 8)."""
    return np.array([(color >> shift & 31) << 3 | (color >> shift & 31) >> 2 for shift in (0, 5, 10)])


def lightness(value):
    return np.cbrt((np.asarray(value, dtype=float) / 255.0) ** genback.GAMMA + genback.FLARE)


def nearest_level(value):
    """The 3-bit level whose DAC output is nearest by lightness to the SFC's 5-bit value."""
    return int(np.abs(lightness(value << 3 | value >> 2) - lightness(DAC)).argmin())


# Each 5-bit value's level by itself. Evenly spaced levels (round(v * 7 / 31)) put 3, 7, 8 and
# 12 a level too bright and 24 and 28 a level too dark.
LEVELS = [nearest_level(value) for value in range(32)]
TIE = 0.1          # of the gap between two levels: nearer than this to the middle is a tie


def level_table(images):
    """[3-bit level for each 5-bit value] for a picture: images are arrays of 5-bit components
    (each component of each picture as its own array).

    Each value takes its nearest level by lightness, except where that is a tie: the source's
    light gray 28 (231) is as near 206 as 255. There the choice keeps the borders the picture
    has: a value that would join a value it borders (as 28 would join the white 31 of the power-on
    logo's lines, and the lines would vanish) takes the other level. The levels keep the values'
    order; among the ways with the fewest lost borders (counted by the pixels along them and their
    lightness), the one nearest by lightness."""
    count, borders = np.zeros(32), np.zeros((32, 32))
    for image in images:
        image = np.asarray(image)
        count += np.bincount(image.ravel(), minlength=32)
        for a, b in ((image[:, 1:], image[:, :-1]), (image[1:], image[:-1])):
            apart = a != b
            np.add.at(borders, (np.minimum(a, b)[apart], np.maximum(a, b)[apart]), 1)
    value_light = lightness(np.arange(32) << 3 | np.arange(32) >> 2)
    level_light = lightness(DAC)
    choices = []
    for v in range(32):
        far = np.abs(value_light[v] - level_light)
        best, second = np.argsort(far)[:2]
        tie = abs(far[best] - far[second]) < TIE * abs(level_light[best] - level_light[second])
        choices.append(sorted({int(best), int(second)}) if tie and count[v] else [int(best)])
    # A shortest path over the values in order: (lost borders, lightness error), the state being
    # the level and where the run of values on that level starts.
    used = [v for v in range(32) if count[v]]
    ways = {(level, 0): ((0.0, count[used[0]] * (value_light[used[0]] - level_light[level]) ** 2), None)
            for level in choices[used[0]]}
    history = [ways]
    for i in range(1, len(used)):
        v, nxt = used[i], {}
        for (level, run), ((lost, error), _) in ways.items():
            for to in choices[v]:
                if to < level:
                    continue
                joined = sum(borders[used[j], v] * (value_light[v] - value_light[used[j]]) ** 2
                             for j in range(run, i)) if to == level else 0.0
                key = (to, run if to == level else i)
                cost = (lost + joined, error + count[v] * (value_light[v] - level_light[to]) ** 2)
                if key not in nxt or cost < nxt[key][0]:
                    nxt[key] = (cost, (level, run))
        if not nxt:
            raise ValueError('No order-keeping levels for the picture')
        ways = nxt
        history.append(ways)
    table = list(LEVELS)
    key = min(ways, key=lambda k: ways[k][0])
    for i in range(len(used) - 1, -1, -1):
        table[used[i]] = key[0]
        key = history[i][key][1]
    return table


def nearest(color, levels=LEVELS):
    """(r, g, b) 3-bit levels of a 15-bit color (levels: a table from level_table).

    The 5-bit gray 16 of the snow's darkest step falls to level 3 this way, below the snow's main
    level 4, so the outer outline of the lettering stays apart from the snow."""
    return tuple(levels[color >> shift & 31] for shift in (0, 5, 10))


def word(levels):
    red, green, blue = levels
    return blue << 9 | green << 5 | red << 1


LATTICE = np.array(list(itertools.product(range(8), repeat=3)))
LATTICE_LIGHT = genback.light(DAC[LATTICE])
LATTICE_LAB = genback.oklab(LATTICE_LIGHT)
LATTICE_ID = {tuple(int(v) for v in row): i for i, row in enumerate(LATTICE)}


def blur_matrix(n, sigma):
    x = np.arange(n)
    m = np.exp(-(x[:, None] - x[None]) ** 2 / (2 * sigma * sigma))
    return m / m.sum(1, keepdims=True)


BLUR_SIGMA = 1.5         # pixels: the screen seen from a little away, where neighbouring colors mix
SAMPLE_STRIDE = 6        # the screen is measured on every sixth pixel each way
OWN_WEIGHT = 0.3         # each color's own distance from the source, against the screen's


def hue_kept(sequence, states):
    """[step, state]: the state's components are in the source color's order at that step (a red
    stays redder than it is green or blue; equal green and blue stay equal), so no step shows a
    tint the source does not have."""
    source = np.array([[c >> shift & 31 for shift in (0, 5, 10)] for c in sequence])   # step, 3
    levels = LATTICE[states]                                                          # state, 3
    kept = np.ones((len(sequence), len(states)), bool)
    for a, b in ((0, 1), (0, 2), (1, 2)):
        order = np.sign(source[:, a] - source[:, b])[:, None]
        diff = np.sign(levels[:, a] - levels[:, b])[None]
        kept &= np.where(order == 0, diff == 0, diff * order >= 0)
    return kept


def blend_paths(sequences, pixels, rounds=2, levels=LEVELS):
    """[[3-bit levels at each step] for each color] for colors that change along the blend.

    sequences: [[15-bit source color at each step]] for each color; pixels: an image of color
    numbers (the colors' indices into sequences, -1 where none of them shows).

    The blend moves each component by 5-bit values; the MD has 4-5 levels on the way, so each
    color alone would hold for several steps and then jump (the screen changed in 23 of the 31
    steps, by up to half again the source's largest step). The colors of the snow are fine noise,
    so the eye sees their mix. Each color takes a path through the levels that never turns back
    (each component goes only the way the source goes, from the nearest levels at the start to
    those at the end), and the paths are chosen together so that the screen, blurred by
    BLUR_SIGMA, stays near the source's at every step, with each color near its own source color
    too. A color is fitted with the others fixed (a shortest path over the steps), a few rounds."""
    count, steps = len(sequences), len(sequences[0])
    gy, gx = blur_matrix(pixels.shape[0], BLUR_SIGMA), blur_matrix(pixels.shape[1], BLUR_SIGMA)
    rows, cols = np.arange(0, pixels.shape[0], SAMPLE_STRIDE), np.arange(0, pixels.shape[1], SAMPLE_STRIDE)
    weights = np.stack([(gy @ (pixels == k) @ gx.T)[np.ix_(rows, cols)].ravel() for k in range(count)])
    shown = weights.sum(0) > 1e-3
    weights = weights[:, shown]
    share = weights.sum(1) / weights.sum()
    source_light = genback.light(np.array([[source_rgb8(c) for c in seq] for seq in sequences], float))
    source_lab = genback.oklab(source_light)                                   # color, step, 3
    target = genback.oklab(np.einsum('kp,ksc->spc', weights, source_light))   # step, pixel, 3
    ends = [(LATTICE_ID[nearest(seq[0], levels)], LATTICE_ID[nearest(seq[-1], levels)]) for seq in sequences]
    # The nearest levels at each step, as the start, and for colors that show nowhere.
    paths = np.array([[LATTICE_ID[nearest(c, levels)] for c in seq] for seq in sequences])
    for k, (a, z) in enumerate(ends):
        lo, hi = np.minimum(LATTICE[a], LATTICE[z]), np.maximum(LATTICE[a], LATTICE[z])
        paths[k] = [LATTICE_ID[tuple(int(v) for v in np.clip(LATTICE[i], lo, hi))] for i in paths[k]]
    for _ in range(rounds):
        for k, (a, z) in enumerate(ends):
            if a == z and len({*sequences[k]}) == 1:
                continue
            near = weights[k] > 1e-4
            if not near.any():
                continue
            way = np.sign(LATTICE[z] - LATTICE[a])
            lo, hi = np.minimum(LATTICE[a], LATTICE[z]), np.maximum(LATTICE[a], LATTICE[z])
            states = np.flatnonzero(np.all((LATTICE >= lo) & (LATTICE <= hi), 1))
            light = LATTICE_LIGHT[paths]                                            # color, step, 3
            rest = (np.einsum('kp,ksc->spc', weights[:, near], light)
                    - weights[k, near][None, :, None] * light[k][:, None, :])     # step, pixel, 3
            seen = genback.oklab(rest[:, None] + weights[k, near][None, None, :, None]
                                 * LATTICE_LIGHT[states][None, :, None, :])      # step, state, pixel, 3
            cost = ((seen - target[:, None, near]) ** 2).sum((-1, -2)) / weights.shape[1]
            cost += OWN_WEIGHT * share[k] * ((LATTICE_LAB[states][None] - source_lab[k][:, None]) ** 2).sum(-1)
            cost[~hue_kept(sequences[k], states)] = np.inf
            move = LATTICE[states][None] - LATTICE[states][:, None]
            allowed = np.all(np.where(way == 0, move == 0, move * way >= 0), 2)
            step_cost = np.where(allowed, 0.0, np.inf)
            start, end = list(states).index(a), list(states).index(z)
            total = np.full(len(states), np.inf)
            total[start] = 0.0
            back = []
            for s in range(1, steps):
                options = total[:, None] + step_cost
                best = options.argmin(0)
                total = options[best, np.arange(len(states))] + cost[s]
                back.append(best)
            if not np.isfinite(total[end]):
                raise RuntimeError(f'No path through the MD levels for blend color {k}')
            way_back = [end]
            for best in reversed(back):
                way_back.append(int(best[way_back[-1]]))
            paths[k] = states[way_back[::-1]]
    return [[tuple(int(v) for v in LATTICE[i]) for i in path] for path in paths]


def md_steps(snow_source, logo_source, snow, logo):
    """(snow steps, lettering steps) as MD color words: the still palettes by nearest levels
    (level_table over the pictures the screen holds), the
    blend (the second spray and the 31 steps after it, and the lettering's 32) by blend_paths."""
    snow_source, logo_source = [list(p) for p in snow_source], [list(p) for p in logo_source]
    start = len(snow_source) - len(logo_source)            # the snow step where the blend starts
    snow, logo = np.asarray(snow), np.asarray(logo)
    sequences, numbers = [], np.full(snow.shape, -1)
    for name, palettes, image, where in (('snow', snow_source[start:], snow, logo == 0),
                                         ('logo', logo_source, logo, logo > 0)):
        for index in range(1, 16):
            numbers[where & (image == index)] = len(sequences)
            sequences.append([palette[index] for palette in palettes])
    # The pictures the screen holds: the hidden snow, the sprayed blood with the red lettering, the
    # snow back with the lettering.
    held = [np.asarray(snow_source[0])[snow],
            np.where(logo > 0, np.asarray(logo_source[0])[logo], np.asarray(snow_source[start])[snow]),
            np.where(logo > 0, np.asarray(logo_source[-1])[logo], np.asarray(snow_source[-1])[snow])]
    levels = level_table([picture >> shift & 31 for picture in held for shift in (0, 5, 10)])
    paths = blend_paths(sequences, numbers, levels=levels)
    snow_steps = [[word(nearest(c, levels)) for c in palette] for palette in snow_source[:start]]
    snow_steps += [[0] + [word(paths[index - 1][s]) for index in range(1, 16)]
                   for s in range(len(logo_source))]
    logo_steps = [[0] + [word(paths[15 + index - 1][s]) for index in range(1, 16)]
                  for s in range(len(logo_source))]
    for steps, palettes in ((snow_steps, snow_source), (logo_steps, logo_source)):
        for row, palette in zip(steps, palettes):
            row[0] = word(nearest(palette[0], levels))
    return snow_steps, logo_steps


def preview_rgb(color):
    return [int(DAC[value]) for value in (color >> 1 & 7, color >> 5 & 7, color >> 9 & 7)]


def save_indexed(path, pixels, colors):
    image = Image.new('P', (WIDTH, HEIGHT))
    image.putdata([value for row in pixels for value in row])
    image.putpalette([channel for color in colors for channel in preview_rgb(color)] + [0] * 3 * 240)
    image.save(path)
    with Image.open(path) as saved:
        if saved.mode != 'P' or saved.tobytes() != image.tobytes():
            raise RuntimeError(f'Indexed PNG changed color indices: {path}')


def build(source, output):
    rom = (source / 'original.smc').read_bytes()
    snow_source, logo_source = source_steps(rom)
    snow = indices(*decoded(source, SNOW_GFX), SNOW_ROW)
    logo = indices(*decoded(source, LOGO_GFX), LOGO_ROW)
    if any(value == 0 for row in snow for value in row):
        raise ValueError('The title snow must not use the backdrop color')
    snow_steps, logo_steps = md_steps(snow_source, logo_source, snow, logo)
    output.mkdir(parents=True, exist_ok=True)
    save_indexed(output / 'snow.png', snow, snow_steps[0])
    save_indexed(output / 'logo.png', logo, logo_steps[-1])
    for name, step in (('sprayed', 2), ('final', -1)):
        snow_colors = [preview_rgb(color) for color in snow_steps[step]]
        logo_colors = [preview_rgb(color) for color in logo_steps[0 if step == 2 else -1]]
        preview = Image.new('RGB', (WIDTH, HEIGHT))
        preview.putdata([tuple(logo_colors[l] if l else snow_colors[s]) for srow, lrow in zip(snow, logo)
                         for s, l in zip(srow, lrow)])
        preview.save(output / f'preview-{name}.png')
    manifest = dict(format='kamaitachi-md-title', version=1, snow='snow.png', logo='logo.png',
                    music=TITLE_MUSIC, blend_steps=BLEND_STEPS, snow_steps=snow_steps, logo_steps=logo_steps,
                    source_snow_steps=snow_source, source_logo_steps=logo_source)
    (output / 'title.json').write_text(json.dumps(manifest) + '\n')
    print(f'Title: {sum(v != 0 for row in logo for v in row)} lettering pixels, '
          f'{len(snow_steps)} snow and {len(logo_steps)} lettering palettes', flush=True)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepare_source output directory')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.source, args.output)
