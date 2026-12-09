"""Engine services $23/$27: the rows read out of the ROM and the cursor's path, on synthetic data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/common'))
import option_rows  # noqa: E402

# The rows the services ask for by byte, as the ROM lays them out ($00:A5BE and $00:A640 read the
# rows' glyphs from 0, $24 and $46), so the synthetic rows have to be as long as the source's.
LENGTHS = (17, 16, 7)
LABELS = (0x678, 0x68F, 0x6A0)
BEATS = (220, 200, 180, 100, 90, 80, 70, 60, 50, 40, 30, 25, 20, 16, 13, 11, 9, 7, 5)


def at(address):
    return (address >> 16 & 0x7F) * 0x8000 + (address & 0xFFFF) - 0x8000


def image(beats=BEATS, lengths=LENGTHS, tail=(0x00, 0x80, 0x7E)):
    rom = bytearray(0x10000)

    def put(address, values):
        for index, value in enumerate(values):
            rom[at(address) + 2 * index] = value & 0xFF
            rom[at(address) + 2 * index + 1] = value >> 8

    put(option_rows.LETTERS, LABELS + (0xFFFF,))
    glyphs = []
    for row, length in enumerate(lengths):
        glyphs += [0x100 + 0x10 * row + n for n in range(length)] + [0xFFFF]
    put(option_rows.ROWS, glyphs)
    put(option_rows.BEATS, beats)
    after = at(option_rows.BEATS) + 2 * len(beats) - 1
    rom[after:after + len(tail)] = bytes(tail)
    return bytes(rom)


class Rows(unittest.TestCase):
    def test_every_row_is_its_label_and_the_glyphs_up_to_the_terminator(self):
        rows = option_rows.rows(image())
        self.assertEqual([label for label, _ in rows], list(LABELS))
        self.assertEqual([len(body) for _, body in rows], list(LENGTHS))
        self.assertEqual(rows[1][1][0], 0x110)

    def test_a_row_that_is_not_where_the_service_reads_it_is_refused(self):
        with self.assertRaises(ValueError):
            option_rows.rows(image(lengths=(17, 17, 7)))

    def test_the_services_name_their_own_rows(self):
        found = option_rows.extract(image())
        self.assertEqual([entry['service'] for entry in found['services']], list(option_rows.ORDER))
        self.assertEqual([len(entry['rows']) for entry in found['services']], [2, 1])
        self.assertEqual(found['services'][1]['rows'][0]['label'], LABELS[2])


class Beats(unittest.TestCase):
    def test_the_entries_are_the_even_bytes_and_the_last_is_where_the_lookup_reads_it(self):
        table, last = option_rows.beats(image())
        self.assertEqual(sorted(table, reverse=True), list(BEATS))
        self.assertEqual(last, BEATS[-1])

    def test_a_table_that_does_not_count_down_is_refused(self):
        with self.assertRaises(ValueError):
            option_rows.beats(image(beats=BEATS[:-1] + (BEATS[-1] + 1000,)))

    def test_a_byte_that_holds_no_entry_must_not_be_able_to_match_a_count(self):
        with self.assertRaises(ValueError):
            option_rows.beats(image(tail=(0x00, 0x00, 0x00)))


class Cursor(unittest.TestCase):
    def setUp(self):
        self.rom = image()
        self.steps = option_rows.steps(self.rom, 35)

    def test_the_cursor_waits_on_the_first_row_until_the_first_beat(self):
        count = option_rows.SERVICES[35]['count']
        self.assertEqual(self.steps[0], (count - BEATS[0], 0, True))

    def test_the_cursor_takes_the_frames_its_count_asks_for_and_a_frame_for_each_blink(self):
        blinks = sum(1 for frames, _, _ in self.steps if frames == option_rows.BLINK)
        self.assertEqual(sum(frames for frames, _, _ in self.steps),
                         option_rows.SERVICES[35]['count'] + blinks)

    def test_a_gap_longer_than_a_blink_turns_the_cursor_off_and_on_again_where_it_is(self):
        # 220 to 200 is 20 counts, past the 16 a blink costs, so the cursor blinks there.
        self.assertEqual(self.steps[1], (option_rows.BLINK, 1, True))
        self.assertEqual(self.steps[2][1:], (1, False))

    def test_a_beat_moves_the_cursor_to_the_other_row_and_leaves_it_on(self):
        for before, after in zip(self.steps, self.steps[1:]):
            if after[1] != before[1]:
                self.assertTrue(after[2], 'a move draws the cursor on the row it moves to')
        self.assertEqual({row for _, row, _ in self.steps}, {0, 1})

    def test_the_cursor_ends_flickering_every_frame_once_the_counts_run_out(self):
        # Below the table's last entry every frame is a beat: the counts from it down to 0.
        tail = self.steps[-BEATS[-1]:]
        self.assertTrue(all(frames == 1 and visible for frames, _, visible in tail))
        self.assertEqual([row for _, row, _ in tail], [tail[0][1] ^ n % 2 for n in range(len(tail))])

    def test_the_second_service_shows_the_cursor_once_on_its_only_row(self):
        self.assertEqual(option_rows.steps(self.rom, 39), [(1, 0, True)])


if __name__ == '__main__':
    unittest.main()
