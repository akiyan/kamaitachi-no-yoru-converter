#!/usr/bin/env python3
"""Loudness after ITU-R BS.1770 (K-weighting, momentary and gated integrated loudness) in numpy.

The K-weighting's two filters (the head's high shelf and the RLB high-pass) are applied as their
magnitude response through an FFT, at any sample rate, so the power of a stretch matches the standard's
filters without a recursive filter in Python. Channels add up as the standard's front channels (weight
1); a mono signal counts as dual mono, as a console's mono output sounds on two speakers (ffmpeg's
ebur128 counts mono once unless `dualmono`, 3 dB lower).
"""
import math

import numpy as np

MOMENTARY = 0.4                     # seconds
ABSOLUTE_GATE = -70.0               # LUFS
RELATIVE_GATE = -10.0               # LU below the absolutely gated loudness


def _biquad(b, a, w):
    z = np.exp(-1j * w)
    return (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)


def k_response(freqs, rate):
    """|H(f)| of the K-weighting at `rate` (the standard's two filters from their analog prototypes, as
    libebur128 and ffmpeg's ebur128 derive them for any rate)."""
    w = 2 * np.pi * np.asarray(freqs, dtype=np.float64) / rate
    # Stage 1: high shelf, +4 dB above about 1.7 kHz.
    f0, gain, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = math.tan(math.pi * f0 / rate)
    vh = 10 ** (gain / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    shelf = _biquad(((vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0),
                    (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0), w)
    # Stage 2: high-pass at about 38 Hz.
    f0, q = 38.13547087602444, 0.5003270373238773
    k = math.tan(math.pi * f0 / rate)
    a0 = 1 + k / q + k * k
    high = _biquad((1.0, -2.0, 1.0), (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0), w)
    return np.abs(shelf * high)


def k_weighted(samples, rate):
    """The K-weighted signal: samples (n,) or (n, channels) as floats."""
    x = np.asarray(samples, dtype=np.float64)
    mono = x.ndim == 1
    x = x[:, None] if mono else x
    n = len(x)
    size = 1 << max(1, (n - 1).bit_length())
    spectrum = np.fft.rfft(x, size, axis=0) * k_response(np.fft.rfftfreq(size, 1 / rate), rate)[:, None]
    y = np.fft.irfft(spectrum, size, axis=0)[:n]
    return y[:, 0] if mono else y


def frame_power(samples, rate, fps):
    """The K-weighted power of each frame (1 / fps seconds): the mean square, summed over the channels
    (a mono signal twice). Full scale is 1.0."""
    y = k_weighted(samples, rate)
    power = 2 * y * y if y.ndim == 1 else (y * y).sum(axis=1)
    bounds = np.round(np.arange(int(len(power) * fps / rate) + 2) * rate / fps).astype(int)
    bounds = bounds[bounds <= len(power)]
    sums = np.add.reduceat(power, bounds[:-1]) if len(bounds) > 1 else np.zeros(0)
    return sums / np.maximum(1, np.diff(bounds))


def lufs(power):
    return -0.691 + 10 * math.log10(power) if power > 0 else -math.inf


def momentary_max(power, fps):
    """The loudest momentary loudness (LUFS, a 400 ms window) of frame powers (frame_power)."""
    power = np.asarray(power, dtype=np.float64)
    if not len(power):
        return -math.inf
    width = max(1, round(MOMENTARY * fps))
    if len(power) <= width:
        return lufs(float(power.sum() / width))
    sums = np.convolve(power, np.ones(width), 'valid')
    return lufs(float(sums.max() / width))


def integrated(power, fps):
    """Gated integrated loudness (LUFS) of frame powers: 400 ms blocks every 100 ms, the absolute and
    the relative gate."""
    power = np.asarray(power, dtype=np.float64)
    width, hop = max(1, round(MOMENTARY * fps)), max(1, round(0.1 * fps))
    if len(power) < width:
        return -math.inf
    blocks = np.array([power[k:k + width].mean() for k in range(0, len(power) - width + 1, hop)])
    loud = blocks[[lufs(b) > ABSOLUTE_GATE for b in blocks]]
    if not len(loud):
        return -math.inf
    gate = lufs(float(loud.mean())) + RELATIVE_GATE
    kept = loud[[lufs(b) > gate for b in loud]]
    return lufs(float(kept.mean()))
