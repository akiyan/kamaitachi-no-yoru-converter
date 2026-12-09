import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import pcm_banks
from pcm_banks import ALIGN, FIRST_BANK, PAGE_BYTES, WINDOW

OPS = dict(PORT_SFX_PLAY=26, GOTO=18, TEXT=8, END=23, PORT_ON_CHOICE=44, WAIT=7,
           CLEAR=13, KEYWAIT=21, PORT_SFX_WAIT=31, PORT_BGM_WAIT=60, PORT_CHOICE=32, PORT_CULPRIT=41)


class PlayOrderTests(unittest.TestCase):
    def test_the_order_follows_the_program_and_its_jumps(self):
        program = [OPS['PORT_SFX_PLAY'], 3, OPS['GOTO'], 8, OPS['PORT_SFX_PLAY'], 9,
                   OPS['TEXT'], 0, OPS['PORT_SFX_PLAY'], 1, OPS['PORT_SFX_PLAY'], 3,
                   OPS['END'], 0, OPS['PORT_SFX_PLAY'], 7]
        order, layered = pcm_banks.plays(program, OPS)
        self.assertEqual(order, [3, 1])          # 9 is jumped over, 3 is already there, END stops
        self.assertEqual(layered, set())

    def test_a_branch_and_a_layer(self):
        program = [OPS['PORT_ON_CHOICE'], 0, OPS['GOTO'], 8, OPS['PORT_SFX_PLAY'], 4,
                   OPS['END'], 0, OPS['PORT_SFX_PLAY'], 0x8000 | 5, OPS['PORT_SFX_PLAY'], 6]
        order, layered = pcm_banks.plays(program, OPS)
        self.assertEqual(order, [6, 4])          # the choice's own path first, then the one it skips to
        self.assertEqual(layered, {5})


class ClosePlayTests(unittest.TestCase):
    def test_sounds_with_only_text_between_them_are_a_pair(self):
        program = [OPS['PORT_SFX_PLAY'], 1, OPS['TEXT'], 0, OPS['PORT_SFX_PLAY'], 2,
                   OPS['CLEAR'], 0, OPS['PORT_SFX_PLAY'], 3]
        # 2 follows 1 with only text in between; 3 is on the other side of the page clear.
        self.assertEqual(pcm_banks.close_plays(program, OPS), {(1, 2)})

    def test_a_barrier_between_them_is_enough(self):
        for name in ('PORT_SFX_WAIT', 'KEYWAIT', 'PORT_BGM_WAIT', 'PORT_CHOICE', 'PORT_CULPRIT'):
            program = [OPS['PORT_SFX_PLAY'], 1, OPS[name], 0, OPS['PORT_SFX_PLAY'], 2]
            self.assertEqual(pcm_banks.close_plays(program, OPS), set(), name)

    def test_the_walk_follows_jumps_and_both_sides_of_a_branch(self):
        program = [OPS['PORT_SFX_PLAY'], 1, OPS['PORT_ON_CHOICE'], 0, OPS['GOTO'], 10,
                   OPS['PORT_SFX_PLAY'], 2, OPS['END'], 0, OPS['PORT_SFX_PLAY'], 3]
        self.assertEqual(pcm_banks.close_plays(program, OPS), {(1, 3), (1, 2)})

    def test_only_the_sounds_of_the_window_count(self):
        program = [OPS['PORT_SFX_PLAY'], 1, OPS['TEXT'], 0, OPS['PORT_SFX_PLAY'], 2]
        self.assertEqual(pcm_banks.close_plays(program, OPS, ids={1}), set())


