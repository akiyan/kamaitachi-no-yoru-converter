"""build_title.blend_paths: the MD's blood-to-snow blend follows the source's steps on the screen."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'),
                str(Path(__file__).resolve().parents[1] / 'converter/md')]
import build_title as B  # noqa: E402


def rgb15(r, g, b):
    return r | g << 5 | b << 10


class BlendPaths(unittest.TestCase):
    def setUp(self):
        # Four shades of red mixed as fine noise, each going back to a gray over 31 steps as the
        # source's blend does (synthetic values).
        rng = np.random.default_rng(1)
        self.pixels = rng.integers(0, 4, (64, 64))
        starts, ends = (14, 12, 10, 8), (20, 19, 18, 17)
        self.sequences = [[rgb15(round(a + (z - a) * t / 31), round(z * t / 31), round(z * t / 31))
                           for t in range(32)] for a, z in zip(starts, ends)]

    def screen(self, paths):
        light = np.array([[B.genback.light(B.DAC[list(levels)]) for levels in path] for path in paths])
        return B.genback.oklab(light[self.pixels].mean((0, 1)))[:, 0]   # step: the screen's lightness

    def test_ends_are_the_nearest_levels_and_no_component_turns_back(self):
        paths = B.blend_paths(self.sequences, self.pixels)
        for path, seq in zip(paths, self.sequences):
            self.assertEqual(path[0], B.nearest(seq[0]))
            self.assertEqual(path[-1], B.nearest(seq[-1]))
            for c in range(3):
                self.assertEqual([p[c] for p in path], sorted(p[c] for p in path))

    def test_the_screen_moves_in_smaller_steps_than_each_color_alone(self):
        # Each color at its nearest levels holds for several steps and then jumps; the paths
        # chosen together spread the changes over the steps.
        nearest = [[B.nearest(c) for c in seq] for seq in self.sequences]
        alone = np.abs(np.diff(self.screen(nearest)))
        together = np.abs(np.diff(self.screen(B.blend_paths(self.sequences, self.pixels))))
        self.assertLess(together.max(), alone.max())
        self.assertGreater((together > 1e-6).sum(), (alone > 1e-6).sum())


if __name__ == '__main__':
    unittest.main()
