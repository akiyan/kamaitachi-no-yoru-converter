#!/usr/bin/env python3
"""Pictures for the Game Gear: reduce a source screen and fit it to two palettes.

A Game Gear background tile uses one of two 16-color palettes. fit() finds two
palettes of 4-bit colors for a set of pictures (which then share them) and
chooses a palette for every 8x8 cell, alternating between assigning cells to the
palette that shows them best and moving each palette's colors to the mean of
the pixels it shows (k-means). Slots given in `reserved` hold fixed colors in
both palettes (text, for example) and are not used for the pictures. No
dithering. See docs/gg.md.
"""
import numpy as np

import gg_video as video

WIDTH, HEIGHT = video.WIDTH, video.HEIGHT


def shrink(image, size=(WIDTH, HEIGHT)):
    """A PIL image reduced to the Game Gear screen with area averaging, as 8-bit RGB (144, 160, 3)."""
    from PIL import Image
    return np.asarray(image.convert('RGB').resize(size, Image.BOX), dtype=np.float64)


def snap(rgb8):
    """8-bit RGB (..., 3) to the nearest 4-bit Game Gear levels (as Mesen shows them)."""
    return np.abs(np.asarray(rgb8, dtype=np.float64)[..., None] - video.GG_LEVELS).argmin(-1)


def cells(picture):
    """(144, 160, 3) -> (360, 64, 3)."""
    rows, columns = HEIGHT // 8, WIDTH // 8
    return picture.reshape(rows, 8, columns, 8, 3).transpose(0, 2, 1, 3, 4).reshape(rows * columns, 64, 3)


def _kmeans(pixels, k, rng, iterations=12, start=None):
    if len(pixels) == 0:
        return np.zeros((k, 3))
    unique = np.unique(pixels, axis=0)
    if len(unique) <= k:
        return np.vstack([unique, np.repeat(unique[:1], k - len(unique), axis=0)])
    centers = start if start is not None else unique[rng.choice(len(unique), k, replace=False)]
    for _ in range(iterations):
        nearest = ((pixels[:, None] - centers[None]) ** 2).sum(-1).argmin(1)
        for j in range(k):
            members = pixels[nearest == j]
            if len(members):
                centers[j] = members.mean(0)
    return centers


def _smooth(errors, count, columns, weight):
    """Palette per cell minimizing the cells' errors plus `weight` per pair of neighbors (4-connected, within
    one picture) that use different palettes (iterated conditional modes from the plain choice)."""
    choice = errors.argmin(0)
    n = errors.shape[1]
    index = np.arange(n)
    local = index % count
    neighbors = []
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        r, c = local // columns + dr, local % columns + dc
        valid = (r >= 0) & (r < count // columns) & (c >= 0) & (c < columns)
        neighbors.append((np.where(valid, index + dr * columns + dc, 0), valid))
    for _ in range(8):
        cost = errors.copy()
        for other, valid in neighbors:
            for p in range(2):
                cost[p] += weight * (valid & (choice[other] != p))
        new = cost.argmin(0)
        if np.array_equal(new, choice):
            break
        choice = new
    return choice


def fit(pictures, reserved=None, slots=16, rounds=12, seed=1, smoothness=0.5, words=None, single=False):
    """Two palettes for the pictures ((144, 160, 3) 8-bit RGB arrays).

    reserved: {slot: 4-bit RGB} kept in both palettes. words: palettes as fit() returns them, kept as they
    are (the pictures only choose from them). single: one palette for every cell (both the same), so that
    any cell's pixels show right in any other cell. Returns (palettes as two lists of 16 CRAM words,
    and per picture the slot of every pixel (144, 160) and the palette of every cell (18, 20))."""
    reserved = reserved or {}
    free = [s for s in range(slots) if s not in reserved]
    rng = np.random.default_rng(seed)
    rows, columns = HEIGHT // 8, WIDTH // 8
    count = rows * columns
    blocks = np.concatenate([cells(p) for p in pictures])                  # (n, 64, 3)
    if words is None and single:
        palette = _kmeans(blocks.reshape(-1, 3), len(free), rng, iterations=24)
        palettes = [palette, palette]
    if words is None:
        means = blocks.mean(1)
        # Start: the cells split in two by their mean colors (2-means), each palette from its cells' pixels.
        if not single:
            centers = _kmeans(means.copy(), 2, rng, iterations=20)
            choice = ((means[:, None] - centers[None]) ** 2).sum(-1).argmin(1)
            palettes = [_kmeans(blocks[choice == p].reshape(-1, 3), len(free), rng) for p in range(2)]
        for _ in range(0 if single else rounds):
            shown = [video.gg_8bit(snap(p)).astype(np.float64) for p in palettes]
            errors = np.stack([((blocks[:, :, None] - s[None, None]) ** 2).sum(-1).min(-1).sum(-1) for s in shown])
            choice = _smooth(errors, count, columns, smoothness * np.median(errors.min(0)))
            palettes = [_kmeans(blocks[choice == p].reshape(-1, 3), len(free), rng, iterations=6, start=palettes[p].copy())
                        for p in range(2)]
        levels = [snap(p) for p in palettes]
        words = []
        for p in range(2):
            row = [0] * slots
            for k, s in enumerate(free):
                row[s] = int(video.color_word(levels[p][k]))
            for s, rgb in reserved.items():
                row[s] = int(video.color_word(rgb))
            words.append(row)
    else:
        levels = [np.array([[words[p][slot] >> shift & 15 for shift in (0, 4, 8)] for slot in free]) for p in range(2)]
    shown = [video.gg_8bit(levels[p]).astype(np.float64) for p in range(2)]
    results, offset = [], 0
    errors = np.stack([((blocks[:, :, None] - s[None, None]) ** 2).sum(-1).min(-1).sum(-1) for s in shown])
    final = (np.zeros(errors.shape[1], dtype=np.int64) if single
             else _smooth(errors, count, columns, smoothness * np.median(errors.min(0))))
    for picture in pictures:
        block = blocks[offset:offset + count]
        palette = final[offset:offset + count]
        slot_of = np.zeros((count, 64), dtype=np.int64)
        for p in range(2):
            mask = palette == p
            nearest = ((block[mask][:, :, None] - shown[p][None, None]) ** 2).sum(-1).argmin(-1)
            slot_of[mask] = np.array(free)[nearest]
        slots_image = slot_of.reshape(rows, columns, 8, 8).transpose(0, 2, 1, 3).reshape(HEIGHT, WIDTH)
        results.append((slots_image, palette.reshape(rows, columns)))
        offset += count
    return words, results


def render(words, slots_image, cell_palette):
    """The picture the Game Gear shows: (144, 160, 3) 8-bit RGB."""
    per_pixel = np.repeat(np.repeat(cell_palette, 8, 0), 8, 1)
    cram = np.array(words[0] + words[1])
    return video.word_rgb(cram[slots_image + 16 * per_pixel]).astype(np.uint8)
