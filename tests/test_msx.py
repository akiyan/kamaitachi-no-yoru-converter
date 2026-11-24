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
import msx_rom  # noqa: E402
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


class TextTest(unittest.TestCase):
    def glyph(self):
        rows = [0] * 16
        rows[2] = 0x8000                                   # top-left pixel of the 14-row box
        return (10, rows)

    def test_cell_draws_ink_and_shadow(self):
        cell = msx_text.cell(self.glyph()[1])
        self.assertEqual(len(cell), msx_text.GLYPH_W * msx_text.GLYPH_H)
        self.assertEqual(cell[0], msx_picture.TEXT_INK)
        self.assertEqual(cell[msx_text.GLYPH_W + 1], msx_picture.TEXT_SHADOW)
        self.assertEqual(sum(1 for p in cell if p), 2)

    def test_sample_stops_at_the_first_wait_and_wraps(self):
        glyphs = {1: self.glyph()}
        tokens = [('bg', 1, 0, 0, '$00:0000')] + [('glyph', 1)] * 30 + [('para',), ('glyph', 1)]
        records, count = msx_text.sample(tokens, glyphs, x0=16, right=60, limit=24)
        self.assertEqual(count, 24)
        self.assertEqual(len(records), 24 * msx_text.RECORD)
        positions = [(records[k] | records[k + 1] << 8, records[k + 2]) for k in range(0, len(records), msx_text.RECORD)]
        self.assertEqual(positions[:5], [(16, 16), (26, 16), (36, 16), (46, 16), (16, 34)])
        records, count = msx_text.sample(tokens[:5] + [('para',), ('glyph', 1)], glyphs)
        self.assertEqual(count, 4)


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
        streams = {'picture': bytes(128 * 212), 'glyphs': bytes(msx_text.RECORD)}
        defines = dict(PALETTE=[0] * 48, PICTURE_BYTES=128 * 212, GLYPH_COUNT=1, GLYPH_W=msx_text.GLYPH_W,
                       GLYPH_H=msx_text.GLYPH_H, GLYPH_RECORD=msx_text.RECORD)
        with tempfile.TemporaryDirectory() as folder:
            report = msx_rom.build(Path(folder) / 'build', streams, defines)
            rom = (Path(folder) / 'build' / msx_rom.ROM_NAME).read_bytes()
        self.assertEqual(rom[:2], b'AB')
        self.assertEqual(len(rom), report['rom_bytes'])
        self.assertLess(report['code_bytes'], msx_rom.CODE_LIMIT - msx_rom.CODE_START)
        self.assertEqual(set(report['symbols']), {'_frames', '_ready'})


if __name__ == '__main__':
    unittest.main()
