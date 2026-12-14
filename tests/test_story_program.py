"""Read the fixed ROM's generated tables the way main.c does, with synthetic stories only."""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
from compile_port import OPS
from port_route import by_instruction, instruction_of
import story_banks
import story_program


def array(header, name):
    match = re.search(r'\b' + name + r'\[\] = \{([^}]*)\}', header)
    return [int(word.rstrip('UL'), 0) for word in match[1].split(',')] if match else []


class InstructionTests(unittest.TestCase):
    def read(self, program):
        header = '\n'.join(story_program.header(program))
        self.assertIn(f'#define NVL_PROG_LEN {len(program)}UL', header)
        codes, prefixes = array(header, 'NVL_PROG'), array(header, 'NVL_PROG_PREFIX')
        self.assertEqual(len(codes) * 2, len(program))
        if prefixes:
            bits = int(re.search(r'#define NVL_PROG_BITS (\d+)', header)[1])
            self.assertLess(max(codes), 65536)
            self.assertLess(len(codes) * 2 + len(prefixes) * 4, len(program) * 2)
            codes = [prefixes[code >> bits] | (code & ((1 << bits) - 1)) for code in codes]
        else:
            self.assertNotIn('NVL_PROG_BITS', header)
        words = [word for pair in codes for word in (pair >> 16, pair & 0xFFFF)]
        self.assertEqual(words, program)
        return words

    def test_the_full_range_of_codes_and_arguments(self):
        # 1024 prefixes need exactly ten bits. The last argument and its code are both 0xFFFF.
        program = []
        for op in range(64):
            for block in range(16):
                for low in (0, 1, 63):
                    program.extend([op, (block << 12) | 0xFC0 | low])
        bits, prefixes, codes = story_program.encode(program)
        self.assertEqual((bits, len(prefixes), codes[-1]), (6, 1024, 0xFFFF))
        self.read(program)

    def test_jumps_and_bookmarks_still_reach_beyond_65535_words(self):
        program = [OPS['GOTO'], 65536] + [OPS['WAIT'], 1] * 32767
        bookmark = instruction_of(len(program), program)
        program += [OPS['PORT_CHOICE'], 8500, OPS['PORT_ON_CHOICE'], 1, OPS['GOTO'], 2]
        words = self.read(by_instruction(program, OPS))
        self.assertEqual(words[1], bookmark)
        self.assertEqual(words[2 * bookmark:2 * bookmark + 2], [OPS['PORT_CHOICE'], 8500])
        self.assertEqual(words[-1], 1)

    def test_a_tiny_program_needs_no_table(self):
        program = [OPS['WAIT'], 0xFFFF, OPS['END'], 0]
        self.assertEqual(story_program.encode(program)[:2], (None, []))
        self.read(program)

    def test_an_invalid_word_or_missing_argument_stops_the_build(self):
        for program in ([], [OPS['TEXT']], [-1, 0], [0, 65536]):
            with self.assertRaises(ValueError):
                story_program.header(program)


class PageIndexTests(unittest.TestCase):
    def check_index(self, places, near, far):
        header = '\n'.join(story_banks.page_header(places))
        banks, bases = array(header, 'port_page_banks'), array(header, 'NVL_PAGES')
        if not banks:
            bank = int(re.search(r'#define PORT_PAGE_BANK\(page\) (\d+)', header)[1])
            banks = [bank] * len(places)
        small, large = array(header, 'port_page_near'), array(header, 'port_page_far')
        self.assertEqual((bool(small), bool(large)), (near, far))
        self.assertTrue(all(0 <= n <= 255 for n in small))
        self.assertTrue(all(0 <= n <= 65535 for n in large))
        for page, (bank, addresses) in enumerate(places):
            i, offset = page, 0
            if small:
                offset = 2 * small[i]
                i >>= 2
            if large:
                offset += large[i]
                i >>= 8
            self.assertEqual((banks[page], bases[i] + offset), (bank, addresses[0]))

    def test_a_single_bank_and_a_partial_last_group(self):
        _, places = story_banks.pack([[b'x' * 63]] * 2051)
        self.assertIn(f'#define PORT_PAGE_BANK(page) {story_banks.FIRST_BANK}', story_banks.page_header(places))
        self.check_index(places, True, True)

    def test_oversized_offsets_leave_out_only_the_level_that_does_not_fit(self):
        _, places = story_banks.pack([[b'x', b'y' * 512]] + [[b'z']] * 20)
        self.check_index(places, False, True)
        _, places = story_banks.pack([[b'z']] * 3 + [[b'x' * 65536]] + [[b'z']] * 20)
        self.check_index(places, True, False)

    def test_crossing_into_a_fixed_page_keeps_the_bank_and_absolute_address(self):
        _, places = story_banks.pack([[b'x' * (story_banks.PAGE_BYTES - 16)]] + [[b'y' * 32]] * 4,
                                     fixed=(1, 0x1F0000))
        self.check_index(places, False, False)


if __name__ == '__main__':
    unittest.main()
