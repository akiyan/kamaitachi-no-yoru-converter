from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_names  # noqa: E402


def glyph(width, top=3):
    """A solid glyph of `width` columns on rows top-15 (rows 0-1 stay empty, as in the font)."""
    return width, [0] * top + [(0xFFFF << (16 - width)) & 0xFFFF] * (16 - top)


class LayoutTest(unittest.TestCase):
    def test_label_boxes_end_before_the_arrows(self):
        width = {c: 11 for group in gg_names.MODES + gg_names.BUTTONS for c in group}
        boxes = gg_names.label_boxes(gg_names.MODES, width)
        # 2 glyphs: frame, padding, 11 + 2 + 11, padding, frame
        self.assertEqual(boxes[0], (gg_names.LABEL_LEFT, gg_names.LABEL_LEFT + 1 + 1 + 24 + 1, gg_names.LABEL_LEFT + 2))
        self.assertEqual(boxes[1][0], boxes[0][1] + 1 + gg_names.LABEL_GAP)
        with self.assertRaises(ValueError):
            gg_names.label_boxes(gg_names.BUTTONS, {c: 14 for group in gg_names.BUTTONS for c in group})

    def test_box_edges(self):
        slots = np.zeros((20, 20), dtype=np.int64)
        gg_names.box(slots, 2, 3, 6, 7, gg_names.GREEN)
        self.assertEqual(slots[3, 2], gg_names.WHITE)        # top left
        self.assertEqual(slots[3, 6], gg_names.DARK)         # top right
        self.assertEqual(slots[7, 2], gg_names.WHITE)        # bottom left
        self.assertEqual(slots[7, 4], gg_names.DARK)         # bottom
        self.assertEqual(slots[5, 4], gg_names.GREEN)
        self.assertEqual(slots[5, 7], 0)

    def test_quadrant_masks(self):
        masks = gg_names.quadrant_masks(gg_names.GRAY)
        self.assertEqual(len(masks), 96)
        top_left = masks[:24]
        self.assertEqual(top_left[0:3], [0xFF, 0xFF, 0xFF])  # the top edge is white: planes 0 and 1
        self.assertEqual(top_left[3:6], [0xFF, 0x80, 0xFF])  # gray fill (plane 0) right of the white edge
        bottom_right = masks[72:]
        self.assertEqual(bottom_right[21:24], [0x00, 0xFF, 0xFF])   # the bottom edge is dark: plane 1


