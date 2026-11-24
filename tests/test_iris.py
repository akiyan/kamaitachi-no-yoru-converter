"""Picture effects $0C/$0D: the iris's frames for the MD, on a synthetic picture and circle."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import iris  # noqa: E402
import iris_tables  # noqa: E402


def windows(radius):
    """224 (left, right) pairs of a circle around (128, 112) as hex, empty lines as (1, 0)."""
    pairs = []
    for y in range(224):
        dy = y - 112
        if radius * radius < dy * dy: pairs += [1, 0]
        else:
            w = int((radius * radius - dy * dy) ** 0.5)
            pairs += [max(0, 128 - w), min(255, 128 + w)]
    return bytes(pairs).hex()


def assets():
    """A picture whose cell c shows tile c % 4 (tile t: every pixel t + 1), palette line 1, no people."""
    tiles = b''.join(bytes([(t + 1) * 0x11] * 32) for t in range(4))
    maps = b''.join((1 << 13 | c % 4).to_bytes(2, 'big') for c in range(32 * 28))
    return dict(entry={}, tiles=tiles, maps=maps, palette=[[0] * 16] * 4, nsil=0, made=None, masks=b'',
                mask_cells=[], colors={})


class IrisTest(unittest.TestCase):
    def test_slots_follow_the_runs(self):
        self.assertEqual(iris_tables.slot_tile(0), 0xC800 // 32)
        self.assertEqual(iris_tables.slot_tile(64), 1920 + 93)
        self.assertEqual(iris_tables.slot_tile(96), 0xEA00 // 32)
        with self.assertRaises(ValueError):
            iris_tables.slot_tile(iris_tables.POOL)

    def test_inside_tile_keeps_the_pixels_inside(self):
        tile = bytes([0x12] * 32)
        out = iris_tables.inside_tile(tile, [0xC0] + [0] * 7)
        self.assertEqual(out[:4], bytes([0x12, 0, 0, 0]))
        self.assertEqual(out[4:], bytes(28))

    def test_frames_show_the_inside_blank_the_outside_and_edges_in_slots(self):
        data = iris_tables.frames_of([windows(60)] * 64, dict(open=False, people=[]), assets())
        self.assertEqual(len(data), iris_tables.FRAMES)
        frame = data[0]
        n = int.from_bytes(frame[:2], 'big')
        cells = [int.from_bytes(frame[2 + 2 * c:4 + 2 * c], 'big') for c in range(32 * 28)]
        middle = 14 * 32 + 16
        self.assertEqual(cells[middle], iris_tables.TILE_USER_INDEX + (1 << 13 | middle % 4))
        self.assertEqual(cells[0], 0)
        slots = [c for c in cells if c & 0x7FF >= 0xC800 // 32]
        self.assertEqual(len(slots), n)
        self.assertEqual(len(frame), 2 + 2 * 32 * 28 + 32 * n)
        # The end: closing blanks every cell, opening shows the picture.
        self.assertEqual(set(data[-1][2:]), {0})
        opened = iris_tables.frames_of([windows(60)] * 64, dict(open=True, people=[]), assets())[-1]
        self.assertEqual(int.from_bytes(opened[2 + 2 * middle:4 + 2 * middle], 'big'),
                         iris_tables.TILE_USER_INDEX + (1 << 13 | middle % 4))

    def test_the_table_points_at_each_scene(self):
        scenes = [dict(open=False, bg=0, people=[]), dict(open=True, bg=0, people=[])]
        data = iris_tables.table(dict(close=[windows(100)] * 64, open=[windows(20)] * 64), scenes, lambda bg: assets())
        self.assertEqual(int.from_bytes(data[:2], 'big'), 2)
        first, second = (int.from_bytes(data[2 + 4 * k:6 + 4 * k], 'big') for k in range(2))
        self.assertEqual(first, 2 + 8)
        frame0 = int.from_bytes(data[first:first + 4], 'big')
        self.assertEqual(frame0, 4 * iris_tables.FRAMES)
        self.assertLess(first, second)

    def test_only_routes_with_the_effects_use_it(self):
        def events(effect):
            return [dict(event=dict(op='control', token=0x103A, arguments=[dict(value=effect)]))]
        self.assertTrue(iris.used(events(12)))
        self.assertTrue(iris.used(events(13)))
        self.assertFalse(iris.used(events(14)))


if __name__ == '__main__':
    unittest.main()
