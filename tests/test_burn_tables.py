"""Burning people: the converter's tables from the source colours (build_route_backgrounds.burn_tables)."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'), str(Path(__file__).resolve().parents[1] / 'converter/md')]
import build_route_backgrounds as b  # noqa: E402


def md(r, g, bl):
    return (r << 1) | (g << 5) | (bl << 9)


class BurnTableTest(unittest.TestCase):
    def setUp(self):
        # Line 1: picture colours 1-12; the inks 13 dark red, 14 brown, 15 green; the other lines black.
        self.palette = [[0] * 16, [0] + [md(4, 3, 2)] * 12 + [md(1, 0, 0), md(3, 2, 1), md(0, 2, 0)], [0] * 16, [0] * 16]

    def samples(self, line1):
        out = [[None] * 16 for _ in range(4)]
        for i, colours in line1.items(): out[1][i] = np.array(colours, dtype=float)
        return out

    def test_most_pixels_decide_and_dark_results_go_black(self):
        # Index 2's pixels: mostly the dark door (black after the subtraction), a few brighter.
        door, wood = (75, 54, 32), (150, 110, 60)
        table = b.burn_tables(self.samples({2: [door] * 8 + [wood] * 3}), self.palette, 1.0, 'linear', [(1255, 0)])
        self.assertEqual(table[(1255, 0)][1][2], 0)

    def test_the_step_darkens_the_picture_before_the_subtraction(self):
        wood = (150, 110, 60)
        full = b.burn_tables(self.samples({2: [wood]}), self.palette, 1.0, 'linear', [(1255, 0), (1255, 15)])
        self.assertEqual(full[(1255, 0)][1][2], 14)      # (93, 53, 52): the brown ink
        self.assertEqual(full[(1255, 15)][1][2], 0)      # half as bright first: (16, 0, 21), black

    def test_a_magenta_figure_keeps_green(self):
        table = b.burn_tables(self.samples({2: [(120, 120, 120)]}), self.palette, 1.0, 'linear', [(31775, 0)])
        self.assertEqual(table[(31775, 0)][1][2], 15)

    def test_steps_follow_the_103f_commands_to_each_picture(self):
        def cmd(token, *values): return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[cmd(0x1027, 0, 5), cmd(0x103F, 23), cmd(0x1027, 0, 6), cmd(0x103F, 30), cmd(0x1027, 0, 6)])
        self.assertEqual(b.morph_steps(route), {5: {0}, 6: {23, 0}})


if __name__ == '__main__':
    unittest.main()
