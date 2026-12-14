"""The Game Gear's MML for mml2vgm of a song traced from the ROM's driver (converter/gg/gg_mml.py), on synthetic
traces."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/gg'), str(ROOT / 'converter/common')]
import gg_mml  # noqa: E402
import rom_song  # noqa: E402

R = rom_song.DSP_RATE


def note(start, end, voice, sample, pitch, loud=1e6):
    return [(start, 'env', voice, 0xFF, 0xE0, 0, 0.0), (start, 'level', voice, 0.0), (start, 'on', voice, sample, pitch, 100),
            (end, 'level', voice, loud), (end, 'head', voice, loud), (end, 'loud', voice, loud, loud), (end, 'off', voice)]


def song(**more):
    return {**dict(title='t', logical=1, seconds=2.0, timing='exact', gg_parts={'S1': [0, 1]},
                   parts={'1': dict(program=0, reference=[1000, 60], hold=True)}), **more}


def low(**more):
    return song(parts={'1': dict(program=0, reference=[1000, 36], hold=True)}, **more)


class GgMmlTest(unittest.TestCase):
    def test_a_line_below_a2_plays_octaves_up_at_the_psgs_full_level(self):
        # MIDI note 36 (C2, 65 Hz): the SN76489 goes no lower than A2, so the line plays an octave up (o2c).
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        lifted = {}
        text = gg_mml.gwi(events, low(gg_parts={'S3': [0]}), lifted=lifted)
        self.assertEqual(lifted, {'S3': 1})
        self.assertIn("'S3 @0v15o2c#200r#200", text)
        self.assertIn('Format       =VGM', text)
        with self.assertRaisesRegex(ValueError, 'names only PSG parts'):
            gg_mml.gwi(events, song(gg_parts={'F1': [0]}))

    def test_a_melodic_line_on_the_noise_bass_has_its_part(self):
        # S3N is the noise clocked by square 3: a bass line under A2 (311's low strings), so its voices count as
        # placed though they play notes, not drums. Square 3 sets the rate without a sound.
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        text = gg_mml.gwi(events, low(gg_parts={'S3N': [0]}))
        self.assertIn("'S3 @0v0o5c", text)
        self.assertIn("'S4 T250 q0 EON", text)
        self.assertIn('w3', text)

    def test_the_noise_bass_takes_neither_the_drums_nor_square_3(self):
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        with self.assertRaisesRegex(ValueError, 'drums \\("S4"\\) and the bass'):
            gg_mml.gwi(events, low(gg_parts={'S3N': [0], 'S4': [1]}))
        with self.assertRaisesRegex(ValueError, 'square 3 clocks the noise bass'):
            gg_mml.gwi(events, low(gg_parts={'S3N': [0], 'S3': [1]}))

    def test_square_3_clocks_a_drum_that_lies_under_the_fixed_rates(self):
        """The three fixed noise rates sit at 2493, 1507 and 911 Hz. A drum whose own band lies under them
        has to be played brighter than it is, and song 23's 76 Hz pulse came out a hiss over the music
        (2026-12-11). With `gg_noise_clock` square 3 clocks the noise instead, and such a drum keeps its own
        band: as periodic noise where the sample has a pitch (song 23's pulse, tonality 0.67, which runs
        through the opening), as white noise where it has none (its kick, 0.00, which the user wanted left
        as noise). A snare, whose band a fixed rate reaches, keeps that rate and its white hiss."""
        self.assertEqual(gg_mml.noise_rate(68.0, True, tonal=True), (3, 68.0 * gg_mml.NOISE_BASS_OVER, False))
        white = gg_mml.noise_rate(68.0, True, tonal=False)             # no pitch of its own: still noise,
        self.assertEqual(white[0], 7)                                  # white at square 3's rate,
        self.assertAlmostEqual(white[1] * gg_mml.NOISE_OVER_SQUARE3, 68.0)   # its band on the sample's
        self.assertEqual(gg_mml.noise_rate(68.0, False)[0], 6)        # without the clock: the lowest rate
        self.assertEqual(gg_mml.noise_rate(774.0, True)[0], 6)        # near a fixed rate: white, as before
        self.assertEqual(gg_mml.noise_rate(2400.0, True)[0], 4)
        step = int(gg_mml.rom_song.DSP_RATE / 1000)                   # samples of one step at 1000 Hz
        periodic = gg_mml._lfsr(1000.0, 0.05, white=False)[::step]
        white = gg_mml._lfsr(1000.0, 0.05, white=True)[::step]
        self.assertEqual(list(periodic[:16]), list(periodic[16:32]))  # repeats: a pulse of 1/16 of the rate
        self.assertEqual(sum(1 for value in periodic[:16] if value > 0), 1)
        self.assertNotEqual(list(white[:16]), list(white[16:32]))

    def test_same_playback_pitch_does_not_give_a_snare_the_hi_hats_brightness(self):
        for clocked in (False, True):
            self.assertEqual(gg_mml.noise_rate(774, clocked, fixed=4), (6, 1748, True))
            self.assertEqual(gg_mml.noise_rate(6872, clocked, fixed=4), (4, 6992, True))
            self.assertEqual(gg_mml.noise_rate(1500, clocked, fixed=4), (5, 3496, True))
            self.assertEqual(gg_mml.noise_rate(1500, clocked, fixed=6), (6, 1748, True))
        self.assertEqual(gg_mml.noise_rate(52, False, fixed=5), (6, 1748, True))
        self.assertEqual(gg_mml.noise_rate(52, True, fixed=5)[0], 7)

    def test_fixed_noise_follows_typical_backing_not_a_single_rest_or_accent(self):
        n = gg_mml.ATTACK_CLOCKS
        squares = [0.0001] * n * 3 + [0.0] * n
        hits = [(k * n, n * power, -26) for k, power in enumerate((.0001, .0002, .001, .001))]
        self.assertAlmostEqual(gg_mml._drum_trim(hits, squares), 3.0103 + gg_mml.STEP_DB, places=4)
        self.assertEqual(gg_mml._drum_trim(hits, []), 0.0)
        self.assertEqual(gg_mml._drum_trim(hits, [0.01] * n * 4), 0.0)

    def test_fixed_noise_uses_one_trim_per_drum_after_gain_and_weight(self):
        # The strongest attack is last. A separate weak instrument keeps its boost. Changing the
        # loud instrument's gain again should have no effect once the limit has been reached.
        events = (note(0, R // 4, 0, 41, 1000, 1e5) + note(R // 2, R * 3 // 4, 0, 42, 1000, 1e5)
                  + note(R, R * 5 // 4, 0, 41, 1000, 1e6))
        entry = song(gg_parts={'S4': [0]}, parts={'41': {'drums': True}, '42': {'drums': True}})
        levels = {}

        def render(gain, weak):
            entry['gg_gains'] = {'41@S4': gain, '42': weak}
            return gg_mml.gwi(events, entry, rom=b'x', levels=levels)

        with patch.object(gg_mml, 'band_of', return_value=800), patch.object(gg_mml, 'tonal_of', return_value=False), \
                patch.object(gg_mml, 'noise_weight', return_value=2), \
                patch.object(gg_mml, 'note_curve', side_effect=lambda *args: [0.0] * args[4]):
            text = render(30, 4)
            self.assertEqual(text, render(42, 4))
            self.assertAlmostEqual(levels['loudest'], gg_mml.GG_TOP_DB - 6)
            self.assertEqual(levels['over'], 0)
            self.assertRegex(text, r'v7o4c.*v12o4c')
            self.assertNotEqual(text, render(30, 0))

    def test_a_drum_the_chip_cannot_stand_for_is_left_out_by_name(self):
        """Song 23's pulse is a 68 Hz drum struck every third of a second, which the chip can only make as
        a rattle or a buzz; after three ways of rendering it the user asked for such things to be dropped
        (2026-12-11). `gg_drums_left_out` drops that sample's hits and says so, needs a reason, and refuses
        a sample no voice of the song strikes, so a typo is not taken for a decision."""
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        drum = song(parts={'1': dict(drums={'1000': 40}, name='a drum')}, gg_parts={'S4': [0]})
        left_out = []
        text = gg_mml.gwi(events, dict(drum, gg_drums_left_out={'1': 'the chip has no band for it'}),
                          left_out=left_out)
        self.assertIn('drum 1 (1 hits): the chip has no band for it', left_out)
        self.assertNotIn('v15', text)                  # nothing is struck: the part rests the song long
        with self.assertRaisesRegex(ValueError, 'needs a reason'):
            gg_mml.gwi(events, dict(drum, gg_drums_left_out={'1': '  '}))
        with self.assertRaisesRegex(ValueError, 'no voice of this song strikes'):
            gg_mml.gwi(events, dict(drum, gg_drums_left_out={'9': 'a sample this song never strikes'}))

    def test_the_noise_clock_asks_for_square_3_and_a_noise_part(self):
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        drum = song(parts={'1': dict(drums={'1000': 40}, name='a drum')}, gg_parts={'S4': [0]},
                    gg_noise_clock=True)
        text = gg_mml.gwi(events, drum)
        self.assertIn("'S3 T250 q0 v0", text)          # square 3 silent, only the rate
        self.assertNotIn("'S3 @", text)                # and no line of its own
        with self.assertRaisesRegex(ValueError, 'square 3 clocks the noise'):
            gg_mml.gwi(events, song(parts=drum['parts'], gg_parts={'S3': [1], 'S4': [0]}, gg_noise_clock=True))
        with self.assertRaisesRegex(ValueError, 'without a noise part'):
            # A melodic song: a drum voice without "S4" is refused earlier, by the part every drum needs.
            gg_mml.gwi(events, song(gg_parts={'S1': [0]}, gg_noise_clock=True))

    def test_a_sample_that_holds_a_chord_gives_each_square_one_of_its_notes(self):
        """One square cannot sound a chord a single sample holds (212's sample 16), so gg_chord says which
        note each plays - and a chord-holding sample with no member stops the build instead of coming out
        as one note without a word."""
        chord = song(parts={'1': dict(program=0, reference=[1000, 60], hold=True, chord=[0, 4, 19])})
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        text = gg_mml.gwi(events, {**chord, 'gg_parts': {'S1': [0], 'S2': [0]},
                                   'gg_chord': {'S1': 0, 'S2': 2}})
        self.assertIn("'S1 @0v15o3c", text)           # the note itself (C4)
        self.assertIn("'S2 @0v15o4g", text)           # 19 semitones up (G5)
        with self.assertRaisesRegex(ValueError, 'holds a chord'):
            gg_mml.gwi(events, chord)
        with self.assertRaisesRegex(ValueError, 'cannot play member'):
            gg_mml.gwi(events, {**chord, 'gg_chord': {'S1': 3}})
        with self.assertRaisesRegex(ValueError, 'plays no chord-holding sample'):
            gg_mml.gwi(events, song(gg_chord={'S1': 0}))

    def test_a_chord_member_is_for_a_square_not_the_noise_bass(self):
        chord = song(parts={'1': dict(program=0, reference=[1000, 36], hold=True, chord=[0, 7])})
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        with self.assertRaisesRegex(ValueError, 'chord member is for a square'):
            gg_mml.gwi(events, {**chord, 'gg_parts': {'S3N': [0]}, 'gg_chord': {'S3': 1, 'S3N': 1}})

    def test_a_drum_on_the_noise_bass_has_nowhere_to_go(self):
        drum = song(parts={'1': dict(program=0, reference=[1000, 36], hold=True), '2': dict(drums={'1000': 38})})
        events = sorted(note(0, R // 4, 0, 1, 1000) + note(R // 2, R // 2 + 400, 0, 2, 1000), key=lambda e: e[0])
        with self.assertRaisesRegex(ValueError, 'play drums or gg_noise_samples'):
            gg_mml.gwi(events, {**drum, 'gg_parts': {'S3N': [0]}})

    def test_a_note_just_under_the_quietest_step_plays_at_it_and_one_far_under_stays_silent(self):
        muted = {}
        # Its loudest moment 0.6 steps under volume 0.5 (2.2 dB under the quietest step): lifted, the shape kept.
        self.assertEqual(gg_mml._reach([-0.1, -0.5, -1.5], 1, 'S1', muted), [1.0, 0.6, -0.4])
        # 4 steps (8 dB) under: left silent.
        self.assertEqual(gg_mml._reach([-3.0, -4.0], 1, 'S1', muted), [-3.0, -4.0])
        # A note that sounds is left alone.
        self.assertEqual(gg_mml._reach([3.0, 2.0], 1, 'S1', muted), [3.0, 2.0])
        self.assertEqual(muted, {'S1': [1, 1, 3]})

    def test_volume_steps_and_a_pitch_move_on_the_tone_period(self):
        # A volume moves at most every CURVE_CLOCKS clocks.
        self.assertEqual(gg_mml._steps([15, 14, 13, 12, 12, 11, 11, 11, 10]), [(0, 15), (3, 12), (6, 11)])
        # A level hovering between two steps keeps its volume; two voices at one level sound 3 dB (1.5 steps) up.
        self.assertEqual(gg_mml._steps([10.4, 10.6, 10.4, 10.6, 10.5, 10.6, 10.4]), [(0, 10)])
        self.assertAlmostEqual(gg_mml._power_sum(10, 10), 11.505, places=2)
        # A pitch a tenth of a semitone up is a shorter period: mml2vgm's shift is negative on the SN76489.
        part = dict(reference=[1000, 69])
        segments = gg_mml._segments(part, 1000, [(R // 10, round(1000 * 2 ** (0.1 / 12)))], 0, 100, lift=0)
        self.assertEqual(segments[0][1:], (69, 0))
        self.assertEqual(segments[1][1], 69)
        self.assertLess(segments[1][2], 0)

    def test_a_voice_without_a_part_stops_unless_it_is_left_out_with_a_reason(self):
        events = sorted(note(0, R, 2, 1, 1000), key=lambda e: e[0])
        with self.assertRaisesRegex(ValueError, 'voices \\[2\\]'):
            gg_mml.gwi(events, song())
        with self.assertRaisesRegex(ValueError, 'needs a reason'):
            gg_mml.gwi(events, song(gg_left_out={'2': ' '}))
        left = []
        gg_mml.gwi(events + sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0]),
                   song(gg_left_out={'2': 'no channel'}), left_out=left)
        self.assertEqual(left, ['voice 2 (1 notes): no channel'])

    def test_the_mega_drives_keys_do_not_change_the_game_gears_song(self):
        # noise_samples, drums_on and gains are the Mega Drive's; the Game Gear reads its own (2026-11-27, the user:
        # the two consoles' code apart).
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        plain = gg_mml.gwi(events, song())
        self.assertEqual(gg_mml.gwi(events, song(noise_samples=[1], drums_on={'1': 'F6'}, gains={'1': 6},
                                                 md_parts={'F1': [0, 1]})), plain)
        self.assertNotEqual(gg_mml.gwi(events, song(gg_gains={'1': -6})), plain)


if __name__ == '__main__':
    unittest.main()
