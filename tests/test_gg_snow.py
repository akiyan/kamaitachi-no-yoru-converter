from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_scene  # noqa: E402
import gg_snow  # noqa: E402
import snow_wind  # noqa: E402

# A wind of steps to the right, then to the left and up.
WIND = [(7, 3), (-1, 1), (-9, 0), (3, -1)] * 32 + [(0, 1)]


class SnowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            cls.report = gg_snow.build(Path(folder), WIND)
            cls.data = (Path(folder) / 'snow.bin').read_bytes()

    def pension(self):
        """The pension's records in snow.bin as (frames, sprites) Y, X and pattern."""
        banks = np.frombuffer(self.data, np.uint8, gg_snow.BANKS * gg_snow.BANK).reshape(gg_snow.BANKS, -1)
        records = banks[:, :gg_snow.PER_BANK * gg_snow.RECORD].reshape(gg_snow.FRAMES, gg_snow.RECORD).astype(int)
        return records[:, :64], records[:, 64::2], records[:, 65::2]

    def forest(self):
        """The forest's wind steps on the rings (WIND_ENTRIES, 2), y0 and its records' X and pattern (frames, sprites)."""
        at = self.report['forest']['bank'] * gg_snow.BANK
        head = np.frombuffer(self.data, np.uint8, gg_snow.BANK, at).astype(int)
        steps = head[:2 * gg_snow.WIND_ENTRIES].reshape(-1, 2)
        y0 = head[gg_snow.Y0_AT:gg_snow.Y0_AT + gg_snow.SPRITES]
        size = gg_snow.FOREST_BANKS * gg_snow.BANK
        records = np.frombuffer(self.data, np.uint8, size, at + gg_snow.BANK).reshape(gg_snow.FOREST_FRAMES, -1)
        return steps, y0, records[:, 0::2].astype(int), records[:, 1::2].astype(int)

    def sprite_table(self, y0, x, offsets):
        """What draw.s snow_forest writes: Y and X of the 64 sprites with the layers' (x, y) offsets."""
        layer = np.arange(gg_snow.SPRITES) // gg_snow.LAYER
        ox, oy = np.array(offsets)[layer].T
        y = (y0 + oy) % gg_snow.HEIGHT + gg_snow.WINDOW_Y - gg_snow.SPRITE_HEIGHT - 1
        return y, (x + ox) % gg_snow.WIDTH + gg_snow.WINDOW_X - 8

    def test_banks_and_what_the_interrupt_assumes(self):
        self.assertLessEqual(gg_snow.PER_BANK * gg_snow.RECORD, gg_snow.BANK)
        self.assertEqual(gg_snow.FOREST_PER_BANK * gg_snow.FOREST_RECORD, gg_snow.BANK)
        self.assertLessEqual(gg_snow.Y0_AT + gg_snow.SPRITES, gg_snow.BANK)
        self.assertLessEqual(len(gg_snow.KINDS) * gg_snow.TILES * 32, gg_snow.BANK)
        self.assertEqual(len(self.data), (self.report['patterns']) * gg_snow.BANK + len(gg_snow.KINDS) * gg_snow.TILES * 32)
        self.assertEqual(self.report['bytes'], len(self.data))
        source = (ROOT / 'targets/gg/engine/src/draw.s').read_text()
        for line in (f'SNOW_RECORD = {gg_snow.RECORD}',
                     f'SNOW_RECORDS_END = 0x{(0x8000 + gg_snow.PER_BANK * gg_snow.RECORD) >> 8:02X}',
                     f'FOREST_RECORD = {gg_snow.FOREST_RECORD}',
                     f'FOREST_RECORDS_END = 0x{(0x8000 + gg_snow.FOREST_PER_BANK * gg_snow.FOREST_RECORD) >> 8:02X}',
                     f'FOREST_Y0 = 0x8000 + {gg_snow.Y0_AT}', f'FOREST_LAYER = {gg_snow.LAYER}',
                     f'FOREST_WIDTH = {gg_snow.WIDTH}', f'FOREST_HEIGHT = {gg_snow.HEIGHT}',
                     f'FOREST_X = {gg_snow.WINDOW_X - 8}',
                     f'FOREST_Y = {gg_snow.WINDOW_Y - gg_snow.SPRITE_HEIGHT - 1}'):
            self.assertIn(line, source)
        self.assertEqual(gg_snow.PER_BANK * gg_snow.RECORD % 256, 0)

    def test_the_wind_on_the_rings(self):
        steps, _, _, _ = self.forest()
        self.assertEqual(steps.tolist(), [[dx % gg_snow.WIDTH, dy % gg_snow.HEIGHT] for dx, dy in WIND])
        # The word the interrupt reads: ($1CEC >> 5) & $FE, the wind before and then the wind now.
        for count in (0, 1888, 6270, 8190):
            k = ((count >> 5) & 0xFE) // 2
            self.assertEqual(k, snow_wind.entry(count))

    def test_no_line_has_more_than_the_vdp_shows(self):
        y, _, _ = self.pension()
        self.assertFalse((y == 0xD0).any())     # would end the list
        for frame in (y[..., None] + 1 + np.arange(gg_snow.SPRITE_HEIGHT)) % 256:
            self.assertLessEqual(np.bincount(frame.ravel()).max(), gg_snow.LINE_LIMIT)
        # The forest's layers slide past each other: each has at most LAYER_LIMIT on a line of its ring.
        _, y0, x, _ = self.forest()
        for layer in y0.reshape(-1, gg_snow.LAYER):
            lines = (layer[:, None] + np.arange(gg_snow.SPRITE_HEIGHT)) % gg_snow.HEIGHT
            self.assertLessEqual(np.bincount(lines.ravel()).max(), gg_snow.LAYER_LIMIT)
        rng = np.random.default_rng(5)
        for _ in range(200):
            offsets = [(int(rng.integers(gg_snow.WIDTH)), int(rng.integers(gg_snow.HEIGHT))) for _ in range(2)]
            ys, xs = self.sprite_table(y0, x[int(rng.integers(gg_snow.FOREST_FRAMES))], offsets)
            self.assertFalse((ys == 0xD0).any())
            lines = (ys[:, None] + 1 + np.arange(gg_snow.SPRITE_HEIGHT)).ravel()
            self.assertLessEqual(np.bincount(lines).max(), gg_snow.LINE_LIMIT)
            self.assertGreaterEqual(xs.min(), gg_snow.WINDOW_X - 8)
            self.assertLess(xs.max(), gg_snow.WINDOW_X + 160)

    def test_sprites_use_even_patterns_of_their_own_tiles(self):
        _, _, tile = self.pension()
        _, _, _, forest = self.forest()
        for tiles in (tile, forest):
            self.assertFalse((tiles % 2).any())
            self.assertGreaterEqual(tiles.min() + 256, gg_snow.TILE)
            self.assertLess(tiles.max() + 1 + 256, gg_snow.TILE + gg_snow.TILES)
            self.assertTrue((tiles == tiles[0]).all())
        # The near layer's clusters, then the far's (single specks).
        near = (forest[0, :gg_snow.LAYER] + 256 - gg_snow.TILE) // 2
        far = (forest[0, gg_snow.LAYER:] + 256 - gg_snow.TILE) // 2
        self.assertTrue((near < gg_snow.NEAR_CLUSTERS).all() and (far >= gg_snow.NEAR_CLUSTERS).all())
        # Below the arrows' patterns (profile.c).
        self.assertLessEqual(gg_snow.TILE + gg_snow.TILES, 443)

    def test_sprites_leave_the_window_before_they_wrap(self):
        y, x, _ = self.pension()
        self.assertGreaterEqual(x.min(), gg_snow.WINDOW_X - 8)
        self.assertLess(x.max(), gg_snow.WINDOW_X + 160)
        self.assertGreaterEqual(y.min() + 1, gg_snow.WINDOW_Y - gg_snow.SPRITE_HEIGHT)
        self.assertLess(y.max() + 1, gg_snow.WINDOW_Y + 144)

    def test_pension_wind_and_the_forest_wander_loop_without_a_step(self):
        def steps(values, size):
            return (np.roll(values, -1, axis=0) - values + size // 2) % size - size // 2

        y, x, _ = self.pension()
        dx, dy = steps(x, gg_snow.WIDTH), steps(y, gg_snow.HEIGHT)
        for values in (dx, dy):
            self.assertLessEqual(abs(values[-1]).max(), abs(values[:-1]).max())
        self.assertAlmostEqual(dx.mean(), gg_snow.SCENES[0x08]['wind'][0], delta=.2)
        self.assertAlmostEqual(dy.mean(), gg_snow.SCENES[0x08]['wind'][1], delta=.2)
        _, _, x, _ = self.forest()
        wander = steps(x, gg_snow.WIDTH)
        self.assertLessEqual(abs(wander).max(), 1)          # a few pixels to and fro, the last frame to the first too
        self.assertEqual(wander.sum(axis=0).tolist(), [0] * gg_snow.SPRITES)

    def test_patterns_are_specks_in_the_snows_slot(self):
        start = self.report['patterns'] * gg_snow.BANK
        tiles = np.frombuffer(self.data, np.uint8, offset=start).reshape(-1, 4)
        for plane in range(4):
            bits = tiles[:, plane]
            if gg_scene.SLOT_SNOW >> plane & 1:
                self.assertTrue((bits == tiles[:, 3]).all())
            else:
                self.assertFalse(bits.any())
        scenes = np.unpackbits(tiles[:, 3]).reshape(len(gg_snow.KINDS), -1, gg_snow.SPRITE_HEIGHT, 8)
        for scene in scenes:
            for pixels in scene:
                self.assertGreater(pixels.sum(), 0)
                self.assertLess(pixels.sum(), 32)          # specks, not boxes over the text
        far = scenes[1][gg_snow.NEAR_CLUSTERS:]
        self.assertTrue(all(pixels.sum() <= gg_snow.FAR['specks'] for pixels in far))

    def test_the_same_every_time(self):
        self.assertEqual(gg_snow.records(0x08), self.data[:gg_snow.BANKS * gg_snow.BANK])


if __name__ == '__main__':
    unittest.main()
