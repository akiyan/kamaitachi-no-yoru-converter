"""The MML for mml2vgm of a song traced from the ROM's driver (converter/common/rom_mml.py), on synthetic traces."""
from pathlib import Path
import sys
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/common'))
import rom_mml  # noqa: E402
import rom_song  # noqa: E402

R = rom_song.DSP_RATE
VOICES = {'lead': dict(alg=7, fb=0, op=[dict(ar=31, dr=5, sr=2, rr=7, sl=3, tl=10, ks=0, ml=1, dt=0)] * 4)}


def note(start, end, voice, sample, pitch, loud=1e6):
    return [(start, 'env', voice, 0xFF, 0xE0, 0, 0.0), (start, 'level', voice, 0.0), (start, 'on', voice, sample, pitch, 100),
            (end, 'level', voice, loud), (end, 'head', voice, loud), (end, 'loud', voice, loud, loud), (end, 'off', voice)]


def song(**more):
    return {**dict(title='t', logical=1, seconds=2.0, timing='exact', md_parts={'F1': [0, 1]},
                   parts={'1': dict(program=0, reference=[1000, 60], fm='lead', hold=True)}), **more}


class RomMmlTest(unittest.TestCase):
    def test_a_line_on_two_voices_is_one_part_and_every_note_sounds(self):
        # Voice 1 repeats the key while voice 0 still holds it: both notes are in the part.
        events = sorted(note(0, R, 0, 1, 1000) + note(R // 2, R * 3 // 2, 1, 1, 1000))
        text = rom_mml.gwi(events, song(), VOICES)
        part = ''.join(line[4:] for line in text.splitlines() if line.startswith("'F1 ") and 'T250' not in line)
        # The song opens with the lead-in (rom_mml.LEAD_CLOCKS a part): the voice first, then the wait.
        self.assertEqual(part, '@1 r#4v127o5c#100c#200r#100')
        self.assertIn("'Cn1 T250 r#4 L r#400", text)   # the lead-in before the loop point

    def test_a_held_sample_takes_the_voice_without_its_decay_and_stops_at_the_key_off(self):
        # No faster sustain rate while it sounds: the driver's key-off ends the note, and the S-DSP's
        # key-off silences a voice in about 8 ms, so the release is that fast (RR 11), not the voice's 7.
        text = rom_mml.gwi(sorted(note(0, R, 0, 1, 1000)), song(), VOICES)
        self.assertEqual(rom_mml.KEY_OFF_RELEASE, 11)
        self.assertIn("'@ 031,000,000,011,000,010,000,001,000", text)

    def test_the_sources_decay_goes_to_a_carrier_that_holds_and_leaves_a_falling_one_its_own(self):
        # A voice with `envelope`: "source" falls as the source's note does while the key is down. The
        # carrier with no decay of its own takes that fall; a carrier that already dies away keeps its own,
        # because that fall is what the voice sounds like (bass_punch's bite on the 15th partial dies in
        # 30 ms, and the sample's 14 dB/s left it ringing: 2026-11-28).
        voices = {'punch': dict(alg=4, fb=6, envelope='source', op=[
            dict(ar=31, dr=8, sr=4, rr=10, sl=0, tl=20, ks=0, ml=1, dt=0),
            dict(ar=31, dr=0, sr=0, rr=8, sl=0, tl=4, ks=0, ml=1, dt=0),
            dict(ar=31, dr=20, sr=12, rr=10, sl=3, tl=0, ks=0, ml=7, dt=0),
            dict(ar=31, dr=18, sr=18, rr=8, sl=3, tl=12, ks=0, ml=15, dt=0)])}
        # ADSR2 $E6: a sustain rate of 6 under the key, so the note is not held but falls while it sounds.
        events = [(at, 'env', 0, 0xFF, 0xE6, *rest[3:]) if kind == 'env' else (at, kind, *rest)
                  for at, kind, *rest in sorted(note(0, R, 0, 1, 1000))]
        text = rom_mml.gwi(events, song(parts={'1': dict(program=0, reference=[1000, 60], fm='punch')}), voices)
        self.assertEqual(rom_mml.decay_of((0xFF, 0xE6)), (20, 3, 0))
        # The carriers also take the driver's key-off release (KEY_OFF_RELEASE 11), as any note without a
        # gate time does; what the source's decay changes is their DR, SR and SL.
        self.assertIn("'@ 031,020,003,011,000,004,000,001,000", text)   # the carrier that held: the source's fall
        self.assertIn("'@ 031,018,018,011,003,012,000,015,000", text)   # the one that falls keeps its own
        self.assertIn("'@ 031,008,004,010,000,020,000,001,000", text)   # a modulator is left alone

    def test_a_song_on_a_given_scale_plays_under_its_top_and_says_what_goes_over(self):
        # A Mega Drive jingle is put on the effects' scale (md_music.jingle_top_db), not under its own
        # loudest note: its volumes stand under top_db, 0.75 dB a step, and what goes over plays at the top.
        events = sorted(note(0, R, 0, 1, 1000))
        levels = {}
        rom_mml.gwi(events, song(), VOICES, levels=levels, top_db=0.0)
        loudest = levels['loudest']
        part = lambda text: ''.join(line for line in text.splitlines() if line.startswith("'F1 ") and 'T250' not in line)
        self.assertIn('v127', part(rom_mml.gwi(events, song(), VOICES)))
        left_out, levels = [], {}
        quieter = rom_mml.gwi(events, song(), VOICES, left_out=left_out, levels=levels, top_db=loudest + 7.5)
        self.assertIn('v117', part(quieter))
        self.assertEqual((left_out, levels['over']), ([], 0.0))
        left_out, levels = [], {}
        over = rom_mml.gwi(events, song(), VOICES, left_out=left_out, levels=levels, top_db=loudest - 3.0)
        self.assertIn('v127', part(over))
        self.assertAlmostEqual(levels['over'], 3.0)
        self.assertEqual(len(left_out), 1)
        self.assertIn('3.0 dB over the top', left_out[0])
        with self.assertRaisesRegex(ValueError, 'GG_TOP_DB'):
            rom_mml.gwi(events, song(gg_parts={'S1': [0]}), VOICES, output='GG', top_db=0.0)

    def test_a_second_pcm_line_plays_under_the_xgm_drivers_but_not_in_a_vgm(self):
        # The XGM drivers mix several PCM channels on the Z80 (mml2vgm's E10 and up), so a pitchless sample
        # can sound beside the drums; a plain VGM is the chip alone, which has one DAC.
        events = sorted(note(0, R, 0, 1, 1000) + note(0, R, 1, 2, 1000))
        parts = {'1': dict(drums={'1000': 42}), '2': dict(program=0, reference=[1000, 60])}
        entry = song(parts=parts, md_parts={'F6': [0], 'F7': [1]}, pcm_samples=[2])
        left_out = []
        text = rom_mml.gwi(events, entry, VOICES, output='XGM', drums=[], left_out=left_out)
        self.assertIn("'E06 T250 m1", text)
        self.assertIn("'E10 T250 m1", text)
        self.assertEqual(left_out, [])
        left_out = []
        text = rom_mml.gwi(events, entry, VOICES, drums=[], left_out=left_out)
        self.assertIn("'F6 T250 m1", text)
        self.assertNotIn("'F7", text)
        self.assertEqual(len(left_out), 1)
        self.assertIn('F7', left_out[0])

    def test_xgm2_drums_say_their_speed_before_each_instrument(self):
        # mml2vgm sets the XGM2 play command's half-speed bit from the part's noise value, not from the
        # sample's rate (akiyan/kamaitachi-ops#90): w1 before a sample stored at the half rate, w0 before one
        # at full rate. Other formats take no `w` on the drums.
        events = sorted(note(0, R // 2, 0, 1, 1000) + note(R // 2, R, 0, 2, 1000))
        parts = {'1': dict(drums={'1000': 42}), '2': dict(drums={'1000': 42})}
        entry = song(parts=parts, md_parts={'F6': [0]})
        highs = lambda rom, sample, pitch, band: -60.0 if sample == 1 else 0.0      # sample 1 has no highs
        with unittest.mock.patch.object(rom_mml, 'sample_highs', highs):
            drums = []
            text = rom_mml.gwi(events, entry, VOICES, output='XGM2', drums=drums, rom=b'')
            plain = rom_mml.gwi(events, entry, VOICES, output='XGM', drums=[], rom=b'')
        rates = {number: rate for number, _, _, _, _, _, rate, _ in drums}
        line = ''.join(l for l in text.splitlines() if l.startswith("'E06 ") and 'T250' not in l)
        half = next(n for n, rate in rates.items() if rate == 6650)
        full = next(n for n, rate in rates.items() if rate == 13300)
        self.assertIn(f'w1@{half}', line)
        self.assertIn(f'w0@{full}', line)
        self.assertNotIn('w1@', ''.join(l for l in plain.splitlines() if l.startswith("'E06 ")))
        self.assertNotIn('w0@', ''.join(l for l in plain.splitlines() if l.startswith("'E06 ")))

    def test_a_melodic_line_on_a_pcm_part_stops_the_build(self):
        # As for F6: a line named only in a PCM part has no part of its own to play on.
        events = sorted(note(0, R, 0, 1, 1000))
        with self.assertRaisesRegex(ValueError, 'no part in md_parts'):
            rom_mml.gwi(events, song(md_parts={'F7': [0]}), VOICES, output='XGM')

    def test_drums_sent_to_a_part_the_song_does_not_have_stop_the_build(self):
        events = sorted(note(0, R, 0, 1, 1000))
        drums = {'1': dict(drums={'1000': 42})}
        with self.assertRaisesRegex(ValueError, "drums_on sends sample 1 to \\['F6'\\]"):
            rom_mml.gwi(events, song(parts=drums, md_parts={'S4': [0]}, drums_on={'1': 'F6+S4'}), VOICES)

    def test_a_pitch_move_is_a_tied_note_with_an_f_number_shift_and_the_loop_point_is_the_conductors(self):
        events = sorted(note(0, R, 0, 1, 1000) + [(R // 2, 'pitch', 0, 1006)])
        text = rom_mml.gwi(events, song(loop_from=0.5), VOICES)
        self.assertIn('o5c#100&c\\4\\#100', text)       # 1006/1000 on the table's c: 643 x 0.6 % = 4
        self.assertIn("'Cn1 T250 r#104 L r#300", text)

    def test_a_note_ends_where_the_driver_sets_a_faster_sustain_rate_and_falls_at_that_rate(self):
        # ADSR2 $F6 a quarter of a second into a one-second note: sustain rate 22, a fall of 68 dB a second.
        events = sorted(note(0, R, 0, 1, 1000) + [(R // 4, 'env', 0, 0xFF, 0xF6, 0, 1e6)], key=lambda e: e[0])
        text = rom_mml.gwi(events, song(), VOICES)
        self.assertIn("'F1 @1 r#4v127o5c#50r#350", text)
        self.assertEqual(rom_mml.release_rate(22), 7)
        self.assertIn("'@ 031,000,000,007,000,010,000,001,000", text)

    def test_fm_channel_6_is_kept_for_pcm_and_a_psg_line_falls_by_a_software_envelope(self):
        events = sorted(note(0, R, 0, 1, 1000) + [(R // 4, 'env', 0, 0xFF, 0xF4, 0, 1e6)], key=lambda e: e[0])
        with self.assertRaisesRegex(ValueError, 'no part in md_parts'):
            rom_mml.gwi(events, song(md_parts={'F6': [0]}), VOICES)      # a melodic voice named only in F6
        text = rom_mml.gwi(events, song(md_parts={'S1': [0]}), VOICES)
        # Sustain rate 20 falls 45 dB a second: a 2 dB step every 9 clocks. MIDI's C4 is the PSG's o3c.
        # The long form, its sustain's step 0: a held note keeps its level.
        self.assertIn("'@ E 0, 15, 0, 15, 0, 1, 15, 255, 0, 0, 9, 1", text)
        self.assertIn("'S1 T250 q0 EON", text)
        self.assertIn("'S1 @0v12o3c#50r#350", text)

    def test_the_game_gears_output_takes_gg_parts_at_the_psgs_full_level_and_lifts_a_line_below_a2(self):
        # MIDI note 36 (C2, 65 Hz): the SN76489 goes no lower than A2, so the line plays an octave up (o2c).
        events = sorted(note(0, R, 0, 1, 1000), key=lambda e: e[0])
        bass = song(md_parts={'F1': [0]}, gg_parts={'S3': [0]},
                    parts={'1': dict(program=0, reference=[1000, 36], fm='lead', hold=True)})
        lifted = {}
        text = rom_mml.gwi(events, bass, VOICES, output='GG', lifted=lifted)
        self.assertEqual(lifted, {'S3': 1})
        self.assertIn("'S3 @0v15o2c#200r#200", text)
        self.assertIn('Format       =VGM', text)
        self.assertNotIn("'F1", text)
        with self.assertRaisesRegex(ValueError, 'names only PSG parts'):
            rom_mml.gwi(events, song(gg_parts={'F1': [0]}), VOICES, output='GG')

    def test_psg_volume_steps_and_a_pitch_move_on_the_tone_period(self):
        # A volume moves at most every CURVE_CLOCKS clocks.
        self.assertEqual(rom_mml._steps([15, 14, 13, 12, 12, 11, 11, 11, 10]), [(0, 15), (3, 12), (6, 11)])
        # A level hovering between two steps keeps its volume; two voices at one level sound 3 dB (1.5 steps) up.
        self.assertEqual(rom_mml._steps([10.4, 10.6, 10.4, 10.6, 10.5, 10.6, 10.4]), [(0, 10)])
        self.assertAlmostEqual(rom_mml._power_sum(10, 10), 11.505, places=2)
        # A pitch a tenth of a semitone up is a shorter period: mml2vgm's shift is negative on the SN76489.
        part = dict(reference=[1000, 69])
        segments = rom_mml._segments(part, 1000, [(R // 10, round(1000 * 2 ** (0.1 / 12)))], 0, 100, psg_lift=0)
        self.assertEqual(segments[0][1:], (69, 0))
        self.assertEqual(segments[1][1], 69)
        self.assertLess(segments[1][2], 0)

    def test_a_note_across_the_end_of_the_turn_stays_keyed_on_and_one_across_the_loop_point_is_split(self):
        # A note from 1.5 s to 2.5 s in a 2 s song that loops from 0.25 s, and one from 0 to 0.5 s.
        events = sorted(note(0, R // 2, 0, 1, 1000) + note(R * 3 // 2, R * 5 // 2, 0, 1, 1000), key=lambda e: e[0])
        text = rom_mml.gwi(events, song(loop_from=0.25, md_parts={'F1': [0]}), VOICES)
        self.assertIn("'F1 @1 r#4v127o5c#50&c#50r#200c#100&", text)

    def test_a_voice_without_a_part_stops_the_conversion(self):
        with self.assertRaisesRegex(ValueError, 'voices \\[2\\]'):
            rom_mml.gwi(sorted(note(0, R, 2, 1, 1000)), song(), VOICES)


if __name__ == '__main__':
    unittest.main()
