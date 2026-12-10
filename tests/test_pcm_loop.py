import sys
import struct
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'), str(Path(__file__).resolve().parents[1] / 'converter/md')]
from inspect_pcm_loops import cadence, inspect
from pcm_loop import ALIGNMENT, MIN_SILENCE, NTSC_FULL_RATE, convert_loop, pack_silent_loop, pack_silent_once, prepare_loop


class LoopTests(unittest.TestCase):
    def test_packed_loop_reconstructs_every_sample_and_keeps_intro_separate(self):
        data = bytearray(32 * ALIGNMENT)
        data[4 * ALIGNMENT + 127] = 255  # signed PCM -1 is still audible
        data[10 * ALIGNMENT + 1] = 1
        data[12 * ALIGNMENT + 9] = 41
        data[20 * ALIGNMENT - 1] = 128
        packed, schedule = pack_silent_loop(data, 9 * ALIGNMENT)
        self.assertEqual(schedule, [
            dict(start_sample=4 * ALIGNMENT, offset_bytes=0, bytes=ALIGNMENT),
            dict(start_sample=10 * ALIGNMENT, offset_bytes=ALIGNMENT, bytes=3 * ALIGNMENT),
            dict(start_sample=19 * ALIGNMENT, offset_bytes=4 * ALIGNMENT, bytes=ALIGNMENT),
        ])
        reconstructed = bytearray(len(data))
        for segment in schedule:
            start, offset, size = (segment[key] for key in ('start_sample', 'offset_bytes', 'bytes'))
            reconstructed[start:start + size] = packed[offset:offset + size]
        self.assertEqual(reconstructed, data)

    def test_a_sound_played_once_drops_its_silences_and_keeps_its_timeline(self):
        data = bytearray(40 * ALIGNMENT)
        data[2 * ALIGNMENT + 5] = 3                  # after a leading silence of two blocks
        data[4 * ALIGNMENT] = 255                    # a gap of one block stays inside the segment
        data[12 * ALIGNMENT + 255] = 7               # after a gap of seven blocks: a segment of its own
        packed, schedule = pack_silent_once(data)    # the trailing 27 blocks go
        self.assertEqual(schedule, [
            dict(start_sample=2 * ALIGNMENT, offset_bytes=0, bytes=3 * ALIGNMENT),
            dict(start_sample=12 * ALIGNMENT, offset_bytes=3 * ALIGNMENT, bytes=ALIGNMENT),
        ])
        reconstructed = bytearray(len(data))
        for segment in schedule:
            start, offset, size = (segment[key] for key in ('start_sample', 'offset_bytes', 'bytes'))
            reconstructed[start:start + size] = packed[offset:offset + size]
        self.assertEqual(reconstructed, data)

    def test_a_sound_played_once_keeps_silences_too_short_to_save(self):
        data = bytearray(10 * ALIGNMENT)
        for block in (0, 3, 6):                      # gaps of two blocks, three silent blocks at the end
            data[block * ALIGNMENT] = 1
        self.assertLess(3 * ALIGNMENT, MIN_SILENCE)
        self.assertIsNone(pack_silent_once(data))
        self.assertIsNone(pack_silent_once(bytes(10 * ALIGNMENT)))

    def test_packing_leaves_continuous_intro_seams_and_loop_wraps_to_xgm2(self):
        data = bytearray(32 * ALIGNMENT)
        data[3 * ALIGNMENT] = data[4 * ALIGNMENT] = 1
        self.assertIsNone(pack_silent_loop(data, 4 * ALIGNMENT))
        data[0] = data[-1] = 1
        self.assertIsNone(pack_silent_loop(data, 0))

    def test_click_cadence_including_wrap_after_alignment(self):
        rate = 32000
        spacing = 12517
        source = np.zeros(1100 + 3 * spacing + 700)
        for tick in range(3):
            onset = 1200 + tick * spacing
            source[onset:onset + 192] = np.hanning(192)
        pcm, timing = prepare_loop(source, rate, 1100, 1100 + 3 * spacing, True)
        above = pcm > 0.5
        onsets = np.flatnonzero(above & ~np.roll(above, 1))
        intervals = np.diff(np.r_[onsets, onsets[0] + len(pcm)])
        self.assertEqual(len(pcm) % 256, 0)
        self.assertEqual(len(onsets), 3 * timing['cycles'])
        self.assertLessEqual(int(np.ptp(intervals)), 1)
        self.assertLess(abs(intervals.mean() / (NTSC_FULL_RATE / 2) - spacing / rate), 0.001)

    def test_crossfade_preserves_cadence_and_removes_large_seam_step(self):
        # A synthetic continuous signal with a large DC jump when cut and wrapped.
        t = np.arange(1 << 15) / 32000
        source = 0.2 * np.sin(2 * np.pi * 293 * t) + t - 0.5
        stock, stock_timing = prepare_loop(source, 32000, 2000, 28000, True)
        blended, timing = prepare_loop(source, 32000, 2000, 28000, True, crossfade_frames=512)
        self.assertEqual(timing['output_cycle_seconds'], stock_timing['output_cycle_seconds'])
        self.assertLess(abs(blended[0] - blended[-1]), 0.25 * abs(stock[0] - stock[-1]))
        self.assertLess(abs(blended[-1] - blended[0]), np.percentile(np.abs(np.diff(blended)), 95))

    def test_equal_power_crossfade_keeps_the_level_of_noise(self):
        # Uncorrelated noise: weights summing to one dip by 3 dB in the middle of the splice.
        source = np.random.default_rng(1).standard_normal(40000) * 0.1
        rate = NTSC_FULL_RATE / 2
        n = 4000
        def middle(**options):
            result, _ = prepare_loop(source, rate, 10000, 30000, True, crossfade_frames=n,
                                     preserve_intro=True, **options)
            cycle = result[-20000:]
            return np.sqrt(np.mean(cycle[-n // 2 - 500:-n // 2 + 500] ** 2)) / np.sqrt(np.mean(cycle[:n] ** 2))
        self.assertLess(middle(), 0.8)
        self.assertGreater(middle(equal_power=True), 0.9)

    def test_intro_is_stored_once_before_aligned_loop_address(self):
        intro = np.full(512, 0.75)
        cycle = 0.2 * np.sin(np.arange(2560) * (2 * np.pi / 128))
        values = np.r_[intro, cycle]
        result, timing = prepare_loop(values, NTSC_FULL_RATE / 2, len(intro), len(values),
                                      True, preserve_intro=True)
        offset = timing['loop_offset_bytes']
        self.assertEqual(offset, len(intro))
        np.testing.assert_allclose(result[:offset], intro)
        np.testing.assert_allclose(result[offset:], cycle)
        faded, _ = prepare_loop(values, NTSC_FULL_RATE / 2, len(intro), len(values),
                                True, preserve_intro=True, fade_intro=True)
        self.assertEqual(faded[0], 0)
        self.assertAlmostEqual(faded[offset // 2], 0.375)
        np.testing.assert_array_equal(faded[offset:], result[offset:])

    def test_rejects_invalid_window_and_splice_without_context(self):
        with self.assertRaisesRegex(ValueError, 'inside the WAV'):
            prepare_loop(np.zeros(100), 32000, 0, 110, False)
        with self.assertRaisesRegex(ValueError, 'adjacent WAV frames'):
            prepare_loop(np.zeros(100), 32000, 0, 100, True, 4)
        with self.assertRaisesRegex(ValueError, 'byte budget'):
            prepare_loop(np.zeros(32000), 32000, 0, 32000, False, max_bytes=256)

    def test_sampler_end_is_inclusive_and_drives_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'recording.wav'
            with wave.open(str(source), 'wb') as wav:
                wav.setparams((1, 2, 8000, 0, 'NONE', ''))
                tone = 8000 * np.sin(np.arange(8192) * (2 * np.pi / 32))
                wav.writeframes(tone.astype('<i2').tobytes())
            sampler = struct.pack('<15I', *([0] * 7), 1, 0, 42, 0, 1024, 6143, 0, 0)
            data = source.read_bytes() + b'JUNK\x01\0\0\0x\0'
            data += struct.pack('<4sI', b'smpl', len(sampler)) + sampler
            source.write_bytes(data[:4] + struct.pack('<I', len(data) - 8) + data[8:])

            result = inspect(source)
            self.assertEqual(result['status'], 'sampler_loop')
            self.assertEqual((result['start_frame'], result['end_frame']), (1024, 6144))
            automatic = root / 'automatic.pcm'
            convert_loop(source, automatic, half=True)
            explicit = root / 'explicit.pcm'
            convert_loop(source, explicit, start_frame=1024, end_frame=6144, half=True)
            self.assertEqual(automatic.read_bytes(), explicit.read_bytes())

    def test_inspection_reports_click_cadence_without_creating_loop_points(self):
        rate = 16000
        tick = 8000 * np.hanning(320) * np.sin(np.arange(320) * 0.4)
        period = 6400
        mono = np.tile(np.pad(tick, (0, period - len(tick))), 12)
        result = cadence(np.column_stack((mono, -mono)), rate)
        self.assertEqual(result['status'], 'recurring_envelope')
        self.assertAlmostEqual(result['period_seconds'], period / rate)
        self.assertNotIn('start_frame', result)

    def test_continuous_noise_and_steady_tone_do_not_set_a_cadence(self):
        rate = 16000
        t = np.arange(rate * 5) / rate
        rng = np.random.default_rng(1234)
        levels = rng.uniform(0.2, 1.2, 50)
        noise = rng.normal(0, 1200, len(t)) * np.repeat(levels, rate // 10)
        tone = 8000 * np.sin(2 * np.pi * 800 * t)
        self.assertEqual(cadence(noise[:, None], rate)['status'], 'no_reliable_envelope_period')
        self.assertEqual(cadence(tone[:, None], rate)['status'], 'steady_envelope')
