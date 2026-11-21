from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import boot_logo  # noqa: E402
import gg_boot  # noqa: E402
import gg_video as video  # noqa: E402


class FadeTests(unittest.TestCase):
    def test_channels_step_down_red_first(self):
        white = 31 << 10 | 31 << 5 | 31
        whole = 2 << 10
        self.assertEqual(gg_boot.fade_color(white, whole), 29 << 10 | 29 << 5 | 29)
        self.assertEqual(gg_boot.fade_color(white, whole | 2 << 7), 29 << 10 | 29 << 5 | 28)
        self.assertEqual(gg_boot.fade_color(white, whole | 5 << 7), 29 << 10 | 28 << 5 | 28)
        self.assertEqual(gg_boot.fade_color(3, 9 << 10), 0)

    def test_fade_lengths(self):
        self.assertEqual(gg_boot.fade_delta(122), 1057)
        steps = gg_boot.fade_in_steps(27, 122)
        self.assertEqual((len(steps), steps[0], steps[-1]), (25, 27 * 1024 - 32 - 1057, 0))
        self.assertTrue(all(a > b for a, b in zip(steps[:-1], steps[1:])))
        out = gg_boot.fade_out_steps(27, 119)
        self.assertEqual((len(out), out[0]), (40, 1024 + 668))
        self.assertTrue(out[-1] >> 10 >= 27 > out[-2] >> 10)

    def test_copyright_schedule(self):
        colors = [0, 27, 13] + [0] * 13
        program = dict(fade_in=122, hold=180, fade_out=119)
        frames, report = gg_boot.copyright_frames(program, colors, 400, 690)
        start = boot_logo.LAUNCHER_FRAME + gg_boot.FADE_IN_LATENCY
        self.assertEqual(report['fade_in'], start)
        self.assertEqual(frames[start - 1][1], 0)
        self.assertEqual(frames[start][1], 1)                       # 27 less 26 levels
        full = start + report['fade_in_frames'] - 1
        self.assertEqual(frames[full], colors)
        self.assertEqual(report['fade_out'], full + 180 + gg_boot.FADE_OUT_LATENCY)
        self.assertEqual(frames[report['fade_out'] - 1], colors)
        self.assertEqual(frames[report['black']], [0] * 16)


class TitleTests(unittest.TestCase):
    def test_schedule(self):
        states = gg_boot.title_states([None] * 34, [None] * 32)
        self.assertEqual(states[0], (0, 0, 1, False))
        self.assertEqual(states[56][2], 15)
        self.assertEqual(states[119][:2], (0, 0))
        self.assertEqual(states[120][0], 1)
        self.assertEqual(states[122], (2, 0, 15, True))
        self.assertEqual(states[142][:2], (3, 1))
        self.assertEqual(states[232][:2], (33, 31))
        self.assertEqual(states[gg_boot.FADE_OUT_AT][2], 14)
        self.assertEqual((len(states), states[-1][2]), (1312, 0))

    def test_title_levels_keep_the_outline_apart(self):
        levels = [gg_boot.TITLE_LEVELS[v] for v in (20, 19, 18, 17, 16)]
        self.assertEqual(levels, [10, 9, 9, 8, 7])
        self.assertEqual(video.NEAREST[18], 8)

    def test_merge_keeps_the_larger_class(self):
        trajectories = [np.array([[0.0, 0, 0]]), np.array([[1.0, 0, 0]]), np.array([[50.0, 0, 0]])]
        kept, merges = gg_boot.merge_classes([5, 6, 7], np.array([10.0, 3.0, 1.0]), trajectories, np.array([1.0]), 2)
        self.assertEqual((sorted(kept), merges), ([5, 7], {6: 5}))


class PictureTests(unittest.TestCase):
    def test_box_weights_and_average(self):
        weights = gg_boot.box_weights(4, 2, 0.5, 0)
        self.assertTrue(np.allclose(weights, [[1, 1, 0, 0], [0, 0, 1, 1]]))
        image = np.array([[1, 2], [1, 2]])
        rgb = np.array([[0, 0, 0], [0, 0, 0], [200, 0, 0], [100, 0, 0]], dtype=float)
        half = gg_boot.box_weights(2, 1, 0.5, 0)
        chosen, area = gg_boot.nearest_to_average(image, rgb, [1, 2, 3], half, half)
        self.assertEqual((int(chosen[0, 0]), float(area[0, 0])), (3, 4.0))   # average 100: index 3

    def test_mixed_cells_switch_rows(self):
        old = {(r, c): (b'o', 0) for r in video.ROWS for c in range(6, 26)}
        new = {(r, c): (b'n', 0) for r in video.ROWS for c in range(6, 26)}
        mixed = gg_boot.mixed_cells(old, new, 2)
        self.assertEqual({mixed[(r, 6)][0] for r in (3, 4)}, {b'n'})
        self.assertEqual(mixed[(5, 6)][0], b'o')
        self.assertIs(gg_boot.mixed_cells(old, new, 2), mixed)


if __name__ == '__main__':
    unittest.main()
