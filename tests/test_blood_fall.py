"""Picture effect $0E: the blood's tiles, tilemaps and colour steps for the MD, on synthetic data."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import blood_fall  # noqa: E402
import blood_tables  # noqa: E402


def lerp_table():
    """The source's kind of table: step s moves a component by round(d * s / 31)."""
    out = bytearray(2048)
    for step in range(32):
        for d in range(-32, 32):
            out[step << 6 | (d + 32)] = round(d * step / 31) & 0xFF
    return bytes(out)


class BloodFallTest(unittest.TestCase):
    def test_colour_steps_go_from_the_start_to_the_red(self):
        table, red = lerp_table(), 0x0018
        self.assertEqual(blood_fall.step_color(table, 0x0844, red, 0), 0x0844)
        self.assertEqual(blood_fall.step_color(table, 0x0844, red, 31), red)
        middle = blood_fall.step_color(table, 0, red, 16)
        self.assertEqual((middle & 31, middle >> 5 & 31, middle >> 10), (12, 0, 0))

    def test_tiles_take_colour_1_for_the_backdrop(self):
        tile = bytearray(32)
        tile[0] = 0x80                  # row 0, pixel 0: plane 0 (1),
        tile[16] = 0x80                 # plane 2 (4)
        tile[17] = 0x80                 # and plane 3 (8): colour 13
        words = blood_tables.md_tile(bytes(tile))
        self.assertEqual(words[0] >> 12, 13)
        self.assertEqual(words[0] & 0xFFF, 0x111)          # the other pixels of the row: colour 1
        self.assertEqual(words[2:], [0x1111] * 14)

    def test_table_lists_tiles_then_one_period_per_row(self):
        tiles = bytes(32 * 3)
        blood = dict(tiles=tiles.hex(), maps=[[[1] * 14], [[2] * 14, [1] * 14]], steps=[[0] * 9] * 32)
        words = [int.from_bytes(b, 'big') for b in (lambda t: [t[i:i + 2] for i in range(0, len(t), 2)])(blood_tables.table(blood))]
        self.assertEqual(words[0], 3)
        first, second = words[1], words[2]
        self.assertEqual(first, 3 + 16 * 3)
        self.assertEqual(words[first], 1)
        self.assertEqual(words[second], 2)
        self.assertEqual(words[second + 1:second + 15], [2] * 14)

    def test_a_tilemap_outside_the_tiles_is_refused(self):
        blood = dict(tiles=bytes(32).hex(), maps=[[[1] * 14]], steps=[[0] * 9] * 32)
        with self.assertRaises(ValueError):
            blood_tables.table(blood)

    def test_palettes_put_the_ramp_in_8_to_15(self):
        steps = [[0x7FFF] + [0x001F] * 8] * 32
        colors = blood_tables.palettes(dict(steps=steps))
        self.assertEqual(colors[0][1], 0xEEE)
        self.assertEqual(colors[0][8:], [0x00E] * 8)
        self.assertEqual(colors[0][2:8], [0] * 6)

    def test_only_routes_with_the_effect_use_it(self):
        def events(effect):
            return [dict(event=dict(op='control', token=0x103A, arguments=[dict(value=effect)]))]
        self.assertTrue(blood_fall.used(events(0x0E)))
        self.assertFalse(blood_fall.used(events(0x0F)))


if __name__ == '__main__':
    unittest.main()
