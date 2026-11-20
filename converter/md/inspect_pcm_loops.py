#!/usr/bin/env python3
"""Audit batches of WAVs for authored loops and recurring volume patterns."""
import argparse
import json
from pathlib import Path
import wave

import numpy as np

from pcm_loop import forward_loop_bounds, read_pcm16_wave, read_wave_loops


def normalized_correlation(values, max_lag):
    """Correlate each pair of overlapping windows, removing their own means."""
    n = len(values)
    lags = np.arange(max_lag + 1)
    overlap = n - lags
    values = values - values.mean()
    prefix = np.r_[0, values.cumsum()]
    power = np.r_[0, (values ** 2).cumsum()]
    left = prefix[overlap]
    right = prefix[n] - prefix[lags]
    left_power = power[overlap] - left ** 2 / overlap
    right_power = power[n] - power[lags] - right ** 2 / overlap
    denom = np.sqrt(np.maximum(left_power, 0) * np.maximum(right_power, 0))
    fft_len = 1 << (2 * n - 1).bit_length()
    spectrum = np.fft.rfft(values, fft_len)
    covariance = np.fft.irfft(abs(spectrum) ** 2, fft_len)[:max_lag + 1] - left * right / overlap
    return np.divide(covariance, denom, out=np.zeros_like(denom), where=denom > 0)


def cadence(samples, rate):
    """Report a measurable cadence, without inferring an authored loop point."""
    width = max(1, round(rate * 0.005))
    counts = len(samples) // width
    if counts * width / rate < 0.6:
        return dict(status='too_short')
    blocks = samples[:counts * width].reshape(counts, width, -1)
    local_dc = blocks.mean(axis=1, keepdims=True)
    rms = np.sqrt(np.mean((blocks - local_dc) ** 2, axis=(1, 2)))
    active = np.flatnonzero(rms > max(3, rms.max() * 0.02))
    if not len(active):
        return dict(status='silent')
    # Keep interior rests, but do not correlate leading or trailing silence.
    rms = rms[active[0]:active[-1] + 1]
    minimum = max(2, round(0.15 * rate / width))
    # Three complete cycles with a little headroom for selecting the best lag.
    maximum = min(len(rms) // 3, round(10 * rate / width))
    if maximum <= minimum + 1:
        return dict(status='too_short')
    if float(rms.std()) < 0.08 * float(rms.mean()):
        return dict(status='steady_envelope')
    similarity = normalized_correlation(rms, maximum + 1)
    peaks = np.flatnonzero((similarity[1:-1] >= similarity[:-2]) & (similarity[1:-1] > similarity[2:])) + 1
    peaks = peaks[(peaks >= minimum) & (similarity[peaks] >= 0.85)]
    for lag in peaks:
        # A high aggregate correlation is insufficient. The last three
        # cycles must also agree without correcting their level individually.
        rows = rms[-3 * lag:].reshape(3, lag)
        centered = rows - rows.mean(axis=1, keepdims=True)
        norm = np.linalg.norm(centered, axis=1)
        levels = rows.max(axis=1)
        if np.min(norm) <= 0 or min(levels) < 0.5 * max(levels):
            continue
        correlations = (centered[:-1] * centered[1:]).sum(axis=1) / (norm[:-1] * norm[1:])
        if np.min(correlations) >= 0.80:
            return dict(status='recurring_envelope', period_seconds=float(lag * width / rate),
                        resolution_seconds=width / rate, minimum_cycle_similarity=float(np.min(correlations)))
    return dict(status='no_reliable_envelope_period')


def inspect(source):
    samples, rate = read_pcm16_wave(source)
    loops = read_wave_loops(source, len(samples))
    result = dict(path=str(source), frames=len(samples), sample_rate=rate,
                  duration_seconds=len(samples) / rate, sampler_loops=loops)
    if loops:
        try:
            start, end = forward_loop_bounds(loops)
        except ValueError as exc:
            return dict(result, status='sampler_loop_needs_review', reason=str(exc))
        return dict(result, status='sampler_loop', start_frame=start, end_frame=end,
                    period_seconds=(end - start) / rate)
    return dict(result, **cadence(samples, rate))


def inspect_batch(paths):
    for path in paths:
        try:
            yield inspect(path)
        except (OSError, EOFError, ValueError, wave.Error) as exc:
            yield dict(path=str(path), status='error', reason=str(exc))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wav', type=Path, nargs='+')
    args = parser.parse_args()
    rows = list(inspect_batch(args.wav))
    print(json.dumps(rows, indent=2))
    if any(row['status'] == 'error' for row in rows):
        raise SystemExit(1)
