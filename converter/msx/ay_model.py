#!/usr/bin/env python3
"""A model of the MSX's AY-3-8910 as openMSX plays it, for the effects' design (msx_sfx.py).

The build cannot run an emulator, so it hears its AY streams through this model: three squares, the
17-bit noise, the mixer (a channel sounds the AND of its tone and its noise, each on unless its
register 7 bit is set) and volumes 3 dB a step. Calibrated on 2026-11-24 against openMSX recordings
(C-BIOS_MSX2, register writes at volume 15 to 1, noise periods 1 to 31, tone and noise together): the
levels agree within 0.2 dB and the octave bands within about 1 dB. FULL is a channel at volume 15 in
openMSX's mono recording (a square there is -17.9 dB RMS).
"""
import numpy as np

CLOCK = 1789773                 # MSX PSG clock
TICK = CLOCK / 8                # the tone counter: a square changes every `period` ticks
NOISE_RATE = CLOCK / 16         # the noise shifts every `period` of these
RATE = 44100
FPS = 3579545 / (228 * 262)     # MSX (NTSC) frames a second
FULL = 2 * 10 ** (-17.9 / 20)
AMPLITUDE = [0.0] + [FULL * 10 ** (-3 * (15 - v) / 20) for v in range(1, 16)]
_TAPS = 95
_noise = None


def noise_bits():
    """One period of the noise's 17-bit LFSR output (bit 0; feedback bit 0 xor bit 3)."""
    global _noise
    if _noise is None:
        state, out = 1, np.empty(131071, np.uint8)
        for k in range(131071):
            out[k] = state & 1
            state = (state >> 1) | (((state ^ (state >> 3)) & 1) << 16)
        _noise = out
    return _noise


def _lowpass(cut, rate):
    n = np.arange(_TAPS) - (_TAPS - 1) / 2
    h = np.sinc(2 * cut / rate * n) * np.blackman(_TAPS)
    return h / h.sum()


_FILTER = _lowpass(19000, TICK)


def tone_period(frequency):
    """The AY's 12-bit tone period nearest `frequency` (moved by octaves into its range)."""
    n = CLOCK / (16 * frequency)
    while n > 4095:
        n /= 2
    while n < 2:
        n *= 2
    return max(1, min(4095, round(n)))


def render(frames, fps=FPS):
    """Mono samples at RATE (openMSX's scale) of register states, one {register: value} a frame
    (registers 0-10; a missing one is 0, register 7 0x3F)."""
    noise = noise_bits()
    tone_at, noise_at, chunks = [0, 0, 0], 0, []
    for k, regs in enumerate(frames):
        n = round((k + 1) * TICK / fps) - round(k * TICK / fps)
        t = np.arange(n)
        mixer = regs.get(7, 0x3F)
        step = 2 * max(1, regs.get(6, 0) & 31)          # ticks a noise value lasts
        bits = noise[((noise_at + t) // step) % len(noise)]
        noise_at += n
        out = np.zeros(n)
        for c in range(3):
            period = max(1, regs.get(2 * c, 0) | (regs.get(2 * c + 1, 0) & 15) << 8)
            square = ((tone_at[c] + t) // period) % 2
            tone_at[c] = (tone_at[c] + n) % (2 * period)
            volume = regs.get(8 + c, 0) & 15
            if volume:
                on = (square.astype(np.uint8) | (mixer >> c & 1)) & (bits | (mixer >> (3 + c) & 1))
                out += AMPLITUDE[volume] * on
        chunks.append(out)
    x = np.concatenate(chunks) if chunks else np.zeros(1)
    x = np.convolve(x, _FILTER, 'same')
    y = np.interp(np.arange(int(len(x) * RATE / TICK)) * TICK / RATE, np.arange(len(x)), x)
    return y - y.mean() if len(y) else y
