"""The MSX's culprit's name entry (msx_culprit) on synthetic tables."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx')]
import msx_culprit  # noqa: E402
import msx_text  # noqa: E402
import profile_source  # noqa: E402

E = profile_source.CULPRIT_END
# test_culprit.CHECK: person 0's first name cannot be typed, its second can; person 2 is one glyph.
CHECK = dict(drop=[0x50], suffixes=[[0x60, 0x61], [0x62]], separator=0x39,
             people=[[[0x80, 0x81], [0x10, 0x11], [0x12]], [[0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26]], [[0x30]]],
             results=[[9, 1, 2, 3]])


class Parts:
    """msx_culprit.Parts' tables without a ROM: 0x10 at row 0 column 1, 0x11 at row 2 column 3, 0x30 at row 8
    column 9, an empty cell (TYPED_SPACE) at row 4 column 4; other codes elsewhere."""

    def __init__(self):
        self.hiragana = [0x100 + k for k in range(msx_culprit.ROWS * msx_culprit.COLUMNS)]
        for (row, column), code in {(0, 1): 0x10, (2, 3): 0x11, (8, 9): 0x30, (4, 4): msx_culprit.TYPED_SPACE}.items():
            self.hiragana[row * msx_culprit.COLUMNS + column] = code


def entry(branch=1):
    return msx_culprit.Entry(Parts(), (CHECK, 0, branch))


def press(model, keys):
    return [model.press(key) for key in keys]


class EntryTest(unittest.TestCase):
    def test_route_name_keys(self):
        keys = msx_culprit.culprit_keys(Parts(), CHECK, 0, 1)
        self.assertEqual(keys, ['right', 'one', 'down', 'down', 'right', 'right', 'one', 'end'])
        model = entry()
        sounds = press(model, keys)
        self.assertTrue(model.ended)
        self.assertEqual(model.name, [0x10, 0x11, None, None, None, None])
        self.assertEqual(sounds[-1], ['decide'])
        self.assertEqual(msx_culprit.culprit_keys(Parts(), CHECK, 0, 3)[-2:], ['one', 'end'])
        self.assertEqual(msx_culprit.culprit_keys(Parts(), CHECK, 0, 2), [])   # seven places: none typed

    def test_another_name_is_cleared(self):
        model = entry()
        self.assertEqual(press(model, ['right', 'one', 'end']), [[], ['decide'], ['decide']])
        self.assertFalse(model.ended)
        self.assertEqual((model.name, model.place, model.row, model.column), ([None] * 6, 0, 0, 1))
        self.assertEqual(model.press('end'), [])            # an empty name: silent, and no further

    def test_buttons_and_edges(self):
        self.assertEqual([msx_culprit.button_for_row(r) for r in range(msx_culprit.ROWS)], [0, 0, 0, 1, 1, 1, 2, 2, 3])
        for b, row in enumerate(msx_culprit.BUTTON_GRID_ROW):
            self.assertEqual(msx_culprit.button_for_row(row), b)
        model = entry()
        press(model, ['left', 'up'])
        self.assertEqual((model.row, model.column), (0, 0))  # the table's left and top edges hold
        press(model, ['down'] * 4 + ['right'] * 10)
        self.assertEqual((model.column, model.side), (msx_culprit.COLUMNS, msx_culprit.BACK))
        press(model, ['down', 'down', 'down', 'up', 'up', 'up', 'up', 'up'])
        self.assertEqual(model.side, msx_culprit.SPACE)
        press(model, ['down', 'down', 'left'])
        self.assertEqual((model.row, model.column), (6, msx_culprit.COLUMNS - 1))

    def test_space_back_and_clear(self):
        model = entry()
        press(model, ['right'] * 10)                        # to the space button
        self.assertEqual(model.press('one'), ['decide'])
        self.assertEqual(model.name[0], msx_culprit.TYPED_SPACE)
        self.assertEqual(model.press('two'), ['switch'])    # back: the place before, its code removed
        self.assertEqual((model.name[0], model.place), (None, 0))
        self.assertEqual(model.press('two'), [])
        press(model, ['one', 'one', 'down', 'one'])         # two spaces, then back from the button
        self.assertEqual((model.name[:2], model.place), ([0, None], 1))
        self.assertEqual(press(model, ['down', 'one']), [[], ['switch']])
        self.assertEqual((model.name, model.row, model.column), ([None] * 6, 0, 0))
        press(model, ['down'] * 4 + ['right'] * 4)
        self.assertEqual(model.press('one'), ['decide'])    # an empty cell types a space too
        self.assertEqual(model.name[0], msx_culprit.TYPED_SPACE)

    def test_a_full_name_moves_to_end(self):
        model = entry()
        model.press('right')
        sounds = press(model, ['one'] * 7)
        self.assertEqual(sounds, [['decide']] * 6 + [[]])
        self.assertEqual((model.column, model.side, model.place), (msx_culprit.COLUMNS, msx_culprit.FINISH, 5))
        self.assertEqual(model.press('one'), ['decide'])    # "end": the name is not the route's, cleared
        self.assertEqual(model.name, [None] * 6)


class TablesTest(unittest.TestCase):
    def test_check_tables_are_culprit_c_s(self):
        tables = msx_culprit.check_tables(CHECK)

        def words(data):
            return [int.from_bytes(data[k:k + 2], 'little') for k in range(0, len(data), 2)]
        self.assertEqual(words(tables['drop']), [0x50, E])
        self.assertEqual(words(tables['suffixes']), [0x60, 0x61, E, 0x62, E, E])
        self.assertEqual(words(tables['names']), [0x80, 0x81, E, 0x10, 0x11, E, 0x12, E, 0x39,
                                                  0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, E, 0x39, 0x30, E, E])
        self.assertEqual(tables['results'], bytes([9, 1, 2, 3]))

    def test_the_tables_reject_a_short_list(self):
        with self.assertRaises(ValueError):
            msx_culprit.check_tables(dict(CHECK, results=[[9, 1, 2]]))


class ProgramTest(unittest.TestCase):
    GLYPHS = {1: (10, [0, 0, 0x8000] + [0] * 13), msx_text.CURSOR_ARROW: (8, [0, 0, 0x8000] + [0] * 13),
              msx_text.CURSOR_PAGE: (8, [0, 0, 0x8000] + [0] * 13)}

    def font(self, tokens):
        return msx_text.Font(self.GLYPHS, msx_text.used_codes(tokens, []))

    def test_culprit_command(self):
        tokens = [('glyph', 1), ('clear',), ('bg_out', 122, True, '$00:0000'), ('culprit', 1, 0x21)]
        code = msx_text.program(tokens, self.font(tokens))
        self.assertEqual(code[-4:], bytes([msx_text.CULPRIT, 1, 0x21, msx_text.END]))

    def test_the_entry_needs_a_black_screen(self):
        for tokens in ([('bg_out', 122, True, '$00:0000'), ('glyph', 1), ('culprit', 1, 0x21)],
                       [('glyph', 1), ('clear',), ('culprit', 1, 0x21)]):
            with self.assertRaises(ValueError):
                msx_text.program(tokens, self.font(tokens))


if __name__ == '__main__':
    unittest.main()
