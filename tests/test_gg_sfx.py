import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_music  # noqa: E402
import gg_sfx  # noqa: E402


def voice(level, pitch=0x1000, f0=None, noise=False, keyed=False, sample_noise=False):
    traits = None if noise else dict(noise=sample_noise, f0=f0, brightness=2000.0, flatness=0.5 if sample_noise else 0.0)
    return dict(level=level, srcn=0, pitch=pitch, noise=noise, volume=1.0, echo=False, keyed=keyed, traits=traits)


def frame(*voices, noise_clock=0):
    return dict(voices=list(voices) + [None] * (8 - len(voices)), noise_clock=noise_clock, master=1.0, echo=0.0,
                peak=1000)


class TraitsTest(unittest.TestCase):
    def test_tone(self):
        wave = (np.sin(2 * np.pi * 500 * np.arange(64 * 16) / 32000) * 8000).astype(int).tolist()
        traits = gg_sfx.sample_traits(wave, 0)
        self.assertFalse(traits['noise'])
        self.assertAlmostEqual(traits['f0'], 500, delta=10)

    def test_noise_and_looped_noise(self):
        rng = np.random.default_rng(1)
        noise = (rng.standard_normal(4096) * 4000).astype(int).tolist()
        self.assertTrue(gg_sfx.sample_traits(noise, None)['noise'])
        # A loop of noise repeats itself, but is still noise, even when coloured (low flatness).
        self.assertTrue(gg_sfx.sample_traits(noise[:1800], 0)['noise'])
        smooth = np.convolve(rng.standard_normal(1777), np.ones(24) / 24, 'same') * 8000
        self.assertTrue(gg_sfx.sample_traits(smooth.astype(int).tolist(), 0)['noise'])


class PcmTest(unittest.TestCase):
    def test_volume_bytes_keep_the_waveform_polarity_and_end_in_silence(self):
        samples = np.zeros(1200, dtype=np.int16)
        samples[400], samples[401] = -16000, 16000
        encoded = gg_sfx.encode_pcm(samples)
        self.assertEqual(len(encoded), len(samples))
        self.assertTrue(all((value & 0xF0) == 0x90 for value in encoded))
        self.assertEqual((encoded[0], encoded[-1]), (0x9F, 0x9F))
        self.assertGreater(encoded[400], encoded[402])
        self.assertLess(encoded[401], encoded[402])

    def test_pcm_keeps_effect_ids_and_does_not_cross_a_bank(self):
        # (A menu sound comes last, after the ways' effects.)
        tokens = [('audio', 0x1041, [5]), ('glyph', 1), ('audio', 0x1041, [6])]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sounds, voices = root / 'sounds.json', root / 'voices.json'
            sounds.write_text(json.dumps(dict(sounds=[dict(logical_id=i, loop=False) for i in (5, 6)]
                                                 + [dict(logical_id=9, loop=False, menu='bookmark_decide')])))
            voices.write_text(json.dumps(dict(sounds={'5': {'pcm': True}})))
            music = root / 'music.json'
            music.write_text(json.dumps(dict(bgm={})))
            payload = b'\x9f\x90\x9f'
            packed = bytes(gg_music.BANK - 1)
            with mock.patch.object(gg_sfx, 'SOUNDS', sounds), mock.patch.object(gg_sfx, 'VOICES', voices), \
                    mock.patch.object(gg_sfx, 'MUSIC', music), \
                    mock.patch.object(gg_sfx, 'render_pcm', return_value=payload), \
                    mock.patch.object(gg_sfx, 'traces', return_value={(6,): [frame(voice(3000, f0=500))],
                                                                  (9,): [frame(voice(3000, f0=900))]}), \
                    mock.patch.object(gg_sfx, 'pack', return_value=(packed, [(0, 0, 0, 0)] * 2)):
                report = gg_sfx.build(root, root / 'out', tokens)
            self.assertEqual([row['logical'] for row in report['sounds']], [5, 6, 9])
            self.assertEqual((root / 'out/sfx.bin').read_bytes()[gg_music.BANK:], payload)
            self.assertEqual(gg_sfx.defines(report)['SFX_SOUNDS'].split('},')[0], '{{1,32768,0,3,128')
            self.assertEqual(gg_sfx.defines(report)['SFX_MENU_DECIDE'], 2)


