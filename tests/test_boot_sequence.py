from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md'), str(ROOT / 'targets/md/engine/scripts')]
from sfc_bus import Bus  # noqa: E402
from build_logo import md_words, split_palettes, tile_words, unpack  # noqa: E402
from port_route import boot_program  # noqa: E402
import compile_port  # noqa: E402

ROM = bytes(0x8000 * 4)


class BusTests(unittest.TestCase):
    def test_vram_port_increment_and_remap(self):
        bus = Bus(ROM)
        bus.write(0x2115, 0x80)           # increment after the high byte
        bus.write(0x2116, 0x00)
        bus.write(0x2117, 0x10)
        for value in (1, 2, 3, 4):
            bus.write(0x2118 + (value + 1) % 2, value)
        self.assertEqual(bytes(bus.vram[0x2000:0x2004]), bytes([1, 2, 3, 4]))
        bus.write(0x2115, 0x01)           # increment by 32 words after the low byte
        bus.write(0x2116, 0x00)
        bus.write(0x2117, 0x00)
        bus.write(0x2118, 9)
        bus.write(0x2118, 8)
        self.assertEqual((bus.vram[0], bus.vram[64]), (9, 8))
        bus.write(0x2115, 0x04)           # 2bpp remap: word $0001 -> $0008
        bus.write(0x2116, 0x01)
        bus.write(0x2118, 7)
        self.assertEqual(bus.vram[0x10], 7)

    def test_cgram_and_oam_latches(self):
        bus = Bus(ROM)
        bus.write(0x2121, 3)
        bus.write(0x2122, 0x34)
        bus.write(0x2122, 0xF2)           # bit 15 is not stored
        self.assertEqual(bytes(bus.cgram[6:8]), bytes([0x34, 0x72]))
        bus.write(0x2102, 1)
        bus.write(0x2103, 0)
        for value in (5, 6, 7):
            bus.write(0x2104, value)
        self.assertEqual(bytes(bus.oam[2:4]), bytes([5, 6]))
        bus.write(0x2103, 1)              # high table, written directly
        bus.write(0x2102, 0)
        bus.write(0x2104, 0xAA)
        self.assertEqual(bus.oam[0x200], 0xAA)

    def test_dma_modes_and_math(self):
        bus = Bus(ROM)
        bus.wram[0x100:0x104] = bytes([1, 2, 3, 4])
        bus.write(0x2115, 0x80)
        for offset, value in enumerate((0x01, 0x18, 0x00, 0x01, 0x7E, 0x04, 0x00)):
            bus.write(0x4300 + offset, value)
        bus.write(0x420B, 1)
        self.assertEqual(bytes(bus.vram[0:4]), bytes([1, 2, 3, 4]))
        self.assertEqual(bus.dma[5] | bus.dma[6] << 8, 0)
        for offset, value in enumerate((0x08, 0x22, 0x00, 0x01, 0x7E, 0x04, 0x00)):
            bus.write(0x4310 + offset, value)
        bus.write(0x2121, 0)
        bus.write(0x420B, 2)              # fixed source: four writes of 1
        self.assertEqual(bytes(bus.cgram[0:4]), bytes([1, 1, 1, 1]))
        bus.write(0x4202, 12)
        bus.write(0x4203, 11)
        self.assertEqual(bus.read(0x4216) | bus.read(0x4217) << 8, 132)
        bus.write(0x4204, 100)
        bus.write(0x4205, 0)
        bus.write(0x4206, 7)
        self.assertEqual((bus.read(0x4214), bus.read(0x4216)), (14, 2))

    def test_hdma_table_lines(self):
        bus = Bus(ROM)
        table = bytes([3, 0x10, 0x00, 0x82, 0x20, 0x01, 0x30, 0x01, 0])
        bus.wram[0x200:0x200 + len(table)] = table
        for offset, value in enumerate((0x02, 0x0D, 0x00, 0x02, 0x00)):
            bus.write(0x4340 + offset, value)
        self.assertIsNone(bus.hdma_lines(4, 8))
        bus.write(0x420C, 0x10)
        lines = bus.hdma_lines(4, 8)
        self.assertEqual(lines[:3], [(0x10, 0x00)] * 3)
        self.assertEqual(lines[3:5], [(0x20, 0x01), (0x30, 0x01)])
        self.assertEqual(lines[5:], [(0x30, 0x01)] * 3)


class LogoConversionTests(unittest.TestCase):
    def test_tile_words_round_trip_and_colors(self):
        pixels = np.arange(64).reshape(8, 8) % 16
        self.assertTrue(np.array_equal(unpack(tile_words(pixels)), pixels))
        self.assertEqual(int(md_words(np.array([31, 0, 16]))), (3 << 9) | (7 << 1))

    def test_palette_split_keeps_every_cell_in_one_palette(self):
        cells = {frozenset(range(1, 11)), frozenset(range(8, 18)), frozenset({1, 2})}
        first, second, _ = split_palettes(cells, slots=15)
        for cell in cells:
            self.assertTrue(cell <= set(first) or cell <= set(second))
        with self.assertRaises(ValueError):
            split_palettes({frozenset(range(1, 17))}, slots=15)


class LauncherTests(unittest.TestCase):
    def test_copyright_program_stops_at_the_title(self):
        def control(token, *values):
            return dict(token=token, arguments=[dict(value=v) for v in values])
        boot = dict(events=[control(0x1040, 2), control(0x1027, 122, 125), control(0x1041, 47), control(0x104E, 180),
                            control(0x103B, 37), control(0x1028, 119), control(0x1000, 1), control(0x103B, 2),
                            control(0x1044, 40, 48)])
        backgrounds = dict(resources=[dict(sfc_id=125, md_id=4, source_fade_max=27)])
        ops = compile_port.OPS
        self.assertEqual(boot_program(boot, backgrounds, ops), [
            ops['BG'], 4, ops['FADEIN'], 0x4000 | 27 << 7 | 122, ops['WAIT'], 180,
            ops['FADEOUT'], 0x4000 | 26 << 7 | 119, ops['WAIT'], 10])
        with self.assertRaises(ValueError):
            boot_program(dict(events=boot['events'][:3]), backgrounds, ops)


if __name__ == '__main__':
    unittest.main()