class EntryTest(unittest.TestCase):
    def data(self):
        rows = lambda n, base: [[base + 10 * r + c for c in range(10)] for r in range(n)]  # noqa: E731
        return dict(kanji=rows(20, 1000), hiragana=rows(9, 100), katakana=rows(9, 300), readings=set(), placeholder=7)

    def test_the_first_glyph_replaces_the_name_and_back_keeps_it(self):
        entry = gg_names.Entry(self.data(), [55, 56])
        entry.press('two')                                                  # the source keeps the name it began with
        self.assertEqual(entry.name[:2], [55, 56])
        entry.press('one')
        self.assertEqual((entry.name[:2], entry.place), ([1000, None], 1))

    def test_typing_moving_and_scrolling(self):
        entry = gg_names.Entry(self.data(), [55])
        for button in ('left', 'right', 'down', 'down', 'one'):            # hiragana, back to the table, row 1
            entry.press(button)
        self.assertEqual((entry.mode, entry.name[:2], entry.place), (1, [110, None], 1))
        for button in ('two', 'two'):                                        # back twice: the place, then the one before
            entry.press(button)
        self.assertEqual((entry.name[:2], entry.place), ([None, None], 0))
        entry.set_mode(0)
        for _ in range(8):
            entry.press('down')
        self.assertEqual((entry.row, entry.top), (5, 4))                    # from row 1: 4 down, then 4 rows on
        entry.press('one')
        self.assertEqual(entry.result([1]), [1090])
        self.assertTrue(entry.press('pause'))

    def test_edges_lead_to_the_labels(self):
        entry = gg_names.Entry(self.data(), [])
        entry.press('up')
        self.assertEqual((entry.column, entry.side), (gg_names.Entry.MODES_SIDE, 0))
        entry.press('one')
        for _ in range(9):
            entry.press('right')
        entry.press('down')
        entry.press('right')
        self.assertEqual((entry.column, entry.side), (gg_names.Entry.BUTTONS_SIDE, 0))   # row 1 of 6: space
        entry.press('one')
        self.assertEqual(entry.name[0], gg_names.SPACE)
        self.assertEqual(entry.result([9]), [gg_names.SPACE])


    def culprit(self):
        """A check whose list 0 takes person 0 (one name the table lacks, then 100 101) to branch 1."""
        check = dict(drop=[7], suffixes=[[180, 181]], separator=0x39, people=[[[999], [100, 101]], [[150]]],
                     results=[[9, 1, 2]])
        return check, 0, 1

    def test_culprit_entry(self):
        data = self.data()
        entry = gg_names.Entry(data, [], self.culprit())
        self.assertEqual(entry.mode, 1)                                      # hiragana only
        for button in ('left', 'up'):                                        # no labels to the left or above
            entry.press(button)
        self.assertEqual((entry.row, entry.column), (0, 0))
        for button in ('down', 'down', 'down', 'down', 'down', 'one'):      # 150: another person's name
            entry.press(button)
        self.assertEqual(entry.name[0], 150)
        self.assertTrue(entry.press('pause'))
        self.assertEqual(entry.answer, 2)
        entry = gg_names.Entry(data, [], self.culprit())
        for button in ('one', 'right', 'one'):
            entry.press(button)
        self.assertEqual(entry.name[:3], [100, 101, None])
        for _ in range(8):
            entry.press('right')
        entry.press('right')                                                # past the last column: the buttons
        self.assertEqual((entry.column, entry.side), (gg_names.Entry.BUTTONS_SIDE, 0))
        entry.press('right')
        entry.press('right')
        entry.press('right')
        self.assertTrue(entry.press('one'))                                 # "end" with the route's name
        self.assertEqual(entry.answer, 1)

    def test_culprit_keys(self):
        self.assertEqual(gg_names.culprit_keys(self.data(), *self.culprit()), ['one', 'right', 'one', 'pause'])
        check, _, _ = self.culprit()
        self.assertEqual(gg_names.culprit_keys(self.data(), check, 0, 2), ['down'] * 5 + ['one', 'pause'])
        self.assertEqual(gg_names.culprit_keys(self.data(), check, 0, 3), [])
        self.assertEqual(gg_names.culprit_keys(self.data(), check, 0, 9), ['one', 'pause'])

    def test_culprit_screen_has_no_tables_labels(self):
        glyphs = {c: glyph(8) for group in gg_names.MODES + gg_names.BUTTONS for c in group}
        base = np.zeros((gg_names.HEIGHT, gg_names.WIDTH), dtype=np.int64)
        with_modes, without = gg_names.frames(base, glyphs), gg_names.frames(base, glyphs, modes=False)
        band = slice(gg_names.MODE_Y, gg_names.MODE_Y + 16)
        self.assertTrue(with_modes[band].any())
        self.assertFalse(without[band].any())
        self.assertTrue((without[gg_names.BUTTON_Y:] == with_modes[gg_names.BUTTON_Y:]).all())


class CheckTest(unittest.TestCase):
    def strips(self):
        def strip(tiles, ink):
            image = np.zeros((16, 8 * tiles), dtype=np.int64)
            image[4, :ink] = 1
            return image
        return dict(guest=strip(14, 107), guest_suffix=strip(3, 19), companion=strip(9, 65),
                    companion_suffix=strip(8, 62))

    def test_short_names_stay_on_their_line(self):
        width = {1: 11, 2: 11}
        places, names = gg_names.check_places([[1], [2]], width, self.strips())
        # The guest's name fits after its strip; the companion's does not (the strip after it is wide).
        (before, x0, y0), (after, x1, y1), (before2, _, y2), (after2, x3, y3) = places
        self.assertEqual((before, after, y1), ('guest', 'guest_suffix', y0))
        self.assertEqual(names[0][1], ((gg_names.CHECK_LEFT + 112 + 7) & ~7) + 1)
        self.assertEqual(x1 % 8, 0)
        self.assertEqual(names[1][1], gg_names.INDENT_X)
        self.assertGreater(y3, y2)
        self.assertLessEqual(y3 + 16, gg_names.CHECK_BOTTOM)

    def test_long_names_take_four_lines(self):
        width = {1: 12}
        places, names = gg_names.check_places([[1] * 6, [1] * 6], width, self.strips())
        ys = [y for _, _, y in places]
        self.assertEqual(len(set(ys)), 4)
        self.assertLessEqual(max(ys) + 16, gg_names.CHECK_BOTTOM)
        self.assertGreaterEqual(min(ys), gg_names.CHECK_TOP)
        self.assertTrue(all(x + 8 * 8 <= gg_names.WIDTH for name, x, _ in places if name == 'companion_suffix'))


if __name__ == '__main__':
    unittest.main()
