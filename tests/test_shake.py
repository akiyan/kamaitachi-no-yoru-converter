"""The shakes of the picture read out of the ROM's handlers (converter/md/shake.py), on synthetic code."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/md'))
import shake  # noqa: E402


def write(rom, at, data):
    offset = shake.lorom(*at)
    rom[offset:offset + len(data)] = data


def long_read(target):
    """LDA long,X of the word at `target`."""
    return bytes([0xBF, target & 0xFF, target >> 8 & 0xFF, target >> 16])


def store(address):
    return bytes([0x8D, address & 0xFF, address >> 8])


def immediate(opcode, value):
    return bytes([opcode, value & 0xFF, value >> 8])


TABLE = 0x038DB8


def car(steps=((2, 0), (3, 8)), long_steps=((-1, 1), (3, 9), (3, -3)),
        passes=4, mask=0x1F, add=0x10, table=TABLE, long_offset=None,
        wind=1, clear=False):
    """A ROM with the car's handler ($21) where the reader looks for each of its instructions."""
    rom = bytearray(0x400000)
    spec = shake.EFFECTS[0x21]
    write(rom, spec['table_at'], long_read(table))
    write(rom, spec['second_at'], long_read(table + 2))
    write(rom, spec['sentinel_at'], immediate(0xC9, shake.SENTINEL))
    write(rom, spec['shadows'][0], store(shake.BG1_H))
    write(rom, spec['shadows'][1], store(shake.BG1_V))
    write(rom, spec['passes_at'], immediate(0xA9, passes))
    write(rom, spec['mask_at'], immediate(0x29, mask))
    write(rom, spec['add_at'], immediate(0x69, add))
    write(rom, spec['wind_at'], immediate(0xA9, wind))
    if clear:
        write(rom, (0x03, 0x8CB0), bytes([0x9C, shake.WIND & 0xFF, shake.WIND >> 8]))
    pairs = bytearray()
    for across, down in steps:
        pairs += (across & 0xFFFF).to_bytes(2, 'little') + (down & 0xFFFF).to_bytes(2, 'little')
    pairs += shake.SENTINEL.to_bytes(2, 'little')
    if long_offset is None:
        long_offset = len(pairs)
    pairs = pairs.ljust(long_offset, b'\xAA')
    for across, down in long_steps:
        pairs += (across & 0xFFFF).to_bytes(2, 'little') + (down & 0xFFFF).to_bytes(2, 'little')
    pairs += shake.SENTINEL.to_bytes(2, 'little')
    write(rom, spec['long_at'], immediate(0xE0, long_offset))
    write(rom, (table >> 16, table & 0xFFFF), bytes(pairs))
    return bytes(rom)


def tremor(steps=((3, 1), (3, 4), (-1, -3)), table=0x038D12):
    """A ROM with $34's handler where the reader looks for its instructions: the earthquake's table,
    the picture's two scrolls, and a sentinel that ends the walk."""
    rom = bytearray(0x400000)
    spec = shake.EFFECTS[0x34]
    write(rom, spec['table_at'], long_read(table))
    write(rom, spec['second_at'], long_read(table + 2))
    write(rom, spec['sentinel_at'], immediate(0xC9, shake.SENTINEL))
    write(rom, spec['shadows'][0], store(shake.BG1_H))
    write(rom, spec['shadows'][1], store(shake.BG1_V))
    pairs = bytearray()
    for across, down in steps:
        pairs += (across & 0xFFFF).to_bytes(2, 'little') + (down & 0xFFFF).to_bytes(2, 'little')
    pairs += shake.SENTINEL.to_bytes(2, 'little')
    write(rom, (table >> 16, table & 0xFFFF), bytes(pairs))
    return bytes(rom)


class OneShot(unittest.TestCase):
    """$34: the earthquake's table walked once, which ends itself at the sentinel."""

    def test_the_table_comes_out_as_a_shake_that_does_not_repeat(self):
        out = shake.table(tremor(), 0x34)
        self.assertEqual([[3, 1], [3, 4], [-1, -3]], out['steps'])
        self.assertFalse(out['repeats'])
        self.assertEqual('$03:8D12', out['address'])
        # One part only, and no wind of its own: the fields the car's table carries stay away.
        for key in ('long_steps', 'passes', 'interval_mask', 'interval_add', 'wind'):
            self.assertNotIn(key, out)

    def test_another_scroll_than_the_picture_s_is_refused(self):
        rom = bytearray(tremor())
        write(rom, shake.EFFECTS[0x34]['shadows'][1], store(shake.BG2_V))
        with self.assertRaisesRegex(ValueError, 'writes other scrolls'):
            shake.table(bytes(rom), 0x34)


