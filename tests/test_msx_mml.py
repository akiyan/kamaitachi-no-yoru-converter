"""The MSX2's MML for mml2vgm of a song traced from the ROM's driver (converter/msx/msx_mml.py), on
synthetic traces: here the YM2413's own five drums (its rhythm mode), which a song takes instead of the
AY's noise where the source's drums sit below the 1441 Hz that noise reaches."""
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/msx'), str(ROOT / 'converter/common')]
import msx_mml  # noqa: E402
import rom_song  # noqa: E402

R = rom_song.DSP_RATE
# What the source's drums of 300 ペンション・シュプール measure, so the test reads as the song does.
BANDS = {3: 55.0, 4: 134.0, 6: 800.0, 5: 6872.0}


def hit(start, end, voice, sample, pitch=1000, loud=1e6):
    return [(start, 'env', voice, 0xFF, 0xE0, 0, 0.0), (start, 'level', voice, 0.0),
            (start, 'on', voice, sample, pitch, 100), (end, 'level', voice, loud),
            (end, 'head', voice, loud), (end, 'loud', voice, loud, loud), (end, 'off', voice)]


def drums(*samples):
    return {str(sample): dict(drums={'1000': 35}, name=f'drum {sample}') for sample in samples}


def song(**more):
    return {**dict(title='t', logical=1, seconds=2.0, timing='exact', msx_parts={'R1': [0]},
                   parts=drums(3, 4, 5, 6)), **more}


def centroid(_rom, sample, _pitch, _adsr, tools=None):
    return BANDS[sample]


