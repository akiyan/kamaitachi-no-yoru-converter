"""Picture effect $4B: 「終」 as one sprite whose pixels come through in the source's order, on synthetic data."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import end_glyph  # noqa: E402
import end_glyph_tables  # noqa: E402


class EndGlyphTest(unittest.TestCase):
    def test_the_pattern_covers_the_tile_from_the_source_seed(self):
        order = end_glyph_tables.order()
        self.assertEqual(len(set(order)), 64)
        self.assertEqual(order[:3], [(0, 2), (0, 1), (2, 4)])     # s = 5, 6, 19

    def test_tiles_are_column_major_in_the_text_white(self):
        data = bytearray(256)
        data[64 * 1 + 16 * 2] = 0x80          # tile row 1, column 2: its top left pixel (plane 0)
        data[64 * 3 + 16 * 0 + 15] = 0x01     # tile row 3, column 0: its bottom right pixel (plane 1)
        lines = end_glyph_tables.header_lines(dict(tiles=data.hex()))
        tiles = [int(v, 16) for v in next(l for l in lines if 'tiles' in l).split('{')[1].rstrip('};').split(',')]
        self.assertEqual(len(tiles), 128)
        set_rows = {i: v for i, v in enumerate(tiles) if v}
        # A 4x4 sprite's tiles run down each column: column 2, row 1 is tile 9; column 0, row 3 is tile 3.
        self.assertEqual(set_rows, {9 * 8: 0xF0000000, 3 * 8 + 7: 0x0000000F})

    def test_only_routes_with_the_effect_use_it(self):
        def events(effect):
            return [dict(event=dict(op='control', token=0x103A, arguments=[dict(value=effect)]))]
        self.assertTrue(end_glyph.used(events(0x4B)))
        self.assertFalse(end_glyph.used(events(0x4C)))


if __name__ == '__main__':
    unittest.main()
