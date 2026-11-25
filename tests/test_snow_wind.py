from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common')]
import snow_wind  # noqa: E402


class SnowWindTest(unittest.TestCase):
    def test_table_words_are_displacements_a_frame(self):
        rom = bytearray(0x20000)
        at = snow_wind.lorom(*snow_wind.TABLE)
        words = [0x0307, 0x00FF, 0x01F7, 0xFFFE] + [0x0100] * (snow_wind.ENTRIES - 3)
        for k, w in enumerate(words):
            rom[at + 2 * k:at + 2 * k + 2] = w.to_bytes(2, 'little')
        winds = snow_wind.table(bytes(rom))
        self.assertEqual(len(winds), snow_wind.ENTRIES + 1)
        self.assertEqual(winds[:4], [(7, 3), (-1, 1), (-9, 2), (-2, 0)])

    def test_entry_changes_every_64_counts(self):
        # the forest adds 2 a frame: a new entry every 32 frames; the table wraps after 128
        self.assertEqual(snow_wind.entry(1888), 29)
        self.assertEqual(snow_wind.entry(1888 + 2 * 32 * 3), 32)
        self.assertEqual(snow_wind.entry(64 * 128 + 5), 0)
        self.assertEqual(snow_wind.start({'bank': 6, 'address': 0xC080}), 1888)
        self.assertEqual(snow_wind.start({'bank': 6, 'address': 0x834C}), 0)


if __name__ == '__main__':
    unittest.main()
