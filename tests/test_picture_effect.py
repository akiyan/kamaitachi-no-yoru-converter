"""Picture effects $30 (curtains) and $0B (vignette), on synthetic data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'decoder/tools'), str(ROOT / 'converter/md')]
import picture_effect_30 as effect  # noqa: E402
import picture_effect_0b as vignette  # noqa: E402
from build_route_backgrounds import (curtain_backgrounds, curtain_files, silhouette_backgrounds,  # noqa: E402
                                    silhouette_copies, silhouette_tints, tint_inks, vignette_backgrounds)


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
                         tiles=[[[15 if x == y == 1 else 0 for x in range(8)] for y in range(8)]] * 2,
                         tiles_per_class=1, classes=[[r % 2] * 64 for r in range(56)], colors=[2, 4],
                         hide_x=144, hide_y=99, hide_width=1, hide=[[[0]], [[128]], [[1]]])
        header, body = curtain_files(3, sides, tiles, ([(2, 0), (4, 1)], particles))
        self.assertIn('#define SNOW_TILES_PER_CLASS 1', header)
        self.assertIn('#define SNOW_HIDE_X 144', header)
        self.assertIn('snow_hide[3][SNOW_HIDE_HEIGHT][SNOW_HIDE_WIDTH] = {{{0}},{{128}},{{1}}}', body)
        self.assertIn('snow_class[56][64] = {{0,0,', body)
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


class CurtainSnow(unittest.TestCase):
    def test_colors_fit_the_free_slots_and_follow_the_room(self):
        import numpy as np
        from build_route_backgrounds import snow_colors, SNOW_COLORS
        image = np.zeros((224, 256, 3))
        image[:, :80] = (10, 10, 40)        # a dark window
        image[:, 80:160] = (110, 80, 30)    # brown wood
        image[:, 160:] = (200, 190, 150)    # a bright curtain
        classes, words, index = snow_colors(np, image, [32, 57, 82, 106, 131])
        self.assertLessEqual(len(words), SNOW_COLORS)
        self.assertEqual({classes[30][5], classes[30][30], classes[30][50]}, {0, 1, 2})
        dark, bright = classes[30][5], classes[30][50]
        level = lambda word: max((word >> 1) & 7, (word >> 5) & 7, (word >> 9) & 7)
        # Added to the dark window the grays stay dark; on the bright curtain they near white.
        self.assertLess(level(words[index[dark][0] - 1]), level(words[index[bright][0] - 1]))
        self.assertEqual(level(words[index[bright][-1] - 1]), 7)
        self.assertTrue(all(1 <= i <= len(words) for row in index for i in row))



class Vignette(unittest.TestCase):
    def test_route_detection(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[event(0x1027, 122, 3), event(0x103A, 11), event(0x1027, 122, 54),
                             event(0x103A, 0), event(0x103A, 11), event(0x1027, 127, 36),
                             event(0x103A, 0), event(0x1027, 122, 4), event(0x103A, 55), event(0x1029, 122, 9)])
        self.assertEqual(vignette_backgrounds(route), {(54, 0), (36, 0), (9, 1)})

    def test_one_picture_with_two_vignettes_has_two_copies(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[event(0x103A, 11), event(0x1027, 122, 5), event(0x103A, 55), event(0x1027, 122, 5)])
        self.assertEqual(vignette_backgrounds(route), {(5, 0), (5, 1)})
        route['events'].append(event(0x1031, 7))
        self.assertEqual(silhouette_backgrounds(route), {('vignette', 5, 1)})

    def test_the_copy_reserves_silhouette_colors_only_for_people_shown_on_it(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[event(0x1027, 122, 5), event(0x1031, 7), event(0x103A, 11), event(0x1027, 122, 5),
                             event(0x1027, 122, 6), event(0x1031, 8), event(0x103A, 0), event(0x1027, 122, 6)])
        self.assertEqual(silhouette_backgrounds(route), {5, ('vignette', 6, 0)})

    def test_an_ending_gets_ink_copies_of_the_pictures_the_route_shows_without_people(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        show, people = lambda n: event(0x1027, 122, n), event(0x1031, 7)
        choice = dict(event=dict(op='choice'))
        route = dict(events=[show(5), show(6), people, show(8), choice, show(9)], branches=[
            dict(choice=dict(index=4), events=[show(5), people, show(6), people, show(12), people,
                                               event(0x1028, 122), event(0x103A, 11), show(9), people],
                 merge=None, endpoint={})])
        # 5: plain on the route; 6: with people there already; 12: only on the way to the ending.
        self.assertEqual(silhouette_copies(route), ({6, 12, ('vignette', 9, 0)}, {5}))
        route['branches'][0]['events'].insert(0, people)          # on 8, which is up at the choice
        with self.assertRaisesRegex(ValueError, 'shown before its choice'):
            silhouette_copies(route)
        route['branches'][0]['merge'] = dict(index=5)               # a branch that rejoins has no copies
        self.assertEqual(silhouette_copies(route), ({5, 6, 8, 12, ('vignette', 9, 0)}, set()))

    def test_an_endings_colored_people_get_copies_with_that_ink(self):
        def event(address, token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values],
                                   source_ready_cursor=dict(lorom=f'$01:{address:04X}')))
        route = dict(events=[dict(event=dict(op='choice'))], branches=[dict(choice=dict(index=0), merge=None, events=[
            event(0x8000, 0x1028, 122), event(0x8002, 0x103E, 6), event(0x8004, 0x103C, 10), event(0x8006, 0x103D, 10),
            event(0x8008, 0x1031, 1), event(0x800A, 0x1027, 122, 5), event(0x800C, 0x1027, 122, 7),
            event(0x800E, 0x103C, 31), event(0x8010, 0x103D, 0), event(0x8012, 0x103E, 31), event(0x8014, 0x1031, 2),
            event(0x8016, 0x1027, 122, 8), event(0x8018, 0x1031, 3)])])  # the color is for one person only
        red, green = 10 << 10 | 10 << 5 | 6, 31 << 10 | 31
        self.assertEqual(silhouette_tints(route), {(5, red): {'$01:800A'}, (7, green): {'$01:800C'}})
        self.assertEqual(tint_inks(red), [(73, 0, 0), (109, 36, 36), (146, 73, 73)])
        self.assertEqual(tint_inks(green), [(0, 73, 0), (0, 109, 0), (0, 146, 0)])
        route['branches'][0]['merge'] = dict(index=0)
        self.assertEqual(silhouette_tints(route), {})

    def test_subtraction_in_source_levels(self):
        import numpy as np
        levels = np.array([[[31, 16, 2], [10, 10, 10]]], np.int16)
        picture = np.rint(levels * 255 / 31).astype(np.uint8)
        subtract = np.array([[[1, 1, 1], [31, 31, 31]]], np.int16)
        out = vignette.apply(picture, subtract)
        self.assertEqual(np.rint(out.astype(float) * 31 / 255).astype(int).tolist(), [[[30, 15, 1], [0, 0, 0]]])


if __name__ == '__main__':
    unittest.main()
