import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import pcm_banks
from pcm_banks import ALIGN, FIRST_BANK, PAGE_BYTES, WINDOW

OPS = dict(PORT_SFX_PLAY=26, GOTO=18, TEXT=8, END=23, PORT_ON_CHOICE=44, WAIT=7)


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


class PackTests(unittest.TestCase):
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
