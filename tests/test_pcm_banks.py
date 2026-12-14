import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import pcm_banks
from pcm_banks import ALIGN, FIRST_BANK, PAGE_BYTES, WINDOW

OPS = dict(PORT_SFX_PLAY=26, GOTO=18, TEXT=8, END=23, PORT_ON_CHOICE=44, WAIT=7,
           CLEAR=13, KEYWAIT=21, PORT_SFX_WAIT=31, PORT_BGM_WAIT=60, PORT_CHOICE=32, PORT_CULPRIT=41,
           PORT_IF_FLAG=63, PORT_IF_WORK=84, PORT_IF_NOT_WORK=85)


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


    def test_a_gate_is_a_branch_too(self):
        # A way's gate skips the next command like a choice's option, so both sides are walked
        # (2026-12-10: the sounds past a gate were left out of the pages).
        for gate in ('PORT_IF_FLAG', 'PORT_IF_WORK', 'PORT_IF_NOT_WORK'):
            program = [OPS[gate], 1, OPS['GOTO'], 8, OPS['PORT_SFX_PLAY'], 4,
                       OPS['END'], 0, OPS['PORT_SFX_PLAY'], 6, OPS['END'], 0]
            order, _layered = pcm_banks.plays(program, OPS)
            self.assertEqual(sorted(order), [4, 6], gate)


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

    def test_a_gate_opens_both_sides_of_the_pair_walk(self):
        for gate in ('PORT_IF_FLAG', 'PORT_IF_WORK', 'PORT_IF_NOT_WORK'):
            program = [OPS['PORT_SFX_PLAY'], 1, OPS[gate], 0, OPS['GOTO'], 10,
                       OPS['PORT_SFX_PLAY'], 2, OPS['END'], 0, OPS['PORT_SFX_PLAY'], 3]
            self.assertEqual(pcm_banks.close_plays(program, OPS), {(1, 3), (1, 2)}, gate)

    def test_only_the_sounds_of_the_window_count(self):
        program = [OPS['PORT_SFX_PLAY'], 1, OPS['TEXT'], 0, OPS['PORT_SFX_PLAY'], 2]
        self.assertEqual(pcm_banks.close_plays(program, OPS, ids={1}), set())