class PsgTest(unittest.TestCase):
    def test_tone_and_noise_channels(self):
        frames = [frame(voice(4000, 0x1000, 440.0, keyed=True), voice(2000, noise=True, keyed=True), noise_clock=16),
                  frame(voice(1000, 0x2000, 440.0), voice(2000, noise=True), noise_clock=16),
                  frame()]
        out = gg_sfx.psg(frames, 4000)
        period = gg_sfx.period(440.0)
        self.assertEqual(out[0][4], period)                     # square 2 at the voice's pitch
        self.assertEqual(out[0][5], 0)                          # at the reference level
        self.assertEqual(out[0][7], gg_sfx.attenuation(2000, 4000))
        self.assertEqual(out[0][6] & 0b100, 0b100)              # white noise at a fixed rate
        self.assertEqual(out[1], {4: gg_sfx.period(880.0), 5: gg_sfx.attenuation(1000, 4000)})
        self.assertEqual(out[2], {5: 15, 7: 15})                # silent
        self.assertEqual(gg_sfx.channels_of(out), 0b1100)

    def test_bell_partials_and_clicks(self):
        bell = voice(4000, 0x1000, 1000.0, keyed=True)
        bell['traits']['partials'] = [(9000.0, 1.0), (3500.0, 0.8), (3700.0, 0.4), (3200.0, 0.3)]
        louder = dict(bell, level=8000, keyed=False)
        quieter = dict(bell, level=3000, keyed=False)
        out = gg_sfx.psg([frame(bell), frame(quieter), frame(louder), frame(louder), frame(louder)], 8000, 1, 2, True)
        # The two strongest partials below PARTIAL_MAX on squares 2 and 1, at their strengths.
        self.assertEqual((out[0][4], out[0][2]), (gg_sfx.period(3500.0), gg_sfx.period(3700.0)))
        self.assertEqual((out[0][5], out[0][3]), (gg_sfx.attenuation(4000, 8000), gg_sfx.attenuation(2000, 8000)))
        # Struck (keyed, then much louder than the frame before): white noise for two frames, 8 dB down the second.
        self.assertEqual((out[0][6], out[0][7]), (0b100, gg_sfx.attenuation(4000, 8000)))
        self.assertEqual(out[1][7], gg_sfx.attenuation(4000, 8000) + 4)
        self.assertEqual(out[2][7], 0)                                   # struck again: loud again
        self.assertEqual((out[3][7], out[4][7]), (4, 15))
        self.assertEqual(gg_sfx.channels_of(out), 0b1110)

    def test_same_pitch(self):
        first = voice(4000, 0x1000, 1000.0, keyed=True)
        second = voice(4000, 0x0C00, 1000.0, keyed=True)
        out = gg_sfx.psg([frame(first), frame(None, second)], 4000, same_pitch=True)
        self.assertEqual(out[0][4], gg_sfx.period(1000.0))
        self.assertNotIn(4, out[1])                                     # the second strike keeps the first's pitch
        out = gg_sfx.psg([frame(first), frame(None, second)], 4000)
        self.assertEqual(out[1][4], gg_sfx.period(750.0))

    def test_noise_voices_add_up(self):
        frames = [frame(voice(2000, noise=True), voice(2000, noise=True), noise_clock=16)]
        out = gg_sfx.psg(frames, 4000)
        self.assertEqual(out[0][7], gg_sfx.attenuation(2000 * 2 ** 0.5, 4000))   # 3 dB above one voice

    def test_noise_follows_square_2_without_tones(self):
        frames = [frame(voice(3000, 0x1000, sample_noise=True, keyed=True)),
                  frame(voice(3000, 0x0800, sample_noise=True))]
        out = gg_sfx.psg(frames, 3000)
        self.assertEqual(out[0][6], 0b111)                      # white noise at square 2's period
        self.assertEqual(out[0][5], 15)                         # square 2 itself silent
        self.assertGreater(out[1][4], out[0][4])                # half the pitch: a longer period

    def test_attenuation(self):
        self.assertEqual(gg_sfx.attenuation(1000, 1000), 0)
        self.assertEqual(gg_sfx.attenuation(500, 1000), 3)      # 6 dB
        self.assertEqual(gg_sfx.attenuation(0, 1000), 15)


