from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import route_text  # noqa: E402
import gg_rom  # noqa: E402
import gg_route  # noqa: E402
import gg_save  # noqa: E402
import gg_text  # noqa: E402

PUNCT = {token: 0x6E0 + token - 0x1058 for token in range(0x1058, 0x1062)}


def text(*codes):
    return dict(event=dict(op='text', glyph_codes=list(codes)))


def control(token, *values):
    return dict(event=dict(op='control', token=token, arguments=[dict(type='value', value=v) for v in values]))


def font(widths):
    """A synthetic font: code -> width, one ink pixel per glyph (the cursors' in their second row)."""
    widths = {gg_text.CURSOR_ARROW: 6, gg_text.CURSOR_PAGE: 9, gg_text.ELLIPSIS: 12, **widths}
    rows = {c: (w, [0, 0, 0x8000] + [0] * 13) for c, w in widths.items()}
    rows[gg_text.CURSOR_ARROW] = (6, [0, 0, 0, 0x8000] + [0] * 12)
    rows[gg_text.CURSOR_PAGE] = (9, [0, 0, 0, 0x4000] + [0] * 12)
    return gg_text.Font(rows, set(widths))


def choice_event(selected, *previews):
    options = [dict(option_index=k, preview=p) for k, p in enumerate(previews)]
    return dict(event=dict(op='choice', token=0x1054, options=options, selected_option=selected))