class PitchTest(unittest.TestCase):
    def test_driver_pitch_moves_stay_tied_to_one_attack(self):
        lead = song(parts={'0': dict(reference=[1000, 60])}, msx_parts={'F1': [0]}, msx_voices={'0': 4})
        events = sorted(hit(0, R, 0, 0) + [(R // 4, 'pitch', 0, 1010), (R // 2, 'pitch', 0, 750)],
                        key=lambda event: event[0])
        self.assertIn('o5c#200', msx_mml.gwi(events, lead))
        text = msx_mml.gwi(events, dict(lead, msx_pitch_moves=True))
        self.assertIn(r'o5c#50&o5c\2#50&o4g#100', text)

    def test_slide_reaches_its_last_pitch_at_release_without_extending_the_note(self):
        moves = [(R // 2, 750), (R * 3 // 4, 500)]
        self.assertEqual(msx_mml._segments(dict(reference=[1000, 60]), 1000, moves, 0, 100),
                         [(0, 60, 0), (99, 55, 0)])


class RhythmTest(unittest.TestCase):
    def test_a_tuned_drum_takes_the_bands_note_and_a_noisy_one_keeps_its_own(self):
        bd, sd, tom = msx_mml.RHYTHM[0], msx_mml.RHYTHM[1], msx_mml.RHYTHM[2]
        key, _shift, band = msx_mml.rhythm_tune(bd, 55.0)
        self.assertAlmostEqual(band, 55.0)
        self.assertEqual(msx_mml._note(key, 0, False), 'o2a')       # the BD sounds the note it is given
        _key, _shift, low = msx_mml.rhythm_tune(bd, 5.0)
        self.assertAlmostEqual(low, 20.0)                            # clamped to what the drum reaches
        key, _shift, band = msx_mml.rhythm_tune(tom, 410.0)
        self.assertAlmostEqual(band, 410.0)
        self.assertEqual(msx_mml._note(key, 0, False), 'o3e')        # the TOM sounds five times its note
        key, _shift, band = msx_mml.rhythm_tune(sd, 800.0)
        self.assertEqual((key, band), (msx_mml.RHYTHM_KEY, 3962.0))  # noise: its own band, a fixed key

    def test_each_sample_takes_the_drum_whose_band_is_nearest(self):
        line = [(0, 1, 0, sample, 1000, -20.0, 0, -20.0, {}) for sample in (3, 4, 5, 6)]
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid', centroid):
            plan, bands = msx_mml.rhythm_plan(b'rom', line, song()['parts'])
        self.assertEqual({sample: [drum[0] for drum in drums] for sample, drums in plan.items()},
                         {3: ['BD'], 4: ['TOM'], 5: ['HH'], 6: ['SD']})
        self.assertEqual(bands[3], 55.0)
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid', centroid):
            plan, _bands = msx_mml.rhythm_plan(b'rom', line, song()['parts'], forced={'5': 'CYM'})
        self.assertEqual(plan[5][0][0], 'CYM')

    def test_a_sample_whose_sound_one_drum_cannot_carry_takes_two(self):
        # 301's snare runs from 100 Hz to 6 kHz: the TOM holds its body and the SD its noise.
        line = [(0, 1, 0, sample, 1000, -20.0, 0, -20.0, {}) for sample in (3, 5, 6)]
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid', centroid):
            plan, _bands = msx_mml.rhythm_plan(b'rom', line, drums(3, 5, 6), forced={'6': 'TOM+SD'})
        self.assertEqual([drum[0] for drum in plan[6]], ['TOM', 'SD'])
        self.assertEqual([drum[0] for drum in plan[3]], ['BD'])     # the rest are still measured
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid', centroid):
            with self.assertRaisesRegex(ValueError, 'the same drum to two samples'):
                msx_mml.rhythm_plan(b'rom', line, drums(3, 5, 6), forced={'6': 'TOM+SD', '3': 'SD'})

    def test_more_drums_than_the_chip_has_stops_the_build(self):
        line = [(0, 1, 0, sample, 1000, -20.0, 0, -20.0, {}) for sample in range(1, 7)]
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid', lambda *a, **k: 1000.0):
            with self.assertRaisesRegex(ValueError, 'the YM2413 has 5 drums'):
                msx_mml.rhythm_plan(b'rom', line, drums(*range(1, 7)))

    def test_the_rhythm_block_writes_its_parts_and_turns_rhythm_mode_on(self):
        events = sorted(hit(0, R // 4, 0, 3) + hit(R // 2, R * 3 // 4, 0, 5), key=lambda e: e[0])
        report = {}
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid', centroid):
            text = msx_mml.gwi(events, song(parts=drums(3, 5)), rom=b'rom', rhythm=report)
        self.assertIn("'L10 T250 q0 m1", text)        # the BD's line turns the chip's drums on
        self.assertIn("'L14 T250 q0\n", text)         # the HH's line follows without it
        self.assertNotIn("'L11", text)                # a drum the song does not play has no line
        self.assertIn('1 hits, the source\'s band 55 Hz: BD at 55 Hz', report['3'])
        self.assertIn('+6.5 semitones', report['5'])  # the chip's HH stands above the source's hi-hat

    def test_a_hit_the_drum_cannot_reach_is_said_with_the_build(self):
        # 306 せまりくる恐怖's tambourine runs from 802 to 5391 Hz, where the TOM stops at 2610: the hits
        # it cannot reach are said, not bent in silence.
        bands = {1000: 1349.0, 2000: 2697.0, 4000: 5391.0}
        events = sorted(hit(0, R // 8, 0, 4, pitch=1000) + hit(R // 4, R * 3 // 8, 0, 4, pitch=2000)
                        + hit(R // 2, R * 5 // 8, 0, 4, pitch=4000), key=lambda e: e[0])
        report = {}
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid',
                               lambda _rom, _sample, pitch, _adsr, tools=None: bands[pitch]):
            msx_mml.gwi(events, song(parts=drums(4)), rom=b'rom', rhythm=report)
        self.assertIn('the TOM reaches 82-2610 Hz', report['4'])
        self.assertIn('1 of the 3 hits', report['4'])        # 2697 Hz is within a semitone of its reach
        self.assertIn('the furthest 5391 Hz by 12.6 semitones', report['4'])
        bands = {1000: 1349.0, 2000: 1604.0, 4000: 2697.0}   # all of them within the TOM's reach
        report = {}
        with mock.patch.object(msx_mml.rom_mml, 'noise_centroid',
                               lambda _rom, _sample, pitch, _adsr, tools=None: bands[pitch]):
            msx_mml.gwi(events, song(parts=drums(4)), rom=b'rom', rhythm=report)
        self.assertNotIn('reaches', report['4'])

    def test_a_note_another_voice_covers_on_the_same_channel_is_said(self):
        # 306's two breath voices hold a semitone apart from 5 ms apart: the noise has one of them.
        events = sorted(hit(0, R * 2, 0, 5, pitch=1000) + hit(R // 100, R * 2, 1, 5, pitch=1060),
                        key=lambda e: e[0])
        left_out = []
        msx_mml.gwi(events, song(msx_parts={'N1': [0, 1]}, parts=drums(5), msx_noise_samples=[5]),
                    left_out=left_out)
        said = '\n'.join(left_out)
        self.assertIn('N1: 1 note(s) cut short by another voice', said)
        self.assertIn("voice 0's 2.00 s note with 1.99 s of it lost to voice 1", said)

    def test_rhythm_mode_refuses_a_melody_on_the_channels_it_takes(self):
        events = sorted(hit(0, R // 4, 0, 3), key=lambda e: e[0])
        with self.assertRaisesRegex(ValueError, 'channels 7'):
            msx_mml.gwi(events, song(msx_parts={'R1': [0], 'F7': [1]},
                                     parts={**drums(3), '1': dict(program=0, reference=[1000, 60])}),
                        rom=b'rom')


if __name__ == '__main__':
    unittest.main()