class FadeTests(unittest.TestCase):
    def test_each_variant_is_exact_and_keeps_its_length(self):
        size = 2 * ALIGN
        effect = dict(file='tail', release_bytes=size, release_phases=[0, 1])
        first = b'\x01' * (ALIGN - 1) + bytes(ALIGN + 1)
        second = bytes(ALIGN + 7) + b'\x02' * (ALIGN - 7)
        for a, b, shared in ((first, second, ALIGN), (first, bytes(size), ALIGN),
                             (bytes(size), bytes(size), size), (second, first, 0),
                             (b'\x01' * size, b'\x01' * size, 0)):
            with self.subTest(shared=shared):
                samples = {'tail': a + b}
                data = pcm_banks.share_fades(samples, [effect], {'tail'})['tail']
                self.assertEqual(samples['tail'], a + b)
                self.assertEqual(len(data), size * 2 - shared)
                self.assertEqual((data[:size], data[-size:]), (a, b))

    def test_only_plain_two_variant_files_without_other_users(self):
        samples = {'coded': bytes(2 * ALIGN), 'three': bytes(3 * ALIGN), 'shared': bytes(2 * ALIGN)}
        effects = [dict(file=name, release_bytes=ALIGN, release_phases=list(range(len(data) // ALIGN)))
                   for name, data in samples.items()] + [dict(file='shared')]
        self.assertEqual(pcm_banks.share_fades(samples, effects, {'three', 'shared'}), samples)

    def test_sharing_does_not_regroup_pages_or_change_codes(self):
        original = {'coded': bytes(2 * ALIGN), 'tail': bytes(2 * ALIGN), 'fill': bytes(PAGE_BYTES - 4 * ALIGN)}
        order = list(original)
        packed = dict(original, tail=bytes(ALIGN))
        # These would now fit on one page. Retain the old split instead.
        before, old_places = pcm_banks.pack(original, order, vq={'coded'})
        after, places = pcm_banks.pack(packed, order, vq={'coded'}, original=original)
        self.assertEqual(len(after), 2)
        self.assertEqual(places, old_places)
        self.assertEqual(after, [before[0][:-ALIGN], before[1]])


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


class SpareTests(unittest.TestCase):
    """The sounds kept in the fixed area instead of a window (pcm_banks.spare)."""
    QUARTER = PAGE_BYTES // 4

    def samples(self, *quarters):
        return {name: bytes(int(q * self.QUARTER)) for name, q in zip('abcdef', quarters)}

    def test_the_fewest_bytes_that_free_a_page(self):
        samples = self.samples(2, 2, 1, 0.5)     # a and b fill a page, c and d a second one
        cost, names = pcm_banks.cheapest(samples, list('abcd'))
        self.assertEqual(names, {'c', 'd'})      # cheaper than a or b alone, which free nothing anyway
        self.assertEqual(cost, int(1.5 * self.QUARTER) + 2 * ALIGN)
        self.assertEqual(pcm_banks.page_count({'a': samples['a'], 'b': samples['b']}, list('ab')), 1)

    def test_a_window_that_fits_its_pages_gives_none_for_free(self):
        samples = self.samples(2, 2)
        self.assertEqual(pcm_banks.cheapest(samples, list('ab')),
                         (4 * self.QUARTER + 2 * ALIGN, {'a', 'b'}))   # only the whole window frees its page
        self.assertIsNone(pcm_banks.cheapest({}, []))

    def test_a_group_leaves_whole(self):
        samples = self.samples(3.75, 0.5, 0.25)          # a, b, c: 4.5 quarters, two pages
        self.assertEqual(pcm_banks.cheapest(samples, list('abc'))[1], {'b'})
        # b sounds with a, so it leaves with a or not at all, and c alone frees no page.
        self.assertEqual(pcm_banks.cheapest(samples, list('abc'), together=[('b', 'a')])[1], {'a', 'b'})

    def test_the_room_decides_and_the_next_page_is_offered(self):
        windows = {'ambiences': (self.samples(2, 2, 0.25), list('abc'), (), frozenset()),
                   'one-shots': (self.samples(3, 1.5), list('ab'), (), frozenset())}
        kept, used, offer = pcm_banks.spare(windows, 0)
        self.assertEqual((kept, used), ({'ambiences': set(), 'one-shots': set()}, 0))
        self.assertEqual(offer, self.QUARTER // 4 + ALIGN)          # the ambiences' c, the cheapest page
        kept, used, offer = pcm_banks.spare(windows, offer)
        self.assertEqual(kept, {'ambiences': {'c'}, 'one-shots': set()})
        self.assertEqual(used, self.QUARTER // 4 + ALIGN)
        self.assertEqual(offer, int(1.5 * self.QUARTER) + ALIGN)    # then the one-shots' b



class KeepFixedTests(unittest.TestCase):
    def test_a_kept_page_plays_from_the_fixed_area_and_the_later_pages_close_up(self):
        F = FIRST_BANK
        pages = [bytearray(b'a' * 512), bytearray(b'b' * 256), bytearray(b'c' * 256)]
        places = dict(x=(F, WINDOW), y=(F + 1, WINDOW), z=(F + 2, WINDOW))
        window, moved, kept = pcm_banks.keep_fixed(pages, places, F, (1, 0x1F8000))
        self.assertEqual([bytes(p) for p in window], [b'a' * 512, b'c' * 256])
        self.assertEqual(kept, b'b' * 256)
        self.assertEqual(moved, dict(x=(F, WINDOW), y=(pcm_banks.NO_PAGE, 0x1F8000), z=(F + 1, WINDOW)))
        report = pcm_banks.report(window, moved, ['x', 'y', 'z'], first_bank=F)
        self.assertEqual(report['sounds'], 2)
        self.assertEqual(report['play_order_crossings'], [['x', 'z']])

    def test_a_kept_page_starts_on_a_32_kb_bank_below_the_story_window(self):
        pages = [bytearray(256)]
        with self.assertRaises(ValueError):
            pcm_banks.keep_fixed(pages, {}, FIRST_BANK, (0, 0x1F8100))
        with self.assertRaises(ValueError):
            pcm_banks.keep_fixed(pages, {}, FIRST_BANK, (0, pcm_banks.FIXED_BYTES))
        with self.assertRaises(ValueError):
            pcm_banks.keep_fixed(pages, {}, FIRST_BANK, (1, 0x1F8000))



class LayerTests(unittest.TestCase):
    def test_the_layers_are_a_page_at_the_top_of_the_fixed_area(self):
        samples = dict(a=bytes(range(256)) * 3, b=bytes([5]) * 512)
        block, address, places = pcm_banks.layers(samples)
        self.assertEqual(len(block), 1280)
        self.assertEqual(address, pcm_banks.FIXED_BYTES - pcm_banks.FIXED_ALIGN)
        self.assertEqual(places, dict(a=(pcm_banks.NO_PAGE, address), b=(pcm_banks.NO_PAGE, address + 768)))
        self.assertEqual(block[768:], samples['b'])

    def test_codes_open_their_bank_with_its_codebook(self):
        samples = dict(a=bytes(range(256)) * 128, b=bytes([5]) * 512)
        block, address, places = pcm_banks.layers(samples, vq={'a'})
        self.assertEqual(address % pcm_banks.FIXED_ALIGN, 0)
        self.assertEqual(places['a'], (pcm_banks.NO_PAGE, address + pcm_banks.pcm_vq.BOOK))
        self.assertEqual(len(block), pcm_banks.pcm_vq.BOOK + len(samples['a']) // 2 + 512)
        self.assertLessEqual(address + len(block), pcm_banks.FIXED_BYTES)

    def test_no_layers_take_nothing(self):
        self.assertEqual(pcm_banks.layers({}), (b'', pcm_banks.FIXED_BYTES, {}))
        with self.assertRaises(ValueError):
            pcm_banks.layers(dict(a=bytes(PAGE_BYTES + 256)))


if __name__ == '__main__':
    unittest.main()
