import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/common'))
import luma_tone  # noqa: E402


def bgr(r, g, b):
    return b << 10 | g << 5 | r


class LumaTone(unittest.TestCase):
    def rom(self, table):
        rom = bytearray(0x300000)
        at = (luma_tone.TABLE >> 16) * 0x8000 + (luma_tone.TABLE & 0x7FFF)
        for n, color in enumerate(table):
            rom[at + 2 * n:at + 2 * n + 2] = color.to_bytes(2, 'little')
        return bytes(rom)

    def test_entry_is_the_sources_even_offset_halved(self):
        # (5R + 10G + 2B) >> 3, made even ($03:C349), is the byte offset; the entry is half of it
        self.assertEqual(luma_tone.entry(0), 0)
        self.assertEqual(luma_tone.entry(bgr(9, 0, 0)), 2)            # 45 >> 3 = 5 -> 4 -> entry 2
        self.assertEqual(luma_tone.entry(bgr(0, 9, 0)), 5)            # 90 >> 3 = 11 -> 10 -> entry 5
        self.assertEqual(luma_tone.entry(bgr(31, 31, 31)), 32)        # 527 >> 3 = 65 -> 64: past the tones
        self.assertEqual(luma_tone.entry(bgr(31, 31, 15)), 30)        # 495 >> 3 = 61 -> 60 -> entry 30
        self.assertEqual(max(luma_tone.entry(bgr(r, g, b)) for r in range(32) for g in range(32) for b in range(32)),
                         luma_tone.ENTRIES - 1)

    def test_extract_reads_the_table_and_tone_looks_it_up(self):
        table = [bgr(n, max(n - 1, 0), n * 3 // 4) for n in range(32)] + [0]
        rom = self.rom(table)
        self.assertEqual(luma_tone.extract(rom), table)
        self.assertEqual(luma_tone.tone(rom, bgr(0, 9, 0)), table[5])

    def test_define_and_image_take_entry_32_as_31(self):
        table = [bgr(n, max(n - 1, 0), n * 3 // 4) for n in range(32)] + [0]
        rom = self.rom(table)
        self.assertTrue(luma_tone.define(rom).startswith('{{0,0,0},{1,0,0},{2,1,1},'))
        self.assertEqual(luma_tone.define(rom).count('{'), 33)
        # white reaches entry 32, past the tones: taken as 31, not as the black past the table
        picture = [[[255, 255, 255], [0, 0, 0], [0, 255 * 9 / 31, 0]]]
        toned = luma_tone.image(picture, rom)
        self.assertEqual([round(v * 31 / 255) for v in toned[0][0]], [31, 30, 23])
        self.assertEqual([round(v * 31 / 255) for v in toned[0][1]], [0, 0, 0])
        self.assertEqual([round(v * 31 / 255) for v in toned[0][2]], [5, 4, 3])     # green 9: entry 5

    def test_a_short_rom_stops(self):
        with self.assertRaises(ValueError):
            luma_tone.extract(bytes(0x1000))


if __name__ == '__main__':
    unittest.main()
