from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_video as video  # noqa: E402
import gg_logo  # noqa: E402
import gg_rom  # noqa: E402


def frame_from(values, palette=0, scroll=0, cram=None):
    """A Frame showing a (144, 256) ring of 4-bit values; non-blank cells use the palette."""
    tiles = video.ring_tiles(values)
    cells = {}
    for row in range(video.HEIGHT // 8):
        for column in range(32):
            tile = tiles[row, column].tobytes()
            cells[(row + video.ROWS.start, column)] = (tile, palette if tile != video.BLANK else 0)
    return video.Frame(cells, cram or list(range(32)), scroll)


def shown(commands):
    """The window of every replayed frame as CRAM indices."""
    return [video.render(*state) for state in video.replay(commands)]


class TileTests(unittest.TestCase):
    def test_tile_round_trip_and_planes(self):
        pixels = np.arange(64).reshape(8, 8) % 16
        data = video.tile_bytes(pixels)
        self.assertEqual(len(data), 32)
        self.assertTrue(np.array_equal(video.tile_pixels(data), pixels))
        # Row 0 is 0-7: plane 0 holds the odd pixels, plane 3 none of them.
        self.assertEqual(data[:4], bytes([0b01010101, 0b00110011, 0b00001111, 0]))

    def test_ring_tiles_matches_single_tiles(self):
        values = np.random.default_rng(1).integers(0, 16, (16, 24))
        tiles = video.ring_tiles(values)
        self.assertEqual(tiles.shape, (2, 3, 32))
        self.assertEqual(tiles[1, 2].tobytes(), video.tile_bytes(values[8:16, 16:24]))


class ColorTests(unittest.TestCase):
    def test_quantize_brightness_and_levels(self):
        self.assertEqual(video.quantize([31, 31, 31]).tolist(), [15, 15, 15])
        self.assertEqual(video.quantize([31, 0, 16], 0).tolist(), [0, 0, 0])
        # 5-bit 16 shows as 132; the nearest 4-bit level is 8 (shown as 140).
        self.assertEqual(int(video.quantize([16, 0, 0])[0]), 8)
        self.assertEqual(int(video.color_word([1, 2, 3])), 0x321)
        self.assertEqual(video.word_rgb(0xF00).tolist(), [0, 0, 255])


class EncoderTests(unittest.TestCase):
    def test_scrolled_lines_replay_exactly(self):
        ring = np.zeros((video.HEIGHT, 256), dtype=np.int64)
        ring[40:72] = np.random.default_rng(2).integers(0, 16, (32, 256))
        frames, wanted = [], []
        for step in range(4):
            scroll = [(4 * step * (1 if y % 2 else -1)) & 255 for y in range(video.HEIGHT)]
            frames.append(frame_from(ring, scroll=scroll))
            x = np.arange(video.WINDOW_X, video.WINDOW_X + video.WIDTH)
            wanted.append(ring[np.arange(video.HEIGHT)[:, None], (x[None, :] - np.array(scroll)[:, None]) & 255])
        commands, costs = video.Encoder(budget=10 ** 9).encode(frames)
        for got, want in zip(shown(commands), wanted):
            self.assertTrue(np.array_equal(got, want))
        # Only the first frame writes VRAM; the others change the scroll (and turn on line interrupts).
        self.assertTrue(all(isinstance(c[0], str) for cmds in commands[1:] for c in cmds))
        self.assertIn(('reg', 0, video.REG0 | video.REG0_LINE_IRQ), commands[1])

    def test_budget_spreads_uploads_over_earlier_frames(self):
        blank = np.zeros((video.HEIGHT, 256), dtype=np.int64)
        busy = blank.copy()
        busy[0:32] = np.random.default_rng(3).integers(1, 16, (32, 256))
        frames = [frame_from(blank)] * 12 + [frame_from(busy)]
        budget = video.VBLANK_BUDGET
        commands, costs = video.Encoder(budget=budget).encode(frames)
        self.assertLessEqual(max(costs), budget)
        self.assertTrue(np.array_equal(shown(commands)[-1], busy[:, video.WINDOW_X:video.WINDOW_X + video.WIDTH]))
        uploads = [sum(len(c[1]) // 32 for c in cmds if not isinstance(c[0], str) and (c[0] & 0x3FFF) < 0x3800)
                   for cmds in commands]
        self.assertGreater(sum(uploads[:-1]), 0)
        with self.assertRaises(ValueError):
            video.Encoder(budget=budget).encode([frame_from(blank), frame_from(busy)])

    def test_palette_bit_and_cram_writes(self):
        values = np.zeros((video.HEIGHT, 256), dtype=np.int64)
        values[0:8, 48:56] = 3
        cram = [0] * 16 + [0x0F0] * 16
        commands, _ = video.Encoder().encode([frame_from(values, palette=1, cram=cram)])
        vram, ram, scroll = next(video.replay(commands))
        self.assertEqual(int(video.render(vram, ram, scroll)[0, 0]), 16 + 3)
        self.assertEqual(ram[32:34], bytes([0xF0, 0x00]))


class StreamTests(unittest.TestCase):
    def test_frames_stay_inside_a_bank(self):
        frames = [[(0x4000, bytes(200))], [(0x4000, bytes(200))], [('uniform', b'\x05')]]
        stream, offsets = video.serialize(frames, bank_size=256)
        self.assertEqual(offsets, [0, 256, 256 + 205])
        self.assertEqual(stream[205:207], video.NEXT_BANK.to_bytes(2, 'little'))
        self.assertEqual(stream[256:259], bytes([0x00, 0x40, 200]))
        self.assertEqual(stream[-5:], bytes([2, 0, 5, 0, 0]))


class LogoTests(unittest.TestCase):
    def test_split_palettes_keeps_cells_whole(self):
        cells = {frozenset(range(1, 12)), frozenset(range(20, 30)), frozenset(range(1, 9)) | frozenset(range(20, 28))}
        with self.assertRaises(ValueError):
            gg_logo.split_palettes(cells)
        first, second = gg_logo.split_palettes({frozenset(range(1, 12)), frozenset(range(20, 30))})
        self.assertTrue(set(range(1, 12)) <= set(first) or set(range(1, 12)) <= set(second))
        self.assertLessEqual(max(len(first), len(second)), gg_logo.PALETTE_SLOTS)


class RomTests(unittest.TestCase):
    def test_intel_hex_and_header(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'a.ihx'
            path.write_text(':0300100001020300\n:00000001FF\n')
            image = gg_rom.read_ihx(path)
        self.assertEqual(bytes(image[0x10:0x13]), b'\x01\x02\x03')
        rom = bytearray(0x8000)
        rom[0] = 7
        gg_rom.header(rom)
        self.assertEqual(bytes(rom[0x7FF0:0x7FF8]), b'TMR SEGA')
        self.assertEqual(rom[0x7FFA] | rom[0x7FFB] << 8, 7)
        self.assertEqual(rom[0x7FFF], 0x7C)


if __name__ == '__main__':
    unittest.main()