class StreamTest(unittest.TestCase):
    def test_one_shot_and_loop(self):
        changes = [{5: 0}, {}, {5: 4}]
        one_shot = gg_sfx.stream_items(changes, None, {5: 15})
        self.assertEqual(one_shot, [b'\xd0', 2, b'\xd4', 1, b'\xdf', gg_music.LOOP])
        loop = gg_sfx.stream_items(changes, 1, {5: 15})
        self.assertEqual(loop, [b'\xd0', 1, None, 1, b'\xd4', 1, gg_music.LOOP])
        data, starts = gg_sfx.pack([one_shot, loop])
        self.assertEqual(starts[0], (0, 0, 0, 0))
        self.assertEqual(starts[1][:2], (0, 6))
        self.assertEqual(starts[1][2:], (0, 8))                 # the loop starts after the first group

    def test_commands(self):
        report = dict(sounds=[dict(logical=88, loop=None, frames=512, start_frame=1, markers=[143, 195],
                                   marker_min_frames=None),
                              dict(logical=81, loop=116, frames=235, start_frame=2, markers=None, marker_min_frames=None),
                              dict(logical=35, loop=None, frames=190, start_frame=2, markers=None,
                                   marker_min_frames=213)])
        tokens = [('audio', 0x1041, [88]), ('audio', 0x1046, [88]), ('audio', 0x1046, [88]), ('audio', 0x1046, [88]),
                  ('audio', 0x1041, [81]), ('audio', 0x1046, [81]), ('audio', 0x1044, [40, 81]),
                  ('audio', 0x1041, [35]), ('audio', 0x1046, [35]), ('audio', 0x1041, [7])]
        self.assertEqual(gg_sfx.commands(tokens, report), [
            ('sound', 0), ('sound_wait', 0, 142), ('sound_wait', 0, 194), ('sound_wait', 0, 512),
            ('sound', 1), None, ('sound_stop', 1), ('sound', 2), ('sound_wait', 2, 211), None])

    def test_loops_started_together(self):
        # 197 and 74 loop and start together (a one-shot and a fade between them): one effect. 75, which
        # loops from before, does not join them; a loop started after a stop of the loop playing neither.
        tokens = [('audio', 0x1041, [75]), ('glyph', 1), ('audio', 0x1041, [107]), ('audio', 0x1041, [197]),
                  ('audio', 0x1041, [76]), ('audio', 0x1044, [40, 75]), ('audio', 0x1041, [74]), ('glyph', 1),
                  ('audio', 0x1041, [74]), ('glyph', 1), ('audio', 0x1041, [89]), ('audio', 0x1042, [89]),
                  ('audio', 0x1043, [30, 81])]
        starts = gg_sfx.plays(tokens)
        self.assertEqual(starts, {0: (75,), 2: (107,), 3: (197, 74), 4: (76,), 6: None, 8: (74,), 10: (89,),
                                  12: (81,)})
        self.assertEqual(gg_sfx.route_effects(tokens), [(75,), (107,), (197, 74), (76,), (74,), (89,), (81,)])
        tokens = tokens[3:7]
        report = dict(sounds=[dict(logical=197, logicals=[197, 74], loop=10), dict(logical=76, loop=None),
                              dict(logical=74, loop=5)])
        stop = [('audio', 0x1042, [74]), ('audio', 0x1042, [197])]
        self.assertEqual(gg_sfx.commands(tokens + stop, report),
                         [('sound', 0), ('sound', 1), None, None, ('sound_stop', 0), None])

    def test_an_effect_out_of_the_reference_leaves_the_others_levels(self):
        quiet = [frame(voice(1000, f0=500))] * 4
        loud = [frame(voice(9000, f0=300))] * 4
        tokens = [('audio', 0x1041, [5]), ('glyph', 1), ('audio', 0x1041, [6])]

        def built(settings, played):
            with tempfile.TemporaryDirectory() as folder:
                table, voices = Path(folder) / 'sounds.json', Path(folder) / 'voices.json'
                table.write_text(json.dumps(dict(sounds=[dict(logical_id=5, loop=False), dict(logical_id=6, loop=False)])))
                voices.write_text(json.dumps(dict(sounds=settings)))
                music = Path(folder) / 'music.json'
                music.write_text(json.dumps(dict(bgm={})))
                with mock.patch.object(gg_sfx, 'SOUNDS', table), mock.patch.object(gg_sfx, 'VOICES', voices), \
                        mock.patch.object(gg_sfx, 'MUSIC', music), \
                        mock.patch.object(gg_sfx, 'traces', return_value={(5,): quiet, (6,): loud}):
                    return gg_sfx.build(Path(folder), Path(folder) / 'out', played)
        alone = built({}, tokens[:1])
        both = built({'6': dict(reference=False)}, tokens)
        self.assertEqual([s['logical'] for s in both['sounds']], [5, 6])
        self.assertEqual(both['reference'], alone['reference'])
        self.assertGreater(built({}, tokens)['reference'], alone['reference'])     # without the mark it sets it

    def test_swell(self):
        # A steady noise (its level within a few steps, never silent): a seamless slow swell around its mean.
        rng = np.random.default_rng(3)
        rows = [{4: int(60 + rng.integers(-3, 4)), 5: 15, 6: 7, 7: int(5 + rng.integers(-1, 2))} for _ in range(400)]
        before = {4: 61, 5: 15, 6: 7, 7: 9}
        changes = gg_sfx.swell(rows, before)
        self.assertEqual(len(changes), gg_sfx.SWELL_FRAMES)
        self.assertNotIn(6, changes[0])                         # the noise is not restarted at the join
        played = gg_sfx.states(changes, before)
        again = gg_sfx.states(changes, played[-1])
        self.assertEqual(again, played[:1] + again[1:])         # each turn joins the next
        self.assertEqual(again[0], played[0])
        levels = [r[7] for r in played]
        self.assertEqual(max(levels) - min(levels), 3)          # about 5 +- SWELL_STEPS, rounded
        self.assertTrue(3 <= min(levels) and max(levels) <= 7)
        self.assertLessEqual(max(abs(a - b) for a, b in zip(levels, levels[1:] + levels[:1])), 1)
        louder = [r[4] for r in played if r[7] == min(levels)]
        softer = [r[4] for r in played if r[7] == max(levels)]
        self.assertLess(max(louder), min(softer))               # higher as it swells
        self.assertLess(sum(len(c) for c in changes), 120)      # a few bytes a turn
        # Not steady: silent at times, a tone, or the level spread too far.
        self.assertIsNone(gg_sfx.swell(rows[:-1] + [{**rows[0], 7: 15}], before))
        self.assertIsNone(gg_sfx.swell([{**r, 5: 3} for r in rows], before))
        self.assertIsNone(gg_sfx.swell([{**r, 7: 2 + 8 * (k % 2)} for k, r in enumerate(rows)], before))
        # Its start: the first frame within a step of the level after the first second.
        rising = [{7: v} for v in (15, 12, 9, 7, 6)] + [{7: 5}] * 100
        self.assertEqual(gg_sfx.steady_start(rising), 4)

    def test_a_song_loops_over_its_measured_turn(self):
        # A song the source starts as an effect: traced as long as its turn (loop_frames) and looped over it.
        song = [frame(voice(3000 + 100 * (k % 5), f0=200 + 50 * (k % 5))) for k in range(40)]
        tokens = [('audio', 0x1041, [5])]
        with tempfile.TemporaryDirectory() as folder:
            table, voices = Path(folder) / 'sounds.json', Path(folder) / 'voices.json'
            table.write_text(json.dumps(dict(sounds=[dict(logical_id=5, loop=True)])))
            voices.write_text(json.dumps(dict(sounds={'5': dict(loop_frames=[10, 30])})))
            music = Path(folder) / 'music.json'
            music.write_text(json.dumps(dict(bgm={})))
            with mock.patch.object(gg_sfx, 'SOUNDS', table), mock.patch.object(gg_sfx, 'VOICES', voices), \
                    mock.patch.object(gg_sfx, 'MUSIC', music), \
                    mock.patch.object(gg_sfx, 'traces', return_value={(5,): song}) as traced:
                report = gg_sfx.build(Path(folder), Path(folder) / 'out', tokens)
        self.assertEqual(traced.call_args.args[3], {(5,): 30})
        sound = report['sounds'][0]
        self.assertEqual((sound['loop'], sound['frames'], sound['swell']), (10, 30, False))

    def test_an_effect_played_as_a_song_is_no_effect(self):
        with tempfile.TemporaryDirectory() as folder:
            table, music = Path(folder) / 'sounds.json', Path(folder) / 'music.json'
            table.write_text(json.dumps(dict(sounds=[dict(logical_id=9, loop=True), dict(logical_id=5, loop=False)])))
            music.write_text(json.dumps(dict(bgm={'9': 14, '62': 14})))
            with mock.patch.object(gg_sfx, 'SOUNDS', table), mock.patch.object(gg_sfx, 'MUSIC', music):
                tokens = [('audio', 0x1041, [9]), ('audio', 0x1041, [5]), ('audio', 0x1042, [9])]
                self.assertEqual(gg_sfx.plays(tokens), {1: (5,)})

    def test_a_control_switches_a_loop_to_its_ending(self):
        report = dict(sounds=[dict(logical=144, logicals=[144], loop=0, frames=410, start_frame=1, stops=[],
                                   markers=None, marker_min_frames=None, switches={'9': 1}),
                              dict(logical=144, logicals=[144], switch=9, loop=None, frames=52, start_frame=2,
                                   stops=[], markers=None, marker_min_frames=61)])
        tokens = [('audio', 0x1041, [144]), ('audio', 0x1046, [144]), ('audio', 0x1047, [9, 144]),
                  ('audio', 0x1046, [144]), ('audio', 0x1046, [144])]
        self.assertEqual(gg_sfx.commands(tokens, report),
                         [('sound', 0), None, ('sound_switch', 0, 1, 0, 0, 0), ('sound_wait', 1, 61), None])

    def test_a_switch_waits_for_the_loops_turn(self):
        # 36: the ending at the loop's turns every 2,949/16 frames from its start command; its stream starts
        # 2 frames in, the ending's at once. 144: every 7.5 frames from 274, not before frame 335.
        self.assertEqual(gg_sfx.switch_turns(dict(switch_period_16=2949, switch_points_16=[2949]), 0 - 2),
                         dict(switch_period=2949, switch_point=2917, switch_first=0))
        rule = dict(switch_period_16=120, switch_points_16=[4384], switch_first_frames=335)
        self.assertEqual(gg_sfx.switch_turns(rule, 0 - 10), dict(switch_period=120, switch_point=4224, switch_first=325))
        self.assertEqual(gg_sfx.switch_turns(dict(loop=False), 0), dict(switch_period=0, switch_point=0, switch_first=0))
        with self.assertRaises(ValueError):
            gg_sfx.switch_turns(dict(switch_period_16=5513, switch_points_16=[1755, 2122]), 0)
        report = dict(sounds=[dict(logical=36, logicals=[36], loop=366, frames=550, start_frame=2, stops=[],
                                   markers=None, marker_min_frames=None, switches={'9': 1}),
                              dict(logical=36, logicals=[36], switch=9, loop=None, frames=200, start_frame=0, stops=[],
                                   markers=None, marker_min_frames=None, switch_period=2949, switch_point=2917,
                                   switch_first=0)])
        tokens = [('audio', 0x1041, [36]), ('audio', 0x1047, [9, 36])]
        self.assertEqual(gg_sfx.commands(tokens, report), [('sound', 0), ('sound_switch', 0, 1, 2949, 2917, 0)])

    def test_a_layered_loop_stays_under_the_next_loop(self):
        # 36 (layered) keeps playing when 82 starts after it; its control still switches it to the ending.
        report = dict(sounds=[dict(logical=36, logicals=[36], loop=366, frames=550, start_frame=2, stops=[],
                                   markers=None, marker_min_frames=None, switches={'9': 2}, layer=True),
                              dict(logical=82, logicals=[82], loop=0, frames=479, start_frame=3, stops=[],
                                   markers=None, marker_min_frames=None),
                              dict(logical=36, logicals=[36], switch=9, loop=None, frames=200, start_frame=0,
                                   stops=[], markers=None, marker_min_frames=None)])
        tokens = [('audio', 0x1041, [36]), ('glyph', 1), ('audio', 0x1041, [82]), ('glyph', 1),
                  ('audio', 0x1047, [9, 36]), ('audio', 0x1046, [36]), ('audio', 0x1042, [82])]
        self.assertEqual(gg_sfx.commands(tokens, report),
                         [('sound', 0), ('sound', 1), ('sound_switch', 0, 2, 0, 0, 0), ('sound_wait', 2, 200),
                          ('sound_stop', 1)])
        unlayered = dict(report, sounds=[dict(report['sounds'][0], layer=False), *report['sounds'][1:]])
        self.assertEqual(gg_sfx.commands(tokens, unlayered)[2], None)      # 82 replaced it
        rows = dict(bank=0, offset=0, loop_bank=0, loop_offset=0, channels=12)
        masks = gg_sfx.defines(dict(sounds=[dict(rows, loop=0, layer=True), dict(rows, loop=0)]))['SFX_SOUNDS']
        self.assertEqual(masks, '{{0,32768,1,32768,76},{0,32768,1,32768,12}}')

    def test_omitted_effect(self):
        report = dict(sounds=[], omitted={'146': dict(frames=284)})
        tokens = [('audio', 0x1041, [146]), ('audio', 0x1046, [146]), ('audio', 0x1042, [146])]
        self.assertEqual(gg_sfx.commands(tokens, report), [None, ('pause', 284), None])


if __name__ == '__main__':
    unittest.main()
