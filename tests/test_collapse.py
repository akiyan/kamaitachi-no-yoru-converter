"""Picture effect $4E: the sinking person's sprites, on synthetic data."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
import collapse  # noqa: E402


def figure(cells):
    f = [[False] * 256 for _ in range(224)]
    for cy, cx in cells:
        for r in range(8):
            for p in range(8): f[cy * 8 + r][cx * 8 + p] = True
    return f


class CollapseTest(unittest.TestCase):
    def test_the_drop_follows_the_source_head(self):
        drops = [collapse.drop(n) for n in range(1, collapse.FRAMES + 1)]
        self.assertEqual(drops, sorted(drops))
        self.assertEqual((collapse.drop(20), collapse.drop(100)), (27, 131))

    def test_sprites_cover_bands_and_share_filled_blocks(self):
        f = figure([(cy, cx) for cy in range(10, 18) for cx in range(4, 10)])
        f[80][32] = False                                  # one cell not whole
        spr = collapse.sprites(f)
        self.assertEqual(sum(w * h for _, _, w, h, _ in spr), 48)
        self.assertTrue(all(w <= 4 and h <= 4 for _, _, w, h, _ in spr))
        self.assertEqual(sum(1 for *_, t in spr if t is not None), 1)
        lines = collapse.header_lines([spr])
        self.assertIn('#define PORT_COLLAPSES 1', lines)

    def test_too_many_tiles_are_refused(self):
        spr = collapse.sprites(figure([(cy, cx) for cy in range(28) for cx in range(32) if (cy + cx) % 2]))
        with self.assertRaises(ValueError):
            collapse.header_lines([spr])


if __name__ == '__main__':
    unittest.main()
