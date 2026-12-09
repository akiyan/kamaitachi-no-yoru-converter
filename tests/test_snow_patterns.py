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
        # 2026-11-24: the bigger flakes left the patterns (the runtime draws the source's, PORT_FLAKES).
        self.assertEqual(hashlib.sha256(light).hexdigest(),
                         'c3d7bcb56187ac0e3c274d279b37969c3dd0cc16b50f5c170c197adcbb45fd74')

    def test_light_points_make_the_frames(self):
        points, light = snow.make_light_points(), snow.make_light_animation()
        offsets = [o for o, in iter_unpack('>H', points[:2 * (snow.LIGHT_FRAMES + 1)])]
        self.assertEqual(2 * offsets[-1], len(points))
        size = snow.WIDTH * snow.HEIGHT // 2
        for f in range(snow.LIGHT_FRAMES):
            frame, seen = bytearray(size), set()
            for k in range(offsets[f], offsets[f + 1]):
                w = int.from_bytes(points[2 * k:2 * k + 2], 'big')
                self.assertNotIn(w >> 4, seen)                  # the runtime writes, it does not or
                seen.add(w >> 4)
                frame[w >> 4] = (w >> 2 & 3) << 4 | w & 3
            self.assertEqual(bytes(frame), light[f * size:(f + 1) * size], f)
        self.assertLess(len(points), 12 * 1024)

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
                         'fc532bad0f8c7efa3eaa231e64d801928148922189980bebdd9e537ac3e3b3b1')
