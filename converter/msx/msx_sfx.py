#!/usr/bin/env python3
"""MSX sound effects: the source's effects, traced on its sound driver, designed for the AY-3-8910
(docs/msx.md).

gg_sfx traces every effect of the route on the decoder's SPC700/S-DSP model (each frame: the voices'
levels, samples, pitches and the output's K-weighted power) and decides their windows, loops, endings
and waits; gg_sfx.build() reports which part of which trace each effect plays. This module designs the
AY's registers from those traces itself (not from the Game Gear's PSG streams):

- tonal voices: squares at their pitch, as the Game Gear's psg() chooses them (data/audio/gg-sfx.json's
  `tones`, `partials`, `clicks` and `same_pitch`, unless data/audio/msx-sfx.json gives its own).
- noise voices, most of the ROM's effects (sampled noises from a 100 Hz thud to a 7 kHz hiss): each
  frame's spectrum of the sample where it plays (at its pitch; the S-DSP noise's from its clock), in
  third octaves, is compared with what the AY plays: its noise at periods 1-31; a square at the noise's
  centre that moves at random within WOBBLE each frame (a narrow or a low noise: a wind's whistle, a
  thud); or that square with the noise a few steps lower on a second channel. The closest by
  A-weighted level differences (where either has sound) plays; the noise alone unless another is
  closer by `margin_db`. A noise's level follows its envelope: its power over SMOOTH frames either side
  between strikes (a noise's mean level changes by a few dB from frame to frame by itself; written as
  volume steps every frame that sounded rough).
- levels: 3 dB a volume step from the effect's loudest channel, a step changed when the level moves
  HYSTERESIS steps. Each effect's loudest momentary loudness (400 ms, BS.1770; the trace's power, and
  for the MSX ay_model's rendering) is set to the source's plus `music_balance` (data/audio/msx-sfx.json:
  how much lower the MSX's songs play in openMSX than the source's), so that an effect stands to the
  songs as in the source; `gain_db` moves an effect.
- a steady noise's loop (the Game Gear's swell: the winds) keeps the trace's start, then swells slowly:
  a volume step either way and its noise a little higher as it rises.

For the effects the Game Gear plays as PCM (the screams), trace the same span of the original instead
and follow it on the AY too. That keeps the wait lengths without stopping the text to play a sample.

Stream (music.c plays it beside the song, a group a frame):
  0x40 | r, v    write v to AY register r (0-10; in 7 only the effect's channels' bits count)
  0x80 | n       end of the group; the next group plays n frames later (1-125)
  0xFD           a looping effect goes on from its loop point (SFX_SOUNDS)
  0xFE           continue at the start of the next bank
  0xFF           a one-shot effect ends (its channels go back to the song)
"""
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / 'data/audio/msx-sfx.json'
OPLL_OPTIONS = ROOT / 'data/audio/msx-opll.json'
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg'), str(ROOT / 'converter/msx')]
import ay_model  # noqa: E402
import gg_music  # noqa: E402
import gg_sfx  # noqa: E402
import render_route_sfx  # noqa: E402
import loudness  # noqa: E402

BANK = 0x4000
PSG = 0x40
WAIT, WAIT_MAX, LOOP, NEXT_BANK, END = 0x80, 125, 0xFD, 0xFE, 0xFF
FPS = ay_model.FPS
DSP_RATE = gg_sfx.DSP_RATE
FRAME = DSP_RATE / FPS                          # DSP samples a frame
CENTERS = 1000 * 2 ** (np.arange(-14, 13) / 3)  # third octaves, 40 Hz to 16 kHz
EDGES = np.sqrt(CENTERS[:-1] * CENTERS[1:])
LOW, HIGH = CENTERS[0] * 2 ** (-1 / 6), CENTERS[-1] * 2 ** (1 / 6)
TONE_GRID = 1000 * 2 ** (np.arange(-24, 13) / 6)    # a square for a noise: sixth octaves, 63 Hz to 4 kHz
NOISE_PERIODS = tuple(range(1, 32))
NOISE_STEPS = (1, 2, 3, 4, 5)                   # the noise beside a square: that many steps lower
WOBBLE = 1 / 8                                  # octaves a square for a noise moves at most, each frame
FAMILIES = ('noise', 'tone', 'tone+noise')
SMOOTH = 2                                      # frames either side: a noise's envelope
CHOICE_SMOOTH = 4                               # frames either side: the median of a noise's choices
HYSTERESIS = 0.75                               # volume steps a level moves before its step changes
SEGMENT = 2048                                  # samples of a sample around where it plays
RANGE_DB = 60                                   # spectra compared within this of their loudest band
CANDIDATE_FRAMES = 40
CLICK_PERIOD = 1                                # the clapper's hit (gg_sfx clicks): the brightest noise
SWELL_STEPS = 1                                 # a steady noise's swell: volume steps either way
OFFSET_PASSES = 4                               # model renderings that set an effect's level
_candidates = None


