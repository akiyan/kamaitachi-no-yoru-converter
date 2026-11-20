import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from render_silhouettes import render_oam_frame


class PackedSilhouetteTests(unittest.TestCase):
    def test_oam_palette_selects_one_plane_in_shared_tile(self):
        # Four pixels: transparent, plane 0 only, plane 1 only, both.
        gfx = bytes([0x50, 0x30] + [0] * 14)
        for palette, expected in ((0, [0, 255, 0, 255]), (1, [0, 0, 255, 255])):
            with self.subTest(palette=palette):
                image, _ = render_oam_frame(gfx, dict(
                    positions_xy=[[0, 0]], raw_oam_entries=[palette << 9]), 8)
                self.assertEqual([image.getpixel((x, 0))[3] for x in range(4)], expected)
                self.assertEqual(sum(image.getchannel("A").histogram()[1:]), 2)

    def test_flip_applies_to_selected_plane(self):
        gfx = bytes([0x80, 0] + [0] * 14)
        image, _ = render_oam_frame(gfx, dict(
            positions_xy=[[16, 24]], raw_oam_entries=[0xC000]), 8)
        self.assertEqual(image.getbbox(), (23, 31, 24, 32))

    def test_unknown_palette_is_not_silently_merged(self):
        with self.assertRaisesRegex(ValueError, 'palette'):
            render_oam_frame(bytes(16), dict(positions_xy=[[0, 0]], raw_oam_entries=[0x400]), 8)


if __name__ == '__main__': unittest.main()
