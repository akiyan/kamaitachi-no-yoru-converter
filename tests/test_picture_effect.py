"""Picture effects $30 (curtains) and $0B (vignette), on synthetic data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'decoder/tools'), str(ROOT / 'converter/md'),
                str(ROOT / 'targets/md/engine/scripts')]
import compile_port  # noqa: E402
from port_route import extract  # noqa: E402
import picture_effect_30 as effect  # noqa: E402
import picture_effect_0b as vignette  # noqa: E402
import background_lens  # noqa: E402
from build_route_backgrounds import (overlay_pairs, check_one_conversion, curtain_backgrounds, effect_files,  # noqa: E402
                                    overlay_pool, silhouette_backgrounds, static_backgrounds, static_room,
                                    vignette_backgrounds)
import television  # noqa: E402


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

    def test_run_sources_share_substrings_and_a_suffix_but_not_partial_tiles(self):
        a, b, c, d = (bytes([i]) * 32 for i in range(4))
        pool, offsets = overlay_pool([(b, c), (a, b, c), (c, d), (a, b, c)])
        self.assertEqual((pool, offsets), (a + b + c + d, [1, 0, 2, 0]))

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
        tiles.append({9: bytes(range(32)), 10: bytes(range(32))})   # the cells the overlay never moves
        header, body = effect_files(3, sides, [9, 10], tiles, ([(2, 0), (4, 1)], particles))
        self.assertIn('#define SNOW_TILES_PER_CLASS 1', header)
        self.assertIn('#define SNOW_HIDE_X 144', header)
        self.assertIn('snow_hide[3][SNOW_HIDE_HEIGHT][SNOW_HIDE_WIDTH] = {{{0}},{{128}},{{1}}}', body)
        self.assertIn('snow_class[56][64] = {{0,0,', body)
        self.assertIn('#define PORT_CURTAIN_BG 3', header)
        self.assertIn('#define CURTAIN_MAX_RUNS 2', header)
        self.assertIn('curtain_run_first[2][CURTAIN_MAX_RUNS] = {{5,40},{7,0}}', body)
        self.assertIn('curtain_run_len[2][CURTAIN_MAX_RUNS] = {{2,1},{1,0}}', body)
        self.assertIn('curtain_script[CURTAIN_SCRIPT_LEN][2] = {{2,0},{4,1}}', body)
        self.assertIn('#define CURTAIN_STILL_CELLS 2', header)
        self.assertIn('curtain_still_first[CURTAIN_STILL_RUNS] = {9}', body)
        self.assertIn('curtain_still_len[CURTAIN_STILL_RUNS] = {2}', body)
        self.assertIn('#define CURTAIN_COVER_RUNS 3', header)       # 5-7, 9-10 and 40
        self.assertIn('curtain_cover_first[CURTAIN_COVER_RUNS] = {5,9,40}', body)
        self.assertIn('curtain_cover_len[CURTAIN_COVER_RUNS] = {3,2,1}', body)
        self.assertIn('snow_motion[] = {511,32768,256,32768,', body)
        self.assertIn('snow_motion_start[8] = {0,2,4,6,8,10,12,14}', body)
        self.assertIn('snow_tiles[SNOW_PARTICLE_TILES][8] = {{0,251658240,', body)
        none_header, none_body = effect_files(None, {}, (), None, None)
        self.assertIn('#define PORT_CURTAIN_BG 65535', none_header)
        self.assertNotIn('curtain_tiles', none_body)
        self.assertIn('#define PORT_OVERLAYS 0', none_header)


class CurtainCommand(unittest.TestCase):
    """The command runs the effect, not the load of the room's picture: the same picture is shown
    on other ways with its curtains still."""
    @staticmethod
    def compile(*commands):
        events = []
        def cursor():
            return dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1)
        for token, *args in commands:
            if token is None:
                events.append(dict(node='t', event=dict(op='text', text='x', glyph_codes=[1],
                                                        source_ready_cursor=cursor())))
                continue
            events.append(dict(node='t', event=dict(op='control', token=token,
                                                    arguments=[dict(value=v) for v in args],
                                                    source_ready_cursor=cursor())))
        return extract(dict(names={}, events=events), dict(resources=[dict(sfc_id=5, md_id=0)]),
                       compile_port.OPS, compile_port.PUNCT, compile_port.key)

    def test_start_and_stop(self):
        pages, _, program, *_ = self.compile((0x1027, 127, 5), (None,), (0x103A, 48), (None,),
                                             (0x103A, 0), (None,))
        curtain = compile_port.OPS['PORT_CURTAIN']
        self.assertEqual([arg for op, arg in zip(program[::2], program[1::2]) if op == curtain], [1, 0])
        self.assertEqual([page['scene']['curtain'] for page in pages], [0, 1, 0])

    def test_a_picture_that_loads_while_it_runs_stops_the_build(self):
        with self.assertRaises(ValueError):
            self.compile((0x1027, 127, 5), (None,), (0x103A, 48), (None,), (0x1027, 127, 5), (None,))


class OverlayAsset(unittest.TestCase):
    """The overlay ($1037) on BG2: picture effect $2C blinks it, services $11/$12 show and hide it."""
    def test_pair_detection(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        blink = [event(0x1037, 112), event(0x1027, 127, 111), event(0x103A, 44), event(0x103A, 0)]
        self.assertEqual(overlay_pairs(dict(events=blink)), {111: [112]})
        self.assertEqual(overlay_pairs(dict(events=[event(0x1027, 127, 111)])), {})
        # An overlay no effect blinks is a pair too: the services show it (the television).
        self.assertEqual(overlay_pairs(dict(events=blink[:2])), {111: [112]})
        with self.assertRaises(ValueError):      # a blink over a picture with no overlay
            overlay_pairs(dict(events=blink[1:]))
        # A second pair is carried as well. The $1037 comes while 111 is on screen, so that picture
        # takes 113 too ($00:B318 shows it there and then), and 110 takes it as the arming stands.
        more = blink + [event(0x1037, 113), event(0x1027, 127, 110), event(0x103A, 44)]
        self.assertEqual(overlay_pairs(dict(events=more)), {110: [113], 111: [112, 113]})
        # A service that turns BG2 off between the two ($12) drops the arming: 110 comes up without
        # it, and only the picture the $1037 found on screen holds the pair.
        off = blink + [event(0x1037, 113), event(0x103B, 18), event(0x1027, 127, 110)]
        self.assertEqual(overlay_pairs(dict(events=off)), {111: [112, 113]})
        # Over a picture that has faded out there is nothing to show: the next one takes it alone.
        later = blink + [event(0x1028, 111), event(0x1037, 113), event(0x1027, 127, 110)]
        self.assertEqual(overlay_pairs(dict(events=later)), {110: [113], 111: [112]})
        # A picture another way overlays differently takes both pairs, in their own order: the
        # runtime picks by the overlay the $1037 arms (`overlay_src`).
        self.assertEqual(overlay_pairs(dict(events=blink + [event(0x1037, 113),
                                                            event(0x1027, 127, 111)])),
                         {111: [112, 113]})

    def test_runs_and_tiles(self):
        cells = [3, 4, 9]
        states = [{cell: bytes(32) for cell in cells}, {cell: bytes([255] * 32) for cell in cells}]
        header, body = effect_files(None, {}, (), None, None,
                                    overlays=[(5, cells, states, 112),
                                              (5, [1], [{1: bytes(32)}, {1: bytes(32)}], 113)])
        self.assertIn('#define PORT_OVERLAYS 2', header)
        self.assertIn('#define OVERLAY_TILES 4', header)
        self.assertIn('#define OVERLAY_RUNS 3', header)
        # Both pairs are the same picture's, told apart by the overlay each holds.
        self.assertIn('overlay_bg[PORT_OVERLAYS] = {5,5}', body)
        self.assertIn('overlay_src[PORT_OVERLAYS] = {112,113}', body)
        self.assertIn('overlay_run_at[PORT_OVERLAYS + 1] = {0,2,3}', body)
        self.assertIn('overlay_run_tile[2][OVERLAY_RUNS] = {{0,0,0},{2,2,0}}', body)
        self.assertIn('overlay_run_first[OVERLAY_RUNS] = {3,9,1}', body)
        self.assertIn('overlay_run_len[OVERLAY_RUNS] = {2,1,1}', body)
        self.assertIn('overlay_tiles[OVERLAY_TILES * 8] = {0,0,', body)
        self.assertIn('4294967295,4294967295};', body)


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

    def test_one_picture_under_two_vignettes_is_one_conversion(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[event(0x103A, 11), event(0x1027, 122, 5), event(0x103A, 55), event(0x1027, 122, 5)])
        self.assertEqual(vignette_backgrounds(route), {(5, 0), (5, 1)})
        route['events'].append(event(0x1031, 7))
        self.assertEqual(silhouette_backgrounds(route), {5})

    def test_people_under_a_vignette_reserve_the_colors_of_the_one_conversion(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[event(0x1027, 122, 5), event(0x1031, 7), event(0x103A, 11), event(0x1027, 122, 5),
                             event(0x1027, 122, 6), event(0x1031, 8), event(0x103A, 0), event(0x1027, 122, 6)])
        self.assertEqual(silhouette_backgrounds(route), {5, 6})

    def test_people_on_any_way_reserve_the_colors_of_the_one_conversion(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        route = dict(events=[event(0x1027, 122, 5), dict(event=dict(op='choice'))], branches=[dict(
            choice=dict(index=1), merge=None, events=[event(0x1027, 122, 5), event(0x1031, 7)])])
        self.assertEqual(silhouette_backgrounds(route), {5})
        check_one_conversion([dict(md_id=0, source_sha256='a'), dict(md_id=1, source_sha256='b')])
        with self.assertRaisesRegex(ValueError, 'same picture'):
            check_one_conversion([dict(md_id=0, source_sha256='a'), dict(md_id=1, source_sha256='a')])
        # A composite of the picture is still the picture.
        with self.assertRaisesRegex(ValueError, 'same picture'):
            check_one_conversion([dict(md_id=0, sfc_id=5, source_sha256='a'), dict(md_id=1, sfc_id=5, source_sha256='b')])

    def test_subtraction_in_source_levels(self):
        import numpy as np
        levels = np.array([[[31, 16, 2], [10, 10, 10]]], np.int16)
        picture = np.rint(levels * 255 / 31).astype(np.uint8)
        subtract = np.array([[[1, 1, 1], [31, 31, 31]]], np.int16)
        out = vignette.apply(picture, subtract)
        self.assertEqual(np.rint(out.astype(float) * 31 / 255).astype(int).tolist(), [[[30, 15, 1], [0, 0, 0]]])


class Lens(unittest.TestCase):
    def overlay(self):
        import numpy as np
        amount = np.zeros((224, 256, 3), np.int16)
        amount[:8, :8] = 31                  # outside the circle
        amount[:8, 8:12] = 9                 # a rim beside clear pixels
        amount[8:16, :8] = 1                 # too little to show
        return amount

    def test_the_states_of_the_rim_and_their_cells(self):
        steps, state = background_lens.states(self.overlay())
        self.assertEqual(steps, [9])
        self.assertEqual([state[0, 8], state[0, 9], state[1, 8], state[0, 12]], [1, 2, 2, 0])
        self.assertEqual((int(state[0, 0]), int(state[8, 0])), (background_lens.BLACK, background_lens.CLEAR))
        cells, masks = background_lens.mask_cells(state)
        self.assertEqual(cells[:3] + [cells[32]], [0xFFFF, 1, 0, 0])
        self.assertEqual(masks, [[0x12120000 if row % 2 == 0 else 0x21210000 for row in range(8)]])

    def test_an_overlay_that_is_not_gray_or_has_too_many_steps_is_rejected(self):
        amount = self.overlay()
        amount[100, 100] = (3, 4, 5)
        with self.assertRaisesRegex(ValueError, 'gray'):
            background_lens.states(amount)
        amount = self.overlay()
        for k in range(8): amount[100, k] = 12 + k
        with self.assertRaisesRegex(ValueError, 'steps'):
            background_lens.states(amount)

    def test_the_lens_takes_only_colors_of_the_picture(self):
        white, middle, dark = 0xEEE, 0x888, 0x444
        palette = [[0] * 16 for _ in range(4)]
        palette[1][1:4] = white, middle, dark
        palette[1][13:] = 0x666, 0x666, 0x666          # nearer, but reserved for people
        tables = background_lens.remap(palette, [{}, {1: (31, 31, 31), 2: (18, 18, 18), 3: (9, 9, 9)}, {}, {}], [12, 24])
        self.assertEqual(tables[1][:16], list(range(16)))
        self.assertEqual(tables[1][15 << 4:], [0] * 16)
        for state in range(1, 5):
            for color in (1, 2, 3):
                self.assertIn(tables[1][state << 4 | color], {0, 1, 2, 3})
        self.assertNotEqual((tables[1][1 << 4 | 1], tables[1][2 << 4 | 1]), (1, 1))     # white got darker
        self.assertEqual((tables[1][3 << 4 | 3], tables[1][4 << 4 | 3]), (0, 0))          # dark went black

    def test_the_source_levels_under_each_color(self):
        import numpy as np
        levels = np.full((224, 256, 3), 10.0)
        levels[:4] = 20
        colors = background_lens.picture_colors(bytes([0x11] * 16 + [0x33] * 16), [0x2000] * 896, levels)
        self.assertEqual([sorted(c) for c in colors], [[], [1, 3], [], []])
        self.assertAlmostEqual(float(colors[1][1][0]), 10 + 10 / 28)
        self.assertAlmostEqual(float(colors[1][3][0]), 10)

    def test_flipped_tiles_are_rejected(self):
        import numpy as np
        with self.assertRaisesRegex(ValueError, 'flipped'):
            background_lens.picture_colors(bytes(32), [0x0800], np.zeros((224, 256, 3)))

    def test_the_block_that_goes_to_the_picture_page(self):
        _, state = background_lens.states(self.overlay())
        table = [(i >> 4) * 3 + (i & 15) & 15 for i in range(256)]     # any (state, color) -> color
        data = background_lens.block(state, [table] * 4)
        cells = 2 * 4 * 256
        self.assertEqual(len(data), cells + 896 * 2 + 32)
        self.assertEqual(data[cells:cells + 6], bytes([0xFF, 0xFF, 0, 1, 0, 0]))
        masks = cells + 1792
        self.assertEqual(data[masks:masks + 8], bytes([0x21, 0x21, 0, 0, 0x12, 0x12, 0, 0]))     # swapped
        # main.c LENS_BYTE: the two indexes of a byte without a shift.
        left, right = data[:1024], data[1024:2048]
        for mask in (0x12, 0xF3, 0x40, 0x0E):
            swapped = (mask >> 4 | mask << 4) & 0xFF
            for value in range(256):
                x = (value ^ swapped) & 15
                self.assertEqual(left[value ^ x] | right[swapped ^ x],
                                 table[mask & 0xF0 | value >> 4] << 4 | table[(mask & 15) << 4 | value & 15])
        header, body = background_lens.sources([7])
        self.assertIn('#define BACK_LENSES 1', header)
        self.assertEqual(body, ['const u16 back_lens_bg[BACK_LENSES] = {7};'])
        self.assertEqual(background_lens.sources([]), (['#define BACK_LENSES 0'], []))


if __name__ == '__main__':
    unittest.main()


class TelevisionStatic(unittest.TestCase):
    """Picture effect $0F ($03:A135): the static between the television's channels."""
    def rom(self, seed=None, flips=0xA0):
        rom = bytearray(0x300000)
        def put(at, data): rom[television.lorom(*at):television.lorom(*at) + len(data)] = data
        # The $2F table the same module reads: one step, then its end mark.
        put(television.STEPS, bytes([10, 20, 0, 255, 0xE0 | 7, 0xFF, 0xFF]))
        # The seed tile: every pixel colour 8 (planes 0-2 clear, plane 3 set).
        put(television.STATIC_SEED, seed if seed is not None else bytes(16) + bytes([0, 255] * 8))
        put(television.STATIC_RAMP, b''.join(c.to_bytes(2, 'little') for c in range(1, 9)))
        put(television.STATIC_SPAN, bytes([0xA9, 0xDF, 0x01]))       # LDA #$01DF: 16 tiles with the seed
        put(television.STATIC_FLIPS, bytes([0xA9, flips, 0x00]))     # LDA #$00A0
        put(television.STATIC_CELLS, bytes([0xE0, 0x00, 0x07]))      # CPX #$0700: 896 map entries
        return bytes(rom)

    def test_the_rom_gives_the_ramp_the_seed_and_the_counts(self):
        static = television.extract(self.rom())['static']
        self.assertEqual(static, dict(ramp=list(range(1, 9)), color=8, flips=0xA0, tiles=16, cells=896))

    def test_a_seed_of_two_colours_or_a_moved_instruction_stops_the_build(self):
        with self.assertRaises(ValueError) as caught:
            television.extract(self.rom(seed=bytes([1] + [0] * 15) + bytes([0, 255] * 8)))
        self.assertIn('not one colour', str(caught.exception))
        rom = bytearray(self.rom())
        rom[television.lorom(*television.STATIC_FLIPS)] = 0xAD        # LDA abs, not LDA #
        with self.assertRaises(ValueError) as caught:
            television.extract(bytes(rom))
        self.assertIn('$03:A1C3', str(caught.exception))

    def test_the_pictures_the_static_runs_on_are_found(self):
        def event(token, *values):
            return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))
        events = [event(0x1027, 127, 122), event(0x103A, 0x2F), event(0x103A, 0x0F),
                  event(0x1027, 127, 110)]
        self.assertEqual(static_backgrounds(dict(events=events)), {122})
        self.assertEqual(static_backgrounds(dict(events=events[3:])), set())

    def test_an_overlay_that_leaves_no_room_for_the_noise_tiles_stops_the_build(self):
        static_room(122, set(range(0, 896, 20)), 16)                  # 19 free cells between them
        with self.assertRaises(ValueError) as caught:
            static_room(122, set(range(0, 896, 8)), 16)                # only 7
        self.assertIn('7 cells in a row', str(caught.exception))