class Car(unittest.TestCase):
    def test_both_parts_of_the_table_come_out_with_the_counts_of_the_long_runs(self):
        out = shake.table(car(), 0x21)
        self.assertEqual([[2, 0], [3, 8]], out['steps'])
        self.assertEqual([[-1, 1], [3, 9], [3, -3]], out['long_steps'])
        self.assertEqual((4, 0x1F, 0x10), (out['passes'], out['interval_mask'], out['interval_add']))
        self.assertEqual('$03:8DB8', out['address'])

    def test_the_wind_the_shake_turns_the_snow_to_comes_out(self):
        self.assertEqual(1, shake.table(car(wind=1), 0x21)['wind'])
        self.assertEqual(2, shake.table(car(wind=2), 0x21)['wind'])
        self.assertNotIn('wind_after', shake.table(car(), 0x21))

    def test_a_long_part_that_is_not_right_after_the_short_one_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            shake.table(car(long_offset=0x20), 0x21)
        self.assertIn('long shake right after', str(caught.exception))

    def test_a_handler_that_writes_another_scroll_is_refused(self):
        rom = bytearray(car())
        write(rom, shake.EFFECTS[0x21]['shadows'][1], store(shake.BG2_V))
        with self.assertRaises(ValueError) as caught:
            shake.table(bytes(rom), 0x21)
        self.assertIn('writes other scrolls', str(caught.exception))

    def test_a_shake_too_far_from_the_middle_is_not_a_shake(self):
        with self.assertRaises(ValueError) as caught:
            shake.table(car(steps=((2, 0), (3, 80))), 0x21)
        self.assertIn('shakes by (3, 80)', str(caught.exception))

    def test_a_table_without_its_end_is_refused(self):
        rom = bytearray(car())
        write(rom, (TABLE >> 16, TABLE & 0xFFFF), bytes(4 * shake.LIMIT))
        with self.assertRaises(ValueError) as caught:
            shake.table(bytes(rom), 0x21)
        self.assertIn('does not end', str(caught.exception))


class Fine(unittest.TestCase):
    """$4F walks one part and turns the snow back where it ends ($03:8CB0)."""

    def rom(self, steps=((2, -1), (3, 1)), clear=True, wind=1):
        rom = bytearray(0x400000)
        spec = shake.EFFECTS[0x4F]
        table = 0x038CE0
        write(rom, spec['table_at'], long_read(table))
        write(rom, spec['second_at'], long_read(table + 2))
        write(rom, spec['sentinel_at'], immediate(0xC9, shake.SENTINEL))
        write(rom, spec['shadows'][0], store(shake.BG2_H))
        write(rom, spec['shadows'][1], store(shake.BG2_V))
        write(rom, spec['wind_at'], immediate(0xA9, wind))
        if clear:
            write(rom, spec['wind_clear_at'], bytes([0x9C, shake.WIND & 0xFF, shake.WIND >> 8]))
        pairs = bytearray()
        for across, down in steps:
            pairs += (across & 0xFFFF).to_bytes(2, 'little') + (down & 0xFFFF).to_bytes(2, 'little')
        pairs += shake.SENTINEL.to_bytes(2, 'little')
        write(rom, (table >> 16, table & 0xFFFF), bytes(pairs))
        return bytes(rom)

    def test_one_part_and_the_wind_it_leaves(self):
        out = shake.table(self.rom(), 0x4F)
        self.assertEqual([[2, -1], [3, 1]], out['steps'])
        self.assertNotIn('long_steps', out)
        self.assertEqual((1, 0), (out['wind'], out['wind_after']))

    def test_an_end_that_does_not_clear_the_wind_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            shake.table(self.rom(clear=False), 0x4F)
        self.assertIn('does not clear the wind', str(caught.exception))


class Used(unittest.TestCase):
    def test_the_shakes_of_a_way_come_in_the_order_they_first_appear(self):
        def event(effect):
            return dict(event=dict(token=0x103A, arguments=[dict(value=effect)]))
        events = [event(0x4F), event(0), event(0x21), event(0x4F), event(0x33)]
        self.assertEqual([0x4F, 0x21], shake.used(events))


if __name__ == '__main__':
    unittest.main()
