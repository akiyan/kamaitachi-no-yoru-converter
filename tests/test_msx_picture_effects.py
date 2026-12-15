"""MSX ending effects: synthetic pictures, end mark and route instructions."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx')]
import msx_figures as figures  # noqa: E402
import msx_picture as picture  # noqa: E402
import route_text  # noqa: E402
import gg_scene as scene  # noqa: E402  (msx_figures puts converter/gg on the path)


class EndingEffects(unittest.TestCase):
    # A solid 32x32 square at the place in the ROM from which the source reads the end mark.
    ROM = bytes(scene.END_GLYPH_DATA) + bytes([255]) * 256

    def test_end_mark_keeps_text_white_and_the_masks_erase_each_dot_once(self):
        base = np.full((picture.HEIGHT, picture.WIDTH), 2, np.uint8)
        white = figures.marked(base, self.ROM, 2)
        self.assertTrue((base == 2).all())
        self.assertEqual((white == picture.TEXT_INK).sum(), 1024)
        ink = np.full((8, 4), 0xFE, np.uint8)       # alternating body and shadow
        masks = np.frombuffer(figures.dissolve_rows(), np.uint8).reshape(8, 8, 4)
        for step, mask in enumerate(masks):
            ink &= mask
            showing = np.stack([ink >> 4, ink & 15], -1).reshape(8, 8) != 0
            self.assertEqual(showing.sum(), 64 - 8 * (step + 1))
            np.testing.assert_array_equal(np.tile(showing, (4, 4)), scene.end_glyph(self.ROM, 3 + step))

    def commands(self, tokens):
        # Leave scene planning, rendering of the mark, change records and index packing real.
        base = np.zeros((picture.HEIGHT, picture.WIDTH), np.uint8)
        with (patch.object(scene, 'resources', return_value={1: None}),
              patch.object(scene, 'figure_sets', return_value={}),
              patch.object(scene, 'largest', return_value=25),
              patch.object(scene, 'source_image', return_value=None),
              patch.object(picture, 'fit', side_effect=lambda image, count: (base, [(1, 1, 1)] * count))):
            built = figures.build(None, self.ROM, tokens, [1])
        figures.pack(built, [route_text.Way(tokens)], [], [1])
        return [cmd['steps'] for cmd in built['commands'][0]]

    def test_flash_wipe_and_end_mark_on_black_before_text_dissolves(self):
        _, flash, _, wipe, end, dissolve = self.commands([
            ('bg', 1, 127, True, '$00:8000'), ('effect', 0x16), ('bg_out', 30, False, '$00:8010'),
            ('effect', 0x3A), ('effect', 0x4B), ('effect', 0x50)])
        self.assertEqual(flash, [(0x9FFF, 0, None)])
        self.assertEqual(wipe[0][0] >> 13, 2)
        self.assertEqual([stay for _, stay, _ in end], [18, 18, 30])
        self.assertTrue(all(change < 0x1FFF for change, _, _ in end))
        self.assertEqual(dissolve, [(0x3FFF, 32, None)] * 8)

    def test_dissolve_includes_a_real_figure_change_for_each_end_mark_step(self):
        _, _, dissolve = self.commands([('bg', 1, 127, True, '$00:8000'), ('effect', 0x4B), ('effect', 0x51)])
        self.assertEqual(len(dissolve), 8)
        for change, stay, blind in dissolve:
            self.assertTrue(0x2000 <= change < 0x3FFF)
            self.assertEqual((stay, blind), (32, None))
