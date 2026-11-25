from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_credits  # noqa: E402


def glyphs(*widths, gap=4, height=24):
    """A line image of solid glyphs of the given widths with `gap` empty columns between them."""
    image = np.zeros((height, 256), dtype=bool)
    x = 8
    for w in widths:
        image[2:20, x:x + w] = True
        x += w + gap
    return image


class LayoutTest(unittest.TestCase):
    def test_line_fits_as_it_is(self):
        (ink, x), = gg_credits.fitted(glyphs(20, 20), 30)
        self.assertEqual((ink.shape[1], x), (44, 30))

    def test_line_moves_left_then_narrows(self):
        (ink, x), = gg_credits.fitted(glyphs(20, 20, 20, 20, 20, 20, gap=6), 40)   # 150 wide
        self.assertEqual((ink.shape[1], x), (150, gg_credits.RIGHT + 1 - 150))
        (ink, x), = gg_credits.fitted(glyphs(22, 22, 22, 22, 22, 22, 22, gap=6), 40)   # 190 wide: gaps close to GAP
        self.assertEqual(x, gg_credits.LEFT)
        self.assertLessEqual(ink.shape[1], gg_credits.RIGHT + 1 - gg_credits.LEFT)

    def test_squeeze_drops_emptiest_columns_only_a_little(self):
        line = glyphs(24, 24, 24, 24, 24, 24, gap=2)                                  # 154: fits
        self.assertEqual(len(gg_credits.fitted(line, 0)), 1)
        wide = gg_credits.crop(glyphs(25, 25, 25, 25, 25, 25, gap=2))                  # 160: 4 over
        narrowed = gg_credits.narrow(wide, 156)
        self.assertEqual(narrowed.shape[1], 156)
        self.assertIsNone(gg_credits.narrow(gg_credits.crop(glyphs(60, 60, 60, gap=2)), 156))

    def test_split_at_widest_gap(self):
        parts = gg_credits.fitted(glyphs(40, 40, 40, gap=2) | np.roll(glyphs(40, 40, gap=2), 140, axis=1), 10)
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(ink.shape[1] <= gg_credits.RIGHT + 1 - x for ink, x in parts))

    def test_sections_and_frames(self):
        roll = dict(rows=[0, 1, None, None, 2, 3, 4, 5, 6, None], first_row_pixels=30, row_pixels=32,
                    frames_per_pixel=3, start_delay_frames=11)
        self.assertEqual(gg_credits.sections(roll), [[(0, 0), (1, 1)], [(4, 2), (5, 3), (6, 4), (7, 5), (8, 6)]])
        self.assertEqual(gg_credits.page_frame(roll, 4), 11 + 3 * (30 + 32 * 4 + gg_credits.SCREEN_MIDDLE))
        # The source's slower pixels up to the line's: 2 and 4 more frames; one after it does not count.
        roll['pixel_frames'] = {36: 5, 200: 7, 2000: 9}
        self.assertEqual(gg_credits.page_frame(roll, 4), 11 + 3 * (30 + 32 * 4 + gg_credits.SCREEN_MIDDLE) + 2 + 4)

    def test_pages_clear_as_their_last_line_leaves(self):
        line = dict(map=[[1]], tiles=['ff' * 8])
        # A section of 6 lines (two pages of 3), 3 empty rows, a last section of 1.
        roll = dict(rows=[0, 1, 2, 3, 4, 5, None, None, None, 6], lines=[line] * 7, first_row_pixels=30,
                    row_pixels=32, frames_per_pixel=3, start_delay_frames=11)
        frames = [gg_credits.page_frame(roll, row) for row in (0, 3, 9)]
        self.assertEqual([frame for frame, _, _ in gg_credits.pages(roll)], frames)
        self.assertEqual([frame for frame, _ in gg_credits.shown(roll)],
                         [frames[0], frames[1], gg_credits.page_frame(roll, 5, gg_credits.SCREEN_TOP), frames[2]])
        self.assertFalse(gg_credits.shown(roll)[2][1].any())


class TransitionTest(unittest.TestCase):
    def test_shadow(self):
        ink = np.zeros((4, 4), dtype=bool)
        ink[1, 1] = True
        self.assertEqual(np.argwhere(gg_credits.shadowed(ink)).tolist(), [[1, 1], [1, 2], [2, 1], [2, 2]])

    def test_transitions_and_pack(self):
        first = np.zeros((144, 160), dtype=bool)
        first[7, 7] = True                       # cell 0's last pixel: its shadow reaches cells 1, 20, 21
        second = np.zeros((144, 160), dtype=bool)
        second[9, 9] = True                      # cell 21
        steps = gg_credits.transitions([first, second])
        self.assertEqual([c for c, _, _ in steps[0]], [0, 1, 20, 21])
        self.assertEqual(steps[0][0], (0, True, bytes([0, 0, 0, 0, 0, 0, 0, 1])))
        self.assertEqual(steps[0][1], (1, True, bytes(8)))           # shadow only: inked, no ink
        # The second page clears cell 0 and the shadow it cast, and draws in cell 21 (its shadow stays there).
        self.assertEqual({c: inked for c, inked, _ in steps[1]}, {0: False, 1: False, 20: False, 21: True})
        data, places = gg_credits.pack(steps)
        self.assertEqual(places, [(0, 0, 4), (0, 40, 4)])
        self.assertEqual(data[:10], (0x8000).to_bytes(2, 'little') + bytes(7) + bytes([1]))


if __name__ == '__main__':
    unittest.main()
