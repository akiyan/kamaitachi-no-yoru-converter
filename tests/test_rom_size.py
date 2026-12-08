"""The size a build reports is also given in Mbit (2026-12-08, the user)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common')]
import rom_size  # noqa: E402


class RomSizeTest(unittest.TestCase):
    def test_a_whole_number_of_megabits_is_said_without_a_decimal(self):
        self.assertEqual(rom_size.mbit(13_107_200), 100)        # the Mega Drive's cipher-story build
        self.assertEqual(rom_size.mbit(11_010_048), 84)         # its default build
        self.assertEqual(rom_size.mbit(0x100000), 8)
        self.assertEqual(rom_size.said(13_107_200), '100 Mbit (13,107,200 bytes)')

    def test_a_size_between_two_megabits_keeps_one_decimal(self):
        self.assertEqual(rom_size.mbit(rom_size.MBIT + rom_size.MBIT // 2), 1.5)
        self.assertEqual(rom_size.said(196_608), '1.5 Mbit (196,608 bytes)')
        self.assertEqual(rom_size.mbit(100_000), 0.8)


if __name__ == '__main__':
    unittest.main()
