"""Synthetic checks: run this script with the converter venv after gg/build.py."""
from pathlib import Path
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / 'converter/gg')]
import gg_player  # noqa: E402


def vgm(a, b):
    header = bytearray(0x80)
    header[:4] = b'Vgm '
    header[0x34] = 0x80 - 0x34
    header[0x1c] = 0x83 - 0x1c  # loop on the second frame
    return bytes(header) + bytes([0x50, a, 0x62, 0x50, b, 0x62, 0x66])


class GameGearPlayer(unittest.TestCase):
    def test_intro_loop_and_stop(self):
        track = dict(song=1, display='TEST', data=vgm(0x93, 0x94), seconds=1, ends=False)
        rom = gg_player.build([dict(track, intro_data=vgm(0x91, 0x92), intro_seconds=1 / 60),
                               dict(track, ends=True)])
        self.assertEqual(len(rom), 0x10000)
        self.assertEqual(rom[0x7ff0:0x7ff8], b'TMR SEGA')
        self.assertEqual(struct.unpack_from('<H', rom, 0x7ffa)[0], sum(rom[:0x7ff0]) % 65536)
        self.assertEqual(rom[0x4014:0x4017], bytes([2, 90, 1]))  # count, auto-start delay, album
        table, = struct.unpack_from('<H', rom, 0x400c)
        bank, start, loop_bank, loop = struct.unpack_from('<BHBH', rom, table)
        self.assertEqual((bank, start, loop_bank), (2, 0x8000, 2))
        self.assertEqual(rom[start:loop], bytes([0x91, 1, 0x93, 1]))
        self.assertEqual(rom[loop], 0x94)
        self.assertEqual(rom[table + 8 + 3], 0xff)

    def test_bad_intro(self):
        with self.assertRaisesRegex(ValueError, 'outside the intro'):
            gg_player.build([dict(song=1, display='TEST', data=vgm(0x91, 0x92), ends=False,
                                  intro_data=vgm(0x91, 0x92), intro_seconds=10)])


if __name__ == '__main__':
    unittest.main()
