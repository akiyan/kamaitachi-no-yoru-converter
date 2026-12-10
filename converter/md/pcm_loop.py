#!/usr/bin/env python3
"""Convert a specified WAV cycle to seamless, aligned XGM2 PCM."""
import argparse
import json
from pathlib import Path
import struct
import wave

import numpy as np

# XGM2 Timer A, NTSC. SGDK requires 256-byte alignment for address and size.
NTSC_FULL_RATE = 53_693_175 / (7 * 144 * 4)
ALIGNMENT = 256
MIN_SILENCE = 4 * ALIGNMENT


def pack_silent_loop(data, loop_offset):
    """Return packed PCM and its sample schedule, or None for a continuous loop."""
    audible = [start for start in range(0, len(data), ALIGNMENT)
               if any(data[start:start + ALIGNMENT])]
    intro = [start for start in audible if start < loop_offset]
    cycle = [start for start in audible if start >= loop_offset]
    # Require room for frame-aligned starts at the wrap and at the intro seam.
    if not cycle or cycle[0] - loop_offset + len(data) - cycle[-1] - ALIGNMENT < MIN_SILENCE:
        return None
    if intro and cycle[0] - intro[-1] - ALIGNMENT < MIN_SILENCE:
        return None

    ranges = []
    for region in (intro, cycle):
        if not region:
            continue
        start = region[0]
        end = start + ALIGNMENT
        for block in region[1:]:
            if block - end >= MIN_SILENCE:
                ranges.append((start, end))
                start = block
            end = block + ALIGNMENT
        ranges.append((start, end))

    packed = bytearray()
    segments = []
    for start, end in ranges:
        segments.append(dict(start_sample=start, offset_bytes=len(packed), bytes=end - start))
        packed.extend(data[start:end])
    if len(data) - len(packed) < MIN_SILENCE:
        return None
    return bytes(packed), segments


def pack_silent_once(data):
    """Return packed PCM and its sample schedule for a sound that plays once, or None.

    The sound's silences of MIN_SILENCE or more (at its start, inside it and at its end) are left
    out: what sounds is kept in segments, each started at its sample on the sound's timeline
    (main.c portSfxServiceTimeline), and the timeline keeps the sound's whole length, so a wait
    for the sound lasts as long as before. A silence at the start delays the first segment; one
    shorter than MIN_SILENCE inside the sound stays, as the runtime starts segments on video frames.
    None when the silences come to less than MIN_SILENCE, or the sound has nothing audible."""
    audible = [start for start in range(0, len(data), ALIGNMENT) if any(data[start:start + ALIGNMENT])]
    if not audible:
        return None
    ranges = []
    start = audible[0]
    end = start + ALIGNMENT
    for block in audible[1:]:
        if block - end >= MIN_SILENCE:
            ranges.append((start, end))
            start = block
        end = block + ALIGNMENT
    ranges.append((start, end))
    packed = bytearray()
    segments = []
    for start, end in ranges:
        segments.append(dict(start_sample=start, offset_bytes=len(packed), bytes=end - start))
        packed.extend(data[start:end])
    if len(data) - len(packed) < MIN_SILENCE:
        return None
    return bytes(packed), segments


def read_wave_loops(path, frame_count):
    """Read RIFF sampler loop records. Convert their inclusive end to exclusive."""
    with path.open('rb') as source:
        header = source.read(12)
        if len(header) != 12 or header[:4] != b'RIFF' or header[8:] != b'WAVE':
            raise ValueError('Expected a RIFF WAVE file')
        riff_end = int.from_bytes(header[4:8], 'little') + 8
        loops = []
        while source.tell() + 8 <= riff_end:
            chunk = source.read(8)
            if len(chunk) != 8:
                raise ValueError('Truncated WAVE chunk header')
            kind, size = struct.unpack('<4sI', chunk)
            start = source.tell()
            if start + size > riff_end:
                raise ValueError('WAVE chunk extends past RIFF end')
            if kind == b'smpl':
                sampler = source.read(min(36, size))
                if len(sampler) != 36:
                    raise ValueError('Truncated sampler chunk')
                count = int.from_bytes(sampler[28:32], 'little')
                if 36 + 24 * count > size:
                    raise ValueError('Truncated sampler loop table')
                for _ in range(count):
                    record = source.read(24)
                    if len(record) != 24:
                        raise ValueError('Truncated sampler loop record')
                    _, mode, first, last, fraction, plays = struct.unpack('<6I', record)
                    if not first <= last < frame_count:
                        raise ValueError('Sampler loop falls outside the WAV')
                    loops.append(dict(start_frame=first, end_frame=last + 1, mode=mode,
                                      fraction=fraction, play_count=plays))
            source.seek(start + size + size % 2)
    return loops


