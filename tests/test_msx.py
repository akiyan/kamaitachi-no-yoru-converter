"""MSX target, stage M0: SCREEN5 packing, glyph cells and the ASCII16 ROM layout (synthetic data)."""
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx')]
import font_source  # noqa: E402
import msx_noise  # noqa: E402
import msx_picture  # noqa: E402
import msx_music  # noqa: E402
import msx_runs  # noqa: E402
import msx_rom  # noqa: E402
import msx_figures  # noqa: E402
import msx_snow  # noqa: E402
import msx_particles  # noqa: E402
import msx_blades  # noqa: E402
import msx_wave  # noqa: E402
import msx_save  # noqa: E402
import msx_scene  # noqa: E402
import msx_sfx  # noqa: E402
import ay_model  # noqa: E402
import loudness  # noqa: E402
import msx_video  # noqa: E402
import msx_profile  # noqa: E402
import msx_credits  # noqa: E402
import msx_shutter  # noqa: E402
import route_text  # noqa: E402
import zlib  # noqa: E402
import msx_text  # noqa: E402
import gg_text  # noqa: E402  (msx_figures puts converter/gg on the path)


class PictureTest(unittest.TestCase):
    def test_pack_puts_the_left_pixel_high(self):
        rows = [[1, 2, 15, 0]]
        self.assertEqual(msx_picture.pack(rows, width=4), bytes([0x12, 0xF0]))

    def test_pack_rejects_bad_rows(self):
        with self.assertRaises(ValueError):
            msx_picture.pack([[1, 2, 3]], width=3)
        with self.assertRaises(ValueError):
            msx_picture.pack([[16, 0]], width=2)

    def test_levels(self):
        self.assertEqual([msx_picture.level(v) for v in (0, 36, 37, 128, 255)], [0, 1, 1, 4, 7])

    def test_convert_crops_and_keeps_the_text_entries(self):
        from PIL import Image
        image = Image.new('RGB', (256, 224), (255, 0, 0))
        for y in range(msx_picture.CROP_TOP):
            for x in range(256):
                image.putpixel((x, y), (0, 0, 255))      # cut away
        bitmap, colors = msx_picture.convert(image)
        self.assertEqual(len(bitmap), 128 * 212)
        self.assertEqual(len(colors), 16)
        index = bitmap[0] >> 4
        self.assertLess(index, msx_picture.PICTURE_COLORS)
        self.assertEqual(colors[index], (7, 0, 0))
        self.assertEqual(colors[msx_picture.TEXT_INK], (7, 7, 7))
        self.assertEqual(len(msx_picture.palette_bytes(colors)), 48)

    def test_convert_needs_the_source_size(self):
        from PIL import Image
        with self.assertRaises(ValueError):
            msx_picture.convert(Image.new('RGB', (256, 212)))


def glyph(width, column=0):
    """A synthetic glyph: one ink pixel at the top-left of its 14-row box (rows 2-15)."""
    rows = [0] * 16
    rows[2] = 0x8000 >> column
    return (width, rows)


