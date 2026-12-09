"""Picture effects $40 and $31 read out of the ROM's handlers (converter/md/flashes.py), on synthetic code."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/md'))
import flashes  # noqa: E402


def write(rom, at, data):
    offset = flashes.lorom(*at)
    rom[offset:offset + len(data)] = data


def jsl(target):
    return bytes([0x22, target & 0xFF, target >> 8 & 0xFF, target >> 16])


def image(counts=(2, 5, 2, 40, 0), dark=0x0000, colour=0x7FFF, first=0x0110, size=0xF0):
    """A ROM that holds both handlers' instructions where the reader looks for them."""
    rom = bytearray(0x400000)
    spec = flashes.EFFECTS[0x31]
    write(rom, spec['dark_at'], bytes([0xA9, dark & 0xFF, dark >> 8]))
    write(rom, spec['dark_fill_at'], jsl(flashes.FILL))
    write(rom, spec['save_at'], jsl(flashes.SAVE))
    write(rom, spec['table_at'], bytes([0xBF, 0x54, 0x8F, 0x03]))
    write(rom, spec['frames_at'], jsl(flashes.WAIT_FRAMES))
    write(rom, spec['white_at'], bytes([0x20, flashes.WHITE & 0xFF, flashes.WHITE >> 8]))
    write(rom, spec['restore_at'], jsl(flashes.RESTORE))
    write(rom, spec['colour_at'], bytes([0xA9, colour & 0xFF, colour >> 8]))
    write(rom, spec['first_at'], bytes([0xA2, first & 0xFF, first >> 8]))
    write(rom, spec['bytes_at'], bytes([0xA0, size & 0xFF, size >> 8]))
    write(rom, spec['fill_at'], jsl(flashes.FILL))
    write(rom, (0x03, 0x8F54), bytes(counts))
    return bytes(rom)


class Strobe(unittest.TestCase):
    def test_the_table_is_read_in_pairs_up_to_its_zero(self):
        strobe = flashes.numbers(image(), 0x31)
        self.assertEqual([[2, 5], [2, 40]], strobe['steps'])
        self.assertEqual('table', strobe['kind'])
        self.assertEqual(0, strobe['dark'])
        self.assertEqual(0x7FFF, strobe['colour'])
        self.assertEqual(8, strobe['first'])          # colour 8 of the palette, not its byte
        self.assertEqual(120, strobe['colours'])

    def test_a_table_that_does_not_pair_up_is_refused(self):
        with self.assertRaises(ValueError):
            flashes.numbers(image(counts=(2, 5, 2, 0)), 0x31)

    def test_a_table_with_no_end_is_refused(self):
        with self.assertRaises(ValueError):
            flashes.numbers(image(counts=(2, 5) * (flashes.STEPS + 1)), 0x31)

    def test_code_that_is_not_the_handler_is_refused(self):
        for field in ('dark_fill_at', 'save_at', 'frames_at', 'white_at', 'restore_at'):
            rom = bytearray(image())
            write(rom, flashes.EFFECTS[0x31][field], bytes([0xEA, 0xEA, 0xEA, 0xEA]))
            with self.assertRaises(ValueError, msg=field):
                flashes.numbers(bytes(rom), 0x31)


if __name__ == '__main__':
    unittest.main()