def read_pcm16_wave(source):
    with wave.open(str(source), 'rb') as wav:
        channels = wav.getnchannels()
        if wav.getsampwidth() != 2 or channels not in (1, 2):
            raise ValueError('Expected a mono or stereo signed 16-bit PCM WAV')
        input_rate = wav.getframerate()
        frames = wav.getnframes()
        pcm = wav.readframes(frames)
    if len(pcm) != frames * channels * 2:
        raise ValueError('Truncated PCM data')
    return np.frombuffer(pcm, '<i2').reshape(-1, channels).astype(float), input_rate


def forward_loop_bounds(loops):
    if len(loops) != 1:
        raise ValueError('Specify loop bounds when the WAV lacks a single sampler loop')
    loop = loops[0]
    if loop['mode'] or loop['fraction'] or loop['play_count']:
        raise ValueError('Stock XGM2 requires a whole-sample forward loop with unlimited repeats')
    return loop['start_frame'], loop['end_frame']


def select_length(ideal, max_cycles, max_bytes):
    """Keep the shortest buffer within 0.1% cadence error when possible."""
    candidates = []
    for cycles in range(1, max_cycles + 1):
        length = max(ALIGNMENT, round(ideal * cycles / ALIGNMENT) * ALIGNMENT)
        if length > max_bytes:
            break
        error = abs(length / (ideal * cycles) - 1)
        if error <= 0.001:
            return length, cycles
        candidates.append((error, length, cycles))
    if not candidates:
        raise ValueError('A complete aligned cycle exceeds the PCM byte budget')
    _, length, cycles = min(candidates)
    return length, cycles


