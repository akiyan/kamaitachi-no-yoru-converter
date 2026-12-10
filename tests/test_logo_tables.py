"""The logo's scroll tables as runs and its mark's cells as changes (converter/md/build_logo.py, read by
main.c logoPlay). Synthetic tables."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
from build_logo import mark_changes, scroll_runs, unpack_marks, unpack_scroll  # noqa: E402


class ScrollRunTests(unittest.TestCase):
    def test_tables_come_back_from_their_runs(self):
        tables = [[0] * 224,
                  [0] * 31 + [732, 0] * 40 + [5] * 113,         # lines that alternate, and a run past 64
                  [1023 - y % 3 for y in range(224)]]
        values, runs, at = scroll_runs(tables)
        for table, own, start in zip(tables, values, at):
            self.assertEqual(len(own), 4)
            self.assertEqual(unpack_scroll(own, runs, start, 224), table)
        self.assertEqual(at[1] - at[0], 4)                     # 224 lines of one value: four runs of 64 at most
        self.assertEqual(runs[at[0]:at[1]], bytes([63, 63, 63, 31]))

    def test_a_table_with_more_values_than_a_run_holds_stops(self):
        with self.assertRaises(ValueError):
            scroll_runs([[y % 5 for y in range(224)]])


class MarkChangeTests(unittest.TestCase):
    def test_frames_come_back_from_their_changes(self):
        # Tiles numbered in the order they first show, one shown again later.
        cells = [[0, 1, 0, 2], [0, 3, 0, 2], [1, 3, 0, 2], [1, 3, 0, 2]]
        changes = mark_changes(cells)
        self.assertEqual(unpack_marks(changes, len(cells), 4), cells)
        # The first frame: four cells, tile 0 again after 1 follows in full; then one new tile; then tile 1
        # shown again; then nothing.
        self.assertEqual(changes, bytes([4, 0, 1, 0x82, 0, 0, 3, 1, 1, 1, 0x80, 0, 1, 0]))

    def test_tiles_out_of_order_stop(self):
        with self.assertRaises(ValueError):
            mark_changes([[1, 0]])


if __name__ == '__main__':
    unittest.main()
