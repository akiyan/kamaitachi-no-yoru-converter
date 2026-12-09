"""Picture effects $1B/$1C: the lines the window hides a side, read out of the ROM, on synthetic data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/common'))
import slit_band  # noqa: E402

CLOSE = (0, 8, 16, 32, 64, 96, 112)
OPEN = (112, 96, 64, 32, 12)


def at(address):
    return (address >> 16) * 0x8000 + (address & 0x7FFF)


def image(close=CLOSE, open_=OPEN):
    rom = bytearray(0x400000)
    for address, words in ((slit_band.CLOSE, close), (slit_band.OPEN, open_)):
        for index, word in enumerate(tuple(words) + (0x8000,)):
            rom[at(address) + 2 * index] = word & 0xFF
            rom[at(address) + 2 * index + 1] = word >> 8
    return bytes(rom)


class Tables(unittest.TestCase):
    def test_both_tables_end_at_the_negative_word(self):
        band = slit_band.extract(image())
        self.assertEqual(list(CLOSE), band['close'])
        self.assertEqual(list(OPEN), band['open'])
        self.assertEqual(slit_band.HALF, band['half'])

    def test_a_close_that_does_not_shut_the_picture_is_refused(self):
        with self.assertRaises(ValueError):
            slit_band.extract(image(close=CLOSE[:-1]))

    def test_an_open_that_does_not_start_shut_is_refused(self):
        with self.assertRaises(ValueError):
            slit_band.extract(image(open_=OPEN[1:]))

    def test_more_lines_than_the_screen_has_is_refused(self):
        with self.assertRaises(ValueError):
            slit_band.steps(image(close=CLOSE[:-1] + (slit_band.HALF + 1,)), slit_band.CLOSE)

    def test_a_table_with_no_end_is_refused(self):
        rom = bytearray(image())
        for index in range(slit_band.LIMIT + 2):
            rom[at(slit_band.OPEN) + 2 * index] = 0x10
            rom[at(slit_band.OPEN) + 2 * index + 1] = 0
        with self.assertRaises(ValueError):
            slit_band.steps(bytes(rom), slit_band.OPEN)


if __name__ == '__main__':
    unittest.main()