class TokenTests(unittest.TestCase):
    def test_a_wait_before_a_line_feed_breaks_the_line_first(self):
        route = dict(events=[text(1), control(0x100D), dict(event=dict(op='jump')), control(0x100E), text(2),
                             control(0x1060), text(3), control(0x1058), control(0x100E), text(4),
                             control(0x100D), text(5), control(0x100E), text(6)])
        self.assertEqual(route_text.tokens(route, PUNCT), [
            ('glyph', 1), ('para',), ('glyph', 2),
            ('glyph', PUNCT[0x1060]), ('glyph', 3), ('glyph', PUNCT[0x1058]), ('para',), ('glyph', 4),
            ('wait',), ('glyph', 5), ('lf',), ('glyph', 6)])

    def test_waits_quotes_and_hidden_blocks(self):
        route = dict(events=[
            text(1, 2), control(0x1058),                         # 。 outside quotes: para
            control(0x1060), text(3), control(0x1058),           # 「 ... 。 inside: wait
            control(0x1059),                                     # 」 closes: para
            control(0x1002), control(0x1058),                    # suppressed 。: no wait
            control(0x100E), control(0x100D), control(0x101C), control(0x1000, 3),
            control(0x1024), text(9), control(0x1058),           # hidden block
            control(0x1025), text(4),
            control(0x1061), control(0x1002), control(0x105A),   # a suppressed 』, then a page clear: a wait
            control(0x1025), control(0x1025)])
        tokens = route_text.tokens(route, PUNCT)
        self.assertEqual(tokens, [
            ('glyph', 1), ('glyph', 2), ('glyph', PUNCT[0x1058]), ('para',),
            ('glyph', PUNCT[0x1060]), ('glyph', 3), ('glyph', PUNCT[0x1058]), ('wait',),
            ('glyph', PUNCT[0x1059]), ('para',),
            ('glyph', PUNCT[0x1058]),
            ('lf',), ('wait',), ('name', 1), ('sync', 3),
            ('wait',), ('clear',), ('glyph', 4),
            ('glyph', PUNCT[0x1061]), ('glyph', PUNCT[0x105A]), ('wait',), ('clear',), ('clear',)])

    def test_service_7_skips_the_clear_wait(self):
        # The endings before the staff roll: text, a fade to black, $103B $07, then the page clear goes on
        # without a key. The service holds only until that clear.
        route = dict(events=[text(1), control(0x1000, 20), control(0x103A, 69), control(0x103B, 7),
                             control(0x1025), text(2), control(0x1025)])
        self.assertEqual(route_text.tokens(route, PUNCT), [
            ('glyph', 1), ('sync', 20), ('effect', 69), ('clear',), ('glyph', 2), ('wait',), ('clear',)])

    def test_choices(self):
        preview = [dict(op='text', glyph_codes=[5, 6]), dict(op='control', token=0x1058),   # 。 neither waits
                   dict(op='control', token=0x100E), dict(op='control', token=0x101B),    # nor breaks
                   dict(op='control', token=0x1015)]
        route = dict(events=[choice_event(1, preview, [dict(op='text', glyph_codes=[7])]),
                             dict(event=dict(op='choice', token=0x1054, selected_option=0,  # the name entry
                                             options=[dict(option_index=0, preview=[])]))])
        self.assertEqual(route_text.tokens(route, PUNCT), [('choice', 1, [
            (0x678, [('glyph', 5), ('glyph', 6), ('glyph', PUNCT[0x1058]), ('lf',), ('name', 0)]),
            (0x68F, [('glyph', 7)])])])

    def test_culprit_entry(self):
        branch = dict(event=dict(op='choice', token=0x1053, selected_option=1,
                                 options=[dict(option_index=k, preview=[]) for k in range(5)]))
        # The chosen option again ($1016 through $1015) is left out, as the source does.
        route = dict(events=[control(0x1016), text(7), control(0x101C), control(0x1015), text(8),
                             control(0x103B, 4), control(0x103B, 0x21), control(0x1031, 64), branch])
        self.assertEqual(route_text.tokens(route, PUNCT), [('glyph', 8), ('culprit', 1, 1), ('figure', 64, True)])
        with self.assertRaises(ValueError):
            route_text.tokens(dict(events=[control(0x103B, 4), branch]), PUNCT)

    def test_culprit_command(self):
        places = []
        program = gg_text.program([('culprit', 1, 1)], font({}), places=places)
        self.assertEqual(list(program), [gg_text.CULPRIT, 1, 1, gg_text.END])
        self.assertEqual(places, [('culprit', 0)])

    def test_hidden_answer_after_the_entry(self):
        event = choice_event(1, [], [])
        route = dict(events=[control(0x103B, 4), control(0x103B, 0x22), control(0x1031, 64),
                             event, control(0x101D), control(0x101E), control(0x101F)], branches=[])
        gg_route.mark(route, {})
        self.assertEqual(route_text.tokens(route, PUNCT), [('culprit', 2, 1), ('figure', 64, True),
                         ('answer', 1, 2), ('name', 2), ('name', 3), ('name', 4)])

    def test_default_names(self):
        rom = bytearray(0x20000)
        offset = 0xAC6D                                  # LoROM $01:AC6D
        words = [0x2DF, 0xFFFF, 0x25F, 0x1AE, 0xFFFF]
        for k, w in enumerate(words):
            rom[offset + 2 * k:offset + 2 * k + 2] = w.to_bytes(2, 'little')
        self.assertEqual(route_text.default_names(bytes(rom)), [[0x2DF], [0x25F, 0x1AE]])


