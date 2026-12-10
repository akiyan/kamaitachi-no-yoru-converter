"""genback.process の variants: 差し替えるセルの色もパレット選びに入る（重ね絵の人物など）。"""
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

W, H, TW = 256, 224, 32
BASE_RGB = (40, 44, 60)          # 夜の絵のような暗い青灰
FIGURE_RGB = (232, 148, 56)      # そこにない色（重ね絵の人物）
BOX = (slice(64, 96), slice(96, 128))
CELLS = [ty * TW + tx for ty in range(8, 12) for tx in range(12, 16)]


def pictures(root):
    """本画像と、箱の中だけ別の色にした variant。"""
    base = np.zeros((H, W, 3), np.uint8)
    base[:, :] = BASE_RGB
    base[::2] += 6                               # 量子化に仕事をさせる段
    base[:, ::3] += 3
    variant = base.copy()
    variant[BOX[0], BOX[1]] = FIGURE_RGB
    variant[BOX[0], BOX[1]][::2] -= 20
    paths = []
    for name, image in (('base.png', base), ('variant.png', variant)):
        path = root / name
        Image.fromarray(image).save(path)
        paths.append(path)
    return paths


def decoded(tile, palrow):
    """4bpp のタイル → 実機が出す RGB の列。"""
    out = []
    for byte in tile:
        for index in (byte >> 4, byte & 15):
            word = palrow[index]
            out.append([gen.DAC_LEVELS[(word >> shift) & 7] for shift in (1, 5, 9)])
    return np.asarray(out, dtype=np.float64)


class VariantPaletteTests(unittest.TestCase):
    def test_a_cell_the_runtime_swaps_keeps_both_states_colours(self):
        with tempfile.TemporaryDirectory() as tmp:
            base, variant = pictures(Path(tmp))
            tiles, bmap, palrows, variant_tiles = gen.process(
                str(base), 1.0, variants=[(str(variant), CELLS)])
        cell = CELLS[len(CELLS) // 2]
        row = palrows[int(bmap[cell]) >> 13]
        figure = decoded(variant_tiles[0][cell], row).mean(0)
        # 人物の色で描けている（本画像のパレットのままなら、彩度のない灰色になる）。
        self.assertLess(np.linalg.norm(figure - np.array(FIGURE_RGB, float)), 70, figure)
        self.assertGreater(figure.max() - figure.min(), 60, figure)
        # 同じセルの本画像のほうは、元の暗い色のまま。
        plain = decoded(tiles[32 * cell:32 * cell + 32], row).mean(0)
        self.assertLess(np.linalg.norm(plain - np.array(BASE_RGB, float)), 40, plain)

    def test_a_picture_with_no_cells_to_swap_converts_as_it_did(self):
        with tempfile.TemporaryDirectory() as tmp:
            base, variant = pictures(Path(tmp))
            plain = gen.process(str(base), 1.0)
            same = gen.process(str(base), 1.0, variants=[(str(variant), [])])
        self.assertEqual(plain[0], same[0])
        self.assertEqual(list(plain[1]), list(same[1]))
        self.assertEqual(plain[2], same[2])


if __name__ == '__main__':
    unittest.main()
