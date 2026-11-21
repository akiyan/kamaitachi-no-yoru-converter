from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import route_text  # noqa: E402
import gg_text  # noqa: E402

PUNCT = {token: 0x6E0 + token - 0x1058 for token in range(0x1058, 0x1062)}


def text(*codes):
    return dict(event=dict(op='text', glyph_codes=list(codes)))


def control(token, *values):
    return dict(event=dict(op='control', token=token, arguments=[dict(type='value', value=v) for v in values]))


def font(widths):
    """A synthetic font: code -> width, one ink pixel per glyph."""
    rows = {c: (w, [0, 0, 0x8000] + [0] * 13) for c, w in widths.items()}
    return gg_text.Font(rows, set(widths))


class TokenTests(unittest.TestCase):
    def test_waits_quotes_and_hidden_blocks(self):
        route = dict(events=[
            text(1, 2), control(0x1058),                         # 。 outside quotes: para
            control(0x1060), text(3), control(0x1058),           # 「 ... 。 inside: wait
            control(0x1059),                                     # 」 closes: para
            control(0x1002), control(0x1058),                    # suppressed 。: no wait
            control(0x100E), control(0x100D), control(0x101C), control(0x1000, 3),
            control(0x1024), text(9), control(0x1058),           # hidden block
            control(0x1025), text(4)])
        tokens = route_text.tokens(route, PUNCT)
        self.assertEqual(tokens, [
            ('glyph', 1), ('glyph', 2), ('glyph', PUNCT[0x1058]), ('para',),
            ('glyph', PUNCT[0x1060]), ('glyph', 3), ('glyph', PUNCT[0x1058]), ('wait',),
            ('glyph', PUNCT[0x1059]), ('para',),
            ('glyph', PUNCT[0x1058]),
            ('lf',), ('wait',), ('name', 1), ('sync', 3),
            ('clear',), ('glyph', 4)])

    def test_default_names(self):
        rom = bytearray(0x20000)
        offset = 0xAC6D                                  # LoROM $01:AC6D
        words = [0x2DF, 0xFFFF, 0x25F, 0x1AE, 0xFFFF]
        for k, w in enumerate(words):
            rom[offset + 2 * k:offset + 2 * k + 2] = w.to_bytes(2, 'little')
        self.assertEqual(route_text.default_names(bytes(rom)), [[0x2DF], [0x25F, 0x1AE]])


class ProgramTests(unittest.TestCase):
    def test_encoding_and_bank_boundary(self):
        f = font({5: 10, 6: 10})
        data = gg_text.program([('glyph', 6), ('name', 1), ('sync', 2), ('para',), ('clear',)], f)
        self.assertEqual(data, bytes([0x80, 1, gg_text.NAME, 1, gg_text.SYNC, 2, gg_text.PARA, gg_text.CLEAR, gg_text.END]))
        long = gg_text.program([('glyph', 5)] * 8200, f)
        self.assertEqual(long[gg_text.BANK - 2], gg_text.NEXT_BANK)
        self.assertEqual(long[gg_text.BANK:gg_text.BANK + 2], bytes([0x80, 0]))


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.font = font({1: 11, 0x6E0: 6, 0x6ED: 11})        # a glyph, 。 (closing), 「 (opening)

    def lines_after(self, tokens):
        model = gg_text.Layout(self.font, [[1], [1]], draw=False)
        for token in tokens:
            model.run(token)
        return model

    def test_wrap_hang_and_deferred_bracket(self):
        model = self.lines_after([('glyph', 1)] * 11)          # the 11th ends at 144, inside the hard edge
        self.assertEqual((model.line, model.x), (0, gg_text.X0 + 11 * 13))
        model = self.lines_after([('glyph', 1)] * 12)          # the 12th would cross it: wraps
        self.assertEqual((model.line, model.x), (1, gg_text.X0 + 13))
        model = self.lines_after([('glyph', 1)] * 10 + [('glyph', 0x6E0)])
        self.assertEqual((model.line, model.x), (0, gg_text.HANG))  # closing punctuation hangs
        model = self.lines_after([('glyph', 1)] * 10 + [('glyph', 0x6ED)])
        self.assertEqual(model.pending, 0x6ED)                  # opening bracket waits for the next glyph
        model.run(('glyph', 1))
        self.assertEqual((model.line, model.x), (1, gg_text.X0 + 26))

    def test_pages_break_at_waits(self):
        line = [('glyph', 1)] * 5
        tokens = (line + [('para',)]) * 7 + line + line + [('para',)]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]], screens=False)
        self.assertEqual(report, dict(waits=8, added_waits=0, page_breaks=0))
        tokens = (line + [('para',)]) * 7 + [('glyph', 1)] * 20 + [('para',)]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]], screens=False)
        self.assertEqual(report, dict(waits=8, added_waits=0, page_breaks=1))
        tokens = [('glyph', 1)] * 100 + [('para',)]               # more than a screen between waits
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual(report['added_waits'], 1)
        self.assertEqual(len(shots), 2)

    def test_pictures_at_waits_and_program(self):
        line = [('glyph', 1)] * 5
        tokens = line + [('para',), ('bg', 7, 122, True, '$06:8146')] + line + [('para',),
                                                                              ('bg_out', 100, False)] + line + [('wait',)]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual(report['pictures'], [None, 7, 7])
        scene = [dict(steps=[(3, 0), (4, 6)], maximum=19, load=14), dict(maximum=18)]
        data = gg_text.program(tokens, self.font, scene)
        picture = data.index(gg_text.PICTURE)
        self.assertEqual(list(data[picture:picture + 10]), [gg_text.PICTURE, 0, 3, 14, 122, 19 | 0x80,
                                                            gg_text.SHOW, 0, 4, 6])
        fade = data.index(gg_text.FADE_OUT)
        self.assertEqual(list(data[fade:fade + 3]), [gg_text.FADE_OUT, 100, 18])
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]], scene=scene)
        self.assertEqual(report['pictures'], [None, 4, 4])

    def test_effects(self):
        tokens = [('effect', 0x11), ('effect', 0x01), ('effect', 0x22), ('effect', 0x30), ('effect', 0x00), ('wait',)]
        data = gg_text.program(tokens, self.font)
        self.assertEqual(list(data[:6]), [gg_text.FLASH, gg_text.GRAY, gg_text.DARKEN, 46, gg_text.STILL, gg_text.WAIT])
        tokens = [('effect', 0x08), ('effect', 0x30), ('wait',)]
        data = gg_text.program(tokens, self.font, [dict(steps=[]), dict(steps=[(300, 0)])])
        self.assertEqual(list(data[:6]), [gg_text.SNOW, 0x08, gg_text.CURTAINS, 1, 300 - 256, gg_text.WAIT])


if __name__ == '__main__':
    unittest.main()
