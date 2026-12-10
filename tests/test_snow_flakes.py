"""The source's snow sprites: motion words, the pension's halving and the wander lists, on synthetic data."""
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import snow_flakes  # noqa: E402
import snow_flake_tables  # noqa: E402
import gen_port_snow as snow  # noqa: E402


def grey15(level):
    """A BGR15 grey of that level (0-255), as the source's snow palettes hold them."""
    v = level // 8
    return v | v << 5 | v << 10


class StormShadesTest(unittest.TestCase):
    def test_a_shade_is_the_port_s_grey_by_what_the_two_palettes_say(self):
        # The storm ($103A $38) swaps the snow's palette for a brighter one, and each of the port's
        # three shades stands for the entries snow_flake_tables.FOREST maps to it.
        colors, storm = [0] * 16, [0] * 16
        for entry in (11, 12): colors[entry], storm[entry] = grey15(64), grey15(96)     # half again
        for entry in (13, 14): colors[entry], storm[entry] = grey15(96), grey15(96)     # unchanged
        colors[15], storm[15] = grey15(128), grey15(255)                  # past the brightest grey
        shades = snow_flake_tables.storm_shades(dict(colors=colors, storm_colors=storm))
        self.assertEqual([0x909090, 0x808080, 0xFFFFFF], shades)

    def test_a_palette_without_the_shade_s_colours_is_refused(self):
        with self.assertRaises(ValueError):
            snow_flake_tables.storm_shades(dict(colors=[0] * 16, storm_colors=[grey15(96)] * 16))


class SnowFlakesTest(unittest.TestCase):
    def test_a_word_is_a_signed_displacement_of_y_and_x(self):
        self.assertEqual(snow_flakes.displacement(0x01FF), (-1, 2))      # left 1, down 2
        self.assertEqual(snow_flakes.displacement(0xFF01), (1, -1))      # right 1, up 1
        self.assertEqual(snow_flakes.displacement(0x00FE), (-2, 1))
        self.assertEqual(snow_flakes.displacement(0xFFFF), (-1, 0))

    def test_the_pension_halves_each_byte_with_its_sign(self):
        self.assertEqual(snow_flakes.displacement(snow_flakes.halved(0x01FF)), (-1, 1))
        self.assertEqual(snow_flakes.displacement(snow_flakes.halved(0x0402)), (1, 2))
        self.assertEqual(snow_flakes.displacement(snow_flakes.halved(0xFEFE)), (-1, 0))   # bytes $FF, $FF

    def test_wander_has_no_mean(self):
        raw = [[0x0100, 0x0100], [0x01FF, 0xFF01, 0x0000]]
        steps, mean = snow_flakes.wander(raw, False)
        self.assertAlmostEqual(mean[1], (1 + 1 + 2 - 1) / 5)
        flat = [s for l in steps for s in l]
        self.assertLessEqual(abs(sum(x for x, _ in flat)), 2)
        self.assertLessEqual(abs(sum(y for _, y in flat)), 2)

    def test_header_maps_colours_to_the_pattern_shades(self):
        flakes = dict(shapes=[[(2, 2, 15), (1, 2, 11)]] * 4, choice=[0] * 32,
                      forest=[[(1, 2)]] * 8, pension=[[(0, 1)]] * 8,
                      colors=[grey15(64)] * 16, storm_colors=[grey15(96)] * 16)
        lines = '\n'.join(snow_flake_tables.header_lines(flakes))
        # A block: the count, then each pixel's doubled offsets from the centre and its shades.
        self.assertIn('port_flake_forest_px[256] = {2,0,0,0,0,0,112,7,254,0,16,1,0,', lines)
        self.assertIn('port_flake_pension_px[256] = {2,0,0,0,0,0,48,3,254,0,16,1,0,', lines)
        self.assertIn('port_flake_forest_at[9] = {0,1,2,3,4,5,6,7,8}', lines)

    def test_tables_give_the_pattern_byte_and_nibble(self):
        """xtab + ytab (snow_a.s) is the byte pack_frame puts the pixel in, doubled, with the low nibble in bit 0."""
        W, H, M = snow.WIDTH, snow.HEIGHT, snow_flake_tables.MARGIN
        xtab, ytab = snow_flake_tables.xtab(), snow_flake_tables.ytab()
        self.assertEqual((len(xtab), len(ytab)), (W + 2 * M, H + 2 * M))
        for x, y in [(0, 0), (1, 0), (7, 5), (8, 31), (33, 32), (95, 63), (-1, -2), (W, H + 1), (-2, 40)]:
            pixels = [0] * (W * H)
            pixels[(y % H) * W + x % W] = 15
            frame = snow.pack_frame(pixels)
            at = next(i for i, v in enumerate(frame) if v)
            value = xtab[x + M] + ytab[y + M]
            self.assertEqual((value >> 1, value & 1), (at, 1 if frame[at] == 0x0F else 0), (x, y))

    def test_drawing_by_the_tables_equals_drawing_the_image(self):
        """The asm's way (bytes by the tables, OR or the brighter nibble) gives the frame of the drawn image."""
        W, H, M = snow.WIDTH, snow.HEIGHT, snow_flake_tables.MARGIN
        xtab, ytab = snow_flake_tables.xtab(), snow_flake_tables.ytab()
        shapes = [[(0, 1, 11), (1, 0, 11), (1, 1, 14), (1, 2, 11), (2, 1, 11)],
                  [(2, 0, 11), (1, 1, 13), (2, 2, 15), (3, 3, 13), (2, 4, 11), (4, 2, 12)]]
        blocks = snow_flake_tables.shape_blocks(shapes * 2, snow_flake_tables.PENSION)
        rng = random.Random(5)
        base = [rng.choice((0, 0, 0, 1, 2, 3)) for _ in range(W * H)]
        flakes = [(rng.randrange(W), rng.randrange(H), rng.randrange(2)) for _ in range(30)] + [(0, 0, 1), (W - 1, H - 1, 1)]
        image = list(base)
        for cx, cy, shape in flakes:
            for x, y, colour in shapes[shape]:
                at = (cy + y - 2) % H * W + (cx + x - 2) % W
                image[at] = max(image[at], snow_flake_tables.PENSION[colour])
        tiles = bytearray(snow.pack_frame(base))
        for cx, cy, shape in flakes:
            block = blocks[64 * shape:64 * shape + 64]
            for k in range(1, block[0] + 1):
                dx, dy, high, low = block[4 * k:4 * k + 4]
                dx, dy = (dx ^ 0x80) - 0x80, (dy ^ 0x80) - 0x80
                value = xtab[cx + M + dx // 2] + ytab[cy + M + dy // 2]
                at = value >> 1
                if value & 1: tiles[at] = tiles[at] & 0xF0 | max(tiles[at] & 0x0F, low)
                else: tiles[at] = max(tiles[at] & 0xF0, high) | tiles[at] & 0x0F
        self.assertEqual(bytes(tiles), snow.pack_frame(image))

    def test_a_shape_must_fit_the_margin(self):
        with self.assertRaises(ValueError):
            snow_flake_tables.shape_blocks([[(5, 2, 11)]], snow_flake_tables.FOREST)

    def test_only_routes_with_snow_use_it(self):
        def events(effect):
            return [dict(event=dict(op='control', token=0x103A, arguments=[dict(value=effect)]))]
        self.assertTrue(snow_flakes.used(events(9)))
        self.assertFalse(snow_flakes.used(events(10)))


if __name__ == '__main__':
    unittest.main()
