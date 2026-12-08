import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import story_banks
from story_banks import FIRST_BANK, PAGE_BYTES, WINDOW


class PackTests(unittest.TestCase):
    def test_a_block_stays_whole_and_every_item_is_terminated(self):
        pages, places = story_banks.pack([[b'abc', b'de'], [b'f']])
        self.assertEqual([bank for bank, _ in places], [FIRST_BANK, FIRST_BANK])
        page = bytes(pages[0])
        addresses = places[0][1] + places[1][1]
        for address, item in zip(addresses, (b'abc', b'de', b'f')):
            at = address - WINDOW
            self.assertEqual(page[at:at + len(item)], item)
            self.assertEqual(page[at + len(item)], 0)     # the renderer reads to the NUL

    def test_a_block_that_does_not_fit_the_room_left_starts_the_next_page(self):
        pages, places = story_banks.pack([[b'x' * (PAGE_BYTES - 16)], [b'y' * 32]])
        self.assertEqual([bank for bank, _ in places], [FIRST_BANK, FIRST_BANK + 1])
        self.assertEqual(places[1][1], [WINDOW])
        self.assertEqual(len(pages), 2)

    def test_a_block_larger_than_a_page_stops_the_build(self):
        with self.assertRaises(ValueError):
            story_banks.pack([[b'x' * PAGE_BYTES]])

    def test_every_page_is_padded_to_its_full_size(self):
        pages, _ = story_banks.pack([[b'abc']])
        self.assertEqual(len(story_banks.page_bytes(pages)), PAGE_BYTES)


class TableTests(unittest.TestCase):
    def test_a_table_is_written_where_it_was_reserved(self):
        pages, _ = story_banks.pack([[b'abc']])
        bank, address, where = story_banks.place(pages, 48)
        self.assertEqual(bank, FIRST_BANK)
        story_banks.write_at(pages, where, b'\1\2\3')
        at = address - WINDOW
        self.assertEqual(bytes(pages[0][at:at + 4]), b'\1\2\3\0')

    def test_a_table_that_does_not_fit_the_room_left_takes_the_next_page(self):
        pages, _ = story_banks.pack([[b'x' * (PAGE_BYTES - 16)]])
        bank, address, _ = story_banks.place(pages, 64)
        self.assertEqual((bank, address), (FIRST_BANK + 1, WINDOW))

    def test_a_table_larger_than_a_page_stops_the_build(self):
        pages, _ = story_banks.pack([[b'a']])
        with self.assertRaises(ValueError):
            story_banks.place(pages, PAGE_BYTES + 1)

    def test_writing_more_than_was_reserved_stops_the_build(self):
        pages, _ = story_banks.pack([[b'a']])
        _, _, where = story_banks.place(pages, 8)
        with self.assertRaises(ValueError):
            story_banks.write_at(pages, where, b'x' * 9)


if __name__ == '__main__':
    unittest.main()
