from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_rom  # noqa: E402


def record(kind, address, data):
    body = bytes([len(data), address >> 8, address & 0xFF, kind]) + bytes(data)
    return ':' + (body + bytes([-sum(body) & 0xFF])).hex().upper()


class ReadIhxTest(unittest.TestCase):
    def test_banked_code_lands_in_its_bank(self):
        # Slot 0 and bank 1 as linked; bank 2's code linked at $24000 (PROFILE_LINK) goes to the ROM's $8000.
        lines = [record(0, 0x0000, [1, 2]), record(0, 0x4000, [3]),
                 record(4, 0, [gg_rom.PROFILE_LINK >> 24 & 0xFF, gg_rom.PROFILE_LINK >> 16 & 0xFF]),
                 record(0, 0x4000, [4, 5]), record(1, 0, [])]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rom.ihx'
            path.write_text('\n'.join(lines) + '\n')
            image = gg_rom.read_ihx(path)
        self.assertEqual(bytes(image[:2]), b'\1\2')
        self.assertEqual(image[0x4000], 3)
        self.assertEqual(bytes(image[gg_rom.PROFILE_CODE_BANK * gg_rom.BANK:][:2]), b'\4\5')
        self.assertEqual(len(image), gg_rom.PROFILE_CODE_BANK * gg_rom.BANK + 2)

    def test_banked_code_outside_slot_1(self):
        lines = [record(4, 0, [0, 2]), record(0, 0x8000, [1]), record(1, 0, [])]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rom.ihx'
            path.write_text('\n'.join(lines) + '\n')
            with self.assertRaises(ValueError):
                gg_rom.read_ihx(path)


class BankLimitTest(unittest.TestCase):
    def test_a_rom_past_the_mappers_banks_stops_the_build(self):
        """The bank registers take a byte: bank 256 is read as bank 0, so a ROM that needs more cannot
        reach its last banks (the bookmark's were read as the font's, 2026-12-12)."""
        gg_rom.check_banks(gg_rom.BANKS)
        with self.assertRaisesRegex(ValueError, '176 KiB too much'):
            gg_rom.check_banks(gg_rom.BANKS + 11)


if __name__ == '__main__':
    unittest.main()