class TextTest(unittest.TestCase):
    GLYPHS = {1: glyph(10), 2: glyph(10), msx_text.CURSOR_ARROW: glyph(8), msx_text.CURSOR_PAGE: glyph(8),
              0x6E0: glyph(10), 0x6ED: glyph(10), 0x41: glyph(10)}
    NAMES = [[1, 2], [2]]

    def font(self, tokens):
        return msx_text.Font(self.GLYPHS, msx_text.used_codes(tokens, self.NAMES))

    def layout(self, tokens):
        layout = msx_text.Layout(self.font(tokens), self.NAMES)
        return layout, layout.run(tokens)

    def test_font_records(self):
        font = self.font([('glyph', 0x6E0)])
        data = font.data()
        self.assertEqual(len(data), msx_text.RECORD * len(font.codes))
        k = font.index[0x6E0]
        self.assertEqual(data[k * msx_text.RECORD], 10 | 0 << 6)           # closing class
        record = data[k * msx_text.RECORD:(k + 1) * msx_text.RECORD]
        self.assertEqual(record[2:2 + 2 * msx_text.CODES_PARITY], msx_text.glyph_codes(font.rows[0x6E0]))

    def test_glyph_codes_give_the_masks(self):
        rows = [0] * 14
        rows[0], rows[5] = 0x8000, 0x0FF0
        codes, masks = msx_text.glyph_codes(rows), msx_text.glyph_masks(rows)
        table = {}
        for code in range(16):
            i1, i0, s1, s0 = code >> 3 & 1, code >> 2 & 1, code >> 1 & 1, code & 1
            table[code] = (0xFF & ~((0xF0 if i1 or s1 else 0) | (0x0F if i0 or s0 else 0)),
                           (0xF0 if i1 else 0) | (0x0F if i0 else 0), (0xE0 if s1 else 0) | (0x0E if s0 else 0))
        for parity in (0, 1):
            c = codes[parity * msx_text.CODES_PARITY:(parity + 1) * msx_text.CODES_PARITY]
            m = masks[parity * msx_text.MASK_PARITY:(parity + 1) * msx_text.MASK_PARITY]
            self.assertEqual(c[:2], m[:2])                                 # the rows drawn
            for y in range(msx_text.GLYPH_H):
                row = c[2 + 4 * y:6 + 4 * y]
                for j in range(9):
                    code = 0 if j == 8 else (row[j // 2] >> (0 if j % 2 else 4)) & 15
                    self.assertEqual(table[code], tuple(m[2 + 27 * y + 3 * j:5 + 27 * y + 3 * j]))

    def test_font_rejects_glyphs_outside_the_box(self):
        with self.assertRaises(ValueError):
            msx_text.Font({1: (8, [0x8000] + [0] * 15)}, {1})
        with self.assertRaises(ValueError):
            msx_text.Font({1: (8, [0, 0, 1] + [0] * 13)}, {1})

    def test_program_ops(self):
        tokens = [('glyph', 1), ('name', 0), ('lf',), ('para',), ('top', 168), ('sync', 300), ('delay', 2),
                  ('wait',), ('clear',), ('bg', 3, 0, 0, '$00:0000')]
        font = self.font(tokens)
        code = msx_text.program(tokens, font)
        i = font.index[1]
        self.assertEqual(code, bytes([msx_text.GLYPH | i >> 8, i & 0xFF, msx_text.NAME, 0, msx_text.LF,
                                      msx_text.WAIT, msx_text.WAIT_LINE, msx_text.TOP, 168, msx_text.SYNC, 255,
                                      msx_text.DELAY, 2, msx_text.WAIT, msx_text.WAIT_PAGE, msx_text.CLEAR,
                                      msx_text.END]))

    def test_program_branches_leave_a_choice_and_rejoin_the_route(self):
        import route_text
        choice = ('choice', 0, [(1, [('glyph', 2)]), (1, [('glyph', 0x41)]), (1, [('glyph', 2)])])
        route = [('glyph', 1), choice, ('glyph', 2), ('clear',), ('glyph', 0x41)]
        # a way that leaves at alternative 1 and rejoins the route at its clear; one with an ending at 2
        back = route_text.Way(route[:2] + [('glyph', 0x41), ('para',)] + route[3:], 0, 2, 1, 0, 4, 3)
        ending = route_text.Way(route[:2] + [('glyph', 1)], 0, 2, 2, 1)
        font = self.font(route)
        g = [bytes([msx_text.GLYPH | font.index[c] >> 8, font.index[c] & 0xFF]) for c in (1, 2, 0x41)]
        places = {}
        code = msx_text.program(route, font, branches=[dict(way=back), dict(way=ending)], places=places)
        head = (g[0] + bytes([msx_text.CHOICE, 3, 0 | 0b110 << msx_text.SELECTED_BITS])
                + b''.join(bytes([msx_text.OPTION, font.index[1] >> 8, font.index[1] & 0xFF]) + g[k] for k in (1, 2, 1))
                + bytes([msx_text.CHOOSE]))
        self.assertEqual(code[:len(head)], head)
        at = len(head)
        own = at + 10                       # the route's own code after the two BRANCHes
        clear = own + 2                     # the route's clear
        end = clear + 1 + 2 + 1             # after CLEAR, a glyph and END
        self.assertEqual(places, {1: end, 2: end + 2 + 2 + 4})
        self.assertEqual(code[at:own], bytes([msx_text.BRANCH, 1, 0, end & 0xFF, 0x80 | end >> 8,
                                              msx_text.BRANCH, 2, 0, places[2] & 0xFF, 0x80 | places[2] >> 8]))
        self.assertEqual(code[own:end], g[1] + bytes([msx_text.CLEAR]) + g[2] + bytes([msx_text.END]))
        self.assertEqual(code[end:places[2]], g[2] + bytes([msx_text.WAIT, msx_text.WAIT_LINE | msx_text.WAIT_PAGE,
                                                            msx_text.JUMP, 0, clear & 0xFF, 0x80 | clear >> 8]))
        self.assertEqual(code[places[2]:], g[0] + bytes([msx_text.END]))

    def test_automatic_decisions_and_shared_tails_can_jump_forward(self):
        import route_text
        route = [('working', 2, 1), ('gate', 1, 2, 2), ('bg_out',), ('culprit', 0, 1), ('answer', 1, 5)]
        other = route_text.Way(route[:2] + [('working', 2, 0), ('clear',)], 0, 2, 0, 0)
        tail = route_text.Way(route + [('answer', 0, 2), ('clear',)], 0, 5, 4, 1)
        offsets = []
        code = msx_text.program(route, msx_text.Font({}, set()), branches=[dict(way=other), dict(way=tail)],
                                links={(0, 1): {0: (1, 2), 1: (0, 2)}, (0, 4): {4: (2, 5)}},
                                shares=[None, (2, 6, 3), None], offsets=offsets)
        self.assertEqual(code, bytes([msx_text.WORKING, 2, 2, msx_text.GATE, 2,
                                      msx_text.BRANCH, 0, 0, offsets[1][2], 0x80,
                                      msx_text.CULPRIT, 0, 1, msx_text.ANSWER, 5,
                                      msx_text.BRANCH, 4, 0, offsets[2][5], 0x80, msx_text.END,
                                      msx_text.WORKING, 2, 0, msx_text.JUMP, 0, offsets[2][6], 0x80,
                                      msx_text.ANSWER, 2, msx_text.CLEAR, msx_text.END]))

    def test_program_takes_a_branchs_commands_from_its_start(self):
        import route_text
        choice = ('choice', 0, [(1, []), (1, [])])
        route = [('bg', 5, 111, False, '$00:0000'), ('audio', 0x1041, [3]), choice, ('glyph', 1)]
        way = route_text.Way(route[:3] + [('figure', 9, True), ('audio', 0x1041, [4])], 0, 3, 1, 0)
        code = msx_text.program(route, self.font(route), {5: 3}, music=[('play', 1, 0)],
                                figures=[dict(steps=[(msx_text.NO_MASK, 0)], state=0)],
                                branches=[dict(way=way, music=[('play', 1, 0), ('play', 2, 0)],
                                               figures=[dict(steps=[(msx_text.NO_MASK, 0)], state=0),
                                                        dict(steps=[(7, 0)], state=1)])])
        self.assertEqual(code[-8:], bytes([msx_text.SHOW, 7, 0, msx_text.MUSIC, 2, 0, 0, msx_text.END]))

    def test_program_keeps_instructions_in_a_bank(self):
        tokens = [('glyph', 1)] * (msx_text.BANK // 2 + 3)
        code = msx_text.program(tokens, self.font(tokens))
        self.assertEqual(code[msx_text.BANK - 2], msx_text.NEXT_BANK)
        self.assertEqual(code[msx_text.BANK] & msx_text.GLYPH, msx_text.GLYPH)

    def test_wait_flags(self):
        tokens = [('para',), ('choice', 0, [])]
        self.assertEqual(msx_text.wait_flags(tokens, 0), msx_text.WAIT_LINE | msx_text.WAIT_CHOICE)
        tokens = [('wait',), ('audio', 1, ()), ('clear',)]
        self.assertEqual(msx_text.wait_flags(tokens, 0), msx_text.WAIT_PAGE)

    def test_layout_wraps_at_the_right_edge(self):
        # 12 pixels a glyph from 13: the right side reaches 227 at the 18th (13 + 17 * 12 + 10 = 227)
        layout, shots = self.layout([('glyph', 1)] * 19 + [('wait',)])
        self.assertEqual(len(shots), 1)
        code, x, y = shots[0][1]
        # the 18th starts the right-edge state, the 19th (ending at 13 + 18 * 12 + 10 = 239) still fits
        self.assertEqual((x, y), (13 + 19 * 12, 13))
        layout, shots = self.layout([('glyph', 1)] * 20 + [('wait',)])
        self.assertEqual(shots[0][1][1:], (13 + 12, 13 + 23))      # the 20th would end at 251

    def test_closing_glyph_hangs(self):
        tokens = [('glyph', 1)] * 18 + [('glyph', 0x6E0), ('glyph', 1), ('wait',)]
        layout, shots = self.layout(tokens)
        self.assertEqual(shots[0][1][1:], (13 + 12, 13 + 23))

    def test_page_cursor_after_the_last_glyph(self):
        layout, shots = self.layout([('glyph', 1), ('para',), ('clear',)])
        code, x, y = shots[0][1]
        self.assertEqual((code, x, y), (msx_text.CURSOR_PAGE, 13 + 12, 13))

    def test_glyph_masks_for_even_and_odd_x(self):
        rows = [0] * 14
        rows[0] = 0x8000                                    # one ink pixel at (0, 0)
        masks = msx_text.glyph_masks(rows)
        self.assertEqual(len(masks), msx_text.MASK_RECORD)
        even, odd = masks[:msx_text.MASK_PARITY], masks[msx_text.MASK_PARITY:]
        self.assertEqual(even[:2], bytes([0b11, 0]))        # rows 0 and 1 drawn
        # even x: byte 0 has the ink (high nibble) and the shadow (low)
        self.assertEqual(even[2:5], bytes([0x00, 0xF0, 0x0E]))
        self.assertEqual(even[5:8], bytes([0xFF, 0, 0]))
        # row 1: the shadow under the ink and right-down of it
        row1 = 2 + msx_text.MASK_ROW
        self.assertEqual(even[row1:row1 + 3], bytes([0x00, 0, 0xEE]))
        # odd x: the ink in byte 0's low nibble, the shadow in byte 1's high
        self.assertEqual(odd[2:8], bytes([0xF0, 0x0F, 0x00, 0x0F, 0x00, 0xE0]))

    def test_stamp_draws_ink_and_shadow(self):
        screen = {}
        font = self.font([('glyph', 1)])
        msx_text.stamp(screen, font, 1, 20, 13)
        y = 13 - msx_picture.CROP_TOP
        self.assertEqual(screen, {(20, y): 15, (21, y): 14, (20, y + 1): 14, (21, y + 1): 14})

    def test_choice_waits_with_the_cursor_on_the_first_alternative(self):
        options = [(0x41, [('glyph', 1)]), (0x41, [('glyph', 2)])]
        layout, shots = self.layout([('choice', 1, options)])
        shot, cursor = shots[0]
        self.assertEqual(cursor, (msx_text.CURSOR_ARROW, msx_text.CURSOR_X, 13))   # the source's cursor starts there
        y = 13 - msx_picture.CROP_TOP
        self.assertEqual(shot[(msx_text.LABEL_X, y)], msx_text.TEXT_SELECTED)
        self.assertEqual(shot[(msx_text.OPTION_X, y)], msx_text.TEXT_SELECTED)
        self.assertEqual(shot[(msx_text.LABEL_X, y + 23)], 15)
        # pressed on the fixed route's: that one in pink, the first white again
        shot, cursor = layout.chosen[0]
        self.assertEqual(cursor, (msx_text.CURSOR_ARROW, msx_text.CURSOR_X, 13 + 23))
        self.assertEqual(shot[(msx_text.LABEL_X, y + 23)], msx_text.TEXT_SELECTED)
        self.assertEqual(shot[(msx_text.OPTION_X, y + 23)], msx_text.TEXT_SELECTED)
        self.assertEqual(shot[(msx_text.LABEL_X, y)], 15)
        self.assertEqual(len(shots), 1)
        bare = layout.chosen_bare[0]
        self.assertNotIn((msx_text.CURSOR_X, y + 23), bare)
        self.assertEqual(bare[(msx_text.LABEL_X, y + 23)], msx_text.TEXT_SELECTED)


class NoiseAndFitTest(unittest.TestCase):
    """$1D's texture (msx_noise) and the pictures' fit on the Mega Drive's quantizer (msx_picture, 2026-12-13)."""

    def test_walk_draws_trails_in_turning_colours(self):
        bitmap = msx_noise.walk(steps=40)
        self.assertEqual(bitmap.shape, (128, 128))
        self.assertEqual(set(np.unique(bitmap)) - {1}, set(range(2, 16)))      # 40 steps: every trail colour
        self.assertTrue(((bitmap > 1) == (bitmap.T > 1)).all())               # plotted on both sides of the diagonal
        self.assertTrue((msx_noise.walk(steps=40) == bitmap).all())          # seeded: the same every build

    def test_trail_entries_follow_the_ramp(self):
        places = [msx_noise.place(c) for c in range(2, 16)]
        self.assertEqual(places[0], msx_noise.FIRST)
        self.assertEqual(places[-1], msx_noise.FIRST + msx_noise.SLOTS - 1)
        self.assertEqual(places, sorted(places))
        offsets = msx_noise.offsets()
        self.assertEqual((offsets[0], offsets[-1], len(offsets)), (0, 13, msx_noise.SLOTS))
        self.assertLessEqual(msx_picture.PICTURE_COLORS - 1, msx_noise.FIRST + msx_noise.SLOTS - 1)

    def test_figures_on_the_noise_are_black(self):
        base = np.full((4, 4), 3, dtype=np.uint8)
        covered = np.zeros((4, 4), bool)
        covered[1, 2] = True
        out = msx_noise.with_figures(base, covered)
        self.assertEqual(out[1, 2], msx_picture.TEXT_SHADOW)
        self.assertEqual(int((out == 3).sum()), 15)

    def test_fit_keeps_entries_apart_and_dithers_between_them(self):
        from PIL import Image
        ramp = np.zeros((224, 256, 3), np.uint8)
        ramp[..., 0] = np.linspace(0, 255, 256)[None, :].astype(np.uint8)    # a red ramp
        ramp[..., 2] = 40
        indices, colors = msx_picture.fit(Image.fromarray(ramp), 4)
        self.assertEqual(len(set(colors)), 4)                                 # no two entries the same
        self.assertEqual(indices.shape, (212, 256))
        column = indices[:, 100]
        self.assertGreater(len(set(column.tolist())), 1)                      # between two entries: dithered
        shown = msx_picture.shown(np.array(colors))[indices].astype(float)
        light = (shown / 255) ** 2.2
        source = (ramp[6:218].astype(float) / 255) ** 2.2
        # the mean light over blocks follows the source's: at most half the error of a median cut's steps
        mean = lambda a: a.reshape(212 // 4, 4, 32, 8, 3).mean((1, 3))
        cut = Image.fromarray(ramp[6:218]).quantize(colors=4, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        levels = np.vectorize(msx_picture.level)(np.asarray(cut.convert('RGB')))   # the old fit's 3-bit entries
        flat = (msx_picture.shown(levels).astype(float) / 255) ** 2.2
        self.assertLess(np.abs(mean(light) - mean(source))[..., 0].mean(),
                        np.abs(mean(flat) - mean(source))[..., 0].mean() / 2)


class SceneTest(unittest.TestCase):
    def test_levels_round_trip_through_the_runtime_table(self):
        table = msx_scene.five_to_three()
        self.assertEqual(len(table), 32)
        for level in range(8):
            self.assertEqual(table[msx_scene.level5(level)], level)

    def test_record_layout(self):
        colors = [(7, 0, 0)] + [(0, 0, 0)] * 15
        data = msx_scene.record(bytes([0x12]) * (128 * 212), colors)
        self.assertEqual(len(data), msx_scene.RECORD)
        self.assertEqual(data[msx_scene.HEADER:], bytes([0x12]) * (128 * 212))
        self.assertEqual(msx_scene.HEADER, 98)              # scene.c's PICTURE_HEADER
        at = msx_scene.LEVELS_AT
        self.assertEqual(data[at:at + 3], bytes([31, 0, 0]))
        self.assertEqual(data[at + 39], 31)
        dark = msx_scene.record(bytes(128 * 212), [(1, 1, 1)] * 16, maximum=24)
        self.assertEqual(dark[at + 39], 24)                 # the source palette's largest: the fades' length
        self.assertEqual(dark[msx_scene.FITTED_AT], 4)      # the picture's own largest (3-bit 1)

    def test_pictures_go_into_the_rom_as_codes(self):
        rng = np.random.default_rng(1)
        flat = bytes(128 * 212)
        noisy = bytes(rng.integers(0, 256, 128 * 212, dtype=np.uint8))
        mixed = bytes(rng.integers(0, 3, 128 * 212, dtype=np.uint8) // 2 * 0x11)   # runs and short bits
        records = [msx_scene.record(bitmap, [(1, 2, 3)] * 16) for bitmap in (flat, noisy, mixed, noisy)]
        data = msx_scene.stream(records)
        bank = msx_scene.BANK
        starts = []
        for k, record in enumerate(records):
            entry = data[k * msx_scene.INDEX_ENTRY:(k + 1) * msx_scene.INDEX_ENTRY]
            at = int.from_bytes(entry[:2], 'little') * bank + int.from_bytes(entry[2:], 'little') - 0x8000
            starts.append(at)
            self.assertEqual(data[at:at + msx_scene.HEADER], record[:msx_scene.HEADER])
            self.assertLessEqual(at % bank + msx_scene.HEADER, bank)          # the header within one bank
            self.assertEqual(msx_scene.unpack(data, at + msx_scene.HEADER), record[msx_scene.HEADER:])
        self.assertEqual(starts[0], 4 * msx_scene.INDEX_ENTRY)
        self.assertLess(starts[1] - starts[0], msx_scene.HEADER + 450)      # 212 fills of 128 bytes and the END
        self.assertGreater(starts[3], bank)                                  # the second noisy one after a bank's end
        # every code within its bank: a literal across a bank's end goes on after NEXT_BANK
        codes = msx_runs.runs(bytes(range(256)) * 3 + bytes(200))
        self.assertEqual([c[0] for c in codes], [127] * 6 + [0xFD, 0x80 + 72 - 3])
        self.assertEqual(sum(len(c) - 1 if c[0] < 0x80 else c[0] - 0x80 + 3 for c in codes), 968)

    def test_pictures_in_order_of_first_use(self):
        tokens = [('bg', 5, 122, True), ('bg', 2, 122, True), ('bg', 5, 122, True)]
        self.assertEqual(msx_scene.pictures(tokens), [5, 2])

    def test_program_picture_ops(self):
        tokens = [('bg_out', 122, True, '$00:0000'), ('bg', 5, 111, False, '$00:0000')]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {5: 3})
        self.assertEqual(code, bytes([msx_text.FADE_OUT, 122 | msx_text.FADE_SYNC, msx_text.PICTURE, 3, 111,
                                      0xFF, 0xFF, msx_text.END]))
        self.assertEqual(msx_text.program(tokens, msx_text.Font({}, set())), bytes([msx_text.END]))

    def test_program_figure_ops(self):
        # the bg loads with change 2 then, after 4 frames, makes change 3; a figure command makes change 7;
        # an effect that changes nothing emits nothing
        tokens = [('bg', 5, 111, False, '$00:0000'), ('figure', 9, False), ('effect', 0x37)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {5: 3},
                                figures=[dict(steps=[(2, 4), (3, 0)], state=1), dict(steps=[(7, 0)], state=0),
                                         dict(steps=[(msx_text.NO_MASK, 0)], state=0)])
        self.assertEqual(code, bytes([msx_text.PICTURE, 3, 111, 2, 0, msx_text.WAIT_FRAMES, 0, 4,
                                      msx_text.SHOW, 3, 0, msx_text.SHOW, 7, 0, msx_text.END]))
        # a pair command's change goes as a blind, its first step after the given frames
        code = msx_text.program([('figure', 9, True)], msx_text.Font({}, set()), {5: 3},
                                figures=[dict(steps=[(0x102, 0, 17)], state=0)])
        self.assertEqual(code, bytes([msx_text.SHOW_BLIND, 2, 1, 17, msx_text.END]))

    def test_a_figure_changed_at_once_joins_the_blind_after_it(self):
        indexed = [(10, ('figure', 5, False)), (11, ('figure', 6, False)), (12, ('figure', 7, True)),
                   (14, ('figure', 8, True)), (15, ('figure', 9, True))]
        steps = [dict(steps=[(3, 0)]), dict(steps=[(4, 0)]), dict(steps=[(5, 0)]), dict(steps=[(6, 0)]), dict(steps=[])]
        blind = {11: 2, 14: 9, 15: 9}
        # 5 goes with 6's blind; 7 has another token before the next blind; 8 is a blind itself; the blind after
        # it shows nothing
        self.assertEqual([msx_figures.joins_blind(indexed, steps, blind, k) for k in range(5)],
                         [True, False, False, False, False])
        # an animation's cels (frames between them) stay their own
        steps[0] = dict(steps=[(3, 4), (7, 0)])
        self.assertFalse(msx_figures.joins_blind(indexed, steps, blind, 0))

    def test_states_drawn_whole(self):
        import gg_scene
        plain = (5, ((9, 0), (gg_scene.LENS, 1)), None)
        self.assertFalse(msx_figures.drawn(plain))
        self.assertEqual(msx_figures.figures_of(plain), [(9, 0)])
        # The end mark gets text white on top, not a colour matched to this picture.
        ending = (5, ((9, 0), (gg_scene.END_GLYPH, 0)), None)
        self.assertFalse(msx_figures.drawn(ending))
        self.assertEqual(msx_figures.figures_of(ending), [(9, 0)])
        for mark in ((gg_scene.TINT | 9, (0x1234, 0x7FFF)), (gg_scene.COLLAPSE, 8)):
            state = (5, ((9, 0), mark), None)
            self.assertTrue(msx_figures.drawn(state))
            self.assertEqual(msx_figures.figures_of(state), [(9, 0)])

    def test_program_loads_an_effects_picture(self):
        # the red noise ($1D) and the blood ($0E): a picture of their own, loaded with its first state, the
        # others after their frames
        tokens = [('effect', 0x0E)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {0x10E: 4},
                                figures=[dict(picture=0x10E, steps=[(2, 9), (3, 9)], state=1)])
        self.assertEqual(code, bytes([msx_text.PICTURE, 4, msx_text.EFFECT_PICTURE_SPEED | msx_text.FADE_SYNC, 2, 0,
                                      msx_text.WAIT_FRAMES, 0, 9, msx_text.SHOW, 3, 0, msx_text.WAIT_FRAMES, 0, 9,
                                      msx_text.END]))
        # the red noise: loaded the same way; the runtime knows its record and brightens it as the source does
        # from the input (scene.c, NOISE_RECORD)
        code = msx_text.program([('effect', 0x1D)], msx_text.Font({}, set()), {0x11D: 6},
                                figures=[dict(picture=0x11D, steps=[(2, 0)], state=1)])
        self.assertEqual(code, bytes([msx_text.PICTURE, 6, msx_text.EFFECT_PICTURE_SPEED | msx_text.FADE_SYNC, 2, 0,
                                      msx_text.END]))
        self.assertEqual(msx_scene.pictures([('bg', 5, 0, 0), ('effect', 0x1D), ('effect', 0x0E), ('effect', 0x1D)]),
                         [5, 0x11D, 0x10E])

    def test_program_palette_effects(self):
        tokens = [('bg', 5, 111, False, '$00:0000'), ('effect', 0x01), ('effect', 0x11), ('effect', 0x22),
                  ('effect', 0x45), ('effect', 0x37)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {5: 3})
        self.assertEqual(code, bytes([msx_text.PICTURE, 3, 111, 0xFF, 0xFF, msx_text.GRAY, msx_text.FLASH,
                                      msx_text.DARKEN, 42, 0, 0, msx_text.DARKEN, 112, 0, 0, msx_text.END]))
        code = msx_text.program(tokens, msx_text.Font({}, set()), {5: 3}, delays={3: 18, 4: 366})
        self.assertIn(bytes([msx_text.DARKEN, 42, 0, 18, msx_text.DARKEN, 112, 1, 110]), code)

    @patch.object(msx_text, 'TIMING')
    def test_script_starts_before_the_first_pictures_fade_by_its_loading(self, timing):
        # Use synthetic load times independent of revisions to the measured timing table.
        timing.read_text.return_value = '{"commands": {}, "backgrounds": {"1": 88}}'
        tokens = [('clear',), ('audio', 1, [2]), ('bg', 1, 111, False, '$05:FE80'), ('sync', 10)]
        self.assertEqual(msx_text.script_start(tokens, {2: 325}), 325 - 88)
        timing.read_text.return_value = '{"commands": {"$05:FE80": 13}, "backgrounds": {"1": 88}}'
        self.assertEqual(msx_text.script_start(tokens, {2: 325}), 325 - 13)
        with self.assertRaises(ValueError):
            msx_text.script_start(tokens, {})

    def test_program_holds_fades_to_the_source_from_the_input(self):
        # the source's first steps from the last input (gg_text.input_delays, by the command's cursor and
        # its run) go before the PICTURE and the FADE_OUT they belong to
        tokens = [('bg_out', 100, True, '$0A:B632'), ('bg', 5, 100, True, '$0A:B634'), ('sync', 40),
                  ('bg', 5, 123, False, '$0A:B634')]
        delays = gg_text.input_delays(tokens, {'$0A:B632': 1163, '$0A:B634': 1313, '$0A:B634#2': 7})
        self.assertEqual(delays, {0: 1163, 1: 1313, 3: 7})
        code = msx_text.program(tokens, msx_text.Font({}, set()), {5: 3}, fade_delays=delays)
        self.assertEqual(code, bytes([msx_text.INPUT_DELAY, 4, 139, msx_text.FADE_OUT, 100 | msx_text.FADE_SYNC,
                                      msx_text.INPUT_DELAY, 5, 33, msx_text.PICTURE, 3, 100 | msx_text.FADE_SYNC,
                                      0xFF, 0xFF, msx_text.SYNC, 40,
                                      msx_text.INPUT_DELAY, 0, 7, msx_text.PICTURE, 3, 123, 0xFF, 0xFF,
                                      msx_text.END]))
        with self.assertRaises(ValueError):
            msx_text.program(tokens, msx_text.Font({}, set()), {5: 3}, fade_delays={0: 0xFFFF})

    def test_curtain_fit_swaps_each_sides_colours_with_its_cel(self):
        from PIL import Image
        level = lambda *c: tuple(int(v) for v in msx_figures.eight_bit(c))      # exact 3-bit colours
        room, wall, window = level(5, 4, 3), level(6, 6, 5), level(1, 1, 1)
        fabric = (level(4, 3, 1), level(3, 2, 1))               # cel 1, cel 2
        images = []
        for a in range(3):                                      # left cel: blank, 1, 2
            for b in range(3):                                  # right cel
                rgb = np.zeros((224, 256, 3), dtype=np.uint8)
                rgb[:] = room
                rgb[:, 20:60] = window
                rgb[:, 150:190] = wall
                if a:
                    rgb[30:120, 20:40 if a == 1 else 30:60] = fabric[a - 1]
                if b:
                    rgb[30:120, 150:170 if b == 1 else 160:190] = fabric[b - 1]
                images.append(Image.fromarray(rgb))
        indices, colours, sides = msx_figures.curtain_fit(images, (4, 3, 3))
        self.assertEqual([first for first, _ in sides], [4, 7])
        self.assertEqual(len(colours), 10)
        for a in (1, 2):
            for b in (1, 2):
                palette = [list(c) for c in colours]
                for (first, cels), cel in zip(sides, (a, b)):
                    palette[first:first + len(cels[cel - 1])] = cels[cel - 1]
                shown = msx_figures.eight_bit(np.array(palette))[indices]
                want = np.asarray(images[3 * a + b])[msx_picture.CROP_TOP:msx_picture.CROP_TOP + 212]
                self.assertTrue(np.array_equal(shown, want.astype(np.int64)), (a, b))
        # the room's pixels keep one entry whatever the cels
        self.assertTrue((indices[:, 100:140] < 4).all())

    def test_shutter_rings_cover_the_circle_between_their_radii(self):
        def covered(ring):
            out = np.zeros((msx_picture.HEIGHT, msx_picture.WIDTH), dtype=int)
            for x, y, w, h in msx_shutter.rects(*ring):
                self.assertEqual((x % 2, w % 2), (0, 0))
                out[y:y + h, x:x + w] += 1
            return out
        rings = {r: covered(r) for r in msx_shutter.RINGS}
        self.assertTrue(all(m.max() == 1 for m in rings.values()))      # no pixel twice in a ring
        # the closing rings and the disc left (radius 56) are the whole screen, once
        disc = covered((0, 56))
        self.assertTrue(((rings[(104, None)] + rings[(80, 104)] + rings[(56, 80)] + disc) == 1).all())
        # the opening rings put back the ring 32-56 filled and the rest to 112 (then the page kept shows)
        opened = sum(rings[r] for r in msx_shutter.RINGS[4:])
        self.assertTrue(((opened + covered((0, 32)) + covered((112, None))) == 1).all())
        # by pairs of rows
        self.assertTrue(all(y % 2 == 0 and h % 2 == 0
                            for r in msx_shutter.RINGS for _, y, _, h in msx_shutter.rects(*r)))
        data = msx_shutter.build()
        parts = len(msx_shutter.RINGS) + msx_shutter.CLOSING
        self.assertEqual(int.from_bytes(data[:2], 'little'), 2 * parts)
        # a closing ring's commands: HMMV of its rectangles, 10 bytes each (but DY's high byte, the page)
        at = int.from_bytes(data[2:4], 'little')
        x, y, w, h = msx_shutter.rects(*msx_shutter.RINGS[1])[0]
        self.assertEqual(data[at + 1:at + 11], bytes([x, 0, y, w & 0xFF, w >> 8, h, 0, 0xDD, 0, 0xC0]))

    def test_snow(self):
        data = msx_snow.build()
        d = msx_snow.defines()
        self.assertEqual(len(data), d['SNOW_TABLE_AT'] + 2 * (d['SNOW_ENTRIES'] + 1))
        self.assertLessEqual(len(data), 0x4000)
        sprites = [data[d['SNOW_INIT'] + 4 * k:d['SNOW_INIT'] + 4 * k + 4] for k in range(msx_snow.SPRITES)]
        near = [s[1] for s in sprites if not s[2] & 0x80]
        far = [s[1] for s in sprites if s[2] & 0x80]
        self.assertEqual(len(near), 16)
        # each half moves as one, at most 3 of its 32x32 sprites on a line: the two at most 6, whatever the winds
        for half in (near, far):
            self.assertLessEqual(max(sum(1 for y in half if (line - y) % 256 < 32) for line in range(256)), 3)
        # the first of them in the spread order: both halves, over the screen (the staff roll takes the rest)
        first = sprites[:6]
        self.assertEqual(sum(1 for s in first if s[2] & 0x80), 3)
        self.assertGreater(max(s[1] for s in first) - min(s[1] for s in first), 128)
        tokens = [('effect', 0x08), ('effect', 0x09), ('effect', 0x00)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {}, snow_starts={1: 1888})
        self.assertEqual(code, bytes([msx_text.SNOW, 0, 0, 0, msx_text.SNOW, 1, 1888 & 0xFF, 1888 >> 8,
                                      msx_text.SNOW_STOP, msx_text.END]))
        # the curtains, and the blank 12 frames after the input when $00 ends them
        tokens = [('effect', 0x30), ('effect', 0x00)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {}, delays={1: 12})
        self.assertEqual(code, bytes([msx_text.CURTAINS, msx_text.SNOW_STOP, msx_text.CURTAINS_STOP, 0, 12,
                                      msx_text.END]))

    def test_credits_op(self):
        code = msx_text.program([('credits',)], msx_text.Font({}, set()), {})
        self.assertEqual(code, bytes([msx_text.CREDITS, msx_text.END]))
        self.assertEqual(msx_text.program([('credits',)], msx_text.Font({}, set())), bytes([msx_text.END]))

    @staticmethod
    def blade_rects(data):
        """{frame: [(band, first byte, bytes)]} read back from a table of msx_blades."""
        out, at = {}, 0
        while data[at] != msx_blades.END:
            frame, count = data[at], data[at + 1]
            out[frame] = [tuple(data[at + 2 + 3 * k:at + 5 + 3 * k]) for k in range(count)]
            at += 2 + 3 * count
        return out

    def test_blades(self):
        frames = msx_blades.blade_frames()
        self.assertEqual((len(frames), len(frames[0])), (msx_blades.BANDS, msx_blades.BYTES))
        self.assertTrue(all(0 <= f < msx_blades.BLADE_FRAMES for row in frames for f in row))
        # just above the ray up and right of the middle goes first (41 right, 44 up: band 15's middle line 62 is the
        # source's 68), its opposite with it (41 left, 44 down: band 37's 150, the source's 156); just below the ray
        # goes last
        self.assertLessEqual(frames[15][84], 1)
        self.assertLessEqual(frames[37][43], 1)
        self.assertGreaterEqual(frames[16][84], msx_blades.BLADE_FRAMES - 2)
        # the table covers every byte of every band once, in steps of STEP frames, each step's runs as one rectangle
        rects = self.blade_rects(msx_blades.table(frames))
        covered = np.zeros((msx_blades.BANDS, msx_blades.BYTES), int)
        for frame, runs in rects.items():
            self.assertEqual(frame % msx_blades.STEP, 0)
            for band, first, count in runs:
                covered[band, first:first + count] += 1
                self.assertTrue(all(f // msx_blades.STEP * msx_blades.STEP == frame
                                    for f in frames[band][first:first + count]))
        self.assertTrue((covered == 1).all())
        self.assertLessEqual(max(len(runs) for runs in rects.values()), 60)       # the VDP keeps up (docs/msx.md)
        tokens = [('effect', 0x1E), ('effect', 0x14)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {}, delays={0: 10})
        self.assertEqual(code, bytes([msx_text.BLADES_CLOSE, 0, 10, msx_text.BLADES_OPEN, msx_text.END]))

    def test_pictures_under_a_morph_step(self):
        # $103F 12 and 20 are in use; a picture loaded under one gets its map (+ 1), its snow's entry kept when
        # it is shown in snow; from step 30 on, and after it, none
        tokens = [('morph', 20), ('bg', 5, 111, False, '$00:0000'), ('clear',), ('glyph', 1), ('morph', 12),
                  ('bg', 6, 111, False, '$00:0000'), ('morph', 30), ('bg', 5, 111, False, '$00:0000'),
                  ('clear',), ('glyph', 1)]
        font = msx_text.Font(TextTest.GLYPHS, {1, msx_text.CURSOR_ARROW, msx_text.CURSOR_PAGE})
        code = msx_text.program(tokens, font, {5: 3, 6: 4}, morphs=[12, 20], snowy={6})
        g = bytes([msx_text.GLYPH | font.index[1] >> 8, font.index[1] & 0xFF])
        self.assertEqual(code, bytes([msx_text.MORPH, 2, msx_text.PICTURE, 3, 111, 0xFF, 0xFF, msx_text.CLEAR]) + g
                         + bytes([msx_text.MORPH, 1 | 0x80, msx_text.PICTURE, 4, 111, 0xFF, 0xFF,
                                  msx_text.PICTURE, 3, 111, 0xFF, 0xFF, msx_text.CLEAR]) + g + bytes([msx_text.END]))
        pages = msx_save.pages(tokens, [0] * 10, [event(5, 0x100)] * 2 + [event(5, 0x100), event(5, 0x101)] + [event(5, 0x102)] * 6,
                               {5: 3, 6: 4}, morphs=[12, 20], snowy={6})
        self.assertEqual([page[-2] for page in pages], [2])
        data = msx_save.table(pages, [(0, 0x8000)])
        self.assertEqual((len(data), data[24]), (msx_save.RECORD, 2))
        self.assertEqual(msx_save.morph_arg(12, 6, [12, 20], {6}), 0x81)
        self.assertEqual(msx_save.morph_arg(30, 6, [12, 20], {6}), 0)

    def test_wave(self):
        import re
        # a sine of +-32767: the largest amplitude's page reaches MAX either way, the smallest stays within 1
        rom = bytearray(0x300000)
        at = (msx_wave.SINE >> 16) * 0x8000 + (msx_wave.SINE & 0x7FFF)
        for i in range(128):
            rom[at + 2 * i:at + 2 * i + 2] = round(32767 * np.sin(2 * np.pi * i / 128)).to_bytes(2, 'little', signed=True)
        data = msx_wave.build(bytes(rom))
        self.assertEqual(len(data), 128 * len(msx_wave.AMPLITUDES))
        last = [v if v < 8 else v - 16 for v in data[-128:]]
        self.assertEqual((max(last), min(last)), (msx_wave.MAX - 1, -msx_wave.MAX))    # floor, as the source's
        self.assertEqual(last[0], 0)
        self.assertLessEqual(max(v if v < 8 else 16 - v for v in data[:128]), 1)
        # wave.s has the band's numbers as constants
        text = (msx_rom.ENGINE / 'src/wave.s').read_text()
        constants = {name: int(value) for name, value in re.findall(r'^(BAND|FIRST|STEP) = (\d+)', text, re.M)}
        defines = msx_wave.defines()
        self.assertEqual(constants, dict(BAND=defines['WAVE_BAND'], FIRST=defines['WAVE_FIRST'], STEP=defines['WAVE_STEP']))
        tokens = [('bg', 7, 122, True), ('effect', 0x2A), ('clear',), ('glyph', 1), ('effect', 0x00), ('clear',), ('glyph', 1)]
        font = msx_text.Font(TextTest.GLYPHS, {1, msx_text.CURSOR_ARROW, msx_text.CURSOR_PAGE})
        code = msx_text.program(tokens, font, {7: 2})
        self.assertIn(bytes([msx_text.WAVE, msx_text.CLEAR]), code)
        pages = msx_save.pages(tokens, list(range(7)), [event(5, 0x100 + k) for k in range(7)], {7: 2})
        self.assertEqual([page[-1] for page in pages], [True, False])
        self.assertEqual(msx_save.table(pages, [(0, 0x8000)] * 2)[23], 16)

    def test_iris_and_shutter(self):
        # circles around (128, 112) of radius 10 f: a closing iris shows less each frame, an opening one more
        def circle(radius):
            return [(128 - radius, 128 + radius) if abs(y - 112) <= radius else (1, 0) for y in range(224)]
        closing = msx_blades.iris_frames([circle(120 - 10 * f) for f in range(13)], False)
        opening = msx_blades.iris_frames([circle(10 * f) for f in range(13)], True)
        band = 108 // msx_blades.BAND           # the band of lines 108..111: its middle line 110, source y 116
        self.assertEqual(opening[band][64], 1)  # the byte at x 128..129 (middle 129): within 4 of the centre
        self.assertEqual(closing[band][64], 12)
        self.assertEqual(closing[0][0], 0)                       # a corner: gone at once
        self.assertEqual(opening[0][0], msx_blades.IRIS_FRAMES)  # never passed: it goes at the end
        for frames in (closing, opening):
            rects = self.blade_rects(msx_blades.table(frames))
            self.assertEqual(sum(count for runs in rects.values() for _, _, count in runs),
                             msx_blades.BANDS * msx_blades.BYTES)
        blades = msx_blades.table(msx_blades.blade_frames())
        self.assertEqual(msx_blades.build(), 3 * blades)
        self.assertEqual(msx_blades.defines()['BLADE_TABLES'], '{0,%d,%d}' % (len(blades), 2 * len(blades)))
        tokens = [('effect', 0x0C), ('effect', 0x0D), ('effect', 0x07), ('effect', 0x06)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {})
        self.assertEqual(code, bytes([msx_text.IRIS_CLOSE, 0, msx_text.IRIS_CLOSE_LEAD, msx_text.IRIS_OPEN,
                                      msx_text.SHUTTER, msx_text.STRETCH, msx_text.END]))

    def test_pages_keep_the_gray(self):
        tokens = [('bg', 7, 122, True), ('effect', 0x01), ('clear',), ('glyph', 1), ('para',)]
        pages = msx_save.pages(tokens, [0, 1, 2, 3, 4], [event(5, 0x100 + k) for k in range(5)], {7: 2})
        self.assertEqual(pages[0][5], True)
        self.assertEqual(msx_save.table(pages, [(0, 0x8000)])[23], 1)

    def test_blinds_are_the_pair_commands(self):
        tokens = [('figure', 1, True), ('figure', 1, False), ('figure', 2, False)]
        events = [{'event': {'token': 0x1031}}, {'event': {'token': 0x102C}}, {'event': {'token': 0x102B}}]
        self.assertEqual(msx_figures.blinds(tokens, [0, 1, 2], events, b''), {1: 2, 2: 2})

    def test_credits_lines_are_halved_into_sprites(self):
        image = np.zeros((24, 256), dtype=bool)
        image[0:4, 40:48] = True                  # dots 20-23 of rows 0 and 1
        image[0:2, 80:82] = True                  # dot 40: a second sprite (past 20 + 16)
        image[10, 41] = True                      # one pixel of four: no dot
        sprites = msx_credits.sprites(image)
        self.assertEqual([x for x, _ in sprites], [40, 80])
        first = sprites[0][1]
        self.assertEqual(len(first), 32)
        self.assertEqual(first[:3], bytes([0xF0, 0xF0, 0]))     # top left quarter, rows 0-2
        self.assertEqual(first[8:], bytes(24))                   # bottom left, top right, bottom right
        self.assertEqual(sprites[1][1][0], 0x80)
        odd = np.zeros((24, 256), dtype=bool)
        odd[0:2, 41:43] = True                    # kept whole at the odd phase: x one less
        self.assertEqual(msx_credits.sprites(odd), [(41, bytes([0x80]) + bytes(31))])

    def test_credits_pack_rows_lines_and_slow_pixels(self):
        roll = dict(rows=[0, None, 1], pixel_frames={36: 4, 10: 5}, first_row_pixels=30, row_pixels=32,
                    stop_pixels=120, start_delay_frames=11, frames_per_pixel=3)
        lines = [[(8, bytes(range(32)))], [(0, bytes(32)), (100, bytes(32))]]
        data, defines, most = msx_credits.pack(roll, lines)
        self.assertEqual(data[:3], bytes([0, 0xFF, 1]))
        at = defines['CREDITS_LINES_AT']
        first, second = (int.from_bytes(data[at + 2 * k:at + 2 * k + 2], 'little') for k in range(2))
        self.assertEqual(data[first:first + 2], bytes([1, 8]))
        self.assertEqual(data[first + 2:first + 34], bytes(range(32)))
        self.assertEqual(data[second:second + 3], bytes([2, 0, 100]))
        slow = defines['CREDITS_SLOW_AT']
        self.assertEqual(data[slow:slow + 6], bytes([10, 5, 26, 4, 0, 0]))     # steps from the pixel before
        self.assertEqual(defines['CREDITS_OFFSET'], 247)     # the first row's top at scroll 0
        self.assertEqual(most, 3)                            # rows 0 and 2 on the screen from 100
        self.assertEqual(msx_credits.frames_to(roll, 40), 11 + 3 * 40 + 2 + 1)
        roll['pixel_frames'] = {300: 4}
        data, defines, _ = msx_credits.pack(roll, lines)
        slow = defines['CREDITS_SLOW_AT']
        self.assertEqual(data[slow:slow + 6], bytes([255, 3, 45, 4, 0, 0]))    # a step of the usual between

    def test_changes_list_their_rows_by_blind_step(self):
        before = np.zeros((212, 256), dtype=np.uint8)
        after = before.copy()
        after[9, 16:24] = [3, 3, 3, 3, 3, 4, 4, 4]     # step 1: column 2, bytes of no run
        after[16, 40:48] = 5                    # step 0: column 5
        after[17, 24:56] = 1                    # step 1: columns 3-6, one byte
        record = msx_figures.explicit_record(before, after)
        phased = msx_figures.by_phase(record)
        table = [(int.from_bytes(phased[2 + 4 * k:4 + 4 * k], 'little'),
                  int.from_bytes(phased[4 + 4 * k:6 + 4 * k], 'little')) for k in range(msx_figures.PHASES)]
        first = 2 + msx_figures.PHASES * msx_figures.PHASE_ENTRY
        explicit, fill = msx_figures.EXPLICIT, msx_figures.EXPLICIT | msx_figures.FILL
        self.assertEqual(phased[:2], (3).to_bytes(2, 'little'))
        self.assertEqual(table[0], (first, 1))
        # an entry's bytes as codes (msx_runs): a fill of 4, a literal of 4
        self.assertEqual(phased[first:first + 5], bytes([16, 5 | explicit, 1, 0x81, 0x55]))
        self.assertEqual(table[1], (first + 5, 2))
        self.assertEqual(phased[first + 5:first + 13], bytes([9, 2 | explicit, 1, 3, 0x33, 0x33, 0x34, 0x44]))
        self.assertEqual(phased[first + 13:], bytes([17, 3 | fill, 4, 0x11]))
        self.assertEqual(table[2], (len(phased), 0))
        self.assertEqual([msx_figures.entry_bytes(phased, at) for at in (first, first + 5, first + 13)], [5, 8, 4])

    def test_particle_patterns_flip_as_their_attribute(self):
        pixels = [[0] * 8 for _ in range(8)]
        pixels[0][0] = pixels[1][1] = 3
        self.assertEqual(msx_particles.pattern(pixels, 0)[:2], bytes([0x80, 0x40]))
        self.assertEqual(msx_particles.pattern(pixels, 0x40)[:2], bytes([0x01, 0x02]))
        self.assertEqual(msx_particles.pattern(pixels, 0x80)[6:], bytes([0x40, 0x80]))

    def test_changes_join_near_runs_and_go_on_in_parts(self):
        before = np.zeros((212, 256), dtype=np.uint8)
        after = before.copy()
        after[0, 0:8] = 1
        after[0, 32:40] = 2                     # 3 columns after the first run
        self.assertEqual(int.from_bytes(msx_figures.explicit_record(before, after)[:2], 'little'), 2)
        joined = msx_figures.explicit_record(before, after, join=3)
        self.assertEqual(joined[:5], bytes([1, 0, 0, msx_figures.EXPLICIT, 5]))    # one entry, 5 columns
        # a whole screen of bytes does not fit a bank: it goes on in parts by rows where banks end
        whole = msx_figures.explicit_record(before, (np.arange(256) % 16).astype(np.uint8)[None].repeat(212, 0))
        small = msx_figures.explicit_record(before, after)
        data, firsts = msx_figures.stream([small, whole, small])
        parts = [index_entry(data, n) for n in range(4)]
        self.assertEqual(firsts, [0, 1, 3])
        self.assertEqual([p[2] for p in parts], [False, True, False, False])     # the whole's first part goes on
        bank = msx_figures.BANK
        starts = [p[0] * bank + p[1] for p in parts]
        self.assertEqual(starts[0], 4 * msx_figures.INDEX_ENTRY)                  # right after the index
        self.assertEqual(starts[1], starts[0] + len(msx_figures.by_phase(small)))  # no bank started for it
        self.assertEqual(starts[2], bank)                                         # its rest in the next bank
        rows = [int.from_bytes(data[start:start + 2], 'little') for start in starts[1:3]]
        self.assertEqual(sum(rows), 212)
        table = starts[2] + 2                   # the second part's phases: where their rows are, how many
        first_row = min(data[starts[2] + int.from_bytes(data[table + 4 * k:table + 2 + 4 * k], 'little')]
                        for k in range(msx_figures.PHASES) if data[table + 2 + 4 * k])
        self.assertEqual(first_row, rows[0])                                      # rows go on in order
        self.assertLessEqual(starts[1] % bank + len(msx_figures.by_phase(
            msx_figures.split(whole, bank - starts[1] % bank)[0])), bank)

    def test_resume_reuses_split_parts_and_stops_at_the_last(self):
        bare = np.zeros((212, 256), dtype=np.uint8)
        whole = msx_figures.explicit_record(bare, (np.arange(256) % 16).astype(np.uint8)[None].repeat(212, 0))
        one = bare.copy()
        one[0, 0] = 1
        small = msx_figures.explicit_record(bare, one)
        data, firsts = msx_figures.stream([whole, small], [(0, 1), (1, 0)])
        self.assertEqual(firsts, [0, 2, 3, 6])
        parts = [index_entry(data, n) for n in range(9)]
        self.assertEqual([e[:2] for e in parts], [parts[n][:2] for n in (0, 1, 2, 0, 1, 2, 2, 0, 1)])
        self.assertEqual([e[2] for e in parts], [True, False, False, True, True, False, True, True, False])

    def test_resume_accounts_for_erasing_and_the_gaps_between_joined_runs(self):
        bare = np.zeros((212, 256), dtype=np.uint8)
        pair = bare.copy()
        pair[0, :32] = 7
        pair[0, 40:48] = 2
        want = pair.copy()
        want[0, :32] = 0
        change = msx_figures.explicit_record
        target = change(bare, want)
        # The last run only writes background bytes. It must erase the fill of the first change.
        candidates = {3: change(pair, want), 9: change(bare, pair)}
        self.assertEqual(msx_figures.resume_chain(bare, target, candidates), (9, 3))
        # This change would supply the outer columns but overwrite a required middle one.
        ends = bare.copy()
        ends[0, 32:40] = ends[0, 48:56] = 6
        candidates = {1: target, 2: change(bare, ends, join=1)}
        self.assertEqual(msx_figures.resume_chain(bare, change(bare, ends + want), candidates), (2, 1))

    def test_resume_prefers_less_work_among_shortest_chains(self):
        bare = np.zeros((212, 256), dtype=np.uint8)
        first, second, extra = bare.copy(), bare.copy(), bare.copy()
        first[0, :8], second[1, :8], extra[2, :8] = 1, 2, 3
        change = msx_figures.explicit_record
        target = change(bare, first + second)
        # Both candidates restore the first row; the smaller key also rewrites a clean row.
        choices = {0: change(extra, first), 1: change(bare, first), 2: change(bare, second)}
        self.assertEqual(msx_figures.resume_chain(bare, target, choices), (1, 2))
        choices[3] = change(extra, first + second)
        self.assertEqual(msx_figures.resume_chain(bare, target, choices), (3,))

    def test_pack_keeps_only_live_changes_and_caps_resume_work(self):
        bare = np.zeros((212, 256), dtype=np.uint8)
        cells = []
        for i in range(6):
            image = bare.copy()
            image[i, :8] = 3
            cells.append(image)
        records = [msx_figures.explicit_record(bare, a) for a in cells + [cells[0], sum(cells[:4]), sum(cells[:5])]]
        # Token 0 belongs to the parent and token 7 to the rejoined route. Their record (5) is
        # otherwise seen only on a faded-out page. Record 6 duplicates 0.
        cmds = [dict(token=i, steps=[(n, 8, None)]) for i, n in enumerate((5, 0, 1, 2, 3, 4, 6, 5))]
        fig = dict(records=records, record_pictures=[77] * len(records), pictures={77: (bare,)},
                   commands=[cmds], report={})
        pages = [(i, (), bg, None, n, False) for i, (bg, n) in enumerate(((None, 5), (0, 6), (0, 7), (0, 8), (0, 7)))]
        data = msx_figures.pack(fig, [route_text.Way([], start=1, merge=7)], pages, [77])
        self.assertEqual([p[4] for p in pages], [msx_figures.NONE, 0, 6, 5, 6])
        self.assertEqual(cmds[6]['steps'], [(0, 8, None)])
        self.assertEqual(fig['report'], dict(changes=6, bytes=len(data), ordinary=5, resume_only=1,
                                             index_entries=10, unused=1, duplicates=1, resume_steps=[4]))

    def test_changes_past_bank_255_say_so_in_their_address(self):
        before = np.zeros((212, 256), dtype=np.uint8)
        whole = msx_figures.explicit_record(before, (np.arange(256) % 16).astype(np.uint8)[None].repeat(212, 0))
        data, firsts = msx_figures.stream([whole] * 160)                         # about 264 banks
        bank, offset, _ = index_entry(data, firsts[-1])
        self.assertGreater(bank, 255)
        self.assertTrue(data[3 * firsts[-1] + 2] << 8 & msx_figures.HIGH_BANK)
        self.assertGreater(int.from_bytes(data[bank * msx_figures.BANK + offset:][:2], 'little'), 0)
        with self.assertRaisesRegex(ValueError, 'more than 512 banks'):
            msx_figures.stream([whole] * 320)


def index_entry(data, n):
    """figures.bin's index entry n: (its bank in the stream, its offset in the bank, CONTINUED)."""
    address = int.from_bytes(data[3 * n + 1:3 * n + 3], 'little')
    return (data[3 * n] + (256 if address & msx_figures.HIGH_BANK else 0), address & 0x3FFF,
            bool(address & msx_figures.CONTINUED))


def vgm(commands):
    header = bytearray(0x40)
    header[0:4] = b'Vgm '
    header[0x34:0x38] = (0x40 - 0x34).to_bytes(4, 'little')
    return bytes(header) + bytes(commands) + bytes([0x66])


def played(data, start, stop=0.0):
    """[the writes of each group] of a packed song, read as the runtime reads it (music.c): a reference
    (REPEAT and an offset in the bank) plays the group it points at and comes back, a bank mark moves the
    window on, and the song ends at its LOOP."""
    bank, at = start
    out, group, resume = [], bytearray(), None
    while True:
        b = data[bank * msx_music.BANK + at]
        at += 1
        if b < msx_music.WAIT:
            group += bytes([b, data[bank * msx_music.BANK + at]])
            at += 1
        elif b == msx_music.REPEAT:
            resume = at + 2
            at = data[bank * msx_music.BANK + at] | (data[bank * msx_music.BANK + at + 1] << 8)
        elif b == msx_music.NEXT_BANK:
            bank, at = bank + 1, 0
        elif b == msx_music.LOOP:
            return out
        else:
            out.append(bytes(group))
            group = bytearray()
            if resume is not None:
                at, resume = resume, None


class MusicTest(unittest.TestCase):
    def test_the_plan_takes_the_songs_the_ways_play(self):
        """A song only a later play or a way left out reaches takes no room, and needs no MSX parts; a song
        the ways start still stops the build without them."""
        table = dict(bgm={'1': 7, '3': 9}, rom_bgm={'2': 302},
                     selections=[dict(logical=3, control=4)],
                     rom_songs={'301': dict(logical=1, title='a', msx_parts={}),
                                '302': dict(logical=2, title='b', msx_parts={}),
                                '303': dict(logical=3, title='c'),
                                '313': dict(logical=3, title='c from 4', selection=dict(logical=3, control=4), msx_parts={})})
        ways = [[('audio', 0x1041, [1]), ('glyph', 1)], [('audio', 0x1048, [0, 2]), ('audio', 0x1042, [3])]]
        played = route_text.songs_played(ways)
        self.assertEqual(played, {1, 2})
        order, where = msx_music.rom_plan(table, played)
        self.assertEqual([key for key, _ in order], ['301', '302'])
        self.assertEqual((where['bgm'], where['selections']), ({'1': 0, '2': 1}, {}))
        with self.assertRaisesRegex(ValueError, 'ROM song 303 .* has no msx_parts'):
            msx_music.rom_plan(table)                     # every song of the table
        with self.assertRaisesRegex(ValueError, 'ROM song 303 .* has no msx_parts'):
            msx_music.rom_plan(table, played | {3})

    def test_section_uses_driver_timing_and_only_while_the_intro_plays(self):
        timing = dict(logical=2, control=1, first_seconds=5000 / (16 * msx_music.FPS),
                      period_seconds=3000 / (16 * msx_music.FPS))
        table = dict(bgm={'2': 302}, sections=[dict(logical=2, control=1)],
                     rom_songs={'302': dict(logical=2, msx_parts={}),
                                '402': dict(logical=2, section=timing, msx_parts={})})
        self.assertEqual(msx_music.rom_plan(table, set())[0], [])
        order, where = msx_music.rom_plan(table, {2})
        self.assertEqual([key for key, _ in order], ['302', '402'])
        switch = ('audio', 0x1047, [1, 2])
        tokens = [switch, ('audio', 0x1041, [2]), switch, ('audio', 0x1042, [2]), switch]
        music = msx_music.commands(tokens, dict(where, controls={}, tempo={'2': 100}))
        self.assertEqual(music, [None, ('play', 0, 0), ('section', 1, 5000, 3000), ('fade', 0, 0, 1), None])
        code = msx_text.program(tokens, msx_text.Font({}, set()), music=music)
        self.assertIn(bytes([msx_text.MUSIC_SECTION, 1, 19, 136, 11, 184]), code)
        timing['period_seconds'] = 0
        with self.assertRaisesRegex(ValueError, 'Invalid section timing'):
            msx_music.rom_plan(table)

    def test_vgm_writes(self):
        data = vgm([0x51, 0x30, 0x13, 0xA0, 0x08, 0x0F, 0x61, 0xDF, 0x02, 0x62, 0x70, 0x51, 0x20, 0x15])
        writes, end = msx_music.vgm_writes(data)
        self.assertEqual(writes, [(0, 'opll', 0x30, 0x13), (0, 'psg', 8, 0x0F), (735 + 735 + 1, 'opll', 0x20, 0x15)])
        self.assertEqual(end, 1471)
        with self.assertRaises(ValueError):
            msx_music.vgm_writes(vgm([0x52, 0, 0]))

    def test_groups_leave_out_unchanged_writes(self):
        writes = [(0, 'opll', 0x30, 0x13), (0, 'opll', 0x30, 0x13), (0, 'psg', 7, 0xB8),
                  (735, 'opll', 0x20, 0x00), (735, 'opll', 0x20, 0x15), (735, 'opll', 0x30, 0x13)]
        items = msx_music.groups(writes, 735 * 3, fps=60)
        self.assertEqual(items[0], bytes([0x30, 0x13, 0x47, 0xB8, msx_music.WAIT | 1]))
        self.assertEqual(items[1], bytes([0x20, 0x00, 0x20, 0x15, msx_music.WAIT | 2]))

    def test_long_waits_split(self):
        items = msx_music.groups([(0, 'opll', 0x0E, 0x20)], 735 * 300, fps=60)
        self.assertEqual(items[0], bytes([0x0E, 0x20, msx_music.WAIT | msx_music.WAIT_MAX]))
        self.assertEqual(items[1], bytes([msx_music.WAIT | msx_music.WAIT_MAX]))
        self.assertEqual(items[2], bytes([msx_music.WAIT | (300 - 2 * msx_music.WAIT_MAX)]))

    def test_pack_keeps_groups_in_a_bank_and_ends_songs(self):
        # Groups that differ, so that none of them is written as a reference to another.
        groups = [bytes(99) + bytes([k & 0xFF, msx_music.WAIT | 1]) for k in range(170)]
        data, starts = msx_music.pack([groups, [bytes([msx_music.WAIT | 1])]])
        per_bank = (msx_music.BANK - 1) // len(groups[0])
        self.assertEqual(data[per_bank * len(groups[0])], msx_music.NEXT_BANK)
        self.assertEqual(data[starts[1][0] * msx_music.BANK + starts[1][1] - 1], msx_music.LOOP)

    def test_pack_writes_a_repeated_group_as_a_reference_to_the_first(self):
        """The runtime plays the group a reference points at and comes back (music.c): the writes of
        the packed song are the same as the groups it was made of."""
        groups = [bytes([0x30, 0x10, 0x41, 0x02, msx_music.WAIT | 1]),
                  bytes([0x20, 0x15, msx_music.WAIT | 2]),
                  bytes([0x30, 0x10, 0x41, 0x02, msx_music.WAIT | 1]),      # the first one again
                  bytes([0x20, 0x15, msx_music.WAIT | 2]),                  # too short to pay for a reference
                  bytes([0x30, 0x10, 0x41, 0x02, msx_music.WAIT | 1])]
        data, starts = msx_music.pack([groups])
        self.assertEqual(data.count(msx_music.REPEAT), 2)
        self.assertLess(len(data), sum(map(len, groups)))
        self.assertEqual(played(data, starts[0]), [group[:-1] for group in groups])

    def test_pack_does_not_point_at_a_group_in_another_bank(self):
        # A register byte is under WAIT; the value that tells the groups apart may be anything.
        filler = [bytes(98) + bytes([0x30, k & 0xFF, msx_music.WAIT | 1]) for k in range(170)]
        twice = bytes([0x30, 0x10, 0x41, 0x02, 0x42, 0x03, msx_music.WAIT | 1])
        data, starts = msx_music.pack([[twice] + filler + [twice]])
        self.assertNotIn(msx_music.REPEAT, data)
        self.assertEqual(played(data, starts[0])[-1], twice[:-1])

    def test_a_songs_size_is_the_data_the_rom_carries(self):
        """Packed, with the references to the groups it repeats - the number the user's one-bank rule and
        the report are about. Adding up the groups' own bytes called songs that fit one bank too big."""
        groups = [bytes([0x30, 0x10, 0x41, 0x02, msx_music.WAIT | 1]),
                  bytes([0x20, 0x15, 0x21, 0x16, msx_music.WAIT | 2])] * 4
        self.assertEqual(msx_music.song_bytes(groups), len(msx_music.pack([groups])[0]))
        self.assertLess(msx_music.song_bytes(groups), sum(map(len, groups)))

    def test_attenuation_table(self):
        table = msx_music.attenuation_table()
        self.assertEqual((len(table), table[0], table[128], table[64]), (129, 15, 0, 2))

    def test_every_song_takes_the_same_headroom(self):
        # The songs are written against one scale (msx_mml.MSX_TOP_DB) since they come from the ROM's own
        # sequences, so the runtime's attenuation is the headroom the effects and the PCM need, and no
        # song carries a level of its own any more (2026-11-29, when the fan-made MIDI left).
        options = dict(headroom_steps=3)
        for song in ('11', '20', '7'):
            self.assertEqual(msx_music.song_attenuation(song, options), (3, 0))
        self.assertEqual(msx_music.song_attenuation('1', dict(headroom_steps=0)), (0, 0))
        defines = msx_music.defines(dict(songs=[dict(bank=1, offset=2, attenuation=5)]))
        self.assertEqual(defines['MUSIC_SONGS'], '{{1,32770,5}}')

    def test_a_song_waits_for_its_marker(self):
        # $1046 on the song that plays waits for its next marker; on another sound, or with none left, not
        report = dict(bgm={'21': 4, '9': 5}, tempo={'21': 80, '9': 60}, controls={}, markers={'21': [300]})
        tokens = [('audio', 0x1041, [21]), ('audio', 0x1046, [9]), ('audio', 0x1046, [21]), ('audio', 0x1046, [21]),
                  ('audio', 0x1041, [9]), ('audio', 0x1046, [21])]
        commands = msx_music.commands(tokens, report)
        self.assertEqual(commands, [('play', 4, 0), None, ('wait', 300), None, ('play', 5, 0), None])
        # the wait goes into the program; a sound that is a song here is no effect
        code = msx_text.program(tokens[:3], msx_text.Font({}, set()), music=commands[:3],
                                sounds=[('sound', 7), None, ('sound_wait', 7, 9)])
        self.assertEqual(code, bytes([msx_text.MUSIC, 4, 0, 0, msx_text.MUSIC_WAIT, 1, 44, msx_text.END]))

    def test_program_music_ops(self):
        tokens = [('audio', 0x1041, [0, 1]), ('audio', 0x1040, [3]), ('audio', 0x1044, [16, 1])]
        commands = [('play', 4, 300), None, ('fade', 0, 90, 1)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), music=commands)
        self.assertEqual(code, bytes([msx_text.MUSIC, 4, 1, 44, msx_text.MUSIC_FADE, 0, 0, 90, 1, msx_text.END]))


def event(bank, address, bits=0):
    return {'event': {'source_ready_cursor': {'bank': bank, 'address': address, 'bit_buffer': bits}}}


class SaveTest(unittest.TestCase):
    TOKENS = [('clear',), ('clear',), ('bg', 7, 122, True), ('audio', 0x1041, [0, 3]), ('glyph', 1), ('para',),
              ('clear',), ('glyph', 2), ('para',), ('bg_out', 122, True), ('audio', 0x1044, [16, 3]),
              ('clear',), ('glyph', 1), ('clear',)]
    ORIGINS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 4, 13]
    EVENTS = [event(5, 0x100 + k) for k in range(14)]

    def test_pages_keys_and_states(self):
        pages = msx_save.pages(self.TOKENS, self.ORIGINS, self.EVENTS, {7: 2}, [('play', 9, 0), ('fade', 0, 30, 1)])
        # the first clear has another clear before any text; the last page repeats the first key
        self.assertEqual(pages, [(1, (1, 5, 0x104, 0), None, None, msx_save.NO_MASK, False, None, False, 0, False),
                                 (6, (1, 5, 0x107, 0), 2, 9, msx_save.NO_MASK, False, None, False, 0, False)])

    def test_pages_keep_the_figures_shown(self):
        # per 'bg' / 'bg_out' token the state after it: the bg ends in state 8, whose change from none is 5
        pages = msx_save.pages(self.TOKENS, self.ORIGINS, self.EVENTS, {7: 2}, [('play', 9, 0), ('fade', 0, 30, 1)],
                               [dict(steps=[(4, 3), (6, 0)], state=8), dict(steps=[], state=8)], {7: 4, 8: 5})
        self.assertEqual([page[4] for page in pages], [msx_save.NO_MASK, 5])

    def test_table(self):
        data = msx_save.table([(1, (1, 5, 0x104, 2), None, 9, 0x0102)], [(0, 0x8123)])
        self.assertEqual(len(data), msx_save.RECORD)
        self.assertEqual(data[:16], bytes([0, 0, 0, 1, 0, 0, 0, 5, 0, 0, 1, 4, 0, 0, 0, 2]))
        self.assertEqual(data[16:24], bytes([0, 0x23, 0x81, msx_save.NONE, 9, 2, 1, 0]))

    def test_a_ways_own_pages_take_its_context_where_the_cursor_has_a_page(self):
        keys = set()
        route = msx_save.pages(self.TOKENS, self.ORIGINS, self.EVENTS, keys=keys)
        self.assertEqual(keys, {page[1] for page in route})
        # a way that leaves after token 5: its own clears are from token 6 on; the first shows the route's
        # cursor again (in the way's context), the second a cursor of its own; one before its start is not its
        tokens = self.TOKENS[:6] + [('clear',), ('glyph', 2), ('clear',), ('glyph', 1), ('clear',), ('glyph', 2)]
        origins = self.ORIGINS[:6] + [6, 7, 8, 12, 10, 7]
        events = self.EVENTS[:12] + [event(8, 0x200)]
        own = msx_save.pages(tokens, origins, events, start=6, context=0x80000005, keys=keys)
        self.assertEqual([(page[0], page[1]) for page in own],
                         [(6, (0x80000005, 5, 0x107, 0)), (8, (1, 8, 0x200, 0))])
        # the same cursor a third time has both keys: no page
        self.assertEqual(len(keys), 4)
        self.assertEqual(msx_save.pages(tokens, origins, events, start=6, end=8, context=0x80000005, keys=set())[0][1],
                         (1, 5, 0x107, 0))

    def test_table_keeps_records_in_a_bank(self):
        count = msx_save.PER_BANK + 2
        data = msx_save.table([(1, (1, 5, n, 0), None, None, 0xFFFF) for n in range(count)], [(0, 0x8000)] * count)
        self.assertEqual(len(data), msx_save.BANK + 2 * msx_save.RECORD)
        self.assertEqual(data[msx_save.BANK + 8:msx_save.BANK + 12], msx_save.PER_BANK.to_bytes(4, 'big'))
        with self.assertRaises(ValueError):
            msx_save.table([(1, (1, 5, 0, 0), None, None, 0xFFFF)], [])

    def test_program_marks_a_ways_pages(self):
        import route_text
        choice = ('choice', 0, [(1, []), (1, [])])
        route = [('clear',), ('glyph', 1), choice, ('clear',), ('glyph', 1)]
        way = route_text.Way(route[:3] + [('clear',), ('glyph', 2)], 0, 3, 1, 0)
        positions = []
        code = msx_text.program(route, TextTest().font(route), pages={0: 0, 3: 1}, positions=positions,
                                branches=[dict(way=way, pages={3: 2})])
        self.assertEqual(len(positions), 3)
        for n, (bank, address) in enumerate(positions):
            self.assertEqual(code[address - 0x8000:address - 0x8000 + 3], bytes([msx_text.PAGE, n, 0]))

    def test_crc_table_is_zlibs(self):
        table = msx_save.crc_table()
        crc = 0xFFFFFFFF
        for b in b'KMSV-test':
            crc = table[(crc ^ b) & 0xFF] ^ (crc >> 8)
        self.assertEqual(crc ^ 0xFFFFFFFF, zlib.crc32(b'KMSV-test'))

    def test_sram_copy_switches_page_1_from_the_window(self):
        # C-BIOS 0.29a's ENASLT writes the wrong secondary register: fm.s sets it itself, from the copy of the RAM
        # code in the data window (page 2), so that copy must run at any address and be there for the copy
        text = (msx_rom.ENGINE / 'src/fm.s').read_text()
        code = [line.split(';')[0].strip() for line in text.splitlines()]
        self.assertNotIn('ENASLT', ' '.join(code))
        body = code[code.index('slot1:') + 1:]
        body = body[:body.index('ret') + 1]
        constants = set(re.findall(r'^([A-Z_]+)\s*=', text, re.M))
        for line in body:
            self.assertNotRegex(line, r'^(jp|call)\b', line)                    # only relative jumps
            for name in re.findall(r'#([A-Za-z_]\w*)', line):
                self.assertIn(name, constants, line)                            # no address of its own
        self.assertLessEqual(msx_rom.RAM_CODE_BYTES, 0x4000)                      # its copy fits the window
        save = (msx_rom.ENGINE / 'src/save.c').read_text()
        self.assertRegex(save, r'data_bank\(RAMCODE_BANK\);\s*sram_copy\(\);\s*data_bank\(window\);')

    def test_start_up_selects_page_2_without_enaslt(self):
        # the game's and the playlist's start-up put page 2 on their cartridge's slot themselves (subslots 1-3)
        for path in (msx_rom.ENGINE / 'src/crt0.s', ROOT / 'web/player/msx/player.s'):
            code = ' '.join(line.split(';')[0] for line in path.read_text().splitlines())
            self.assertNotIn('ENASLT', code, path.name)
            self.assertIn('(0xFFFF)', code, path.name)
            self.assertIn('SLTTBL', code, path.name)

    def test_program_marks_pages(self):
        tokens = [('clear',), ('glyph', 1), ('para',), ('clear',)]
        font = msx_text.Font(TextTest.GLYPHS, {1, msx_text.CURSOR_ARROW, msx_text.CURSOR_PAGE})
        positions = []
        code = msx_text.program(tokens, font, pages={0: 0}, positions=positions)
        self.assertEqual(code[:4], bytes([msx_text.CLEAR, msx_text.PAGE, 0, 0]))
        self.assertEqual(positions, [(0, 0x8001)])

    def test_route_text_origins(self):
        route = {'events': [{'event': {'op': 'text', 'glyph_codes': [5, 6]}},
                            {'event': {'op': 'control', 'token': route_text.PAGE_CLEAR}}]}
        origins = []
        tokens = route_text.tokens(route, {}, origins)
        self.assertEqual(tokens, [('glyph', 5), ('glyph', 6), ('wait',), ('clear',)])
        self.assertEqual(origins, [0, 0, 1, 1])


def sfx_voice(level, pitch=0x1000, f0=None, noise=False, keyed=False):
    traits = None if noise else dict(noise=False, f0=f0, brightness=2000.0, flatness=0.0, partials=[])
    return dict(level=level, srcn=0, pitch=pitch, noise=noise, volume=1.0, echo=False, keyed=keyed, traits=traits,
                sample=None)


def sfx_frame(*voices, noise_clock=16):
    return dict(voices=list(voices) + [None] * (8 - len(voices)), noise_clock=noise_clock, master=1.0, echo=0.0,
                peak=1000, power=1e-3)


class VideoTest(unittest.TestCase):
    @staticmethod
    def picture(*colours):
        """A picture of vertical stripes of 9-bit codes."""
        out = np.zeros((msx_video.HEIGHT, msx_video.WIDTH), dtype=np.int64)
        width = msx_video.WIDTH // len(colours)
        for k, c in enumerate(colours):
            out[:, k * width:(k + 1) * width] = c
        return out

    def test_palette_then_pixels_replay(self):
        encoder = msx_video.Encoder()
        first = self.picture(0o700, 0o070)
        encoder.keyframe(1, np.where(first == 0o700, 1, 2), 40, 0)
        encoder.frame(40, first)
        encoder.frame(41, self.picture(0o007, 0o070))           # a palette write only
        third = self.picture(0o007, 0o070)
        third[10:20, 100:110] = 0o777                           # a new colour on a free entry
        encoder.frame(42, third)
        self.assertEqual(encoder.shown, 1)
        self.assertEqual([op[0] for op in encoder.frames[41]], [msx_video.PALETTE])
        self.assertIn(msx_video.WRITE, [op[0] for op in encoder.frames[42]])
        shown = msx_video.replay(msx_video.pack(encoder.frames), 43)
        for k in (40, 41, 42):
            self.assertTrue(np.array_equal(shown[k], encoder.targets[k]))

    def test_pack_marks_a_frames_first_operation(self):
        # frame 3's operations after 2 + 130 frames of waits; a frame across a bank starts in the next
        frames = [[bytes([1, 0])], [], [], [bytes([1, 1, 2, 3, 4])]] + [[]] * 129 + [[bytes([4, 1])]]
        marks = {3: None, 133: None}
        data = msx_video.pack(frames, marks)
        self.assertEqual(data[marks[3]:marks[3] + 5], bytes([1, 1, 2, 3, 4]))
        self.assertEqual(data[marks[3] - 1], msx_video.WAIT | 3)
        self.assertEqual(data[marks[133]:marks[133] + 2], bytes([4, 1]))
        big = [[bytes(0x3FF0)], [bytes([4, 2]) + bytes(20)]]
        marks = {1: None}
        data = msx_video.pack(big, marks)
        self.assertEqual(marks[1], msx_video.BANK)
        with self.assertRaises(ValueError):
            msx_video.pack(frames, {2: None})       # no operations there

    def test_copy_and_locked_rows(self):
        encoder = msx_video.Encoder()
        encoder.keyframe(0, np.zeros((msx_video.HEIGHT, msx_video.WIDTH), dtype=np.uint8), 40, 0)
        encoder.load(1, 5, np.full((1, msx_video.WIDTH), 3, dtype=np.uint8), 0, 40)
        encoder.frame(40, self.picture(0))
        target = self.picture(0)
        target[5, 16:48] = 0o123
        encoder.frame(41, target, copies=[(16, 256 + 5, 16, 5, 32, 1)], locked=[5])
        self.assertEqual(encoder.vram[0, 5, 16], 3)
        self.assertEqual(encoder.stats.lossy_pixels, 0)
        shown = msx_video.replay(msx_video.pack(encoder.frames), 42)
        self.assertTrue(np.array_equal(shown[41], target))

    def test_classes_merge_the_closest(self):
        indices = np.zeros((2, 4, msx_video.WIDTH), dtype=np.int64)
        indices[:, 0] = 1
        indices[:, 1] = 2
        indices[:, 2] = 3
        colors = np.array([[0, 0o700, 0o711, 0o070], [0, 0o700, 0o700, 0o070]])
        self.assertEqual(len(set(msx_video.classes(indices, colors, keep=16).values())), 4)
        merged = msx_video.classes(indices, colors, keep=3, merge=True)
        self.assertEqual(merged[1], merged[2])                  # red and nearly red
        kept = msx_video.classes(indices, colors, keep=2)
        self.assertEqual(sum(v is None for v in kept.values()), 2)


class ProfileTest(unittest.TestCase):
    def test_strip_and_glyph_over_a_picture(self):
        canvas = msx_profile.Canvas(np.full((32, msx_video.WIDTH, 3), 5))
        values = np.zeros((16, 8), dtype=np.int64)
        values[0, 0], values[0, 1] = 1, 2
        canvas.strip(values, 8, 4, msx_profile.PINK)
        self.assertEqual(tuple(canvas.rgb[4, 8]), msx_profile.PINK)
        self.assertEqual(tuple(canvas.rgb[4, 9]), msx_profile.SHADOW)
        self.assertEqual(tuple(canvas.rgb[4, 10]), (5, 5, 5))
        canvas.glyph([0x8000] + [0] * 15, 20, 10, msx_profile.CYAN)
        self.assertEqual(tuple(canvas.rgb[10, 20]), msx_profile.CYAN)
        self.assertEqual(tuple(canvas.rgb[11, 21]), msx_profile.SHADOW)

    def test_even_boxes_and_fades(self):
        self.assertEqual(msx_profile.even_box(5, 10), (4, 12))
        self.assertEqual(msx_profile.even_box(4, 16), (4, 16))
        steps = msx_profile.fade_palettes([(31, 31, 31), (2, 2, 2)], [0, 4 << 10])
        self.assertEqual(steps[0], [(31, 31, 31), (2, 2, 2)])
        self.assertEqual(steps[1], [(27, 27, 27), (0, 0, 0)])


class SfxTest(unittest.TestCase):
    def test_pcm_window_keeps_the_gg_wait_and_gets_an_ay_trace(self):
        sound = dict(logical=44, logicals=[44], frames=5, pcm_samples=1000, loop=None)
        trace = [{'peak': 0}] * 4 + [{'peak': 1000}] * 3
        row = msx_sfx.pcm_window(sound, trace)
        self.assertEqual((row['trace'], row['trace_start'], row['frames']), ([44], 2, 5))
        with self.assertRaisesRegex(ValueError, 'Short source trace'):
            msx_sfx.pcm_window(sound, trace[:-1])

    def test_loop_over_ambience_sets_the_layer_bit(self):
        row = dict(msx_bank=0, msx_offset=5, msx_loop=(1, 0), msx_channels=4)
        defs = msx_sfx.defines(dict(sounds=[row, dict(row, layer=True)]))
        self.assertEqual(defs['SFX_SOUNDS'], '{{0,32773,2,32768,4},{0,32773,2,32768,132}}')

    def test_fades_of_effects_last_as_the_source(self):
        from unittest import mock
        tokens = [('audio', 0x1043, [20, 74]), ('glyph', 1), ('audio', 0x1044, [127, 74]), ('audio', 0x1041, [76]),
                  ('audio', 0x1044, [10, 76])]
        report = dict(sounds=[dict(tempo=100), dict(tempo=60)])
        given = [('sound', 0), ('sound_stop', 0), ('sound', 1), None]
        with mock.patch.object(msx_sfx.gg_sfx, 'commands', return_value=given):
            out = msx_sfx.commands(tokens, report)
        # 4096 / 20 steps at 80 a second; rate 127: 8 steps
        self.assertEqual(out, [('sound_fade_in', 0, 154), ('sound_fade_out', 0, 6), ('sound', 1), None])

    def test_ay_model_levels(self):
        square = ay_model.render([{0: 254, 7: 0x3E, 8: 15}] * 30)[4410:]
        self.assertAlmostEqual(10 * np.log10((square ** 2).mean()), -17.9, delta=0.2)
        lower = ay_model.render([{0: 254, 7: 0x3E, 8: 13}] * 30)[4410:]
        self.assertAlmostEqual(10 * np.log10((square ** 2).mean() / (lower ** 2).mean()), 6.0, delta=0.2)
        self.assertEqual(ay_model.tone_period(440.0), 254)

    def test_loudness_of_a_sine(self):
        # BS.1770: a 1 kHz sine at 0 dBFS in one channel is -3.01 LUFS; in two (or dual mono) 0.
        rate = 48000
        sine = 0.1 * np.sin(2 * np.pi * 1000 * np.arange(rate * 2) / rate)
        power = loudness.frame_power(sine, rate, 60)
        self.assertAlmostEqual(loudness.integrated(power, 60), -20.0, delta=0.1)
        self.assertAlmostEqual(loudness.momentary_max(power, 60), -20.0, delta=0.1)
        left = loudness.frame_power(np.stack([sine, 0 * sine], axis=1), rate, 60)
        self.assertAlmostEqual(loudness.integrated(left, 60), -23.01, delta=0.1)

    def test_best_finds_the_ays_own_noise(self):
        keys, table = msx_sfx.candidates()['noise']
        found = msx_sfx.best(table[keys.index(20)])
        self.assertLessEqual(abs(found['noise'][1] - 20), 1)
        self.assertLess(found['noise'][0], 0.5)

    def test_noise_follows_its_envelope(self):
        # a steady noise voice whose frame levels jump by +-2 dB: one volume step all along
        levels = [3000 * 10 ** ((2 if k % 2 else -2) / 20) for k in range(30)]
        frames = [sfx_frame(sfx_voice(a, noise=True, keyed=k == 0)) for k, a in enumerate(levels)]
        plan, mask, family, _ = msx_sfx.design(frames, msx_sfx.Spectra({}), (1, 0, False, False), family='noise')
        states = plan.states(-4)
        self.assertEqual(family, 'noise')
        self.assertEqual(mask, 0b100)                       # the noise on C
        volumes = {s[10] for s in states[3:-3]}
        self.assertEqual(len(volumes), 1)
        self.assertEqual(states[5][7], 0x3F & ~(8 << 2))    # C's noise on, its tone off
        self.assertIn(6, states[5])

    def test_tone_on_a_square_and_offset(self):
        frames = [sfx_frame(sfx_voice(4000, f0=440.0, keyed=True)), sfx_frame(sfx_voice(2000, f0=440.0))]
        plan, mask, family, _ = msx_sfx.design(frames, msx_sfx.Spectra({}), (1, 0, False, False))
        self.assertIsNone(family)
        self.assertEqual(mask, 0b100)
        loud, soft = plan.states(0), plan.states(-3)
        self.assertEqual((loud[0][4] | loud[0][5] << 8, loud[0][10], loud[1][10]), (254, 15, 13))
        self.assertEqual((soft[0][10], soft[1][10]), (12, 10))
        self.assertEqual(loud[0][7], 0x3F & ~(1 << 2))

    def test_quiet_loop_does_not_revert_to_full_volume_after_silent_trial(self):
        from unittest import mock

        # A step estimate of -14 silences the loop. The lowest audible step is near -13.
        def states_at(offset):
            return [{10: max(0, round(14 + offset))}]

        def level(states):
            v = states[0][10]
            return -12 - (14 - v) * 3 if v else -float('inf')

        with mock.patch.object(msx_sfx, 'model_loudness', side_effect=level):
            offset, states, measured = msx_sfx.match_level(states_at, -54)
        self.assertLess(offset, -12)
        self.assertEqual(states, [{10: 1}])
        self.assertEqual(measured, -51)

    def test_swell_moves_a_step_around_the_mean(self):
        states = [{6: 20, 7: 0x37, 8: 8}] * 40
        looped = msx_sfx.swell(states)
        self.assertEqual(len(looped), msx_sfx.gg_sfx.SWELL_FRAMES)
        self.assertEqual({s[8] for s in looped}, {7, 8, 9})
        self.assertTrue(all(s[7] == 0x37 for s in looped))

    def test_items_end_or_loop(self):
        one_shot = msx_sfx.items([{8: 15}, {}, {8: 0}], None)
        self.assertEqual(one_shot[0], bytes([0x48, 15, msx_sfx.WAIT | 2]))
        self.assertEqual(one_shot[-1][-1], msx_sfx.END)
        looping = msx_sfx.items([{8: 15}, {8: 10}], 1)
        self.assertIn(None, looping)
        self.assertEqual(looping[-1][-1], msx_sfx.LOOP)
        data, starts = msx_sfx.pack([one_shot, looping])
        self.assertIsNone(starts[0][1])
        self.assertIsNotNone(starts[1][1])

    def test_program_sound_ops(self):
        tokens = [('audio', 0x1040, [5]), ('audio', 0x1046, [5]), ('audio', 0x1042, [9]), ('audio', 0x1047, [3, 9])]
        sounds = [('sound', 4), ('sound_wait', 4, 300), ('sound_stop', 2), ('sound_switch', 2, 7, 501, 300, 24)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), sounds=sounds)
        self.assertEqual(code, bytes([msx_text.SOUND, 4, msx_text.SOUND_WAIT, 4, 1, 44, msx_text.SOUND_STOP, 2,
                                      msx_text.SOUND_SWITCH, 2, 7, 1, 245, 1, 44, 0, 24, msx_text.END]))
        code = msx_text.program([('audio', 0x1046, [5])], msx_text.Font({}, set()), sounds=[('pause', 30)])
        self.assertEqual(code, bytes([msx_text.WAIT_FRAMES, 0, 30, msx_text.END]))


class FontSourceTest(unittest.TestCase):
    def test_bdf(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'f.bdf'
            path.write_text('STARTCHAR a\nENCODING 5\nDWIDTH 12 0\nBITMAP\n' + '8000\n' * 16 + 'ENDCHAR\n')
            glyphs = font_source.bdf(path)
        self.assertEqual(glyphs[5], (12, [0x8000] * 16))
        self.assertEqual(glyphs[0][0], 8)


class RomTest(unittest.TestCase):
    def test_layout_gives_each_stream_its_own_banks(self):
        values, banks = msx_rom.layout({'a': bytes(msx_rom.BANK + 1), 'b': b'\1'}, {'X': 3})
        self.assertEqual(values, {'X': 3, 'A_BANK': 1, 'B_BANK': 3})
        self.assertEqual([len(b) for b in banks], [2 * msx_rom.BANK, msx_rom.BANK])

    def test_assemble_pads_to_a_power_of_two(self):
        rom = msx_rom.assemble(bytes(msx_rom.BANK), [bytes(msx_rom.BANK)] * 2)
        self.assertEqual(len(rom), 4 * msx_rom.BANK)

    def test_code_bank_needs_the_header_and_stays_in_page_1(self):
        image = {0x4000: 0x41, 0x4001: 0x42, 0x4010: 0xC9}
        bank, size = msx_rom.code_bank(image)
        self.assertEqual(bank[:2], b'AB')
        self.assertEqual(size, 0x11)
        with self.assertRaises(ValueError):
            msx_rom.code_bank({0x4000: 0x00, 0x4001: 0x00})

    def test_second_code_bank_is_read_from_the_banked_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            ihx = Path(tmp) / 'rom.ihx'
            ihx.write_text(':024018004142E5\n:020000040001F9\n:03400000010203B7\n:020000040000FA\n'
                           ':01CD0000C969\n:00000001FF\n')
            image = msx_rom.read_ihx(ihx)
        self.assertEqual(image[0x4018], 0x41)
        self.assertEqual(image[0xCD00], 0xC9)
        bank, size = msx_rom.banked_code(image, 1)
        self.assertEqual((bank[:3], size, len(bank)), (b'\1\2\3', 3, msx_rom.BANK))
        self.assertEqual(msx_rom.stream_order({'text': b'', 'pictures': b'', 'code1': b'', 'font': b''}),
                         ['code1', 'text', 'font', 'pictures'])

    def test_calls_between_the_code_banks_must_be_banked(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'far.rel').write_text('S _near Def0000\nS _helper Def0010\nS _there Ref0000\nS _there2 Ref0000\n')
            (tmp / 'code1.rel').write_text('S _there Def0000\nS _there2 Def0000\nS _near Ref0000\nS _ram Ref0000\n'
                                           'S _helper Ref0000\n')
            names = {'_near': 0x4100, 'b_near': 0, '_helper': 0x4200, '_there': 0x14000, 'b_there': 1,
                     '_there2': 0x14010, '_ram': 0xC000}
            objects = {tmp / 'far.rel': 'c', tmp / 'code1.rel': 'code1'}
            with self.assertRaisesRegex(ValueError, '_there2 in code bank 1'):
                msx_rom.check_banks(objects, names)
            names['b_there2'] = 1
            with self.assertRaisesRegex(ValueError, '_helper in bank 0'):
                msx_rom.check_banks(objects, names)
            names['b_helper'] = 0
            msx_rom.check_banks(objects, names)
            (tmp / 'ram.rel').write_text('S __divuint Ref0000\nS _near Ref0000\n')
            objects[tmp / 'ram.rel'] = 'ram'
            names['__divuint'] = 0x7E61
            with self.assertRaisesRegex(ValueError, "__divuint in bank 0 .SDCC's library"):
                msx_rom.check_banks(objects, names)
        with self.assertRaises(ValueError):
            msx_rom.code_bank({0x4000: 0x41, 0x4001: 0x42, 0x8000: 0})

    def test_c_values(self):
        self.assertEqual(msx_rom.c_value([1, 2]), '{1,2}')
        self.assertEqual(msx_rom.c_value(7), '7')

    @unittest.skipUnless(shutil.which('sdcc') and shutil.which('sdasz80'), 'SDCC is not installed')
    def test_runtime_builds(self):
        tokens = [('glyph', 1), ('para',)]
        with tempfile.TemporaryDirectory() as folder:
            streams, defines, _ = msx_text.build(Path(folder) / 'text', tokens, TextTest.GLYPHS, TextTest.NAMES)
            streams['pictures'] = msx_scene.stream([msx_scene.record(bytes(128 * 212), [(0, 0, 0)] * 16)])
            streams['figures'] = msx_figures.stream([])[0]
            defines.update(CURTAIN_MOST=3, CURTAIN_STEPS=1, CURTAIN_SCRIPT='{0,0}')
            defines['DISSOLVE_ROWS'] = list(msx_figures.dissolve_rows())
            streams['snow'] = msx_snow.build()
            defines.update(msx_snow.defines())
            streams['particles'] = bytes(msx_particles.defines()['PARTICLE_WORDS_AT']) + (0x8000).to_bytes(2, 'little')
            defines.update(msx_particles.defines())
            streams['blades'] = msx_blades.build()
            streams['shutter'] = msx_shutter.build()
            defines.update(msx_shutter.defines())
            defines.update(msx_blades.defines())
            roll = dict(rows=[0], pixel_frames={}, first_row_pixels=30, row_pixels=32, stop_pixels=10,
                        start_delay_frames=11, frames_per_pixel=3)
            streams['credits'], credits_defines, _ = msx_credits.pack(roll, [[(0, bytes(32))]])
            defines.update(credits_defines)
            defines['PALETTE'] = msx_picture.palette_bytes(msx_picture.TEXT_PALETTE)
            defines['FIVE_TO_THREE'] = msx_scene.five_to_three()
            streams['wave'] = bytes(128 * len(msx_wave.AMPLITUDES))
            defines.update(msx_wave.defines())
            defines['MORPH_MAPS'] = '{{' + ','.join(map(str, range(32))) + '}}'
            defines.update(NOISE_RECORD=0, NOISE_RAMP=14, NOISE_DELAY=121, NOISE_BRIGHTEN=44, NOISE_FIRST=2,
                           NOISE_SLOTS=11, NOISE_GROUND=1, NOISE_COLORS='{' + ','.join(['{7,1,4}'] * 15) + '}',
                           NOISE_OFFSETS='{' + ','.join(map(str, msx_noise.offsets())) + '}')
            defines['SEPIA_TONES'] = '{' + ','.join('{%d,%d,%d}' % (n, max(n - 1, 0), n * 3 // 4) for n in range(32)) + '}'
            streams['music'] = msx_music.pack([[bytes([0x0E, 0x20, msx_music.WAIT | 1])]])[0]
            defines.update(msx_music.defines(dict(songs=[dict(bank=0, offset=0)])))
            streams['pages'] = msx_save.table([(0, (1, 5, 0x100, 0), None, None, msx_save.NO_MASK)], [(0, 0x8000)])
            streams['sfx'] = msx_sfx.pack([msx_sfx.items([{8: 15}], None)])[0]
            defines.update(msx_sfx.defines(dict(sounds=[dict(msx_bank=0, msx_offset=0, msx_loop=None,
                                                             msx_channels=4)])))
            defines.update(PAGE_COUNT=1, PAGE_RECORD=msx_save.RECORD)
            report = msx_rom.build(Path(folder) / 'build', streams, defines)
            rom = (Path(folder) / 'build' / msx_rom.ROM_NAME).read_bytes()
        self.assertEqual(rom[:2], b'AB')
        self.assertEqual(len(rom), report['rom_bytes'])
        self.assertLess(report['code_bytes'], msx_rom.CODE_LIMIT - msx_rom.CODE_START)
        self.assertEqual(set(report['symbols']), {'_frames', '_ready', '_text_waits', '_text_done', '_fm_kind',
                                                  '_fm_slot', '_save_count', '_text_resumed', '_profile_waits',
                                                  '_culprit_called', '_culprit_answer', '_text_pc', '_text_bank', '_working'})


if __name__ == '__main__':
    unittest.main()
