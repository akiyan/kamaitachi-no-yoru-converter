"""The title's brightness fade on the MD: a 3-bit level for each level at each brightness.

The source lowers the master brightness (INIDISP) 15 -> 0, one step every 4 frames, and shows
each 5-bit component as floor(c * b / 15) (measured on MesenCE, docs/sfc-title-sequence.md).
Scaling the MD's 3-bit level index instead held most of the screen for 12-16 frames, then
jumped, and kept the darkest grey to the last step before a cut to black.

Here each level v at brightness b aims at the voltage DAC[v] * b / 15 and takes the nearest
level by lightness (the cube root of the light, with a little flare, as genback measures).
Both planes are low priority, so a step may use shadow mode, whose levels are twice as fine
below half brightness (BlastEM: 0 27 49 71 87 103 119 130); a step takes it where that is
nearer the aim, weighted by how much of the screen each level covers (the snow and the
lettering together). A level that is not black stays visible down to brightness 1, as on the
source, where the first visible step of the fade-in is lit too.
"""
import numpy as np

DAC = np.array([0, 49, 87, 119, 146, 174, 206, 255], dtype=float)
SHADOW = np.array([0, 27, 49, 71, 87, 103, 119, 130], dtype=float)
STEPS = 15
FLARE = 0.005


def lightness(value):
    return np.cbrt((np.asarray(value, dtype=float) / 255.0) ** 2.2 + FLARE)


def levels(b, scale):
    """[level shown at brightness b for each level 0..7] on the scale (DAC or SHADOW)."""
    aim = DAC * b / STEPS
    out = np.abs(lightness(aim)[:, None] - lightness(scale)[None]).argmin(1)
    if b:
        out = np.where(DAC > 0, np.maximum(out, 1), 0)
    return out


def tables(weights):
    """(levels[16][8], shadow mask): the CRAM level of each level at each brightness, and bit b
    set where the step is in shadow mode. weights: the screen's components at each level.

    Every step of the source changes the screen, so every step here does too where it can: the
    first step down from full would otherwise hold (146 at 14/15 is nearer 146 than 119). Among
    the candidates (the nearest levels in either mode, and in normal mode the nearest with one
    level a notch lower), the nearest that never shows a level brighter than the step above and
    changes the screen."""
    weights = np.asarray(weights, dtype=float)
    used = weights > 0
    table, mask = [None] * (STEPS + 1), 0
    above = DAC.copy()
    for b in range(STEPS, -1, -1):
        aim = lightness(DAC * b / STEPS)
        candidates = [(False, DAC, levels(b, DAC))]
        if 0 < b < STEPS:
            candidates.append((True, SHADOW, levels(b, SHADOW)))
        nearest = candidates[0][2]
        for v in np.flatnonzero(used):
            if nearest[v] > 1:
                lower = nearest.copy()
                lower[v] -= 1
                candidates.append((False, DAC, lower))
        options = []
        for shadow, scale, pick in candidates:
            cost = float((weights * (lightness(scale[pick]) - aim) ** 2).sum())
            moved = b == STEPS or bool((scale[pick] != above)[used].any())
            brighter = bool((scale[pick] > above).any())
            options.append((brighter, not moved, cost, shadow, pick, scale))
        _, _, _, shadow, pick, scale = min(options, key=lambda o: o[:3])
        above = scale[pick]
        table[b] = [int(v) for v in pick]
        mask |= shadow << b
    return table, mask
