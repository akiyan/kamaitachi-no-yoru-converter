"""genback.process: what the console shows of a picture keeps the source's colours without blocks."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('genback', ROOT / 'targets/md/engine/scripts/genback.py')
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

W, H = 256, 224


def convert(image, **options):
    """(process's result, each cell's palette line (28, 32), the picture as the console shows it)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'picture.png'
        Image.fromarray(image.astype(np.uint8)).save(path)
        result = gen.process(str(path), 1.0, **options)
    tiles, bmap, palrows = result[:3]
    shown = np.zeros((H, W, 3))
    for cell, attr in enumerate(bmap):
        ty, tx = divmod(cell, 32)
        row = palrows[int(attr) >> 13]
        tile = tiles[32 * (int(attr) & 0x7FF):32 * (int(attr) & 0x7FF) + 32]
        for i, byte in enumerate(tile):
            for k, index in enumerate((byte >> 4, byte & 15)):
                word = row[index]
                shown[ty * 8 + i // 4, tx * 8 + 2 * (i % 4) + k] = [gen.DAC_LEVELS[word >> s & 7] for s in (1, 5, 9)]
    return result, (np.asarray(bmap) >> 13).reshape(28, 32), shown


def cell_means(image):
    return image.reshape(28, 8, 32, 8, 3).mean((1, 3))


def wall():
    """A warm wall lit from the middle (5-bit steps, as the SFC gives), with a dark wooden band and a green
    patch: more colours than one palette holds, so the cells take several palettes."""
    y, x = np.mgrid[0:H, 0:W]
    glow = 1 - np.hypot((x - 128) / 160, (y - 100) / 140).clip(0, 1)
    image = np.stack([110 + 90 * glow, 102 + 86 * glow, 78 + 70 * glow], -1)
    image[150:180] = [96, 56, 24] + (x[150:180, :, None] % 16) * [2, 1, 0]
    image[20:60, 20:90] = [40, 96, 48] + (y[20:60, 20:90, None] % 8) * [1, 3, 1]
    return (np.floor(image / 8) * 8).clip(0, 255)


class QuantizerTests(unittest.TestCase):
    def test_no_palette_collapses_onto_one_colour(self):
        (_, _, palrows), _, _ = convert(wall(), use_pal0=False)
        for row, cap in zip(palrows[1:], gen.palette_caps_no_pal0(0)):
            self.assertEqual(len(set(row[1:1 + cap])), cap, [hex(v) for v in row])

    def test_cells_of_different_palettes_average_to_the_source(self):
        image = wall()
        _, groups, shown = convert(image, use_pal0=False)
        self.assertGreater(len(set(groups[2:14].flat)), 1)            # the glow spans palettes
        light = lambda a: (a / 255.0) ** 2.2
        source, md = cell_means(light(image)), cell_means(light(shown))
        # every cell of the wall, whatever its palette, comes out within a small step of the source's
        # light (a block would be a whole step off: (119 vs 146)^2.2 is 0.36 against 0.54)
        wall_cells = np.zeros((28, 32), bool)
        wall_cells[0:18] = True
        wall_cells[2:8, 2:12] = False
        error = np.abs(md - source).max(2)[wall_cells]
        self.assertLess(error.max(), 0.05, error.max())

    def test_near_black_stays_black(self):
        image = np.zeros((H, W, 3))
        image[:] = [8, 16, 8]                          # the SFC's near black of a night picture
        image[96:128, 96:160] = [222, 156, 74]          # a lit window
        _, _, shown = convert(image, use_pal0=False)
        dark = shown[:64]
        self.assertEqual(int(dark.max()), 0)

    def test_nearest_draws_without_a_dither(self):
        image = np.zeros((H, W, 3))
        image[:, :128] = [200, 60, 60]
        image[:, 128:] = [60, 60, 200]
        _, _, shown = convert(image, use_pal0=False, resampling='nearest')
        self.assertEqual(len(np.unique(shown[:, :120].reshape(-1, 3), axis=0)), 1)
        self.assertEqual(len(np.unique(shown[:, 136:].reshape(-1, 3), axis=0)), 1)


if __name__ == '__main__':
    unittest.main()
