"""Which $1047 selector each $1046 of the ways is under (build_route_sfx.marker_reads), on synthetic ways."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/common'))
sys.path.insert(0, str(ROOT / 'converter/md'))
from build_route_sfx import marker_reads  # noqa: E402


def event(token, *values):
    return dict(event=dict(token=token, arguments=[dict(value=v) for v in values]))


def way(*events, branch=None):
    route = dict(events=list(events))
    if branch is not None:
        route['branches'] = [dict(events=list(branch), merge=None, option=0,
                                  choice=dict(index=len(route['events'])))]
    return route


class Reads(unittest.TestCase):
    def test_a_read_after_the_sounds_own_selector_is_under_it(self):
        reads = marker_reads(way(event(0x1041, 160), event(0x1047, 8, 160), event(0x1046, 160)))
        self.assertEqual({160: [8]}, reads)

    def test_a_read_with_no_selector_is_under_none(self):
        reads = marker_reads(way(event(0x1041, 160), event(0x1046, 160)))
        self.assertEqual({160: [None]}, reads)

    def test_a_selector_on_another_sound_does_not_count(self):
        reads = marker_reads(way(event(0x1041, 160), event(0x1047, 8, 144), event(0x1046, 160)))
        self.assertEqual({160: [None], }, reads)

    def test_a_new_play_puts_the_sound_out_from_under_the_selector(self):
        reads = marker_reads(way(event(0x1041, 160), event(0x1047, 8, 160), event(0x1041, 160),
                                 event(0x1046, 160)))
        self.assertEqual({160: [None]}, reads)

    def test_a_stop_or_a_fade_does_the_same(self):
        for token in (0x1042, 0x1044):
            arguments = (160,) if token == 0x1042 else (10, 160)
            reads = marker_reads(way(event(0x1041, 160), event(0x1047, 8, 160),
                                     event(token, *arguments), event(0x1046, 160)))
            self.assertEqual({160: [None]}, reads, f'${token:04X}')

    def test_every_read_of_every_way_is_there(self):
        reads = marker_reads(way(event(0x1041, 160), event(0x1047, 8, 160), event(0x1046, 160),
                                 branch=[event(0x1046, 160)]))
        # The branch sees the way's state at its choice, so its read is under the selector too. A read
        # the ways share is listed once for each of them, which only raises the reads to measure.
        self.assertEqual({160: [8, 8, 8]}, reads)


if __name__ == '__main__':
    unittest.main()
