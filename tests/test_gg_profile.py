from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_picture as picture  # noqa: E402
import gg_profile  # noqa: E402
import gg_video as video  # noqa: E402


def level_rgb(r, g, b):
    """8-bit RGB of 4-bit Game Gear levels, as Mesen shows them."""
    return [float(video.GG_LEVELS[v]) for v in (r, g, b)]


class PictureTests(unittest.TestCase):
    def test_fit_keeps_two_color_sets_apart(self):
        # Left half: ten reds, right half: ten blues, mixed inside every cell. One palette
        # cannot hold all twenty colors, two can.
        reds = [level_rgb(15, k, 0) for k in range(10)]
        blues = [level_rgb(0, k, 15) for k in range(10)]
        image = np.zeros((video.HEIGHT, video.WIDTH, 3))
        for y in range(video.HEIGHT):
            for x in range(video.WIDTH):
                image[y, x] = (reds if x < video.WIDTH // 2 else blues)[(x + y) % 10]
        words, ((slots, cell_palette),) = picture.fit([image], reserved={15: (15, 15, 15)})
        self.assertEqual(words[0][15], int(video.color_word((15, 15, 15))))
        self.assertEqual(words[1][15], words[0][15])
        self.assertTrue((slots != 15).all())
        left, right = cell_palette[:, :10], cell_palette[:, 10:]
        self.assertEqual(len(np.unique(left)), 1)
        self.assertEqual(len(np.unique(right)), 1)
        self.assertNotEqual(left[0, 0], right[0, 0])
        np.testing.assert_array_equal(picture.render(words, slots, cell_palette), image.astype(np.uint8))

    def test_smoothing_flips_a_lone_cell_with_a_small_margin(self):
        # 3x3 cells: all prefer palette 0; the center prefers 1 by 1 (flips) or by 10 (stays).
        for margin, center in ((1.0, 0), (10.0, 1)):
            errors = np.zeros((2, 9))
            errors[1] = 5.0
            errors[1, 4], errors[0, 4] = 0.0, margin
            choice = picture._smooth(errors, 9, 3, weight=2.0)
            self.assertEqual(choice[4], center)
            self.assertTrue((np.delete(choice, 4) == 0).all())

    def test_smoothing_stays_inside_a_picture(self):
        # Two 1x3 pictures side by side in one array: the second's cells are not the first's neighbors.
        errors = np.array([[0.0, 0.0, 0.0, 3.0, 3.0, 3.0], [3.0, 3.0, 3.0, 0.0, 0.0, 0.0]])
        choice = picture._smooth(errors, 3, 3, weight=10.0)
        self.assertEqual(list(choice), [0, 0, 0, 1, 1, 1])


class ScreenTests(unittest.TestCase):
    def test_strip_image_reads_both_halves(self):
        data = bytearray(64)
        data[0], data[1] = 0x80, 0x40               # top half, row 0: text at x 0, shadow at x 1
        data[32 + 2 * 3], data[32 + 2 * 3 + 1] = 0x01, 0x01   # bottom half, row 3, x 7: both planes
        image = gg_profile.strip_image(dict(data=bytes(data).hex(), tiles=2))
        self.assertEqual(image.shape, (16, 16))
        self.assertEqual((image[0, 0], image[0, 1], image[11, 7]), (1, 2, 3))
        self.assertEqual(int((image != 0).sum()), 3)

    def test_welcome_splits_at_a_gap(self):
        image = np.zeros((16, 40), dtype=np.int64)
        image[4, 0:10] = image[4, 15:25] = image[4, 30:40] = 1
        first, second = gg_profile.split_welcome(image, 28)
        self.assertEqual(first.shape[1], 27)
        self.assertEqual(second.shape[1], 10)
        self.assertTrue(second[:, 0].any())

    def test_name_glyphs_draw_with_a_shadow(self):
        slots = np.zeros((video.HEIGHT, video.WIDTH), dtype=np.int64)
        rows = [0, 0, 0x8000] + [0] * 13            # one ink pixel on the glyph's first row
        canvas = gg_profile.Canvas(slots, {7: (5, rows)})
        x = canvas.name([7, 7], 10, 20)
        self.assertEqual(x, 10 + 2 * (5 + 2))
        self.assertEqual(canvas.slots[20, 10], gg_profile.SLOT_NAME)
        self.assertEqual(canvas.slots[21, 11], gg_profile.SLOT_SHADOW)
        self.assertEqual(canvas.slots[20, 17], gg_profile.SLOT_NAME)
        self.assertEqual(canvas.width([7, 7]), 12)


class PackTests(unittest.TestCase):
    def test_every_level_survives_the_round_trip(self):
        words = [int(video.color_word((v, 15 - v, v // 2))) for v in range(16)] * 2
        self.assertEqual(gg_profile.faded(words, 0), words)

    def test_fades_subtract_levels_and_hide_the_text(self):
        white = int(video.color_word((15, 15, 15)))
        dark = int(video.color_word((2, 2, 2)))
        words = [white, dark] + [0] * 30
        # Four 5-bit levels off: white stays bright, the dark gray (5-bit 4) goes black.
        dimmed = gg_profile.faded(words, 4 << 10, keep=(15,))
        self.assertEqual(dimmed[1], 0)
        self.assertTrue(0 < dimmed[0] < white)
        self.assertEqual(gg_profile.faded([white] * 32, 0, keep=(15,))[15], 0)
        self.assertEqual(gg_profile.faded(words, 31 << 10), [0] * 32)

    def test_fade_accumulators(self):
        fade_in = gg_profile.fade_in_accumulators()
        self.assertEqual((len(fade_in), fade_in[0]), (19, 19120))
        self.assertTrue(0 < fade_in[-1] < 256)              # the last step shows the full colors
        fade_out = gg_profile.fade_out_accumulators()
        self.assertEqual(len(fade_out), gg_profile.FRAMES['fade_out_frames'])
        self.assertEqual(fade_out[0] >> 10, 0)                # the first step lowers only red
        self.assertGreaterEqual(fade_out[-1] >> 10, 19)       # the pension's brightest level is 19

    def test_palette_table_order(self):
        book, check = [[1] * 16, [2] * 16], [[3] * 16, [4] * 16]
        table, index = gg_profile.palettes(book, check)
        self.assertEqual(index, dict(bookmarks=0, black=1, fade_in=2, check=21, fade_out=22))
        self.assertEqual(len(table), 22 + gg_profile.FRAMES['fade_out_frames'])
        self.assertEqual(table[0], [1] * 16 + [2] * 16)
        self.assertEqual(table[1], [0] * 32)
        self.assertEqual(table[21], [3] * 16 + [4] * 16)
        self.assertEqual(table[-1], [0] * 32)

    def test_binary_layout(self):
        tiles = [bytes(32), bytes(range(32))]
        data = dict(cram=[[k] * 32 for k in range(3)], cells=[[0] * 360, [1 | 0x8000] * 360], pool=tiles)
        blob = gg_profile.binary(data)
        header = [int.from_bytes(blob[2 * k:2 * k + 2], 'little') for k in range(5)]
        screens, palettes, cram_at, cells_at, pool_at = header
        self.assertEqual((screens, palettes, cram_at), (2, 3, 10))
        self.assertEqual(cells_at, cram_at + 3 * 64)
        self.assertEqual(pool_at % 32, 0)
        self.assertEqual(int.from_bytes(blob[cells_at + 720:cells_at + 722], 'little'), 0x8001)
        self.assertEqual(blob[pool_at + 32:pool_at + 64], tiles[1])
        with self.assertRaises(ValueError):
            gg_profile.binary(dict(data, cells=[[0] * 360] * 23))

    def test_cell_rows_for_the_runtime(self):
        report = dict(frames=gg_profile.FRAMES, cram_index=dict(bookmarks=0, black=1, fade_in=2, check=21, fade_out=22),
                      auto_frames=120, blink_frames=16)
        values = gg_profile.defines(report, 1000)
        rows = [int(v) for v in values['PROFILE_CELL_ROWS'].strip('{}').split(',')]
        self.assertEqual((len(rows), rows[0], rows[19], rows[20], rows[-1]), (360, 0, 0, 1, 17))
        self.assertEqual((values['PROFILE_BOOKMARKS'], values['PROFILE_FADE_IN_STEPS']), (1051, 19))

    def test_auto_timeline(self):
        index = dict(bookmarks=0, black=1, fade_in=2, check=21, fade_out=22)
        timeline, marks = gg_profile.auto_timeline(1000, index, reveal_cells=220)
        self.assertEqual(marks, dict(bookmarks=1051, chosen=1171, text=1245, start=1365, story=1694))
        self.assertEqual(timeline[1001], 'black')
        self.assertEqual(timeline[1051], (0, 0))
        self.assertEqual(timeline[1175], 'black')
        self.assertEqual(timeline[1215], (3, 2))
        self.assertEqual(timeline[1233], (3, 20))
        self.assertEqual(timeline[1244], (3, 20))
        self.assertEqual(timeline[1245], (3, 21))
        reveal = -(-220 // gg_profile.CELLS_PER_FRAME) + 1
        self.assertIsNone(timeline[1245 + reveal])
        self.assertEqual(timeline[1245 + reveal + 1], (4, 21))
        self.assertEqual(timeline[1245 + 16], (5, 21))
        self.assertEqual(timeline[1245 + 32], (4, 21))
        self.assertEqual(timeline[1366], (5, 21))            # start: the text stays two frames
        self.assertIsNone(timeline[1367])
        self.assertIsNone(timeline[1365 + 2 + reveal - 2])
        self.assertEqual(timeline[1365 + 2 + reveal - 1], (3, 21))
        self.assertEqual(timeline[1365 + 23], (3, 22))
        self.assertEqual(timeline[1365 + 23 + 95], (3, 22 + 95))
        self.assertEqual(timeline[1693], 'black')
        self.assertNotIn(1694, timeline)


if __name__ == '__main__':
    unittest.main()
