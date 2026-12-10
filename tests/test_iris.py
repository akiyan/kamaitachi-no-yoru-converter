"""Picture effects $0C/$0D: the iris's lines for the MD and the frames the runtime makes of them, on
synthetic circles and pictures."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import iris  # noqa: E402
import iris_tables  # noqa: E402

T = iris_tables


def windows(radius):
    """224 (left, right) pairs of a circle around (128, 112) as hex, empty lines as (1, 0) (the source's)."""
    pairs = []
    for y in range(224):
        dy = y - 112
        if radius * radius < dy * dy: pairs += [1, 0]
        else:
            w = int((radius * radius - dy * dy) ** 0.5)
            pairs += [max(0, 128 - w), min(255, 128 + w)]
    return bytes(pairs).hex()


def picture(own):
    """Map words: tile c % 5, palette line 1 or 2 and the priority bit by the cell. The tiles: every pixel
    of a row different (row r, pixel p: (r + p + t) % 15 + 1)."""
    words = [(1 + c % 2) << 13 | (c % 3 == 0) << 15 | c % 5 for c in range(32 * 28)]
    tiles = [bytes(((r + 2 * k + t) % 15 + 1) << 4 | (r + 2 * k + 1 + t) % 15 + 1
                   for r in range(8) for k in range(4)) for t in range(5)]
    return words, (lambda c: tiles[(words[c] & 0x7FF)] if not own else tiles[(c * 7) % 5])


def reference(lines, words, own, shown):
    """The frame pixel by pixel: a cell every pixel of which is inside shows the picture, one with none
    the blank tile, the others their tile with the pixels outside cleared."""
    cells, tiles = [], []
    for c in range(32 * 28):
        cy, cx = divmod(c, 32)
        inside = [[lines[8 * cy + y][0] <= 8 * cx + x <= lines[8 * cy + y][1] for x in range(8)] for y in range(8)]
        word = words[c]
        if all(all(row) for row in inside):
            cells.append(((word & 0xF800) | (c if own else word & 0x7FF)) + T.TILE_USER_INDEX)
        elif not any(any(row) for row in inside):
            cells.append(0)
        else:
            cells.append((word & 0xF800) | T.slot_tile(len(tiles)))
            tile = bytearray(shown(c))
            for y in range(8):
                for x in range(8):
                    if not inside[y][x]:
                        tile[4 * y + x // 2] &= 0x0F if x % 2 == 0 else 0xF0
            tiles.append(bytes(tile))
    return cells, tiles


class IrisTest(unittest.TestCase):
    def test_slots_follow_the_runs(self):
        self.assertEqual(T.slot_tile(0), 0xC800 // 32)
        self.assertEqual(T.slot_tile(64), 1920 + 93)
        self.assertEqual(T.slot_tile(96), 0xEA00 // 32)
        with self.assertRaises(ValueError):
            T.slot_tile(T.POOL)

    def test_the_runtime_frame_is_the_circle_pixel_by_pixel(self):
        # Every radius the closing and the opening pass, on shared and own tiles.
        for own in (False, True):
            words, shown = picture(own)
            for radius in list(range(0, 260, 9)) + [3, 4, 7, 8, 112, 113, 120, 128, 255]:
                lines = T.lines_of(windows(radius))
                self.assertEqual(T.frame(lines, words, own, shown), reference(lines, words, own, shown),
                                 f'radius {radius}, own {own}')

    def test_end_frames_hide_or_show_the_picture(self):
        data = dict(close=[windows(60)] * 64, open=[windows(20)] * 64)
        closing, opening = T.frames(data)
        words, shown = picture(False)
        self.assertEqual(T.frame(closing[-1], words, False, shown), ([0] * 896, []))
        cells, tiles = T.frame(opening[-1], words, False, shown)
        self.assertEqual(tiles, [])
        self.assertEqual(cells[100], (words[100] & 0xF800 | words[100] & 0x7FF) + T.TILE_USER_INDEX)

    def test_the_table_makes_the_frames(self):
        # The runtime's frames from the table, closing and opening, on shared and own tiles.
        radii = list(range(255, 0, -4))
        data = dict(close=[windows(r) for r in radii], open=[windows(r) for r in range(0, 256, 4)])
        at, table, masks = T.table(data)
        self.assertEqual([len(row) for row in at], [T.FRAMES, T.FRAMES])
        self.assertLessEqual(len(masks), 256)
        self.assertTrue(all(len(pair) == 2 for pair in masks))
        for own in (False, True):
            words, shown = picture(own)
            for direction, frames in enumerate(T.frames(data)):
                for k, lines in enumerate(frames):
                    self.assertEqual(T.make(table, at[direction][k], masks, words, own, shown),
                                     reference(lines, words, own, shown), f'direction {direction} frame {k}')
        # Closing's first frame: radius 255 crosses every row; its ranges follow, then the masks.
        lines = T.lines_of(windows(255))
        start = at[0][0]
        self.assertEqual((table[start], table[start + 1]), (0, 28))
        self.assertEqual(tuple(table[start + 2:start + 6]), T.row_ranges(lines, 0))
        # The ends: closing has no row, opening every row inside and no mask.
        self.assertEqual(table[at[0][-1] + 1], 0)
        end = at[1][-1]
        self.assertEqual(table[end:end + 2], bytes([0, 28]))
        self.assertEqual(table[end + 2:end + 2 + 4 * 28], bytes([0, 0, 32, 32]) * 28)
        # A frame the same as one before shares its bytes: the circles wider than the screen show it whole,
        # as opening's end does, and the same circle twice is one frame.
        self.assertIn(end, at[1][:-1])
        data['close'][-1] = data['close'][-2] = windows(255)
        shared, _, _ = T.table(data)
        self.assertEqual(shared[0][-2], shared[0][0])
        self.assertEqual(shared[0][-3], shared[0][0])

    def test_the_table_stops_on_what_the_runtime_cannot_make(self):
        lines = T.lines_of(windows(50))
        lines[60], lines[61] = (10, 20), (30, 40)         # two lines that do not overlap
        with self.assertRaises(ValueError):
            T.check_lines(lines)
        with self.assertRaises(ValueError):            # a flipped cell
            T.check_unflipped(bytes(2 * 900) + (0x0800).to_bytes(2, 'big'))
        T.check_unflipped(bytes(2 * 900) + (0xE7FF).to_bytes(2, 'big'))
        with self.assertRaises(ValueError):            # a frame short
            T.frames(dict(close=[windows(60)] * 63, open=[windows(60)] * 64))

    def test_only_routes_with_the_effects_use_it(self):
        def events(effect):
            return [dict(event=dict(op='control', token=0x103A, arguments=[dict(value=effect)]))]
        self.assertTrue(iris.used(events(12)))
        self.assertTrue(iris.used(events(13)))
        self.assertFalse(iris.used(events(14)))


if __name__ == '__main__':
    unittest.main()
