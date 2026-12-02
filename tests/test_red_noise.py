"""Picture effect $1D: its ROM data, its tables and its compilation, on synthetic data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'targets/md/engine/scripts'), str(ROOT / 'converter/md')]
import compile_port  # noqa: E402
import noise_tables  # noqa: E402
import red_noise  # noqa: E402
from port_route import extract  # noqa: E402


class RedNoiseTest(unittest.TestCase):
    def test_rom_data(self):
        rom = bytearray(0x300000)
        at = red_noise.lorom(*red_noise.RAMP)
        rom[at:at + 4] = bytes([0x01, 0x00, 0x02, 0x04])
        at = red_noise.lorom(*red_noise.TILEMAP)
        rom[at:at + 2] = (0xE0EF).to_bytes(2, 'little')
        data = red_noise.extract(bytes(rom))
        self.assertEqual(data['ramp'][:2], [0x0001, 0x0402])
        self.assertEqual(data['tilemap'][0], 0xE0EF)
        self.assertEqual(noise_tables.md_attribute(0xE0EF), 1 << 13 | 1 << 12 | 1 << 11 | 0xEF)

    def test_people_cells(self):
        base = [noise_tables.md_attribute(0x4000 | (c % 256)) for c in range(896)]    # all h-flipped
        figures = [[False] * 256 for _ in range(224)]
        for y in range(8):
            for x in range(8): figures[y][x] = True                                  # cell 0 whole
        figures[8][32] = True                                                        # cell 36: its top-left pixel
        words, edges = noise_tables.scene(base, figures)
        self.assertEqual(words[:2], [1, 0])                                          # cell 0 is black
        self.assertEqual(edges, 1)
        self.assertEqual(words[3], 36)
        self.assertEqual(words[4] >> 8, 0x01)                     # the tile is flipped: its right pixel
        index = 3 + 5                                                     # after the edge entry
        self.assertEqual(words[index + 36] + 1, words[index + 37])                   # tile 36 has slot 0

    def test_solid_fills_the_checkerboard(self):
        masks = [(0, [0b10101010, 0b01010101] * 4)]
        figures = noise_tables.solid(masks)
        self.assertTrue(all(figures[y][x] for y in range(1, 7) for x in range(1, 7)))

    def test_compile_start_and_stop(self):
        events = []
        def cmd(token, *args):
            events.append(dict(node='t', event=dict(op='control', token=token, arguments=[dict(value=v) for v in args],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
        def text():
            events.append(dict(node='t', event=dict(op='text', text='x', glyph_codes=[1],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
        cmd(0x1027, 127, 5); text(); cmd(0x1028, 122); cmd(0x103A, 29); text(); cmd(0x103A, 34); cmd(0x1028, 127)
        cmd(0x103A, 0); cmd(0x1027, 127, 5); text()
        pages, deferred, program, _, *_ = extract(dict(names={}, events=events), dict(resources=[dict(sfc_id=5, md_id=0)]),
                                                 compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = compile_port.OPS
        self.assertEqual([arg for op, arg in zip(program[::2], program[1::2]) if op == ops['PORT_NOISE']], [1, 0])
        self.assertIn(1, [p['scene']['noise'] for p in pages])


if __name__ == '__main__':
    unittest.main()
