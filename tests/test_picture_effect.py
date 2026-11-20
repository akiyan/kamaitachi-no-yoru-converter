"""Picture effect $30 decoding and the curtain asset layout, on synthetic data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'decoder/tools'), str(ROOT / 'converter/md')]
import picture_effect_30 as effect  # noqa: E402
from build_route_backgrounds import curtain_backgrounds, curtain_files  # noqa: E402


class Decompress(unittest.TestCase):
    def test_literals_and_back_references(self):
        rom = bytearray(0x10000)
        start = effect.lorom(0x018000)
        stream = bytes([
            0x03, 1, 2, 3,          # three literal bytes
            0xFD, 0x02,             # 3 bytes back, copy 3
            0x00, 0xFA, 0xFF, 0x01,  # word -6 (bit 15), copy 2
            0x00, 0x04, 0x00, 0x00, 0x00,  # word 4 back, copy 1
            0x00, 0x00, 0x00,       # end
        ])
        rom[start:start + len(stream)] = stream
        self.assertEqual(effect.decompress(bytes(rom), 0x018000), bytes([1, 2, 3, 1, 2, 3, 1, 2, 2]))

    def test_reference_before_start_is_rejected(self):
        rom = bytearray(0x10000)
        start = effect.lorom(0x018000)
        rom[start:start + 2] = bytes([0xFF, 0x00])
        with self.assertRaises(ValueError):
            effect.decompress(bytes(rom), 0x018000)


class CurtainAsset(unittest.TestCase):
    def test_route_detection(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[event(0x1027, 127, 38), event(0x1027, 127, 45), event(0x103A, 48), event(0x103A, 0)])
        self.assertEqual(curtain_backgrounds(route), {45})

    def test_runs_and_tiles(self):
        sides = {'left': [5, 6, 40], 'right': [7]}
        tiles = []
        for side in ('left', 'right'):
            for state in range(3):
                tiles.append({cell: bytes([state * 16 + n for n in range(32)]) for cell in sides[side]})
        particles = dict(masks=[0] * 192, motion=[[0x01FF], [0x0100]] * 4, tile_index=[0, 1] * 4,
                         tiles=[[[15 if x == y == 1 else 0 for x in range(8)] for y in range(8)]] * 2)
        header, body = curtain_files(3, sides, tiles, ([(2, 0), (4, 1)], particles))
        self.assertIn('#define PORT_CURTAIN_BG 3', header)
        self.assertIn('#define CURTAIN_MAX_RUNS 2', header)
        self.assertIn('curtain_run_first[2][CURTAIN_MAX_RUNS] = {{5,40},{7,0}}', body)
        self.assertIn('curtain_run_len[2][CURTAIN_MAX_RUNS] = {{2,1},{1,0}}', body)
        self.assertIn('curtain_script[CURTAIN_SCRIPT_LEN][2] = {{2,0},{4,1}}', body)
        self.assertIn('snow_motion[] = {511,32768,256,32768,', body)
        self.assertIn('snow_motion_start[8] = {0,2,4,6,8,10,12,14}', body)
        self.assertIn('snow_tiles[SNOW_PARTICLE_TILES][8] = {{0,251658240,', body)
        none_header, none_body = curtain_files(None, {}, None, None)
        self.assertIn('#define PORT_CURTAIN_BG 65535', none_header)
        self.assertNotIn('curtain_tiles', none_body)


if __name__ == '__main__':
    unittest.main()
