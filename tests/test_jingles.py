"""Songs that play in place of a one-shot effect (synthetic data)."""
from pathlib import Path
import sys
import unittest

import json
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'targets/md/engine/scripts'), str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
import compile_port  # noqa: E402
import md_music  # noqa: E402
import rom_mml  # noqa: E402


class Jingles(unittest.TestCase):
    EFFECT = dict(logical_id=58, loop=False, half=True, bytes=6656, marker_frames=[])

    def test_effect_index_song_and_the_length_of_its_pcm(self):
        effects = [dict(self.EFFECT, logical_id=12), self.EFFECT]
        lines = compile_port.jingle_cases(effects, {'58': dict(song=203)})
        # 6,656 bytes at 6,650 Hz last just over a second: 60 frames of 59.92 Hz.
        self.assertEqual(lines, ['#define PORT_JINGLE_CASES case 1: *frames = 60; return 203;'])
        self.assertEqual(compile_port.jingle_cases(effects[:1], {'58': dict(song=203)}), [])

    def test_only_a_plain_one_shot_can_be_replaced(self):
        for change in (dict(loop=True), dict(transition=True), dict(marker_frames=[10]), dict(ambience=True)):
            with self.assertRaisesRegex(ValueError, 'plain one-shot'):
                compile_port.jingle_cases([dict(self.EFFECT, **change)], {'58': dict(song=203)})


class JingleScale(unittest.TestCase):
    def test_a_jingle_is_on_the_effects_scale_and_moves_with_their_gain(self):
        # The song plays at the YM2612's top volume for this level on the trace's scale: the effects' gain
        # comes off it, so a louder PCM puts the jingle's notes higher as well.
        with tempfile.TemporaryDirectory() as work:
            levels = Path(work) / 'pcm-levels.json'
            for gain in (9.0, 6.0):
                levels.write_text(json.dumps(dict(gain_db=gain, peak_ceiling=0.8)))
                self.assertAlmostEqual(md_music.jingle_top_db(levels), rom_mml.MD_JINGLE_UNITY_DB - gain)


if __name__ == '__main__':
    unittest.main()
