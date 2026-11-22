from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_scene  # noqa: E402
import gg_snow  # noqa: E402


class SnowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            cls.report = gg_snow.build(Path(folder))
            cls.data = (Path(folder) / 'snow.bin').read_bytes()

    def tables(self, kind):
        """The scene's records in snow.bin as (frames, sprites) Y, X and pattern."""
        start = gg_snow.KINDS.index(kind) * gg_snow.BANKS * gg_snow.BANK
        banks = np.frombuffer(self.data, np.uint8, gg_snow.BANKS * gg_snow.BANK, start).reshape(gg_snow.BANKS, -1)
        records = banks[:, :gg_snow.PER_BANK * gg_snow.RECORD].reshape(gg_snow.FRAMES, gg_snow.RECORD).astype(int)
        return records[:, :64], records[:, 64::2], records[:, 65::2]

    def test_records_do_not_cross_banks_and_patterns_share_one(self):
        self.assertLessEqual(gg_snow.PER_BANK * gg_snow.RECORD, gg_snow.BANK)
        self.assertLessEqual(len(gg_snow.KINDS) * gg_snow.TILES * 32, gg_snow.BANK)
        self.assertEqual(len(self.data), len(gg_snow.KINDS) * (gg_snow.BANKS * gg_snow.BANK + gg_snow.TILES * 32))
        self.assertEqual(self.report['bytes'], len(self.data))
        # What the interrupt assumes (draw.s snow_vblank): the record's size and where a bank's records end.
        source = (ROOT / 'targets/gg/engine/src/draw.s').read_text()
        self.assertIn(f'SNOW_RECORD = {gg_snow.RECORD}', source)
        self.assertIn(f'SNOW_RECORDS_END = 0x{(0x8000 + gg_snow.PER_BANK * gg_snow.RECORD) >> 8:02X}', source)
        self.assertEqual(gg_snow.PER_BANK * gg_snow.RECORD % 256, 0)

    def test_no_line_has_more_than_the_vdp_shows(self):
        for kind in gg_snow.KINDS:
            y, _, _ = self.tables(kind)
            self.assertFalse((y == 0xD0).any())     # would end the list
            lines = (y[..., None] + 1 + np.arange(gg_snow.SPRITE_HEIGHT)) % 256
            for frame in lines:
                self.assertLessEqual(np.bincount(frame.ravel()).max(), gg_snow.LINE_LIMIT)

    def test_sprites_use_even_patterns_of_their_own_tiles(self):
        for kind in gg_snow.KINDS:
            _, _, tile = self.tables(kind)
            self.assertFalse((tile % 2).any())
            self.assertGreaterEqual(tile.min() + 256, gg_snow.TILE)
            self.assertLess(tile.max() + 1 + 256, gg_snow.TILE + gg_snow.TILES)
            self.assertTrue((tile == tile[0]).all())
        # Below the arrows' patterns (profile.c).
        self.assertLessEqual(gg_snow.TILE + gg_snow.TILES, 443)

    def test_sprites_leave_the_window_before_they_wrap(self):
        for kind in gg_snow.KINDS:
            y, x, _ = self.tables(kind)
            self.assertGreaterEqual(x.min(), gg_snow.WINDOW_X - 8)
            self.assertLess(x.max(), gg_snow.WINDOW_X + 160)
            self.assertGreaterEqual(y.min() + 1, gg_snow.WINDOW_Y - gg_snow.SPRITE_HEIGHT)
            self.assertLess(y.max() + 1, gg_snow.WINDOW_Y + 144)

    def test_wind_is_fast_and_the_loop_has_no_step(self):
        def steps(values, size):
            return (np.roll(values, -1, axis=0) - values + size // 2) % size - size // 2

        means = {}
        for kind in gg_snow.KINDS:
            y, x, _ = self.tables(kind)
            dx, dy = steps(x, gg_snow.WIDTH), steps(y, gg_snow.HEIGHT)
            for values in (dx, dy):
                self.assertLessEqual(abs(values[-1]).max(), abs(values[:-1]).max())
            means[kind] = dx.mean(), dy.mean()
            self.assertAlmostEqual(means[kind][0], gg_snow.SCENES[kind]['wind'][0], delta=.2)
            self.assertAlmostEqual(means[kind][1], gg_snow.SCENES[kind]['wind'][1], delta=.2)
        self.assertGreater(-means[0x09][0], means[0x09][1])     # the forest's snow blows sideways

    def test_patterns_are_specks_in_the_snows_slot(self):
        start = len(gg_snow.KINDS) * gg_snow.BANKS * gg_snow.BANK
        tiles = np.frombuffer(self.data, np.uint8, offset=start).reshape(-1, 4)
        for plane in range(4):
            bits = tiles[:, plane]
            if gg_scene.SLOT_SNOW >> plane & 1:
                self.assertTrue((bits == tiles[:, 3]).all())
            else:
                self.assertFalse(bits.any())
        for scene in np.unpackbits(tiles[:, 3]).reshape(len(gg_snow.KINDS), -1, gg_snow.SPRITE_HEIGHT, 8):
            for pixels in scene:
                self.assertGreater(pixels.sum(), 0)
                self.assertLess(pixels.sum(), 32)          # specks, not boxes over the text

    def test_the_same_every_time(self):
        self.assertEqual(gg_snow.records(0x08), self.data[:gg_snow.BANKS * gg_snow.BANK])


if __name__ == '__main__':
    unittest.main()
