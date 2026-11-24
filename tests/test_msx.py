"""MSX target, stage M0: SCREEN5 packing, glyph cells and the ASCII16 ROM layout (synthetic data)."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/msx')]
import font_source  # noqa: E402
import msx_picture  # noqa: E402
import msx_music  # noqa: E402
import msx_rom  # noqa: E402
import msx_scene  # noqa: E402
import msx_text  # noqa: E402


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
        self.assertEqual(data[k * msx_text.RECORD + 2:k * msx_text.RECORD + 4], bytes([0x80, 0]))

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

    def test_stamp_draws_ink_and_shadow(self):
        screen = {}
        font = self.font([('glyph', 1)])
        msx_text.stamp(screen, font, 1, 20, 13)
        y = 13 - msx_picture.CROP_TOP
        self.assertEqual(screen, {(20, y): 15, (21, y): 14, (20, y + 1): 14, (21, y + 1): 14})

    def test_choice_shows_every_alternative_and_the_selected_one_in_pink(self):
        options = [(0x41, [('glyph', 1)]), (0x41, [('glyph', 2)])]
        layout, shots = self.layout([('choice', 1, options)])
        shot, cursor = shots[0]
        self.assertEqual(cursor, (msx_text.CURSOR_ARROW, msx_text.CURSOR_X, 13 + 23))
        y = 13 + 23 - msx_picture.CROP_TOP
        self.assertEqual(shot[(msx_text.LABEL_X, y)], msx_text.TEXT_SELECTED)
        self.assertEqual(shot[(msx_text.OPTION_X, y)], msx_text.TEXT_SELECTED)
        self.assertEqual(shot[(msx_text.LABEL_X, y - 23)], 15)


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
        at = msx_scene.LEVELS_AT
        self.assertEqual(data[at:at + 3], bytes([31, 0, 0]))
        self.assertEqual(data[at + 39], 31)

    def test_pictures_in_order_of_first_use(self):
        tokens = [('bg', 5, 122, True), ('bg', 2, 122, True), ('bg', 5, 122, True)]
        self.assertEqual(msx_scene.pictures(tokens), [5, 2])

    def test_program_picture_ops(self):
        tokens = [('bg_out', 122, True, '$00:0000'), ('bg', 5, 111, False, '$00:0000')]
        code = msx_text.program(tokens, msx_text.Font({}, set()), {5: 3})
        self.assertEqual(code, bytes([msx_text.FADE_OUT, 122 | msx_text.FADE_SYNC, msx_text.PICTURE, 3, 111,
                                      msx_text.END]))
        self.assertEqual(msx_text.program(tokens, msx_text.Font({}, set())), bytes([msx_text.END]))


def smf(division, *tracks):
    out = b'MThd' + (6).to_bytes(4, 'big') + (1).to_bytes(2, 'big') + len(tracks).to_bytes(2, 'big') \
        + division.to_bytes(2, 'big')
    for events in tracks:
        body = b''.join(events) + bytes([0, 0xFF, 0x2F, 0])
        out += b'MTrk' + len(body).to_bytes(4, 'big') + body
    return out


class MusicTest(unittest.TestCase):
    def test_events_with_the_tempo_map(self):
        # 480 ticks a quarter; 120 bpm, then 60 bpm from tick 480
        tempo = [bytes([0, 0xFF, 0x51, 3]) + (500000).to_bytes(3, 'big'),
                 bytes([0x83, 0x60, 0xFF, 0x51, 3]) + (1000000).to_bytes(3, 'big')]
        notes = [bytes([0, 0x90, 60, 100]), bytes([0x83, 0x60, 62, 100]),    # running status
                 bytes([0x83, 0x60, 0x80, 60, 0]), bytes([0, 0xF0, 3, 0x7E, 0x7F, 0xF7])]
        events = msx_music.frame_events(smf(480, tempo, notes), fps=60)
        self.assertEqual(events, [(0, bytes([0x90, 60, 100])), (30, bytes([0x90, 62, 100])),
                                  (90, bytes([0x80, 60, 0])), (90, bytes([0xF0, 0x7E, 0x7F, 0xF7]))])

    def test_groups_start_with_a_status(self):
        items = msx_music.groups([(0, bytes([0x90, 60, 100])), (0, bytes([0x90, 62, 100])),
                                  (2, bytes([0x90, 64, 100])), (300, bytes([0x80, 64, 0]))])
        self.assertEqual(items[0], bytes([0, 5, 0x90, 60, 100, 62, 100]))
        self.assertEqual(items[1], bytes([2, 3, 0x90, 64, 100]))
        self.assertEqual(items[2], bytes([msx_music.WAIT_MAX, 0]))      # 298 frames: 253 and 45
        self.assertEqual(items[3], bytes([298 - msx_music.WAIT_MAX, 3, 0x80, 64, 0]))

    def test_pack_ends_songs_and_keeps_groups_in_a_bank(self):
        big = bytes([0, 255]) + bytes(255)
        data, starts = msx_music.pack([[big] * 70, [bytes([0, 0])]])
        self.assertEqual(starts[0], (0, 0))
        self.assertEqual(data[63 * 257], msx_music.NEXT_BANK)      # a 64th group would end past the bank
        self.assertEqual(starts[1][0], 1)
        self.assertEqual(data[starts[1][0] * msx_music.BANK + starts[1][1] - 1], msx_music.LOOP)

    def test_program_music_ops(self):
        tokens = [('audio', 0x1041, [0, 1]), ('audio', 0x1040, [3]), ('audio', 0x1044, [16, 1])]
        commands = [('play', 4, 300), None, ('fade', 0, 90, 1)]
        code = msx_text.program(tokens, msx_text.Font({}, set()), music=commands)
        self.assertEqual(code, bytes([msx_text.MUSIC, 4, 1, 44, msx_text.MUSIC_FADE, 0, 0, 90, 1, msx_text.END]))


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
            streams['pictures'] = msx_scene.record(bytes(128 * 212), [(0, 0, 0)] * 16)
            defines['PALETTE'] = msx_picture.palette_bytes(msx_picture.TEXT_PALETTE)
            defines['FIVE_TO_THREE'] = msx_scene.five_to_three()
            streams['music'] = msx_music.pack([[bytes([0, 3, 0x90, 60, 100])]])[0]
            defines.update(msx_music.defines(dict(songs=[dict(bank=0, offset=0)])))
            report = msx_rom.build(Path(folder) / 'build', streams, defines)
            rom = (Path(folder) / 'build' / msx_rom.ROM_NAME).read_bytes()
        self.assertEqual(rom[:2], b'AB')
        self.assertEqual(len(rom), report['rom_bytes'])
        self.assertLess(report['code_bytes'], msx_rom.CODE_LIMIT - msx_rom.CODE_START)
        self.assertEqual(set(report['symbols']), {'_frames', '_ready', '_text_waits', '_text_done'})


if __name__ == '__main__':
    unittest.main()
