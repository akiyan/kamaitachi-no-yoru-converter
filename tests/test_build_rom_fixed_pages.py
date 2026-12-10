import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/md'))
import build_rom
from build_rom import FIXED_BYTES


def report(*sizes):
    return dict(pages=[dict(bank=4 + i, bytes=size) for i, size in enumerate(sizes)])


def best(room, reports):
    choices = build_rom.fixed_page_choices(room, reports)
    return choices[0] if choices else {}


class FixedPagesTests(unittest.TestCase):
    def test_every_window_that_fits_the_most_aligned_highest(self):
        kept = best(0x80000, {'story': report(0x7FF00, 0x10001), 'backgrounds': report(0x7F000, 0x20000, 0x7E000),
                              'one-shots': report(0x7FFF0, 0x9000)})
        sounds = FIXED_BYTES - 0x10000                        # 0x9000 on two 32 KB banks
        story = (sounds - 0x10001) // 0x100 * 0x100
        self.assertEqual(kept, {'one-shots': [1, sounds], 'story': [1, story],
                                'backgrounds': [1, story - 0x20000]})
        self.assertEqual(kept['one-shots'][1] % 0x8000, 0)

    def test_the_most_pages_then_the_fewest_bytes(self):
        reports = dict(story=report(0x2FF00), backgrounds=report(0x7F000, 0x20000))
        # Either fits alone, not both: the smaller first, then the other.
        self.assertEqual(build_rom.fixed_page_choices(0x30000, reports),
                         [dict(backgrounds=[1, FIXED_BYTES - 0x20000]), dict(story=[0, FIXED_BYTES - 0x2FF00])])
        # Both, exactly.
        self.assertEqual(len(best(0x4FF00, reports)), 2)
        # The story's candidate is its last page, not its smallest.
        self.assertEqual(best(0x30000, dict(story=report(0x8000, 0x7FFF0), backgrounds=report(0x7F000, 0x20000))),
                         dict(backgrounds=[1, FIXED_BYTES - 0x20000]))
        # A sound page takes its size rounded up to 32 KB banks.
        self.assertEqual(best(0x2C000, {'one-shots': report(0x28001)}), {})
        self.assertEqual(best(0x30000, {'one-shots': report(0x28001)}), {'one-shots': [0, FIXED_BYTES - 0x30000]})

    def test_the_pages_go_below_the_layers(self):
        top = FIXED_BYTES - 0x18000                           # the sounds played as layers above
        self.assertEqual(build_rom.fixed_page_choices(0x30000, {'one-shots': report(0x28001)}, top),
                         [{'one-shots': [0, top - 0x30000]}])
        self.assertEqual(build_rom.fixed_page_choices(0x30000, dict(story=report(0x2FF00)), top),
                         [dict(story=[0, top - 0x2FF00])])

    def test_nothing_is_kept_where_nothing_fits(self):
        self.assertEqual(build_rom.fixed_page_choices(0x1FFFF, dict(story=report(0x7FF00, 0x30000),
                                                                    backgrounds=report(0x20000))), [])


if __name__ == '__main__':
    unittest.main()
