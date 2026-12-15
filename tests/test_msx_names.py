"""The MSX's name entry (msx_names) on synthetic tables."""
from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx'), str(ROOT / 'converter/gg')]
import msx_names  # noqa: E402
import msx_rom  # noqa: E402

COLUMNS, ROWS = msx_names.COLUMNS, msx_names.ROWS


def table(kanji_rows=12):
    """Kanji rows of codes 0x1000 + k, hiragana 0x200 + k, katakana 0x300 + k; one empty kana cell."""
    hiragana = [0x200 + k for k in range(ROWS * COLUMNS)]
    hiragana[4 * COLUMNS + 4] = msx_names.SPACE
    return dict(kanji=[0x1000 + k for k in range(kanji_rows * COLUMNS)], hiragana=hiragana,
                katakana=[0x300 + k for k in range(ROWS * COLUMNS)], kanji_readings=[0, 5])


def entry(name=(0x50,), default=(0x60, 0x61)):
    return msx_names.Entry(table(), list(name), list(default))


def press(model, keys):
    return [model.press(key) for key in keys]


class EntryTest(unittest.TestCase):
    def test_starts_on_the_first_place_with_the_name(self):
        e = entry()
        self.assertEqual(e.name, [0x50] + [None] * 5)
        self.assertEqual((e.place, e.row, e.column, e.mode, e.top), (0, 0, 0, 0, 0))

    def test_types_over_the_name_then_moves_to_end_when_full(self):
        e = entry()
        sounds = press(e, ['right', 'one'] + ['one'] * 5)
        self.assertEqual(sounds, [[], ['decide']] + [['decide']] * 5)
        self.assertEqual(e.name, [0x1001] * 6)
        self.assertEqual(press(e, ['one']), [[]])
        self.assertEqual((e.column, e.side), (COLUMNS, msx_names.msx_culprit.FINISH))

    def test_kanji_scroll_only(self):
        e = entry()
        press(e, ['down'] * 8)
        self.assertEqual((e.row, e.top), (8, 0))
        press(e, ['down'] * 5)
        self.assertEqual((e.row, e.top), (8, 3))      # 12 rows: 3 below the 9 shown
        self.assertEqual(e.cell(), 0x1000 + 11 * COLUMNS)
        press(e, ['left', 'down', 'right'])           # the labels: hiragana, back to the table
        self.assertEqual((e.mode, e.top, e.column), (1, 0, 0))
        press(e, ['down'] * 12)
        self.assertEqual((e.row, e.top), (8, 0))

    def test_buttons_and_back(self):
        e = entry()
        press(e, ['right'] * 10)
        self.assertEqual((e.column, e.side), (COLUMNS, 0))
        press(e, ['down', 'one'])                     # "back" keeps the name the entry began with
        self.assertEqual(e.name, [0x50] + [None] * 5)
        e.name, e.fresh = [None] * 6, False
        press(e, ['down', 'down', 'one'])             # "end" with an empty name: the default
        self.assertTrue(e.ended)
        self.assertEqual(e.name, [0x60, 0x61])

    def test_clear_returns_to_the_first_cell(self):
        e = entry()
        press(e, ['down'] * 10)
        self.assertEqual(e.top, 2)
        press(e, ['right'] * 10)
        e.side = msx_names.msx_culprit.CLEAR
        self.assertEqual(press(e, ['one']), [['switch']])
        self.assertEqual((e.column, e.row, e.top, e.place), (0, 0, 0, 0))

    def test_the_first_glyph_replaces_the_name_and_back_keeps_it(self):
        e = entry(name=(0x50, 0x51))
        self.assertEqual(press(e, ['two']), [[]])          # the source keeps the name it began with
        self.assertEqual(e.name[:2], [0x50, 0x51])
        press(e, ['right', 'one'])
        self.assertEqual(e.name, [0x1001] + [None] * 5)
        self.assertEqual(press(e, ['two']), [['switch']])
        self.assertEqual(e.name, [None] * 6)

    def test_end_keeps_the_glyphs_in_order(self):
        e = entry(name=(0x50, 0x51))
        self.assertEqual(press(e, ['end']), [['decide']])
        self.assertEqual(e.name, [0x50, 0x51])


class LayoutTest(unittest.TestCase):
    def test_prompt_rows(self):
        self.assertEqual(msx_names.grid_rows_under(msx_names.PROMPT_FRAME), (2, 5))

    def test_layout_checks(self):
        ok = (8, [0] * 2 + [0x0F00] * 10 + [0] * 4)
        msx_names.layout_checks({1: ok}, [1])
        high = (8, [0x0F00] * 4 + [0] * 12)
        with self.assertRaises(ValueError):
            msx_names.layout_checks({1: high}, [1])

    def test_palette_gives_the_rarest_pension_colour_to_the_cursor(self):
        codes = np.array([0, 64, 72, 136, 137, 144, 145, 208, 209, 210, 218, 282])
        counts = np.array([90, 50, 40, 60, 10, 2, 20, 30, 70, 5, 8, 9])
        entries, entry, rare = msx_names.palette(codes, counts)
        self.assertEqual(rare, 5)
        self.assertEqual(len(entries), 16)
        self.assertNotEqual(entry[144], 5)
        self.assertEqual(entry[0], 0)


class BanksTest(unittest.TestCase):
    def test_the_name_entry_is_a_code_bank_of_its_own(self):
        self.assertIn('names.c', msx_rom.CODE_BANKS[2])
        self.assertEqual(msx_rom.FIRST_STREAMS, ('code1', 'code2'))


if __name__ == '__main__':
    unittest.main()
