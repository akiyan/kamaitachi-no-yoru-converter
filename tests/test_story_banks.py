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
    def test_text_packed_after_the_tables_fills_the_room_they_leave(self):
        pages = [bytearray()]
        bank, address, _ = story_banks.place(pages, PAGE_BYTES // 2)
        self.assertEqual((bank, address), (FIRST_BANK, WINDOW))
        blocks = [[b'x' * 1022]] * (PAGE_BYTES // 1024)          # a page of text in 1 KB blocks
        pages, places = story_banks.pack(blocks, pages=pages)
        self.assertEqual(len(pages), 2)
        self.assertEqual(len(pages[0]), PAGE_BYTES)                # nothing left over before the next page
        self.assertEqual(len(pages[1]), PAGE_BYTES // 2)
        self.assertEqual(places[0], (FIRST_BANK, [WINDOW + PAGE_BYTES // 2]))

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



class FixedPageTests(unittest.TestCase):
    def test_the_last_page_kept_in_the_fixed_part_is_read_there(self):
        blocks = [[b'x' * (PAGE_BYTES - 4)], [b'abc', b'de']]
        fixed = (1, 0x1F0000)
        pages, places = story_banks.pack(blocks, fixed=fixed)
        self.assertEqual(places[0][0], FIRST_BANK)
        self.assertEqual(places[1], (story_banks.FIXED_PAGE, [0x1F0000, 0x1F0004]))
        bank, address, where = story_banks.place(pages, 8, fixed=fixed)
        self.assertEqual((bank, address), (story_banks.FIXED_PAGE, 0x1F0008))
        story_banks.write_at(pages, where, b'\1\2')
        self.assertEqual(len(story_banks.page_bytes(pages, fixed)), PAGE_BYTES)
        kept = story_banks.fixed_bytes(pages, fixed)
        self.assertEqual(kept[:4], b'abc\0')
        self.assertEqual(kept[8:10], b'\1\2')
        report = story_banks.report(pages, fixed=fixed)
        self.assertEqual(report['pages'], [dict(bank=FIRST_BANK, bytes=PAGE_BYTES - 2)])
        self.assertEqual(report['fixed'], dict(address=0x1F0000, bytes=len(kept)))

    def test_a_page_after_the_kept_one_stops_the_build(self):
        with self.assertRaises(ValueError):
            story_banks.pack([[b'x' * (PAGE_BYTES - 16)], [b'y' * 32]], fixed=(0, 0x100000))
        pages, _ = story_banks.pack([[b'x' * (PAGE_BYTES - 16)]], fixed=(0, 0x100000))
        with self.assertRaises(ValueError):
            story_banks.place(pages, 64, fixed=(0, 0x100000))

    def test_a_kept_page_that_runs_past_the_fixed_part_stops_the_build(self):
        pages, _ = story_banks.pack([[b'abc']], fixed=(0, story_banks.FIXED_END - 2))
        with self.assertRaises(ValueError):
            story_banks.page_bytes(pages, (0, story_banks.FIXED_END - 2))


class HeadTests(unittest.TestCase):
    """Every window page starts with the head (the runs' table): the window then has it whichever
    page is selected. The page the fixed part keeps does without, as the window holds the first."""
    HEAD = b'HEAD'

    def test_every_new_page_starts_with_the_head(self):
        pages = [bytearray(self.HEAD)]
        pages, places = story_banks.pack([[b'x' * (PAGE_BYTES - 16)], [b'y' * 32]], pages=pages, head=self.HEAD)
        self.assertEqual([bytes(page[:4]) for page in pages], [self.HEAD, self.HEAD])
        self.assertEqual(places[1], (FIRST_BANK + 1, [WINDOW + len(self.HEAD)]))
        bank, address, _ = story_banks.place(pages, PAGE_BYTES - 16, head=self.HEAD)
        self.assertEqual((bank, address), (FIRST_BANK + 2, WINDOW + len(self.HEAD)))
        self.assertEqual(story_banks.report(pages, head=self.HEAD)['head'], len(self.HEAD))

    def test_a_block_with_the_head_beyond_a_page_stops_the_build(self):
        with self.assertRaises(ValueError):
            story_banks.pack([[b'x' * (PAGE_BYTES - 2)]], head=self.HEAD)

    def test_the_kept_page_goes_without_the_head(self):
        fixed = (1, 0x1F0000)
        pages, places = story_banks.pack([[b'x' * (PAGE_BYTES - 6)], [b'abc']],
                                         fixed=fixed, pages=[bytearray(self.HEAD)], head=self.HEAD)
        self.assertEqual(places[1], (story_banks.FIXED_PAGE, [0x1F0000]))
        self.assertEqual(story_banks.fixed_bytes(pages, fixed), b'abc\0')


if __name__ == '__main__':
    unittest.main()
