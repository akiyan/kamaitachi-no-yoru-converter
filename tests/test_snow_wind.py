"""The snow's wind: the forest's table and the ones $103A $47-$4A choose (converter/common/snow_wind.py)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common')]
import snow_wind  # noqa: E402


class SnowWindTest(unittest.TestCase):
    def test_table_words_are_displacements_a_frame(self):
        rom = bytearray(0x20000)
        at = snow_wind.lorom(*snow_wind.TABLE)
        words = [0x0307, 0x00FF, 0x01F7, 0xFFFE] + [0x0100] * (snow_wind.ENTRIES - 3)
        for k, w in enumerate(words):
            rom[at + 2 * k:at + 2 * k + 2] = w.to_bytes(2, 'little')
        winds = snow_wind.table(bytes(rom))
        self.assertEqual(len(winds), snow_wind.ENTRIES + 1)
        self.assertEqual(winds[:4], [(7, 3), (-1, 1), (-9, 2), (-2, 0)])

    def test_entry_changes_every_64_counts(self):
        # the forest adds 2 a frame: a new entry every 32 frames; the table wraps after 128
        self.assertEqual(snow_wind.entry(1888), 29)
        self.assertEqual(snow_wind.entry(1888 + 2 * 32 * 3), 32)
        self.assertEqual(snow_wind.entry(64 * 128 + 5), 0)
        self.assertEqual(snow_wind.start({'bank': 6, 'address': 0xC080}), 1888)
        self.assertEqual(snow_wind.start({'bank': 6, 'address': 0x834C}), 0)


TABLES = {1: 0x03E5AA, 2: 0x03E528, 3: 0x03E4A6}


def write(rom, at, data):
    offset = snow_wind.lorom(*at)
    rom[offset:offset + len(data)] = data


def long_read(target):
    return bytes([0xBF, target & 0xFF, target >> 8 & 0xFF, target >> 16])


def store(address):
    return bytes([0x8D, address & 0xFF, address >> 8])


def image(entries=4, numbers=(2, 3, 1, 0), tables=None, split=False):
    """A ROM with the setters, the prologue's mask and the three branches the routine reads with."""
    rom = bytearray(0x400000)
    for effect, number in zip(sorted(snow_wind.VARIANT_SETTERS), numbers):
        write(rom, snow_wind.VARIANT_SETTERS[effect], bytes([0xA9, number & 0xFF, number >> 8]))
    write(rom, snow_wind.VARIANT_MASK_AT, bytes([0x29, (entries - 1) * 2, 0x00]))
    for number, at in snow_wind.VARIANT_READS.items():
        table = TABLES[number]
        write(rom, at, long_read(table + 2))
        write(rom, (at[0], at[1] + 4), store(snow_wind.WIND_NOW))
        write(rom, (at[0], at[1] + 7), long_read(table + (6 if split else 0)))
        write(rom, (at[0], at[1] + 11), store(snow_wind.WIND_BEFORE))
        words = (tables or {}).get(number) or [(k + 1) << 8 | number for k in range(entries + 1)]
        write(rom, (table >> 16, table & 0xFFFF),
              b''.join((word & 0xFFFF).to_bytes(2, 'little') for word in words))
    return bytes(rom)


class Variants(unittest.TestCase):
    def test_each_effect_names_the_table_its_own_handler_writes(self):
        rom = image()
        self.assertEqual([2, 3, 1, 0],
                         [snow_wind.variant_of(rom, effect) for effect in (0x47, 0x48, 0x49, 0x4A)])

    def test_an_effect_that_chooses_no_wind_is_refused(self):
        with self.assertRaises(ValueError):
            snow_wind.variant_of(image(), 0x3F)

    def test_the_mask_of_the_prologue_says_how_long_a_table_is(self):
        self.assertEqual(64, snow_wind.variant_entries(image(entries=64)))
        self.assertEqual(8, snow_wind.variant_entries(image(entries=8)))

    def test_a_table_carries_an_entry_more_than_it_has(self):
        # Entry k's wind is item k + 1 and the fine grains follow item k, so the source reads one
        # word past its last entry, as its own routine does.
        table = snow_wind.variant_table(image(entries=4), 1)
        self.assertEqual(5, len(table))
        self.assertEqual([(1, 1), (1, 2), (1, 3), (1, 4), (1, 5)], table)

    def test_a_pair_the_handler_does_not_keep_in_one_place_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            snow_wind.variant_table(image(split=True), 1)
        self.assertIn('does not keep its pair', str(caught.exception))

    def test_a_table_that_goes_elsewhere_than_the_snow_reads_is_refused(self):
        rom = bytearray(image())
        at = snow_wind.VARIANT_READS[2]
        write(rom, (at[0], at[1] + 4), store(0x1234))
        with self.assertRaises(ValueError) as caught:
            snow_wind.variant_table(bytes(rom), 2)
        self.assertIn('goes elsewhere', str(caught.exception))

    def test_what_a_way_takes_is_the_numbers_its_effects_choose_and_their_tables(self):
        def event(effect):
            return dict(event=dict(token=0x103A, arguments=[dict(value=effect)]))
        events = [event(0x48), event(9), event(0x47), event(0x48)]
        self.assertEqual([0x48, 0x47], snow_wind.used(events))
        out = snow_wind.extract(image(entries=4), snow_wind.used(events))
        self.assertEqual(dict(entries=4, step=1), dict(entries=out['entries'], step=out['step']))
        self.assertEqual({'71': 2, '72': 3}, out['effects'])
        self.assertEqual(['2', '3'], sorted(out['tables']))
        self.assertEqual([[2, 1], [2, 2], [2, 3], [2, 4], [2, 5]], out['tables']['2'])

    def test_the_forest_is_not_a_table_of_its_own_to_carry(self):
        # $4A chooses 0, the forest's own wind, which the runtime already has.
        out = snow_wind.extract(image(entries=4), [0x4A])
        self.assertEqual({'74': 0}, out['effects'])
        self.assertEqual({}, out['tables'])
        self.assertIsNone(snow_wind.extract(image(), []))


if __name__ == '__main__':
    unittest.main()
