"""title_fade.tables: the title's brightness fade follows the source's floor(c * b / 15) step by step."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
import title_fade as T  # noqa: E402

# A snow mostly at level 4 with some 3 and 5, a black backdrop and red lettering (as the source's
# title is).
WEIGHTS = [13000, 6600, 3000, 26000, 118000, 11000, 0, 6400]


def shown(snow, mask, b):
    scale = T.SHADOW if mask >> b & 1 else T.DAC
    return scale[np.asarray(snow[b])]


class TitleFadeTests(unittest.TestCase):
    def setUp(self):
        self.snow, self.mask = T.tables(WEIGHTS)

    def test_ends_are_the_picture_and_black(self):
        self.assertEqual(self.snow[15], list(range(8)))
        self.assertEqual(self.snow[0], [0] * 8)
        self.assertFalse(self.mask & 1 or self.mask >> 15 & 1)     # normal mode at both ends

    def test_levels_never_brighten_as_the_fade_goes_down(self):
        for v in range(8):
            snow = [shown(self.snow, self.mask, b)[v] for b in range(16)]
            self.assertEqual(snow, sorted(snow), (v, snow))

    def test_every_step_changes_the_snow_until_only_the_darkest_level_is_left(self):
        # Scaling the level index held the screen for three or four steps (12-16 frames), then
        # jumped; the first step down from full held too. Below brightness 3 the MD has only 27
        # (shadow) above black, so the last steps can hold.
        used = np.asarray(WEIGHTS) > 0
        for b in range(14, 2, -1):
            self.assertTrue((shown(self.snow, self.mask, b) != shown(self.snow, self.mask, b + 1))[used].any(), b)

    def test_the_main_snow_level_moves_every_two_steps_at_most_above_the_darkest(self):
        values = [shown(self.snow, self.mask, b)[4] for b in range(15, 5, -1)]
        changes = [i for i in range(1, len(values)) if values[i] != values[i - 1]]
        self.assertLessEqual(int(np.diff([0] + changes).max()), 2, values)

    def test_visible_down_to_the_first_step(self):
        for b in range(1, 16):
            self.assertTrue(all(shown(self.snow, self.mask, b)[1:] > 0), b)

    def test_brightness_follows_the_source(self):
        # Mean light of the snow against the source's b/15 voltage, within a few percent of full.
        w = np.asarray(WEIGHTS, dtype=float)
        light = lambda v: (np.asarray(v) / 255.0) ** 2.2
        full = (w * light(T.DAC)).sum()
        for b in range(16):
            md = (w * light(shown(self.snow, self.mask, b))).sum() / full
            source = (w * light(T.DAC * b / 15)).sum() / full
            self.assertLess(abs(md - source), 0.12, (b, md, source))


if __name__ == '__main__':
    unittest.main()
