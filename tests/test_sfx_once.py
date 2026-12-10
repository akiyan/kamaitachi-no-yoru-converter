"""Sounds that play once keep their silences out of the ROM (build_route_sfx.pack_silences) and play
from a timeline of segments (compile_port.sfx_segments, main.c portSfxServiceTimeline). Synthetic PCM."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md'), str(ROOT / 'targets/md/engine/scripts')]
from build_route_sfx import pack_silences  # noqa: E402
from pcm_loop import ALIGNMENT  # noqa: E402

spec = importlib.util.spec_from_file_location('compile_port', ROOT / 'targets/md/engine/scripts/compile_port.py')
compile_port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compile_port)


def sound(blocks, audible):
    data = bytearray(blocks * ALIGNMENT)
    for block in audible:
        data[block * ALIGNMENT] = 9
    return bytes(data)


class PackSilencesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pcm = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def entry(self, name, data, logical, **fields):
        (self.pcm / name).write_bytes(data)
        return dict(dict(logical_id=logical, file=name, loop=False, half=True, bytes=len(data)), **fields)

    def test_a_once_played_sound_becomes_a_timeline_the_compiler_takes(self):
        data = sound(32, [1, 2, 10])
        entry = self.entry('once.pcm', data, 1)
        pack_silences([entry], self.pcm)
        self.assertEqual(entry['timeline_bytes'], len(data))
        self.assertEqual(entry['bytes'], 3 * ALIGNMENT)
        self.assertEqual(compile_port.sfx_segments(entry),
                         [(ALIGNMENT, 0, 2 * ALIGNMENT), (10 * ALIGNMENT, 2 * ALIGNMENT, ALIGNMENT)])

    def test_sounds_played_some_other_way_keep_their_pcm(self):
        data = sound(32, [1, 10])
        entries = [self.entry('jingle.pcm', data, 58),
                   self.entry('tail.pcm', data, 2, release_phases=[0], release_bytes=len(data)),
                   self.entry('selector.pcm', data, 3, transition=True),
                   self.entry('shared.pcm', data, 4), self.entry('shared.pcm', data, 5, loop=True)]
        pack_silences(entries, self.pcm, keep={58})
        for entry in entries:
            self.assertNotIn('segments', entry)
            self.assertEqual((self.pcm / entry['file']).read_bytes(), data)

    def test_a_loop_still_packs_as_a_loop(self):
        data = sound(32, [1, 20])
        entry = self.entry('loop.pcm', data, 6, loop=True, loop_offset_bytes=16 * ALIGNMENT)
        pack_silences([entry], self.pcm)
        self.assertEqual(entry['timeline_bytes'], len(data))
        self.assertEqual(len(compile_port.sfx_segments(entry)), 2)


class SegmentCheckTests(unittest.TestCase):
    ONCE = dict(loop=False, half=True, bytes=2 * ALIGNMENT, timeline_bytes=16 * ALIGNMENT,
                segments=[dict(start_sample=0, offset_bytes=0, bytes=ALIGNMENT),
                          dict(start_sample=8 * ALIGNMENT, offset_bytes=ALIGNMENT, bytes=ALIGNMENT)])

    def test_a_once_played_timeline_needs_no_wrap(self):
        self.assertEqual(len(compile_port.sfx_segments(self.ONCE)), 2)

    def test_a_bad_once_played_timeline_stops_the_build(self):
        for change in (dict(loop_offset_bytes=ALIGNMENT), dict(release_phases=[0]), dict(bytes=3 * ALIGNMENT),
                       dict(segments=[dict(start_sample=0, offset_bytes=0, bytes=ALIGNMENT),
                                      dict(start_sample=2 * ALIGNMENT, offset_bytes=ALIGNMENT, bytes=ALIGNMENT)])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                compile_port.sfx_segments(dict(self.ONCE, **change))

    def test_a_jingle_with_segments_stops_the_build(self):
        effect = dict(self.ONCE, logical_id=58)
        with self.assertRaises(ValueError):
            compile_port.jingle_cases([effect], {'58': dict(song=1)})


if __name__ == '__main__':
    unittest.main()
