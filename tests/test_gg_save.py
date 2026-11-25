from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_save  # noqa: E402
import gg_text  # noqa: E402


def event(n):
    return dict(event=dict(source_ready_cursor=dict(bank=6, address=0x8000 + 2 * n, bit_buffer=n + 1)))


def font():
    widths = {gg_text.CURSOR_ARROW: 6, gg_text.CURSOR_PAGE: 9, gg_text.ELLIPSIS: 12, 1: 8, 2: 8}
    return gg_text.Font({c: (w, [0, 0, 0x8000] + [0] * 13) for c, w in widths.items()}, set(widths))


class SaveTests(unittest.TestCase):
    # A picture with a figure, a song and the forest's snow, then a page; another page loads its own picture.
    tokens = [('bg', 7, 122, True, '$06:8146'), ('figure', 3), ('audio', 0x1041, [1]), ('effect', 0x09),
              ('glyph', 1), ('wait',), ('clear',), ('glyph', 2), ('wait',), ('clear',), ('clear',),
              ('bg', 8, 100, False, '$06:8200'), ('glyph', 1), ('wait',)]
    origins = list(range(len(tokens)))
    events = [event(n) for n in range(len(tokens))]
    scene = [dict(steps=[(3, 0)], maximum=19, load=14), dict(steps=[(4, 0)]), dict(steps=[]),
             dict(steps=[(5, 0)], maximum=20, load=15)]
    music = [('play', 9, 0)]

    def test_pages_by_their_first_glyph(self):
        pages = gg_save.pages(self.tokens, self.origins, self.events)
        # The first clear and the last one start pages; a clear right before another does not.
        self.assertEqual([index for index, _ in pages], [6, 10])
        self.assertEqual(pages[0][1], (1, 6, 0x8000 + 14, 8))
        self.assertEqual(pages[1][1], (1, 6, 0x8000 + 24, 13))

    def test_prologue_brings_back_the_screen_and_jumps_to_the_clear(self):
        positions = {}
        program = gg_text.program(self.tokens, font(), self.scene, self.music, positions=positions)
        code, table, listed = gg_save.build(self.tokens, self.origins, self.events, self.scene, self.music, [], set(),
                                            [0x1234], positions, len(program))
        self.assertEqual(len(listed), 2)
        first = listed[0]
        clear = positions[6]
        self.assertEqual(program[clear], gg_text.CLEAR)
        start = first['prologue'] - len(program)
        # The figure's state over the picture, the snow from its wind counter, the song, then the clear.
        self.assertEqual(list(code[start:start + 18]), [
            gg_text.PICTURE, 0, 4, 14, 122, 19 | 0x80, gg_text.SNOW, 0x09, 0x12, 0x34,
            gg_text.MUSIC, 9, 0, 0, gg_text.JUMP, 0, (0x8000 + clear) >> 8, clear & 0xFF])
        # The last page loads its own picture: the prologue leaves it out.
        start = listed[1]['prologue'] - len(program)
        self.assertEqual(code[start], gg_text.SNOW)
        key, bank, address = struct.unpack_from('>16sBH', table, 0)
        self.assertEqual(struct.unpack('>4I', key), (1, 6, 0x8000 + 14, 8))
        self.assertEqual((bank, address), (0, 0x8000 + listed[0]['prologue']))
        self.assertEqual(len(table), 2 * gg_save.RECORD)

    def test_still_and_fades_leave_the_page_black(self):
        tokens = [('bg', 7, 122, True, '$06:8146'), ('effect', 0x30), ('effect', 0x00), ('clear',), ('glyph', 1)]
        scene = [dict(steps=[(3, 0)], maximum=19, load=14), dict(steps=[(8, 0)]), dict(steps=[])]
        state = gg_save.states(tokens, scene, (), [], set(), [], [3])[3]
        self.assertIsNone(state['picture'])         # still() ends the curtains black
        self.assertIsNone(state['snow'])


if __name__ == '__main__':
    unittest.main()
