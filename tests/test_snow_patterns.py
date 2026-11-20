import hashlib
import sys
import unittest
from pathlib import Path
from struct import iter_unpack


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
import gen_port_snow as snow


class SnowPatterns(unittest.TestCase):
    def test_light_pattern_stays_identical(self):
        light = snow.make_light_animation()
        self.assertEqual(hashlib.sha256(light).hexdigest(),
                         '6465b22ae133d7c1b751ba1c94232bd0be0f30f6f38e949ea8d581c8361b0548')

    def test_heavy_point_bounds_and_wander(self):
        heavy = snow.make_heavy_points()
        x_end = 4 * snow.WIDTH
        y_end = x_end + 4 * snow.HEIGHT
        x_offsets = [offset for offset, in iter_unpack('>H', heavy[:x_end])]
        y_offsets = [offset for offset, in iter_unpack('>H', heavy[x_end:y_end])]
        self.assertEqual(x_offsets[:snow.WIDTH], x_offsets[snow.WIDTH:])
        self.assertEqual(y_offsets[:snow.HEIGHT], y_offsets[snow.HEIGHT:])
        self.assertEqual(len(heavy), y_end + snow.HEAVY_FRAMES * snow.HEAVY_FRAME_BYTES)

        frames = []
        first_image = bytearray(snow.WIDTH * snow.HEIGHT // 2)
        for frame in range(snow.HEAVY_FRAMES):
            start = pos = y_end + frame * snow.HEAVY_FRAME_BYTES
            groups = {}
            point_counts = [0, 0]
            for shade in range(1, 4):
                for layer in range(2):
                    dots = groups[shade, layer] = set()
                    for parity in range(2):
                        count = heavy[pos]
                        pos += 1
                        point_counts[layer] += count
                        for _ in range(count):
                            y, x = heavy[pos:pos + 2]
                            pos += 2
                            self.assertEqual((x & 1, y & 1), (0, 0))
                            x, y = x // 2, y // 2
                            self.assertLess(x, snow.WIDTH)
                            self.assertLess(y, snow.HEIGHT)
                            self.assertEqual(x & 1, parity)
                            dots.add((x, y))
                            if frame == 0:
                                index = x_offsets[x] + y_offsets[y]
                                shift = 0 if parity else 4
                                first_image[index] = (first_image[index] & ~(0xF << shift)) | (shade << shift)
            self.assertEqual(point_counts, [snow.HEAVY_FAR_PIXELS, snow.HEAVY_NEAR_PIXELS])
            self.assertEqual(pos - start, snow.HEAVY_FRAME_BYTES)
            frames.append(groups)

        for previous, current in zip(frames[-1:] + frames[:-1], frames):
            for group, dots in current.items():
                for x, y in dots:
                    self.assertTrue(any(((x + dx) % snow.WIDTH, (y + dy) % snow.HEIGHT) in previous[group]
                                        for dx in (-1, 0, 1) for dy in (-1, 0, 1)))
        self.assertEqual(hashlib.sha256(first_image).hexdigest(),
                         '280fb608babb159efb97c33facf1160bef7a28c315e5b423018cb9eb47c0ffc7')