class PackTests(unittest.TestCase):
    def test_a_pair_that_sounds_together_shares_a_page(self):
        half = PAGE_BYTES // 2
        samples = {'a': bytes(half), 'b': bytes(half), 'c': bytes(ALIGN)}
        # Without the group, next fit fills the first page with a and b and c opens the second one.
        pages, places = pcm_banks.pack(samples, ['a', 'b', 'c'], together=[('b', 'c')])
        self.assertEqual(places['b'][0], places['c'][0])
        self.assertEqual([places[name][0] for name in 'abc'],
                         [FIRST_BANK, FIRST_BANK + 1, FIRST_BANK + 1])
        self.assertEqual(pcm_banks.report(pages, places, ['a', 'b', 'c'],
                                          together=[('b', 'c')])['group_crossings'], [])

    def test_a_group_larger_than_a_page_is_reported(self):
        samples = {'a': bytes(PAGE_BYTES - ALIGN), 'b': bytes(PAGE_BYTES - ALIGN)}
        pages, places = pcm_banks.pack(samples, ['a', 'b'], together=[('a', 'b')])
        self.assertNotEqual(places['a'][0], places['b'][0])
        self.assertEqual(pcm_banks.report(pages, places, ['a', 'b'],
                                          together=[('a', 'b')])['group_crossings'], [['a', 'b']])


    def test_next_fit_keeps_the_play_order_together(self):
        half = PAGE_BYTES // 2
        samples = {'a': bytes(half), 'b': bytes(half), 'c': bytes(ALIGN), 'd': bytes(ALIGN)}
        pages, places = pcm_banks.pack(samples, ['a', 'b', 'c', 'd'])
        self.assertEqual(len(pages), 2)
        # c does not go back into the room a and b left: the page is closed for good.
        self.assertEqual([places[name][0] for name in 'abcd'],
                         [FIRST_BANK, FIRST_BANK, FIRST_BANK + 1, FIRST_BANK + 1])
        self.assertEqual(places['a'][1], WINDOW)
        self.assertEqual(places['c'][1], WINDOW)
        self.assertEqual(places['d'][1], WINDOW + ALIGN)

    def test_a_page_is_filled_again_where_that_saves_one(self):
        half, three = PAGE_BYTES // 2, PAGE_BYTES // 4 * 3
        samples = {'a': bytes(half), 'b': bytes(three), 'c': bytes(half)}
        # Next fit: a, then b in a page of its own, then c in a third. c fits beside a instead.
        pages, places = pcm_banks.pack(samples, ['a', 'b', 'c'])
        self.assertEqual(len(pages), 2)
        self.assertEqual(places['c'][0], places['a'][0])
        self.assertEqual(places['c'][1], WINDOW + half)

    def test_the_largest_groups_first_where_that_saves_a_page(self):
        small, large = ALIGN * 820, ALIGN * 1228            # 820 + 1228 blocks fill a page exactly
        samples = {'a': bytes(small), 'b': bytes(small), 'c': bytes(large), 'd': bytes(large)}
        # In play order both next fit and first fit take three pages (a and b, then c, then d).
        pages, places = pcm_banks.pack(samples, ['a', 'b', 'c', 'd'])
        self.assertEqual(len(pages), 2)
        self.assertTrue(all(len(page) == PAGE_BYTES for page in pages))

    def test_a_group_stays_whole_in_every_way_of_filling(self):
        small, large = ALIGN * 820, ALIGN * 1228
        samples = {'a': bytes(small), 'b': bytes(small), 'c': bytes(large), 'd': bytes(large)}
        pages, places = pcm_banks.pack(samples, ['a', 'b', 'c', 'd'], together=[('a', 'b')])
        # a and b (1640 blocks) fit beside neither c nor d, so the group costs the third page.
        self.assertEqual(places['a'][0], places['b'][0])
        self.assertEqual(len(pages), 3)

    def test_samples_the_route_never_plays_follow_in_name_order(self):
        samples = {'z': bytes(ALIGN), 'y': bytes(ALIGN), 'x': bytes(ALIGN)}
        pages, places = pcm_banks.pack(samples, ['y'])
        self.assertEqual(len(pages), 1)
        self.assertEqual(sorted(places, key=lambda n: places[n][1]), ['y', 'x', 'z'])

    def test_every_sample_starts_on_a_block_boundary(self):
        samples = {'a': bytes(ALIGN * 3), 'b': bytes(ALIGN)}
        pages, places = pcm_banks.pack(samples, ['a', 'b'])
        self.assertTrue(all(address % ALIGN == 0 for _, address in places.values()))
        self.assertEqual(len(pcm_banks.page_bytes(pages)), PAGE_BYTES)

    def test_a_sample_larger_than_a_page_stops_the_build(self):
        with self.assertRaises(ValueError):
            pcm_banks.pack({'a': bytes(PAGE_BYTES + ALIGN)}, ['a'])


class ReportTests(unittest.TestCase):
    def test_the_record_names_where_the_play_order_crosses_a_page(self):
        half = PAGE_BYTES // 2
        samples = {'a': bytes(half), 'b': bytes(half), 'c': bytes(ALIGN)}
        pages, places = pcm_banks.pack(samples, ['a', 'b', 'c'])
        report = pcm_banks.report(pages, places, ['a', 'b', 'c'])
        self.assertEqual(report['play_order_crossings'], [['b', 'c']])
        self.assertEqual(report['sounds'], 3)
        self.assertEqual([page['bank'] for page in report['pages']], [FIRST_BANK, FIRST_BANK + 1])


if __name__ == '__main__':
    unittest.main()