def a_weighting(freqs):
    """A-weighting (dB) at `freqs`."""
    f2 = np.asarray(freqs, dtype=np.float64) ** 2
    r = 12194 ** 2 * f2 * f2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194 ** 2))
    return 20 * np.log10(r) + 2.0


WEIGHTS = a_weighting(CENTERS)


def bands(freqs, power):
    """Third-octave band powers (CENTERS) of a power spectrum."""
    freqs, power = np.asarray(freqs), np.asarray(power)
    keep = (freqs >= LOW) & (freqs < HIGH)
    index = np.searchsorted(EDGES, freqs[keep])
    return np.bincount(index, weights=power[keep], minlength=len(CENTERS))[:len(CENTERS)]


def spectrum_bands(samples, rate, skip=0):
    y = np.asarray(samples[skip:], dtype=np.float64)
    y = y - y.mean()
    power = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
    return bands(np.fft.rfftfreq(len(y), 1 / rate), power)


def candidates():
    """{family: (parameters, band powers)} of what the AY can play for a noise, at volume 15."""
    global _candidates
    if _candidates is None:
        skip = round(0.1 * ay_model.RATE)
        noise = {p: spectrum_bands(ay_model.render([{6: p, 7: 0x37, 8: 15}] * CANDIDATE_FRAMES), ay_model.RATE, skip)
                 for p in NOISE_PERIODS}
        rng = np.random.default_rng(0)
        tones = {}
        for f in TONE_GRID:
            periods = [ay_model.tone_period(f * 2 ** rng.uniform(-WOBBLE, WOBBLE)) for _ in range(CANDIDATE_FRAMES)]
            frames = [{0: p & 255, 1: p >> 8, 7: 0x3E, 8: 15} for p in periods]
            tones[float(f)] = spectrum_bands(ay_model.render(frames), ay_model.RATE, skip)
        both = [((f, p, r), tones[f] + 10 ** (-0.3 * r) * noise[p]) for f in tones for p in NOISE_PERIODS
                for r in NOISE_STEPS]
        _candidates = {family: ([key for key, _ in rows], np.array([b for _, b in rows]))
                       for family, rows in (('noise', list(noise.items())), ('tone', list(tones.items())),
                                            ('tone+noise', both))}
    return _candidates


def _levels(power):
    db = 10 * np.log10(np.maximum(power, 1e-30))
    return np.maximum(db, db.max(axis=-1, keepdims=True) - RANGE_DB)


def distances(source, table):
    """The A-weighted level difference (dB, averaged over the bands either one sounds in, after the
    best gain) of a source spectrum against each row of `table` (band powers)."""
    s = _levels(source) + WEIGHTS
    c = _levels(table) + WEIGHTS
    c = c + (np.log10((10 ** (s / 10)).sum()) - np.log10((10 ** (c / 10)).sum(axis=1)))[:, None] * 10
    w = np.maximum(10 ** (s / 10), 10 ** (c / 10))
    w /= w.sum(axis=1, keepdims=True)
    return (w * np.abs(s - c)).sum(axis=1)


def best(source):
    """{family: (distance, parameters)}: the AY's closest of each family to a noise spectrum."""
    out = {}
    for family, (keys, table) in candidates().items():
        d = distances(source, table)
        k = int(np.argmin(d))
        out[family] = (float(d[k]), keys[k])
    return out


def _gauss(freqs):
    """The S-DSP's interpolation at a sample's own rate (its taps at a whole sample: 0.18, 0.64, 0.18)."""
    return 0.64 + 0.36 * np.cos(2 * np.pi * freqs / DSP_RATE)


