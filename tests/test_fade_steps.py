"""The steps the source's fades take, for the speeds a way names past its table (synthetic data)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import fade_steps  # noqa: E402


def rom(words):
    """A ROM whose words from the fade table's address on are these."""
    out = bytearray(0x200000)
    at = fade_steps.lorom(*fade_steps.TABLE)
    for index, value in words.items():
        out[at + 2 * index] = value & 0xFF
        out[at + 2 * index + 1] = value >> 8
    return bytes(out)


def fade(token, speed):
    """One of a route's events, as route_paths gives them (the event inside its item)."""
    return dict(event=dict(op='control', token=token, arguments=[dict(value=speed)]))


class UsedTests(unittest.TestCase):
    def test_a_speed_inside_the_table_is_not_one_the_port_has_to_carry(self):
        # The runtime works those out with the table's own formula (main.c configureSourceFade).
        self.assertEqual(fade_steps.used([fade(0x1028, 99), fade(0x1026, 0), fade(0x102A, 127)]), set())

    def test_the_speeds_past_the_table_are_named(self):
        self.assertEqual(fade_steps.used([fade(0x1028, 227), fade(0x1028, 227), fade(0x1026, 200)]), {227, 200})

    def test_1029_reads_the_step_one_past_the_speed_it_names(self):
        # $1029 127 is one word past the table, which the way to ending 9 takes ($0A:8112).
        self.assertEqual(fade_steps.used([fade(0x1029, 127)]), {128})
        self.assertEqual(fade_steps.used([fade(0x1029, 126)]), set())

    def test_a_command_that_is_no_fade_names_nothing(self):
        self.assertEqual(fade_steps.used([dict(event=dict(op='control', token=0x103A, arguments=[dict(value=227)]))]), set())


class ExtractTests(unittest.TestCase):
    def test_the_word_the_source_reads_there_comes_out_in_index_order(self):
        data = rom({128: 16416, 227: 6656})
        self.assertEqual(fade_steps.extract(data, {227, 128}), [[128, 16416], [227, 6656]])

    def test_nothing_is_carried_when_no_way_leaves_the_table(self):
        self.assertEqual(fade_steps.extract(rom({}), set()), [])


if __name__ == '__main__':
    unittest.main()