def periodic_resample(samples, length):
    """Resample with a periodic boundary and remove out-of-band harmonics."""
    count = len(samples)
    if count == length:
        return samples.copy()
    spectrum = np.fft.rfft(samples)
    common = min(count, length)
    spectrum = spectrum[:common // 2 + 1]
    if common % 2 == 0:
        # A Nyquist bin is stored once. Split it on upsampling, combine on downsampling.
        spectrum[-1] *= 0.5 if count < length else 2
    return np.fft.irfft(spectrum, n=length) * (length / count)


def prepare_loop(samples, input_rate, start_frame, end_frame, half,
                 crossfade_frames=0, max_cycles=8, max_bytes=65536, preserve_intro=False,
                 intro_start_frame=0, fade_intro=False, equal_power=False):
    """Use an exclusive end frame and preserve the period through any splice.

    ``equal_power`` crossfades with sine and cosine weights, which keep the level of uncorrelated
    signals (noise such as wind) through the splice; the default weights sum to one, which keeps the
    level of a signal that matches across the splice."""
    if not 0 <= start_frame < end_frame <= len(samples):
        raise ValueError('Loop frames must select a non-empty range inside the WAV')
    cycle = samples[start_frame:end_frame].copy()
    if len(cycle) < 2 or not 0 <= crossfade_frames <= len(cycle) // 2:
        raise ValueError('Loop needs at least two frames and a splice no longer than half a cycle')
    if max_cycles < 1 or max_bytes < ALIGNMENT:
        raise ValueError('PCM budget must allow at least one aligned buffer')
    if not 0 <= intro_start_frame <= start_frame or (intro_start_frame and not preserve_intro):
        raise ValueError('Intro start must be inside a preserved intro')
    if fade_intro and (not preserve_intro or intro_start_frame == start_frame):
        raise ValueError('Fade-in needs a preserved intro')
    if crossfade_frames:
        n = crossfade_frames
        # Crossfade with adjacent source audio. The samples on either side of
        # the resulting seam remain contiguous in the source, and the cycle
        # keeps its length. Leave this off for rhythmic sounds.
        u = np.arange(n + 1) / n
        if equal_power:
            weight, other = np.sin(0.5 * np.pi * u), np.cos(0.5 * np.pi * u)
        else:
            weight = 0.5 - 0.5 * np.cos(np.pi * u)
            other = 1 - weight
        if start_frame >= n and (preserve_intro or end_frame + n > len(samples)):
            cycle[-n:] = cycle[-n:] * other[1:] + samples[start_frame - n:start_frame] * weight[1:]
        elif end_frame + n <= len(samples):
            cycle[:n] = cycle[:n] * weight[:-1] + samples[end_frame:end_frame + n] * other[:-1]
        else:
            raise ValueError('Crossfade needs adjacent WAV frames before the start or after the end')
    playback_rate = NTSC_FULL_RATE / (2 if half else 1)
    source_seconds = len(cycle) / input_rate
    intro_size = 0
    if preserve_intro and start_frame > intro_start_frame:
        intro_frames = start_frame - intro_start_frame
        intro_size = round(intro_frames * playback_rate / (input_rate * ALIGNMENT)) * ALIGNMENT
    # The driver's length field is 16-bit in units of 64 DAC samples.
    driver_limit = 65535 * (32 if half else 64)
    length, cycles = select_length(source_seconds * playback_rate, max_cycles,
                                   min(max_bytes, driver_limit) - intro_size)
    output = periodic_resample(np.tile(cycle, cycles), length)
    if intro_size:
        # Reflect the finite intro for resampling so its end is not filtered
        # against its beginning. The actual asset contains only the first half.
        intro = samples[intro_start_frame:start_frame]
        padded = np.concatenate((intro, intro[::-1]))
        prefix = periodic_resample(padded, 2 * intro_size)[:intro_size]
        if fade_intro:
            prefix *= np.arange(intro_size) / intro_size
        output = np.concatenate((prefix, output))
    cycle_seconds = length / (cycles * playback_rate)
    return output, dict(start_frame=start_frame, end_frame=end_frame, input_rate=input_rate,
                        crossfade_frames=crossfade_frames, cycles=cycles, loop_offset_bytes=intro_size,
                        intro_start_frame=intro_start_frame,
                        playback_rate=playback_rate, source_cycle_seconds=source_seconds,
                        output_cycle_seconds=cycle_seconds,
                        cycle_error_seconds=cycle_seconds - source_seconds)


def convert_loop(source, target, *, start_frame=None, end_frame=None, half=False,
                 crossfade_frames=0, max_cycles=8, max_bytes=65536,
                 gain_db=0, peak_ceiling=0.8, invert_right=False, preserve_intro=False,
                 intro_start_frame=0, fade_intro=False, equal_power=False):
    samples, input_rate = read_pcm16_wave(source)
    if start_frame is None and end_frame is None:
        start_frame, end_frame = forward_loop_bounds(read_wave_loops(source, len(samples)))
    elif start_frame is None or end_frame is None:
        raise ValueError('Specify both loop bounds together')
    if samples.shape[1] == 2 and invert_right:
        samples[:, 1] *= -1
    mono = samples.mean(axis=1) / 32768
    output, timing = prepare_loop(mono, input_rate, start_frame, end_frame, half,
                                  crossfade_frames, max_cycles, max_bytes, preserve_intro,
                                  intro_start_frame, fade_intro, equal_power)
    raw, level = quantize_pcm(output, gain_db, peak_ceiling)
    target.write_bytes(raw)
    return dict(bytes=len(raw), half=half, loop_window=timing, level=level)


def quantize_pcm(samples, gain_db, peak_ceiling):
    if not len(samples) or not np.all(np.isfinite(samples)):
        raise ValueError('Invalid PCM samples')
    if not np.isfinite(gain_db) or not 0 < peak_ceiling <= 127 / 128:
        raise ValueError('Invalid gain or peak ceiling')
    peak = float(np.max(np.abs(samples)))
    requested = 10 ** (gain_db / 20)
    gain = min(requested, peak_ceiling / peak) if peak else requested
    quantized = np.rint(samples * gain * 128)
    if np.any(quantized < -128) or np.any(quantized > 127):
        raise ValueError('PCM gain would clip')
    return quantized.astype('i1').tobytes(), dict(
        requested_gain_db=gain_db, applied_gain_db=float(20 * np.log10(gain)),
        source_peak=peak, output_peak=float(np.max(np.abs(quantized)) / 128),
        peak_limited=gain < requested, clipped_samples=0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--start-frame', type=int, help='First input frame. Omit both bounds to use a WAV sampler loop')
    parser.add_argument('--end-frame', type=int, help='Exclusive frame in the input WAV')
    parser.add_argument('--half', action='store_true')
    parser.add_argument('--crossfade-frames', type=int, default=0)
    parser.add_argument('--max-cycles', type=int, default=8)
    parser.add_argument('--max-bytes', type=int, default=65536)
    args = vars(parser.parse_args())
    print(json.dumps(convert_loop(**args), indent=2))