class Spectra:
    """The spectra of the noise voices of the traces (cached by sample, pitch and place)."""

    def __init__(self, samples):
        self.samples = {k: (np.asarray(data, dtype=np.float64), loop) for k, (data, loop) in samples.items()}
        self.cache = {}
        self.chosen = {}

    def best(self, spectrum):
        """best() of a spectrum this object gave (kept, so its id stays its own)."""
        found = self.chosen.get(id(spectrum))
        if found is None:
            found = self.chosen[id(spectrum)] = best(spectrum)
        return found

    def sample(self, key, position, pitch):
        data, loop = self.samples[key]
        n = len(data)
        if loop is not None and n - loop >= 256 and position >= loop:
            part = ('loop',)
            segment = data[loop:][:8192]
        else:
            start = int(max(0, min(n - SEGMENT, position - SEGMENT // 2)))
            part = (start // 256,)
            segment = data[part[0] * 256:part[0] * 256 + SEGMENT]
        cached = self.cache.get((key, pitch) + part)
        if cached is None:
            y = segment - segment.mean()
            power = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
            freqs = np.fft.rfftfreq(len(y), 1 / DSP_RATE)
            power *= _gauss(freqs) ** 2
            heard = freqs * pitch / 4096
            keep = heard < DSP_RATE / 2
            cached = self.cache[(key, pitch) + part] = bands(heard[keep], power[keep])
        return cached

    def dsp_noise(self, clock):
        cached = self.cache.get(('dsp', clock))
        if cached is None:
            rate = DSP_RATE / (gg_sfx.DSP_NOISE_STEP[clock] or 1)
            freqs = np.linspace(1, DSP_RATE / 2, 4096)
            cached = self.cache[('dsp', clock)] = bands(freqs, np.sinc(freqs / rate) ** 2)
        return cached


def is_noise(voice):
    return voice['noise'] or bool(voice['traits'] and voice['traits']['noise'])


def noise_frames(frames, spectra):
    """Per frame: (power of the noise voices, spectrum of the loudest one, struck) or None."""
    out, position, before = [], {}, {}
    for f in frames:
        row = None
        heard = []
        for i, v in enumerate(f['voices']):
            if v is None:
                position.pop(i, None)
                continue
            if v['keyed'] or i not in position or before.get(i) != v.get('sample'):
                position[i] = 0.0
            before[i] = v.get('sample')
            at = position[i] + FRAME * v['pitch'] / 8192        # the middle of this frame
            position[i] += FRAME * v['pitch'] / 4096
            a = gg_sfx.amplitude(f, v)
            if a >= gg_sfx.FLOOR and is_noise(v):
                heard.append((a, i, v, at))
        if heard:
            heard.sort(key=lambda x: -x[0])
            a, i, v, at = heard[0]
            spectrum = spectra.dsp_noise(f['noise_clock']) if v['noise'] else spectra.sample(v['sample'], at, v['pitch'])
            row = (sum(x[0] ** 2 for x in heard), spectrum, any(x[2]['keyed'] for x in heard))
        out.append(row)
    return out


def envelope(noises):
    """dB of the noise frames' power over SMOOTH frames either side, not across a strike or a gap."""
    out = [None] * len(noises)
    k = 0
    while k < len(noises):
        if noises[k] is None:
            k += 1
            continue
        end = k + 1
        while end < len(noises) and noises[end] is not None and not noises[end][2]:
            end += 1
        power = np.array([noises[j][0] for j in range(k, end)])
        for j in range(k, end):
            window = power[max(0, j - k - SMOOTH):j - k + SMOOTH + 1]
            out[j] = 10 * math.log10(window.mean())
        k = end
    return out


def median_filter(values, radius):
    """Each value as the median of its run's values within `radius` (None ends a run)."""
    out = list(values)
    for k, value in enumerate(values):
        if value is None:
            continue
        window = []
        for j in range(k - radius, k + radius + 1):
            if 0 <= j < len(values) and values[j] is not None and all(values[m] is not None
                                                                       for m in range(min(j, k), max(j, k) + 1)):
                window.append(values[j])
        out[k] = sorted(window)[len(window) // 2]
    return out


def choose_family(noises, chosen, margin):
    """The family for an effect's noise: the closest on average (weighted by power), the noise alone
    unless another is closer by `margin` dB."""
    totals = {family: 0.0 for family in FAMILIES}
    weight = 0.0
    for row, options in zip(noises, chosen):
        if row is None:
            continue
        weight += row[0]
        for family in FAMILIES:
            totals[family] += row[0] * options[family][0]
    if not weight:
        return 'noise', {}
    means = {family: totals[family] / weight for family in FAMILIES}
    other = min(('tone', 'tone+noise'), key=lambda family: means[family])
    return (other if means[other] < means['noise'] - margin else 'noise'), means


class Volume:
    """A channel's volume steps with hysteresis."""

    def __init__(self):
        self.step = None

    def __call__(self, level):
        if level is None:
            self.step = None
            return 0
        if self.step is None or abs(level - self.step) > HYSTERESIS:
            self.step = round(level)
        return max(0, min(15, self.step))


def tonal_rows(frames, options):
    """Per frame {square channel index (0, 1, ...): (frequency, dB)} and per frame a click's dB or None,
    the Game Gear's psg() choices for the tonal voices."""
    tones, partials, clicks, same_pitch = options
    channels = max(tones, partials)
    loudest = max((gg_sfx.amplitude(f, v) for f in frames for v in f['voices']), default=0)
    first_pitch = next((v['pitch'] for f in frames for v in f['voices'] if gg_sfx.amplitude(f, v) >= gg_sfx.FLOOR
                        and v['traits'] and not v['traits']['noise']), None)
    pitch_of = (lambda v: first_pitch) if same_pitch and first_pitch else (lambda v: v['pitch'])
    owner, before, click, out, struck_rows = {}, {}, None, [], []
    for f in frames:
        tonal = sorted(((gg_sfx.amplitude(f, v), i, v) for i, v in enumerate(f['voices'])
                        if gg_sfx.amplitude(f, v) >= gg_sfx.FLOOR and not is_noise(v)),
                       key=lambda x: (-x[0], x[1]))
        row = {}
        playing = {i for _, i, _ in tonal}
        for c in list(owner):
            if owner[c] not in playing:
                del owner[c]
        for _, i, _ in tonal:
            if i not in owner.values():
                free = [c for c in range(channels) if c not in owner]
                if free:
                    owner[free[0]] = i
        if partials and tonal:
            a, i, v = tonal[0]
            scale = pitch_of(v) / 4096
            chosen = [(fq * scale, strength) for fq, strength in v['traits'].get('partials', [])
                      if fq * scale <= gg_sfx.PARTIAL_MAX][:partials] or [(v['traits']['f0'] * scale, 1.0)]
            for c, (fq, strength) in enumerate(chosen):
                row[c] = (fq, 20 * math.log10(a * strength / chosen[0][1]))
        elif not partials:
            for c, i in owner.items():
                a, _, v = next(x for x in tonal if x[1] == i)
                row[c] = (v['traits']['f0'] * pitch_of(v) / 4096, 20 * math.log10(a))
        hit = None
        if clicks:
            struck = [a for a, i, v in tonal if a >= gg_sfx.CLICK_FLOOR * loudest
                      and (v['keyed'] or a >= gg_sfx.CLICK_RISE * before.get(i, 0))]
            if struck:
                click = [20 * math.log10(max(struck)), 0]
            before = {i: a for a, i, _ in tonal}
            if click:
                hit = click[0] - 9 * click[1]           # two frames, the second 9 dB (3 steps) lower
                click = [click[0], click[1] + 1] if click[1] < 1 else None
        out.append(row)
        struck_rows.append(hit)
    return out, struck_rows, channels


def design(frames, spectra, options, family=None, margin=2.0, seed=0):
    """AY register states a frame (registers 0-10 of the effect's channels; volumes before the
    effect's offset), the channel mask, the noise family and the families' mean distances."""
    tone_rows, clicks, tone_count = tonal_rows(frames, options)
    if not any(tone_rows):
        tone_count = 0
    noises = noise_frames(frames, spectra)
    chosen = [spectra.best(row[1]) if row is not None else None for row in noises]
    has_noise = any(row is not None for row in noises)
    free = [c for c in (2, 1, 0)][tone_count:]
    means = {}
    if has_noise:
        if family is None:
            family, means = choose_family(noises, chosen, margin)
        if family == 'tone+noise' and len(free) < 2:
            family = 'noise'
        if not free:
            has_noise, family = False, None
    else:
        family = None
    square_channels = [2, 1, 0][:tone_count]
    noise_square = free[0] if has_noise and family in ('tone', 'tone+noise') else None
    noise_channel = (free[1] if family == 'tone+noise' else free[0]) if has_noise and family != 'tone' else None
    click_channel = noise_channel if noise_channel is not None else (free[0] if free else None)
    used = set(square_channels) | {c for c in (noise_square, noise_channel) if c is not None}
    if any(h is not None for h in clicks) and click_channel is not None:
        used.add(click_channel)
    # The noise's choices a frame, smoothed.
    params = [options_row[family][1] if options_row is not None and family else None for options_row in chosen]
    if family == 'noise':
        params = median_filter(params, CHOICE_SMOOTH)
    elif family == 'tone':
        logs = median_filter([math.log2(p) if p is not None else None for p in params], CHOICE_SMOOTH)
        params = [2 ** p if p is not None else None for p in logs]
    elif family == 'tone+noise':
        logs = median_filter([math.log2(p[0]) if p is not None else None for p in params], CHOICE_SMOOTH)
        periods = median_filter([p[1] if p is not None else None for p in params], CHOICE_SMOOTH)
        steps = median_filter([p[2] if p is not None else None for p in params], CHOICE_SMOOTH)
        params = [(2 ** a, b, c) if a is not None else None for a, b, c in zip(logs, periods, steps)]
    level = envelope(noises)
    rng = np.random.default_rng(seed)
    # Levels (dB) per channel a frame, then volume steps from the loudest.
    rows = []
    for k in range(len(frames)):
        regs, db = {}, {}
        noise_on = set()
        for c, (fq, d) in tone_rows[k].items():
            channel = square_channels[c]
            period = ay_model.tone_period(fq)
            regs[2 * channel], regs[2 * channel + 1] = period & 255, period >> 8
            db[channel] = d
        p = params[k]
        if p is not None and level[k] is not None:
            if family == 'noise':
                regs[6] = p
                db[noise_channel] = level[k]
                noise_on.add(noise_channel)
            else:
                fq = (p if family == 'tone' else p[0]) * 2 ** rng.uniform(-WOBBLE, WOBBLE)
                period = ay_model.tone_period(fq)
                regs[2 * noise_square], regs[2 * noise_square + 1] = period & 255, period >> 8
                db[noise_square] = level[k]
                if family == 'tone+noise':
                    regs[6] = p[1]
                    db[noise_channel] = level[k] - 3 * p[2]
                    noise_on.add(noise_channel)
        elif clicks[k] is not None and click_channel is not None and click_channel not in db:
            regs[6] = CLICK_PERIOD
            db[click_channel] = clicks[k]
            noise_on.add(click_channel)
        rows.append((regs, db, noise_on))
    top = max((d for _, db, _ in rows for d in db.values()), default=0.0)
    return Design(rows, used, top), sum(1 << c for c in used), family, means


class Design:
    """An effect's registers a frame with each channel's level (dB) still to be made volume steps."""

    def __init__(self, rows, used, top):
        self.rows, self.used, self.top = rows, used, top

    def states(self, offset=0.0):
        """Register states a frame: volume 15 for the loudest level, 3 dB a step, `offset` steps more
        (a fraction moves where the steps change), each changed when its level moves HYSTERESIS."""
        volumes = {c: Volume() for c in self.used}
        out, state = [], {}
        for regs, db, noise_on in self.rows:
            state = dict(state)
            state.update(regs)
            mixer = 0x3F
            for c in self.used:
                v = volumes[c](15 + (db[c] - self.top) / 3 + offset if c in db else None)
                state[8 + c] = v
                if v:
                    mixer &= ~(8 << c) if c in noise_on else ~(1 << c)
            state[7] = mixer
            out.append(state)
        return out


def swell(states):
    """SWELL_FRAMES states that loop a steady noise (states of its loop as designed): each channel's
    volume a step either way around its mean, its noise and squares a little higher as it rises."""
    if not states:
        return []
    t = np.arange(gg_sfx.SWELL_FRAMES) / gg_sfx.SWELL_FRAMES
    wave = sum(w * np.sin(2 * np.pi * c * t) for c, w in zip(gg_sfx.SWELL_CYCLES, gg_sfx.SWELL_WEIGHTS))
    wave /= np.abs(wave).max()
    template = dict(states[len(states) // 2])
    means = {c: float(np.mean([s.get(8 + c, 0) for s in states])) for c in range(3) if 8 + c in template}
    spreads = {}
    for r in (0, 2, 4, 6):
        if r not in template:
            continue
        values = [s[r] | (s.get(r + 1, 0) << 8 if r < 6 else 0) for s in states if r in s]
        low, middle, high = np.percentile(values, [10, 50, 90])
        spreads[r] = (middle, (high - low) / 2)
    mixers = [s.get(7, 0x3F) for s in states]
    mixer = max(set(mixers), key=mixers.count)
    out = []
    for k in range(gg_sfx.SWELL_FRAMES):
        row = dict(template)
        for c, m in means.items():
            row[8 + c] = int(np.clip(round(m + SWELL_STEPS * wave[k]), 1, 15)) if m >= 0.5 else 0
        for r, (middle, spread) in spreads.items():
            value = int(np.clip(round(middle - wave[k] * spread), 1, 31 if r == 6 else 4095))
            if r == 6:
                row[6] = value
            else:
                row[r], row[r + 1] = value & 255, value >> 8
        row[7] = mixer
        out.append(row)
    return out


def items(states, loop_frame):
    """Stream items of an effect's states; None marks its loop point (pack() records it). The first
    frame and the loop frame write all the effect's registers, the others what changed."""
    registers = sorted({r for s in states for r in s})
    out, group, wait, written = [], bytearray(), 0, {}
    for k, state in enumerate(states):
        if k == loop_frame:
            if group or wait:
                out.append(bytes(group) + split_wait(max(1, wait)))
                group, wait = bytearray(), 0
            out.append(None)
            written = {}
        changed = {r: state[r] for r in registers if r in state and written.get(r) != state[r]}
        if changed:
            if wait:
                out.append(bytes(group) + split_wait(wait))
                group = bytearray()
            for r, v in changed.items():
                group += bytes([PSG | r, v])
            written.update(changed)
            wait = 0
        wait += 1
    out.append(bytes(group) + split_wait(max(1, wait)) + bytes([END if loop_frame is None else LOOP]))
    return out


def split_wait(wait):
    out = bytearray()
    while wait > WAIT_MAX:
        out += bytes([WAIT | WAIT_MAX])
        wait -= WAIT_MAX
    return bytes(out + bytes([WAIT | wait]))


def pack(streams):
    """All effects in one run of banks: (bank, offset) of each start and of its loop (or None)."""
    data, starts = bytearray(), []
    for stream in streams:
        start, loop = divmod(len(data), BANK), None
        for item in stream:
            if item is None:
                loop = divmod(len(data), BANK)
                continue
            if len(data) % BANK + len(item) + 1 > BANK:
                data.append(NEXT_BANK)          # a start or loop recorded here reads on into the next bank
                data += bytes(-len(data) % BANK)
            data += item
        starts.append((start, loop))
    return bytes(data), starts


def music_offset(settings):
    """dB the MSX's songs play below the source's (music_balance, moved by any change of headroom since
    it was measured).

    The balance belongs to one build of the compiler that makes the songs, so it is checked against the
    pin: since 2026-11-29 that is mml2vgm's (the songs come from the ROM's own sequences now), where it
    used to be midi2vgm's. A balance marked `pending` has not been measured against these songs yet and
    only warns, so that a ROM can be built to measure it with (ops scripts/msx_song_levels.py --apply
    balance)."""
    balance = settings['music_balance']
    revision = json.loads(gg_sfx.MUSIC.read_text())['mml2vgm']['revision']
    if balance.get('revision') == 'pending':
        print('warning: data/audio/msx-sfx.json music_balance is not measured against the songs as they '
              'are built now (ops scripts/msx_song_levels.py --apply balance)', file=sys.stderr)
    elif balance.get('revision') != revision:
        raise ValueError(f'data/audio/msx-sfx.json music_balance was measured with mml2vgm {balance.get("revision")}, '
                         f'the pin is {revision}: measure it again (ops scripts/msx_song_levels.py --apply balance)')
    headroom = json.loads(OPLL_OPTIONS.read_text()).get('headroom_steps', 0)
    return balance['offset_db'] - 3 * (headroom - balance['headroom_steps'])


def model_loudness(states):
    """The loudest momentary loudness (LUFS) of states as the AY model plays them in openMSX."""
    if not states:
        return -math.inf
    power = loudness.frame_power(ay_model.render(states), ay_model.RATE, FPS)
    return loudness.momentary_max(power, FPS)


def match_level(states_at, target):
    """Fit a fractional AY volume offset, keeping the nearest audible rendering."""
    def measure(offset):
        states = states_at(offset)
        level = model_loudness(states)
        return abs(target - level), offset, states, level

    # Estimate from the nominal 3 dB steps; quantisation and hysteresis make them nonlinear.
    best = current = measure(0.0)
    for _ in range(OFFSET_PASSES):
        _, offset, _, level = current
        if not (math.isfinite(level) and math.isfinite(target)):
            break
        current = measure(min(0.0, offset + (target - level) / 3))
        if current[0] < best[0]:
            best = current

    # A quiet loop can drop straight to silence. Its infinite error would otherwise
    # leave the initial full-volume rendering as the winner. Search the 15-step range
    # to within 1/16 of a step, using silence as a lower bound, not a stopping point.
    if math.isfinite(target) and best[3] > target + 3:
        low, high = -15.0, best[1]
        for _ in range(8):
            current = measure((low + high) / 2)
            if current[0] < best[0]:
                best = current
            if current[3] < target:
                low = current[1]
            else:
                high = current[1]
    return best[1:]


def pcm_window(sound, trace):
    """Trace matching GG's PCM render: keep its 35 ms of leading silence and its one-shot length."""
    start = max(0, gg_sfx.first_sound(trace) - round(.035 * FPS))
    if start + sound['frames'] > len(trace):
        raise ValueError(f'Short source trace for sound {sound["logical"]}')
    return dict(sound, trace=sound['logicals'], trace_start=start, swell=None)


def build(source, output, tokens, others=(), jobs=1):
    """The route's effects as AY streams (others: the tokens of the ways that leave it, their effects too):
    gg_sfx.build() gives their traces and windows; write sfx.bin
    and sfx.json; returns the report (gg_sfx's rows, with each effect's MSX design and place)."""
    settings = json.loads(SETTINGS.read_text())
    voices = json.loads(gg_sfx.VOICES.read_text())['sounds'] if gg_sfx.VOICES.exists() else {}
    gg = gg_sfx.build(source, output / 'gg', tokens, jobs=jobs, others=others)
    keys = {tuple(row['trace']): row['trace_start'] + row['frames'] for row in gg['sounds'] if 'trace' in row}
    keys.update({tuple(row['logicals']): row['frames'] for row in gg['sounds'] if 'pcm_samples' in row})
    found = gg_sfx.traces(source, list(keys), jobs=jobs, lengths=keys)
    spectra = Spectra(gg_sfx.trace_samples(source, keys))
    offset_db = music_offset(settings)
    streams, rows = [], []
    for index, sound in enumerate(gg['sounds']):
        if 'pcm_samples' in sound:
            sound = pcm_window(sound, found[tuple(sound['logicals'])])
        name = gg_sfx.name(sound['logicals']) + (f':{sound["switch"]}' if sound.get('switch') is not None else '')
        own = dict(voices.get(gg_sfx.name(sound['logicals']), {}))
        own = {k: v for k, v in own.items() if k in ('tones', 'partials', 'clicks', 'same_pitch')}
        own.update(settings.get('sounds', {}).get(name, {}))
        options = (own.get('tones', 1), own.get('partials', 0), own.get('clicks', False), own.get('same_pitch', False))
        trace = found[tuple(sound['trace'])]
        start = sound['trace_start']
        if sound['swell']:
            body = trace[start:]                    # the start as traced, then the swell
        else:
            body = trace[start:start + sound['frames']]
        plan, mask, family, means = design(body, spectra, options, own.get('family'),
                                           settings.get('margin_db', 2.0), seed=index)
        if 'pcm_samples' in sound and not mask:
            raise ValueError(f'No AY channel for sound {name}')
        loop_frame = sound['loop']

        def states_at(offset):
            states = plan.states(offset)
            return states[:loop_frame] + swell(states[loop_frame:]) if sound['swell'] else states
        source_level = loudness.momentary_max([f['power'] for f in body], FPS)
        target = source_level + offset_db + own.get('gain_db', 0.0)
        offset, states, level = match_level(states_at, target)
        streams.append(items(states, loop_frame))
        rows.append(dict(sound, msx_channels=mask, msx_family=family,
                         msx_distances={k: round(v, 2) for k, v in means.items()},
                         msx_offset_steps=round(offset, 2), source_loudness=round(source_level, 2),
                         msx_target=round(target, 2), msx_loudness=round(level, 2)))
    packed, starts = pack(streams)
    rom = (source / 'original.smc').read_bytes()
    for row, (start, loop) in zip(rows, starts):
        row.update(msx_bank=start[0], msx_offset=start[1], msx_loop=loop, tempo=tempo(source, rom, row['logical']))
    (output / 'sfx.bin').write_bytes(packed)
    report = dict(gg, sounds=rows, bytes=len(packed), format='kamaitachi-msx-sfx', version=2, settings=settings,
                  music_offset_db=offset_db)
    (output / 'sfx.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def tempo(source, rom, logical):
    """The tempo byte of a logical sound's sequence record ($01:BBCB, the decoder's decode_seq): its
    fades' steps come 0.8 x tempo a second."""
    tools = source / 'tools'
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    import decode_seq
    sequence, _ = render_route_sfx.sound_descriptor(rom, logical)
    return decode_seq.read_record(rom, sequence)[0][0]


def commands(tokens, report):
    """gg_sfx.commands(): ('sound', k), ('sound_stop', k), ('sound_switch', loop, ending, period, point, first),
    ('sound_wait', k, frames), ('pause', frames) or None, one per 'audio' token; a start that fades in
    ($1043 rate) as ('sound_fade_in', k, frames) and a stop that fades out ($1044 rate) as
    ('sound_fade_out', k, frames), as long as the source's fade (from volume 0 to full or back:
    gg_music.fade_frames of the rate and the effect's tempo). The Game Gear starts and stops them at once:
    an effect that fades in sounded up to 2 s early (2026-11-25)."""
    out = gg_sfx.commands(tokens, report)
    audio = [token for token in tokens if token[0] == 'audio']
    for n, (token, command) in enumerate(zip(audio, out)):
        if not command or len(token[2]) < 2 or not 1 <= token[2][0] <= 127:
            continue
        k = command[1]
        if token[1] == 0x1043 and command[0] == 'sound':
            out[n] = ('sound_fade_in', k, gg_music.fade_frames(token[2][0], report['sounds'][k]['tempo']))
        elif token[1] == 0x1044 and command[0] == 'sound_stop':
            out[n] = ('sound_fade_out', k, gg_music.fade_frames(token[2][0], report['sounds'][k]['tempo']))
    return out


def defines(report):
    """layout.h: per effect its bank (from SFX_BANK), address, loop bank + 1 (0: none), loop address and
    channel mask (bit 7: loop over ambience on layer 2); menu sounds (gg_sfx.MENU_DEFINES)."""
    rows = []
    for s in report['sounds']:
        loop = s['msx_loop']
        channels = s['msx_channels'] | (0x80 if s.get('layer') else 0)
        rows.append(f'{{{s["msx_bank"]},{0x8000 + s["msx_offset"]},{loop[0] + 1 if loop else 0},'
                    f'{0x8000 + loop[1] if loop else 0},{channels}}}')
    menus = {gg_sfx.MENU_DEFINES[s['menu']]: k for k, s in enumerate(report['sounds']) if s.get('menu')}
    return dict(SFX_SOUNDS='{' + ','.join(rows) + '}', SFX_COUNT=len(rows), **menus)