class ProgramTests(unittest.TestCase):
    def test_link_across_occurrences_and_banks(self):
        # Both paths meet the same question. The second must be able to take the first's answer,
        # even though it has no child path of its own in the examples.
        def question(selected):
            return dict(choice_event(selected, [], []), node='q', event_index=0, automatic=True)
        route = dict(events=[dict(question(0), node='start'), question(0)],
                     branches=[dict(choice=dict(index=0), option=1, events=[question(1)])])
        ways = route_text.ways(route, PUNCT)
        with self.assertRaisesRegex(ValueError, 'Incomplete answer'):
            gg_route.links(route, ways[:1], PUNCT, [None])
        links = gg_route.links(route, ways, PUNCT, [None, None])
        self.assertEqual(links[1, 1], {0: (0, 2), 1: (1, 2)})
        offsets = []
        first = ways[0].tokens + [('lf',)] * gg_text.BANK
        data = gg_text.program(first, font({}), branches=[(ways[1], [], [])], links=links, offsets=offsets)
        at = offsets[1][1]
        self.assertEqual(list(data[7:14]), [gg_text.ANSWER, 2, gg_text.BRANCH, 1, 1, 0x80, at % 256 + 7])
        self.assertEqual(list(data[at:at + 7]), [gg_text.ANSWER, 2, gg_text.BRANCH, 0, 0, 0x80, 14])

    def test_flags_and_automatic_branch(self):
        data = gg_text.program([('working', 2, 1), ('working', 1, 0), ('gate', 0, 2, 2)], font({}))
        self.assertEqual(list(data), [gg_text.WORKING, 2, 2, gg_text.WORKING, 1, 0,
                                      gg_text.GATE, 2, gg_text.END])

    def test_short_codes_follow_the_glyph_ops_actually_emitted(self):
        prefix = [('glyph', 2), ('choice', 1, [(0, [('glyph', 9), ('name', 0), ('lf',)]),
                                               (1, [('glyph', 9), ('glyph', 5)])])]
        tail = [('glyph', 3)] * 2
        ways = [route_text.Way(prefix + [('glyph', 4)] + tail),
                route_text.Way(prefix + [('glyph', 9)] + tail, 0, 2, 0)]
        counts = gg_text.glyph_counts(ways, [None, (0, 3, 3)])
        self.assertEqual(counts, {9: 3, 3: 2, 2: 1, 4: 1, 5: 1})
        f = font({n: n + 3 for n in range(10)})
        f.order(counts)
        # Ties are in source code order. The font and bookmark table use the new indices too.
        self.assertEqual(f.codes[:7], [9, 3, 2, 4, 5, 0, 1])
        self.assertEqual(f.index[9], 0)
        self.assertEqual(f.data()[0] & 0x3F, f.width[9])
        self.assertEqual(gg_save.codes_table(f.codes)[:4], bytes([9, 0, 3, 0]))

    def test_glyph_encoding_in_text_and_choices(self):
        f = font({n: 10 for n in range(0x701)})
        glyphs = [('glyph', n) for n in (0, 120, 121, 0x6FF)]
        encoded = [0x87, 0xFF, 0x80, 121, 0x86, 0xFF]
        data = gg_text.program(glyphs + [('name', 1), ('sync', 2), ('para',), ('clear',)], f)
        self.assertEqual(list(data), encoded + [gg_text.NAME, 1, gg_text.SYNC, 2, gg_text.PARA, gg_text.CLEAR,
                                                gg_text.END])
        data = gg_text.program([('choice', 1, [(5, glyphs + [('lf',)]), (0x6FF, [('name', 0)])])], f)
        self.assertEqual(list(data), [gg_text.CHOICE, 2, 1, gg_text.OPTION, 0, 5, *encoded, gg_text.LF,
                                      gg_text.OPTION, 6, 0xFF, gg_text.NAME, 0, gg_text.CHOOSE, gg_text.END])
        with self.assertRaisesRegex(ValueError, '0x700'):
            gg_text.program([('glyph', 0x700)], f)

    def test_neither_form_crosses_a_bank_boundary(self):
        f = font({n: 10 for n in range(122)})
        for n, encoded in [(120, [0xFF]), (121, [0x80, 121])]:
            at = gg_text.BANK - len(encoded)
            data = gg_text.program([('glyph', 0)] * at + [('glyph', n)], f)
            self.assertEqual(data[at], gg_text.NEXT_BANK)
            self.assertEqual(list(data[gg_text.BANK:]), encoded + [gg_text.END])

    def test_only_new_text_reports_enable_short_glyphs(self):
        report = dict(names=[[1], [2]], cursors=[3, 4], ellipsis=5, glyphs=6)
        self.assertEqual(gg_rom.text_defines(report)['TEXT_SHORT_GLYPH'], 0x100)
        report['short_glyph'] = gg_text.SHORT_GLYPH
        self.assertEqual(gg_rom.text_defines(report)['TEXT_SHORT_GLYPH'], 0x87)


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
        self.assertEqual(report, dict(waits=8, added_waits=0, page_breaks=0, choices=0, choice_waits=[], choice_cut=[]))
        tokens = (line + [('para',)]) * 7 + [('glyph', 1)] * 20 + [('para',)]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]], screens=False)
        self.assertEqual(report, dict(waits=8, added_waits=0, page_breaks=1, choices=0, choice_waits=[], choice_cut=[]))
        tokens = [('glyph', 1)] * 100 + [('para',)]               # more than a screen between waits
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual(report['added_waits'], 1)
        self.assertEqual(len(shots), 2)

    def test_text_held_for_a_sound_pages_by_itself(self):
        hold, play = ('audio', gg_text.SOUND_HOLD, [88]), ('audio', 0x1041, [88])
        count = [('glyph', 1)] * 3
        tokens = (count + [hold, ('lf',)]) * 9 + count + [('wait',)]         # 10 lines: the last 2 on the next screen
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual((report['waits'], report['added_waits']), (1, 0))
        self.assertTrue(shots[0][gg_text.Y0 + gg_text.PITCH, gg_text.X0])
        self.assertFalse(shots[0][gg_text.Y0 + 2 * gg_text.PITCH:].any())
        # Another sound command holds nothing, and neither does a hold before the last glyph.
        for tokens in ((count + [play, ('lf',)]) * 9 + count + [('wait',)],
                       (count + [hold] + count + [('lf',)]) * 9 + count + [('wait',)]):
            self.assertEqual(gg_text.layout(tokens, self.font, [[1], [1]])[1]['added_waits'], 1)
        self.assertEqual(list(gg_text.program([hold, play], self.font)), [gg_text.HELD, gg_text.END])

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

    def test_roll_waits_from_its_start(self):
        tokens = [('sync', 3), ('credits',), ('sync', 10), ('bg_out', 127, True, '$0A:0001'),
                  ('bg', 1, 100, True, '$0A:0002'), ('sync', 40)]
        scene = [dict(maximum=10), dict(steps=[(0, 0)], maximum=20, load=13)]
        data = gg_text.program(tokens, self.font, scene, roll_pages=[5000])
        self.assertEqual(list(data[:6]), [gg_text.SYNC, 3, gg_text.CREDITS, gg_text.ROLL_AT, 0, 100])
        done = 100 + 13 + 20 * 1024 // 201 + 1
        self.assertEqual(list(data[-4:-1]), [gg_text.ROLL_AT, (done + 400) >> 8, (done + 400) & 0xFF])
        self.assertEqual(list(gg_text.program(tokens, self.font, scene)[:5]),
                         [gg_text.SYNC, 3, gg_text.CREDITS, gg_text.SYNC, 10])

    def test_morph_before_dim_pictures(self):
        self.assertEqual(route_text.tokens(dict(events=[control(0x103F, 23)]), PUNCT), [('morph', 23)])
        tokens = [('morph', 23), ('bg', 7, 122, True, '$06:8146'), ('wait',),
                  ('morph', gg_text.MORPH_FULL), ('bg', 8, 122, True, '$06:8146'), ('wait',)]
        scene = [dict(steps=[(3, 0)], maximum=19, load=14), dict(steps=[(5, 0)], maximum=19, load=14)]
        data = gg_text.program(tokens, self.font, scene, morphs=[12, 23], snowy={7})
        # The second step of the list; the snow's color stays on 7, which snows. (The first picture's fade
        # waits for the input before it: INPUT_DELAY.)
        self.assertEqual(data[0], gg_text.INPUT_DELAY)
        self.assertEqual(list(data[3:]), [gg_text.MORPH, 2 | 0x80, gg_text.PICTURE, 0, 3, 14, 122, 19 | 0x80,
                                      gg_text.WAIT, gg_text.PICTURE, 0, 5, 14, 122, 19 | 0x80, gg_text.WAIT,
                                      gg_text.END])
        self.assertEqual(gg_text.morph_steps([route_text.Way(tokens=tokens)]), [23])

    def test_pages_the_source_starts_lower(self):
        self.assertEqual(route_text.tokens(dict(events=[control(0x101A, 175), text(1)]), PUNCT),
                         [('top', 168), ('glyph', 1)])
        line = [('glyph', 1)] * 11
        bg = ('bg', 7, 122, True, '$06:8146')
        # Two pages on picture 7 that the source starts at y 168: 3 lines and 2. Both start where 3 fit.
        tokens = [bg, ('clear',), ('top', 168)] + line * 3 + [('wait',), ('clear',), ('top', 168)] + line * 2 + [
            ('wait',), ('clear',)] + line + [('wait',)]
        self.assertEqual(gg_text.tops(tokens, self.font, [[1], [1]]), {7: (168, gg_text.LINES - 3)})
        # A picture whose own pages are shorter starts where the longest page at the same y does.
        other = [('bg', 8, 122, True, '$06:8150'), ('clear',), ('top', 168)] + line + [('wait',)]
        self.assertEqual(gg_text.tops(tokens + other, self.font, [[1], [1]]), {7: (168, 5), 8: (168, 5)})
        lowered = gg_text.with_tops(tokens, {7: (168, 5)})
        self.assertEqual(lowered[2], ('top', 168, 5))
        shots, _ = gg_text.layout(tokens, self.font, [[1], [1]])
        top = gg_text.Y0 + gg_text.PITCH * 5
        self.assertFalse(shots[0][:top].any())
        self.assertEqual(sorted(set(np.nonzero(shots[0])[0])), [top, top + gg_text.PITCH, top + 2 * gg_text.PITCH])
        self.assertEqual(sorted(set(np.nonzero(shots[1])[0])), [top, top + gg_text.PITCH])
        self.assertEqual(sorted(set(np.nonzero(shots[2])[0])), [gg_text.Y0])     # the next page from the top
        self.assertEqual(list(gg_text.program([lowered[1], lowered[2]], self.font)), [gg_text.CLEAR, gg_text.TOP, 5,
                                                                                         gg_text.END])
        with self.assertRaises(ValueError):                              # more than a screen below
            gg_text.tops([bg, ('top', 168)] + line * 8 + [('wait',)], self.font, [[1], [1]])

    def test_cursors(self):
        line = [('glyph', 1)] * 5
        end = gg_text.X0 + 5 * 13
        tokens = line + [('para',)] + line + [('wait',), ('sync', 1), ('clear',)] + line + [('para',), ('clear',)]
        tokens += line + [('para',), ('choice', 0, [(1, [('glyph', 1)])])]
        tokens += [('glyph', 1)] * 10 + [('glyph', 0x6E0), ('para',), ('clear',)]     # 。 hangs at the edge
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        arrow, page = gg_text.CURSOR_ARROW, gg_text.CURSOR_PAGE
        self.assertEqual(report['cursors'], [
            (arrow, gg_text.X0, 1),             # the arrow: the next line's start
            (page, end, 1),                     # cleared next: the page, after the text
            (page, end, 0),                     # before the line feed
            (arrow, gg_text.LABEL_X, 1),        # a choice follows
            (arrow, gg_text.CURSOR_X, 1),       # the choice's, at its label
            (page, gg_text.X0, 1)])             # after hanging punctuation: the next line
        ink = shots[0].copy()
        gg_text.stamp(self.font, ink, *report['cursors'][0])
        self.assertTrue(ink[gg_text.Y0 + gg_text.PITCH + 1, gg_text.X0])

    def test_choices(self):
        def option(glyphs):
            return (1, [("glyph", 1)] * glyphs)
        one, three = option(5), option(25)                     # 1 and 3 lines from OPTION_X (9 a line)
        model = gg_text.Layout(self.font, [[1], [1]])
        self.assertEqual(model.lines([one, three]), 4)
        # Fits below a line of text: the cursor on the first (as the source's), in the selected color,
        # though the fixed route takes the second.
        tokens = [('glyph', 1), ('lf',), ('choice', 1, [one, three]), ('glyph', 1), ('para',)]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual((report['waits'], report['added_waits'], report['choices']), (2, 0, 1))
        self.assertEqual(report['choice_cut'], [False])
        top = gg_text.Y0 + gg_text.PITCH
        self.assertEqual(report['highlights'][0], (top, top + gg_text.GLYPH_ROWS))
        self.assertEqual(report['cursors'][0], (gg_text.CURSOR_ARROW, gg_text.CURSOR_X, 1))
        self.assertTrue(shots[0][gg_text.Y0 + gg_text.PITCH, gg_text.LABEL_X])  # the first label
        self.assertTrue(shots[1][gg_text.Y0, gg_text.X0])                       # cleared after the choice
        # 3 + 3 + 3 lines do not fit a screen: the selected one open, the others cut to a line.
        tokens = [('choice', 0, [three, three, three])]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual((report['waits'], report['added_waits'], report['choice_cut']), (1, 0, [True]))
        self.assertEqual(report['highlights'], [(gg_text.Y0, gg_text.Y0 + 2 * gg_text.PITCH + 14)])
        third = gg_text.Y0 + 4 * gg_text.PITCH                    # the cut ones: 8 glyphs and the ellipsis
        self.assertTrue(shots[0][third, gg_text.OPTION_X + 7 * 13])
        self.assertTrue(shots[0][third, gg_text.OPTION_X + 8 * 13])
        self.assertFalse(shots[0][third, gg_text.OPTION_X + 9 * 13:].any())
        self.assertFalse(shots[0][gg_text.Y0 + 5 * gg_text.PITCH:].any())
        # The cursor on the second: the first cut, the second open below it.
        layout_model = gg_text.Layout(self.font, [[1], [1]])
        layout_model.choice(tokens[0])
        ink, highlight, cursor = layout_model.choice_view(tokens[0][2], 1, layout_model.choice_bases[0])
        self.assertEqual(highlight, (gg_text.Y0 + gg_text.PITCH, gg_text.Y0 + 3 * gg_text.PITCH + 14))
        self.assertEqual(cursor, (gg_text.CURSOR_ARROW, gg_text.CURSOR_X, 1))
        # Text before that does not fit with them, without a wait between: a wait is added.
        tokens = [('glyph', 1)] * 60 + [('choice', 0, [three, three])]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual((report['waits'], report['added_waits']), (2, 1))
        self.assertEqual(report['highlights'][1][0], gg_text.Y0)
        # After a wait the screen is cleared there instead (the page cursor), and cut ones count as cut.
        tokens = [('glyph', 1)] * 60 + [('para',), ('choice', 0, [three, three, three])]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual((report['waits'], report['added_waits'], report['cursors'][0][0]), (2, 0, gg_text.CURSOR_PAGE))
        tokens = [('glyph', 1)] * 12 + [('para',), ('choice', 0, [three, three, three])]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual(report['cursors'][0][0], gg_text.CURSOR_ARROW)  # 2 lines of text and 5 of the choice
        # A choice that does not fit even cut is an error.
        with self.assertRaises(ValueError):
            gg_text.layout([('choice', 0, [option(45)] * 5)], self.font, [[1], [1]])

    def test_effects(self):
        tokens = [('effect', 0x11), ('effect', 0x01), ('effect', 0x22), ('effect', 0x30), ('effect', 0x00), ('wait',)]
        data = gg_text.program(tokens, self.font)
        self.assertEqual(list(data[:6]), [gg_text.FLASH, gg_text.GRAY, gg_text.DARKEN, 46, gg_text.STILL, gg_text.WAIT])
        tokens = [('effect', 0x08), ('effect', 0x30), ('wait',)]
        data = gg_text.program(tokens, self.font, [dict(steps=[]), dict(steps=[(300, 0)])])
        self.assertEqual(list(data[:8]), [gg_text.SNOW, 0x08, 0xFF, 0xFF, gg_text.CURTAINS, 1, 300 - 256, gg_text.WAIT])
        # The forest snows get the wind counter at their start, in order; any after them go on.
        tokens = [('effect', 0x09), ('effect', 0x00), ('effect', 0x09), ('effect', 0x00), ('effect', 0x09), ('wait',)]
        data = gg_text.program(tokens, self.font, [dict(steps=[])] * 5, forest_starts=[1888, 6270])
        self.assertEqual(list(data[:13]), [gg_text.SNOW, 9, 0x07, 0x60, gg_text.STILL, gg_text.SNOW, 9, 0x18, 0x7E,
                                           gg_text.STILL, gg_text.SNOW, 9, 0xFF])
        # The blades: $1E closes now, $14 opens the next picture.
        data = gg_text.program([('effect', 0x1E), ('effect', 0x14), ('wait',)], self.font)
        self.assertEqual(list(data[:5]), [gg_text.BLADES, 0, gg_text.BLADES, 1, gg_text.WAIT])


if __name__ == '__main__':
    unittest.main()
