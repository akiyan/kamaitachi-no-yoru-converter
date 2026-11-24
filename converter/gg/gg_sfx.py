#!/usr/bin/env python3
"""Game Gear sound effects: the ROM's effects, played by the source's sound driver, as PSG streams.

The decoder's SPC700/S-DSP model runs the ROM's driver as for the Mega Drive
(render_route_sfx.py). Every Game Gear frame (59.92 Hz) trace() notes, for each
DSP voice, its mean output level, sample (SRCN), pitch, noise flag and volumes.
Each sample is decoded from the APU RAM and classified (sample_traits): tonal,
with the fundamental its waveform repeats at, or noise, with its brightness.

psg() turns the trace into PSG registers frame by frame: the loudest tonal
voice on square 2 at its pitch (squares 1 and 0 too for the effects that play
chords, data/audio/gg-sfx.json), the noise voices on the noise channel at their
summed level (white noise at the rate nearest the loudest one's brightness; in
an effect without tonal voices, at square 2's period, which follows the voice's
pitch sweeps, square 2 itself silent). Looping effects that the source starts
together are traced together and play as one effect (plays()). The level sets the attenuation, 2 dB a step from the loudest
frame of all effects. Echo, pitch modulation and the envelopes' shapes within a
frame are not reproduced.

Selected one-shots (pcm in data/audio/gg-sfx.json) instead use S-DSP output
resampled to PCM_RATE and packed as PSG volume writes (pcm.s).

The streams use gg_music's format; a looping effect goes back to its loop
start (the Mega Drive's loop windows, data/audio/early-solution-sfx.json; for the
songs the source starts as effects, the turn measured on its driver, `loop_frames`
in data/audio/gg-sfx.json, traced as long as that). A
steady noise (the winds: noise only, never silent, its level within a few steps)
keeps its start from the trace and then loops as a slow swell around its level
(swell()), which joins without a jump; a window of the trace joined with one.
"""
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common')]
import loudness  # noqa: E402
import render_route_sfx  # noqa: E402
import gg_music  # noqa: E402

SOUNDS = ROOT / 'data/audio/early-solution-sfx.json'
MUSIC = ROOT / 'data/audio/early-solution-music.json'
VOICES = ROOT / 'data/audio/gg-sfx.json'
DSP_RATE = render_route_sfx.DSP_RATE
FRAME = DSP_RATE / gg_music.FPS         # DSP samples a Game Gear frame (534.7)
OUTPUT_RATE = render_route_sfx.OUTPUT_RATE
PSG_CLOCK = 3579545
PCM_RATE = round(PSG_CLOCK / 447)        # the sample loop in pcm.s (before any VBlank IRQ)
PCM_MASK = 0x80                         # effect table tag, not a channel mask
LAYERED = 0x40                          # effect table tag: a loop sound.c plays on layer 2, over layer 1's
MAX_SECONDS = 12.0
TRACE_VERSION = 2                       # change when trace() records something else
FLOOR = 24.0                            # voice level (mean |output|) below which a voice is silent
MAX_LAG = 800                           # longest period of a tone at 32 kHz (40 Hz)
PEAK_MERGE = 100                        # Hz: spectral peaks closer than this are one partial
LOOP_SECONDS = 3.5                      # of a looping effect without a window in the map
PARTIAL_MAX = 4000                      # Hz: highest partial played on a square (higher ones are shrill)
CLICK_RISE = 1.4                        # a voice this much louder than the frame before is struck again
CLICK_FLOOR = 0.25                      # of the effect's loudest voice: quieter rises make no click
NOISE_RATES = [PSG_CLOCK / 512, PSG_CLOCK / 1024, PSG_CLOCK / 2048]    # noise shift rates 0-2
# A steady noise's loop (2026-11-23, the user's request: the winds broke off where their windows looped):
# the level rises and falls slowly around its mean, by SWELL_STEPS either way, in two waves of
# SWELL_CYCLES turns in SWELL_FRAMES (4.8 and 3.2 s), the noise a little higher as it swells (over the
# trace's spread of its period). Steady: noise only, never silent, the attenuation's 10th to 90th
# percentile within SWELL_SPREAD steps (after the start, as the trace plays on for 12 seconds).
SWELL_FRAMES, SWELL_CYCLES, SWELL_WEIGHTS = 575, (2, 3), (.6, .4)
SWELL_STEPS = 1.5
SWELL_SPREAD = 3
SWELL_PITCH = 2 ** (1 / 24)
# The source's menu sounds (data/audio/early-solution-sfx.json "menu"): their layout.h names.
MENU_DEFINES = {'bookmark_switch': 'SFX_MENU_SWITCH', 'bookmark_decide': 'SFX_MENU_DECIDE'}
# A looping effect that a control ($1047) switches to an ending of its own (the map's controls with loop
# false and the cycles the Mega Drive renders them after, as 144's 9: the engine goes round to the back
# and stops): the ending is traced from the control and plays in the loop's place, and a wait ($1046)
# on the sound lasts to its end (at least the map's marker_min_frames).
SWITCH = 'switch'               # in a trace's key: (logical, SWITCH, control, delay cycles, deferred cycles)             # the noise's period moves in quarter tones (finer costs bytes, unheard)
# S-DSP noise clock (FLG bits 0-4): samples per step (sdsp.RATES).
DSP_NOISE_STEP = (0, 2048, 1536, 1280, 1024, 768, 640, 512, 384, 320, 256, 192, 160, 128, 96, 80,
                  64, 48, 40, 32, 24, 20, 16, 12, 10, 8, 6, 5, 4, 3, 2, 1)


def decode_brr(ram, start):
    """The BRR sample at `start` in the APU RAM: samples and the index its loop restarts at (None: no loop)."""
    out, p1, p2, at = [], 0, 0, start
    loop_at = None
    for _ in range(4096):
        header = ram[at]
        shift, filt = header >> 4, header >> 2 & 3
        for k in range(16):
            byte = ram[(at + 1 + k // 2) & 0xFFFF]
            s = (byte >> 4 if k % 2 == 0 else byte & 15)
            s = s - 16 if s & 8 else s
            s = (s << shift) >> 1 if shift <= 12 else (-2048 if s < 0 else 0)
            if filt == 1:
                s += p1 + (-p1 >> 4)
            elif filt == 2:
                s += 2 * p1 + (-3 * p1 >> 5) - p2 + (p2 >> 4)
            elif filt == 3:
                s += 2 * p1 + (-13 * p1 >> 6) - p2 + (3 * p2 >> 4)
            s = max(-32768, min(32767, s))
            s = ((s << 1) & 0xFFFF) - 0x10000 if (s << 1) & 0x8000 else (s << 1) & 0xFFFF
            p2, p1 = p1, s >> 1
            out.append(s)
        if header & 1:
            return np.array(out, dtype=np.float64), header & 2
        at = (at + 9) & 0xFFFF
    return np.array(out, dtype=np.float64), False


def sample_of(ram, directory, srcn):
    """The decoded sample `srcn` (int16 list) and the index its loop restarts at (None: no loop)."""
    entry = (directory << 8) + srcn * 4
    start = ram[entry] | ram[entry + 1] << 8
    loop = ram[entry + 2] | ram[entry + 3] << 8
    data, loops = decode_brr(ram, start)
    at = (loop - start) // 9 * 16 if loops and start <= loop < start + len(data) // 16 * 9 else None
    return [int(v) for v in data], at


def sample_traits(data, loop):
    """Whether a sample is noise, its fundamental at 32 kHz (Hz, tonal ones), brightness (Hz) and flatness."""
    data = np.asarray(data, dtype=np.float64)
    body = data[loop:] if loop is not None and len(data) - loop >= 64 else data
    body = body - body.mean()
    if not np.any(body):
        return dict(noise=True, f0=None, brightness=4000.0, flatness=1.0)
    tiled = np.tile(body, 4096 // len(body) + 1)[:4096] if loop is not None else body[:4096]
    spectrum = np.abs(np.fft.rfft(tiled * np.hanning(len(tiled)))) ** 2 + 1e-9
    freqs = np.fft.rfftfreq(len(tiled), 1 / 32000)
    flatness = float(np.exp(np.mean(np.log(spectrum))) / np.mean(spectrum))
    brightness = float((spectrum * freqs).sum() / spectrum.sum())
    # The fundamental: the highest autocorrelation after it first falls below 0, from 40 Hz to 4 kHz.
    # A looped noise sample repeats at its loop length too (the wind's 1,777 samples, 18 Hz): that is
    # not a tone, and as one it became a steady hum once moved up by octaves.
    corr = np.correlate(tiled, tiled, 'full')[len(tiled) - 1:]
    corr = corr / corr[0]
    below = np.flatnonzero(corr[:MAX_LAG + 1] < 0)
    lag, periodic = None, False
    if len(below):
        low, high = max(8, int(below[0])), min(len(corr), MAX_LAG + 1)
        if high > low + 1:
            lag = low + int(np.argmax(corr[low:high]))
            periodic = corr[lag] > 0.5
            # A multiple of the period can score a little higher: take the first peak almost as high.
            for candidate in range(low + 1, lag):
                if corr[candidate] > 0.9 * corr[lag] and corr[candidate] >= corr[candidate - 1] \
                        and corr[candidate] >= corr[candidate + 1]:
                    lag = candidate
                    break
    # The strongest spectral peaks (Hz at 32 kHz, strength against the strongest), peaks closer than
    # PEAK_MERGE kept once: a bell's partials.
    peaks = [k for k in range(2, len(spectrum) - 1) if spectrum[k] > spectrum[k - 1] and spectrum[k] >= spectrum[k + 1]]
    partials = []
    for k in sorted(peaks, key=lambda k: -spectrum[k]):
        if all(abs(freqs[k] - f) > PEAK_MERGE for f, _ in partials):
            partials.append((float(freqs[k]), float(np.sqrt(spectrum[k]))))
        if len(partials) == 8:
            break
    strongest = partials[0][1] if partials else 1.0
    return dict(noise=not periodic or flatness > 0.3, f0=32000 / lag if periodic else None, brightness=brightness,
                flatness=flatness, partials=[(f, a / strongest) for f, a in partials])


def trace(tools, rom, logicals, frames, switch=None):
    """Per Game Gear frame from the start commands of `logicals` (one sound, or the sounds the source
    starts together): {'frames': [{'voices': [8 x dict or None], ..., 'power': its K-weighted power}],
    'samples': {key: decoded sample}}.
    switch: (control, delay_cycles, deferred_cycles): from the moment the control ($1047) goes to the
    one sound that many SPC cycles after its start, as the Mega Drive's render_control."""
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from spc_host import Host
    import sdsp
    host = Host(rom)
    host.boot()
    dsp = host.dsp
    level = [0] * 8
    original = dsp.sample

    def sample():
        original()
        for i, v in enumerate(dsp.voices):
            level[i] += abs(v.output)
    dsp.sample = sample
    keyed = [0]
    write = dsp.write

    def watched(address, value):
        if address == 0x4C:
            keyed[0] |= value
        write(address, value)
    dsp.write = watched
    if switch is None:
        for logical in logicals:
            host.play(*render_route_sfx.sound_descriptor(rom, logical))
    else:
        control, delay, deferred = switch
        sequence, initial = render_route_sfx.sound_descriptor(rom, logicals[0])
        host.play(sequence, initial, deferred)
        host.spc.run(max(0, host.started + delay - host.spc.cycles))
        host.control(sequence, control)
    out, samples, peak, audio = [], {}, [], []
    for f in range(frames):
        count = round((f + 1) * FRAME) - round(f * FRAME)
        level[:] = [0] * 8
        keyed[0] = 0
        stereo = host.render(count)
        audio += stereo
        peak.append(max((abs(v) for v in stereo), default=0))
        regs = dsp.regs
        voices = []
        for i in range(8):
            base = i << 4
            srcn = regs[base + 4]
            noise = bool(regs[0x3D] >> i & 1)
            entry = (regs[0x5D] << 8) + srcn * 4
            key = f'{regs[0x5D]:02x}{srcn:02x}' + bytes(dsp.ram[entry:entry + 4]).hex()
            if level[i] < count and not keyed[0] >> i & 1:
                voices.append(None)         # silent
                continue
            if not noise and key not in samples:
                samples[key] = sample_of(dsp.ram, regs[0x5D], srcn)
            voices.append(dict(level=level[i] / count, srcn=srcn, pitch=regs[base + 2] | (regs[base + 3] & 0x3F) << 8,
                               noise=noise, volume=(abs(sdsp.s8(regs[base])) + abs(sdsp.s8(regs[base + 1]))) / 256,
                               echo=bool(regs[0x4D] >> i & 1), keyed=bool(keyed[0] >> i & 1),
                               sample=None if noise else key))
        out.append(dict(voices=voices, noise_clock=regs[0x6C] & 0x1F,
                        master=(abs(sdsp.s8(regs[0x0C])) + abs(sdsp.s8(regs[0x1C]))) / 256,
                        echo=(abs(sdsp.s8(regs[0x2C])) + abs(sdsp.s8(regs[0x3C]))) / 256, peak=peak[-1]))
    # Each frame's K-weighted power (BS.1770, the two channels summed, full scale 1): its loudness.
    weighted = loudness.k_weighted(np.asarray(audio, dtype=np.float64).reshape(-1, 2) / 32768, DSP_RATE)
    power = (weighted * weighted).sum(axis=1)
    bounds = [round(f * FRAME) for f in range(frames + 1)]
    for f, frame in enumerate(out):
        frame['power'] = float(power[bounds[f]:bounds[f + 1]].mean()) if bounds[f + 1] > bounds[f] else 0.0
    return dict(frames=out, samples=samples)


def with_traits(found):
    """A trace (trace()) with every voice's sample traits in place of the sample key."""
    traits = {key: sample_traits(*sample) for key, sample in found['samples'].items()}
    for frame in found['frames']:
        for voice in frame['voices']:
            if voice is not None:
                voice['traits'] = traits.get(voice.get('sample'))
    return found['frames']


def amplitude(frame, voice):
    """The voice's share of the output: its level through its volume, the master volume and the echo."""
    if voice is None:
        return 0.0
    return voice['level'] * voice['volume'] * (frame['master'] + (frame['echo'] if voice['echo'] else 0))


def first_sound(frames):
    """The first frame with output (the Mega Drive's render trims silence before it, keeping 35 ms)."""
    return next((k for k, f in enumerate(frames) if f['peak'] > 96), 0)


def period(frequency):
    """A square's period for `frequency`, moved by octaves into the PSG's range."""
    n = PSG_CLOCK / (32 * frequency)
    while n > 1023:
        n /= 2
    while n < 8:
        n *= 2
    return max(1, min(1023, round(n)))


def attenuation(level, reference):
    if level <= 0:
        return 15
    return max(0, min(15, round(20 * math.log10(reference / level) / 2)))


def psg(frames, reference, tones=1, partials=0, clicks=False, same_pitch=False):
    """PSG register changes a frame ({register: value}, as gg_music.frames()) for a trace.

    partials > 0: the loudest tonal voice plays its strongest partials (up to PARTIAL_MAX) on that many
    squares, at their strengths, instead of its fundamental on one (a bell's metallic sound).
    clicks: a struck tonal voice (keyed, or CLICK_RISE louder than the frame before) also gives a
    short burst of white noise (a clapper's hit), when no noise voice sounds.
    same_pitch: every tonal voice plays at the pitch of the first one (strikes at falling pitches
    sound like an electronic chime on squares)."""
    tonal_voices = {i for f in frames for i, v in enumerate(f['voices'])
                    if amplitude(f, v) >= FLOOR and v['traits'] and not v['traits']['noise']}  # noqa: F841
    noise_follows = not tonal_voices        # the noise may take square 2's period
    channels = [2, 1, 0][:max(tones, partials)]
    loudest = max((amplitude(f, v) for f in frames for v in f['voices']), default=0)
    first_pitch = next((v['pitch'] for f in frames for v in f['voices'] if amplitude(f, v) >= FLOOR
                        and v['traits'] and not v['traits']['noise']), None)
    pitch_of = (lambda v: first_pitch) if same_pitch and first_pitch else (lambda v: v['pitch'])
    owner = {}                              # square -> voice
    state, out, before, click = {}, [], {}, None
    for f in frames:
        voices = [(amplitude(f, v), i, v) for i, v in enumerate(f['voices'])]
        loud = [x for x in voices if x[0] >= FLOOR]
        tonal = sorted((x for x in loud if x[2]['traits'] and not x[2]['traits']['noise']), reverse=True)
        noisy = sorted((x for x in loud if x[2]['noise'] or (x[2]['traits'] and x[2]['traits']['noise'])),
                       reverse=True)
        regs = {}
        # Keep a square on its voice while that voice sounds; give free squares to the loudest others.
        playing = {i for _, i, _ in tonal}
        for c in list(owner):
            if owner[c] not in playing:
                del owner[c]
        for _, i, _ in tonal:
            if i not in owner.values():
                free = [c for c in channels if c not in owner]
                if free:
                    owner[free[0]] = i
        if partials and tonal:
            a, i, v = tonal[0]
            scale = pitch_of(v) / 4096
            chosen = [(fq * scale, strength) for fq, strength in v['traits'].get('partials', [])
                      if fq * scale <= PARTIAL_MAX][:partials] or [(v['traits']['f0'] * scale, 1.0)]
            top = chosen[0][1]
            for c, (fq, strength) in zip(channels, chosen):
                regs[2 * c] = period(fq)
                regs[2 * c + 1] = attenuation(a * strength / top, reference)
            for c in channels[len(chosen):]:
                regs[2 * c + 1] = 15
        elif partials:
            for c in channels:
                if not (noise_follows and c == 2):
                    regs[2 * c + 1] = 15
        for c in ([] if partials else channels):
            if c in owner:
                a, i, v = next(x for x in tonal if x[1] == owner[c])
                regs[2 * c] = period(v['traits']['f0'] * pitch_of(v) / 4096)
                regs[2 * c + 1] = attenuation(a, reference)
            elif not (noise_follows and c == 2):
                regs[2 * c + 1] = 15
        if clicks:
            struck = [a for a, i, v in tonal if a >= CLICK_FLOOR * loudest
                      and (v['keyed'] or a >= CLICK_RISE * before.get(i, 0))]
            if struck:
                click = [attenuation(max(struck), reference), 0]
            before = {i: a for a, i, _ in tonal}
        if noisy:
            a, i, v = noisy[0]
            if v['noise']:
                step = DSP_NOISE_STEP[f['noise_clock']] or 1
                rate = DSP_RATE / step
            else:
                rate = 2 * v['traits']['brightness'] * v['pitch'] / 4096
            if noise_follows:
                regs[4] = max(1, min(1023, round(PSG_CLOCK / (32 * rate))))
                regs[5] = 15
                regs[6] = 0b111
            else:
                regs[6] = 0b100 | min(range(3), key=lambda r: abs(math.log(NOISE_RATES[r] / rate)))
            # The noise channel carries every noise voice: their levels add up (as powers).
            regs[7] = attenuation(math.sqrt(sum(x[0] ** 2 for x in noisy)), reference)
        elif click:
            # The clapper's hit: white noise at the highest rate for two frames, falling 8 dB.
            regs[6] = 0b100
            regs[7] = min(15, click[0] + 4 * click[1])
            click = [click[0], click[1] + 1] if click[1] < 1 else None
        else:
            regs[7] = 15
            if noise_follows:
                regs[5] = 15
        changed = {}
        for register, value in sorted(regs.items()):
            # The noise register restarts the noise: write it only when it changes or a voice is keyed.
            keyed = register == 6 and ((noisy and noisy[0][2]['keyed']) or (regs.get(7, 15) < 15 and not noisy
                                                                              and state.get(7, 15) == 15))
            if state.get(register) != value or keyed:
                changed[register] = state[register] = value
        out.append(changed)
    return out


def states(changes, state=None):
    """The registers' values at every frame of psg()'s changes."""
    state, out = dict(state or {}), []
    for changed in changes:
        state.update(changed)
        out.append(dict(state))
    return out


def steady_start(rows):
    """The first frame of a noise's level within a step of its median after the first second (its start
    rises to it)."""
    later = [r.get(7, 15) for r in rows[round(gg_music.FPS):]]
    if not later:
        return 0
    middle = float(np.median(later))
    return next((k for k, r in enumerate(rows) if r.get(7, 15) <= middle + 1), 0)


def swell(rows, before):
    """A loop of SWELL_FRAMES changes for a steady noise (rows: its registers a frame from its loop
    start, states()), or None when it is not one. Its first frame writes what differs from `before` (the
    registers the start leaves) or from its last frame, so that each turn joins the next."""
    if not rows or any(set(r) - {4, 5, 6, 7} for r in rows) or any(r.get(5, 15) != 15 for r in rows):
        return None
    if len({r.get(6) for r in rows}) != 1:
        return None
    levels = np.array([r.get(7, 15) for r in rows])
    low, high = np.percentile(levels, [10, 90])
    if levels.max() >= 15 or high - low > SWELL_SPREAD:
        return None
    t = np.arange(SWELL_FRAMES) / SWELL_FRAMES
    wave = sum(w * np.sin(2 * np.pi * c * t) for c, w in zip(SWELL_CYCLES, SWELL_WEIGHTS))
    wave /= np.abs(wave).max()
    level = np.clip(np.round(levels.mean() - SWELL_STEPS * wave), 0, 14).astype(int)
    periods = [r[4] for r in rows if 4 in r]
    if periods:
        low, middle, high = np.percentile(periods, [10, 50, 90])
        moved = (middle - wave * (high - low) / 2) / middle
        quarters = np.round(np.log(moved) / np.log(SWELL_PITCH))
        period = np.clip(np.round(middle * SWELL_PITCH ** quarters), 1, 1023).astype(int)
    out = []
    for k in range(SWELL_FRAMES):
        row = {r: v for r, v in rows[0].items() if r in (5, 6)}
        row[7] = int(level[k])
        if periods:
            row[4] = int(period[k])
        out.append(row)
    changes = [{r: v for r, v in out[0].items() if before.get(r) != v or out[-1].get(r) != v}]
    changes += [{r: v for r, v in row.items() if prior.get(r) != v} for prior, row in zip(out, out[1:])]
    return changes


def channels_of(stream):
    """The channel mask a stream writes (bit n: channel n)."""
    mask = 0
    for changed in stream:
        for register in changed:
            mask |= 1 << (register >> 1)
    return mask


def _trace_job(arguments):
    tools, rom_path, key, frames = arguments
    rom = Path(rom_path).read_bytes()
    if SWITCH in key:                   # (logical, SWITCH, control, delay cycles, deferred cycles)
        return key, trace(Path(tools), rom, key[:1], frames, key[2:])
    return key, trace(Path(tools), rom, key, frames)


def name(key):
    """'197+74' for the sounds of a key (a tuple of logical IDs)."""
    return '+'.join(map(str, key))


def plays(tokens):
    """{index of a start token ($1041 / $1043) of an effect: the key it starts}. Looping effects the
    source starts together (only sound commands between them) make one key, given at the first start
    and None at the others: one effect with the voices of both, as the runtime plays one looping
    effect at a time. A sound that the music table maps (`bgm` of data/audio/early-solution-music.json: the
    songs the source starts as effects, such as 20, レクイエム) plays as that song (gg_music) and is no
    effect here."""
    config = {s['logical_id']: s for s in json.loads(SOUNDS.read_text())['sounds']}
    songs = {int(k) for k in json.loads(MUSIC.read_text())['bgm']}
    out, group, run, group_run = {}, [], 0, -1
    for k, token in enumerate(tokens):
        if token[0] != 'audio':
            run += 1                    # anything else ends a run of sound commands
            continue
        logical = token[2][-1] if token[2] else None
        if token[1] in (0x1042, 0x1044) and logical in group:
            group = []                  # stopped: what starts next does not join it
            continue
        if token[1] not in (0x1041, 0x1043) or logical not in config or config[logical].get('silent') \
                or logical in songs:
            continue                    # (silent: the ROM's sequence outputs nothing)
        if not config[logical]['loop']:
            out[k] = [logical]
        elif group and group_run == run and logical not in group:
            group.append(logical)
            out[k] = None
        else:
            group, group_run = [logical], run
            out[k] = group
    return {k: tuple(v) if v is not None else None for k, v in out.items()}


def route_effects(tokens):
    """The keys of the effects the route starts (plays()), in order."""
    found = []
    for key in plays(tokens).values():
        if key is not None and key not in found:
            found.append(key)
    return found


def traces(source, keys, jobs=None, lengths=None):
    """The traces of `keys`, cached in source/out/audio/gg-sfx-traces.json: MAX_SECONDS, or for a key in
    `lengths` that many frames when longer."""
    tools = source / 'tools'
    digest = hashlib.sha256(f'{TRACE_VERSION}:{MAX_SECONDS}:{FLOOR}'.encode()
                            + render_route_sfx.renderer_digest(tools).encode()
                            + Path(loudness.__file__).read_bytes()).hexdigest()
    cache_path = source / 'out/audio/gg-sfx-traces.json'
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    if cache.get('digest') != digest:
        cache = dict(digest=digest, traces={})
    frames = {key: max(round(MAX_SECONDS * gg_music.FPS), (lengths or {}).get(key, 0)) for key in keys}
    pending = [(str(tools), str(source / 'original.smc'), key, frames[key]) for key in keys
               if len(cache['traces'].get(name(key), {}).get('frames', ())) < frames[key]]
    if pending:
        print(f'Trace {len(pending)} source sound effects for the Game Gear', flush=True)
        with ProcessPoolExecutor(jobs or os.cpu_count()) as executor:
            for key, result in executor.map(_trace_job, pending):
                cache['traces'][name(key)] = result
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache) + '\n')
    return {key: with_traits(cache['traces'][name(key)])[:frames[key]] for key in keys}


def trace_samples(source, keys):
    """The decoded samples (data, loop index or None) of the traces of `keys` (traces() first), by the
    key that the trace's voices name."""
    cache = json.loads((source / 'out/audio/gg-sfx-traces.json').read_text())['traces']
    return {sample: (data, loop) for key in keys for sample, (data, loop) in cache[name(key)]['samples'].items()}


def loop_window(sound):
    """(start, end) of a looping effect's window in samples at OUTPUT_RATE: the map's, else the first
    loop_seconds (3.5), as the Mega Drive's build_route_sfx does."""
    window = sound.get('loop_window')
    if window:
        return window['start_frame'], window['end_frame']
    return 0, round(sound.get('loop_seconds', LOOP_SECONDS) * OUTPUT_RATE)


def encode_pcm(samples):
    """Map mono 16-bit PCM to square 0's logarithmic volume ladder."""
    signal = samples.astype(float)
    peak = np.max(np.abs(signal), initial=0)
    if peak == 0:
        raise ValueError('Silent PSG PCM effect')
    levels = 10.0 ** (-np.arange(16) / 10)
    levels[-1] = 0
    # Centre on a hardware level so the quiet parts do not alternate between steps.
    bias = levels[3]
    fade = min(len(signal) // 2, round(.025 * PCM_RATE))
    envelope = np.ones(len(signal))
    if fade:
        envelope[:fade] = np.linspace(0, 1, fade)
        envelope[-fade:] = envelope[:fade][::-1]
    target = (bias + signal * (.46 / peak)) * envelope
    boundaries = (levels[:-1] + levels[1:]) / 2
    attenuation = 15 - np.searchsorted(boundaries[::-1], target)
    return (0x90 | attenuation.astype(np.uint8)).tobytes()


def render_pcm(source, logical):
    rom = (source / 'original.smc').read_bytes()
    sequence, control = render_route_sfx.sound_descriptor(rom, logical)
    samples = render_route_sfx.render_sound(source / 'tools', rom, sequence, control)
    raw = subprocess.run(
        ['ffmpeg', '-v', 'error', '-f', 's16le', '-ar', str(OUTPUT_RATE), '-ac', '2', '-i', '-',
         '-ar', str(PCM_RATE), '-ac', '1', '-f', 's16le', '-'],
        input=samples.astype('<i2', copy=False).tobytes(), capture_output=True, check=True).stdout
    return encode_pcm(np.frombuffer(raw, dtype='<i2'))


def append_pcm(data, pcm):
    """Keep each sample in one slot-2 bank during cycle-timed playback."""
    if not 0 < len(pcm) <= gg_music.BANK:
        raise ValueError(f'PSG PCM effect must fit in one bank ({len(pcm)} bytes)')
    if len(data) % gg_music.BANK + len(pcm) > gg_music.BANK:
        data += bytes(-len(data) % gg_music.BANK)
    bank, offset = divmod(len(data), gg_music.BANK)
    data += pcm
    return bank, offset


def build(source, output, tokens, jobs=None, others=()):
    """Trace the effects of the route and of the other ways' tokens (route_text.ways), then the menu
    sounds (the map's "menu": one-shots the runtime starts itself, MENU_DEFINES), write sfx.bin (gg_music's
    stream format) and sfx.json. The route's come first and alone set the reference of the levels, so that other ways
    leave the route's effects as they are; of the route's, those omitted or marked "reference": false
    (data/audio/gg-sfx.json) do not set it either."""
    sounds = {s['logical_id']: s for s in json.loads(SOUNDS.read_text())['sounds']}
    voices = json.loads(VOICES.read_text())['sounds'] if VOICES.exists() else {}
    keys = route_effects(tokens)
    played = []
    for key in keys:
        settings = voices.get(name(key), {})
        if not settings.get('omit') and settings.get('reference', True):
            played.append(key)
    for more in others:
        keys += [key for key in route_effects(more) if key not in keys]
    keys += [(logical,) for logical, s in sorted(sounds.items()) if s.get('menu') and (logical,) not in keys]
    lengths = {key: voices[name(key)]['loop_frames'][1] for key in keys
               if 'loop_frames' in voices.get(name(key), {})}
    switching = [(key, (key[0], SWITCH, int(control), rule['render_delay_cycles'],
                        rule.get('render_deferred_cycles', 0)), rule)
                 for key in keys if len(key) == 1 and sounds[key[0]]['loop']
                 and not voices.get(name(key), {}).get('omit')
                 for control, rule in sorted(sounds[key[0]].get('controls', {}).items())
                 if rule.get('loop') is False and not rule.get('stop') and 'render_delay_cycles' in rule]
    pcm_keys = {key for key in keys if voices.get(name(key), {}).get('pcm')}
    found = traces(source, [key for key in keys if key not in pcm_keys]
                   + [switch for _, switch, _ in switching], jobs, lengths)
    # (Over the first MAX_SECONDS of each, as before the songs' longer traces.)
    head = round(MAX_SECONDS * gg_music.FPS)
    levels = [amplitude(f, v) for key in played if key not in pcm_keys
              for f in found[key][:head] for v in f['voices'] if amplitude(f, v) >= FLOOR]
    reference = float(np.percentile(levels, 99.5)) if levels else FLOOR
    streams, report, omitted, pcm = [], [], {}, []
    for key in keys:
        if key in pcm_keys:
            if len(key) != 1 or sounds[key[0]]['loop']:
                raise ValueError(f'PSG PCM requires a one-shot effect: {key}')
            samples = render_pcm(source, key[0])
            pcm.append((len(report), samples))
            report.append(dict(logical=key[0], logicals=list(key), frames=math.ceil(len(samples) * gg_music.FPS / PCM_RATE),
                               loop=None, start_frame=0, channels=1, stops=[], markers=None,
                               marker_min_frames=None, pcm_samples=len(samples)))
            continue
        frames = found[key]
        settings = voices.get(name(key), {})
        start = first_sound(frames)
        last = max((k for k, f in enumerate(frames) if any(amplitude(f, v) >= FLOOR for v in f['voices'])),
                   default=start)
        if settings.get('omit'):
            omitted[name(key)] = dict(frames=last + 1 - start, note=settings.get('note'))
            continue
        trimmed = max(0, start - round(0.035 * gg_music.FPS))
        to_frame = lambda sample: trimmed + round(sample / OUTPUT_RATE * gg_music.FPS)  # noqa: E731
        entries = [sounds[logical] for logical in key]
        loop = None
        if 'loop_frames' in settings:
            # A song the source starts as an effect: one turn as measured on the driver.
            loop = tuple(settings['loop_frames'])
            body = frames[start:loop[1]]
        elif len(key) > 1:
            # Sounds started together: from the last of their loop starts to the trace's end (the
            # driver keeps each looping), so every one of them sounds in the loop.
            loop = (max(to_frame(loop_window(e)[0]) for e in entries), len(frames))
            body = frames[start:]
        elif entries[0]['loop']:
            first, end = loop_window(entries[0])
            loop = (to_frame(first), min(len(frames), to_frame(end)))
            body = frames[start:loop[1]]
        else:
            body = frames[start:last + 1]
        level = reference * 10 ** (settings.get('gain_db', 0) / 20)
        options = (settings.get('tones', 1), settings.get('partials', 0), settings.get('clicks', False),
                   settings.get('same_pitch', False))
        changes = psg(body, level, *options)
        loop_frame = None if loop is None else max(0, loop[0] - start)
        swelled = None
        if loop is not None and settings.get('swell', True) and 'loop_frames' not in settings:
            # A steady noise: its start as traced, then the swell (the whole trace tells its level).
            whole = psg(frames[start:], level, *options)
            rows = states(whole)
            begin = loop_frame or steady_start(rows)
            swelled = swell(rows[begin:], rows[begin - 1] if begin else {})
            if swelled is not None:
                changes, loop_frame = whole[:begin] + swelled, begin
        silence = {r: 15 for r in (1, 3, 5, 7) if channels_of(changes) >> (r >> 1) & 1}
        streams.append(stream_items(changes, loop_frame, silence))
        report.append(dict(logical=key[0], logicals=list(key), frames=len(changes), loop=loop_frame,
                           swell=swelled is not None, trace=list(key), trace_start=start,
                           start_frame=start, channels=channels_of(changes), tones=settings.get('tones', 1),
                           **dict(menu=entries[0]['menu']) if len(key) == 1 and entries[0].get('menu') else {},
                           **dict(layer=True) if loop_frame is not None and len(key) == 1
                           and entries[0].get('layer_start_cursor') else {},
                           stops=sorted({int(c) for e in entries for c, rule in e.get('controls', {}).items()
                                         if rule.get('stop')}),
                           markers=entries[0].get('marker_frames') if len(key) == 1 else None,
                           marker_min_frames=entries[0].get('marker_min_frames') if len(key) == 1 else None))
    for key, switch, rule in switching:
        # The ending a control switches the loop to: from the switch (the Mega Drive's trim of its render).
        base = next(row for row in report if row['logicals'] == list(key))
        settings = voices.get(name(key), {})
        level = reference * 10 ** (settings.get('gain_db', 0) / 20)
        trim = round(rule.get('trim_start_samples', 0) / DSP_RATE * gg_music.FPS)
        frames = found[switch][trim:]
        start = first_sound(frames)
        last = max((k for k, f in enumerate(frames) if any(amplitude(f, v) >= FLOOR for v in f['voices'])),
                   default=start)
        changes = psg(frames[start:last + 1], level, settings.get('tones', 1), settings.get('partials', 0),
                      settings.get('clicks', False), settings.get('same_pitch', False))
        silence = {r: 15 for r in (1, 3, 5, 7) if channels_of(changes) >> (r >> 1) & 1}
        streams.append(stream_items(changes, None, silence))
        base.setdefault('switches', {})[str(switch[2])] = len(report)
        report.append(dict(logical=key[0], logicals=list(key), switch=switch[2], frames=len(changes), loop=None,
                           swell=False, trace=list(switch), trace_start=trim + start, start_frame=start,
                           channels=channels_of(changes),
                           tones=settings.get('tones', 1), stops=[], markers=None,
                           marker_min_frames=rule.get('marker_min_frames'),
                           **switch_turns(rule, start - base['start_frame'])))
    data, starts = pack(streams)
    for row, (bank, offset, loop_bank, loop_offset) in zip(
            (row for row in report if 'pcm_samples' not in row), starts):
        row.update(bank=bank, offset=offset, loop_bank=loop_bank, loop_offset=loop_offset)
    data = bytearray(data)
    for index, samples in pcm:
        bank, offset = append_pcm(data, samples)
        report[index].update(bank=bank, offset=offset, loop_bank=0, loop_offset=0)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'sfx.bin').write_bytes(data)
    result = dict(format='kamaitachi-gg-sfx', version=2, reference=reference, bytes=len(data), sounds=report,
                  omitted=omitted)
    (output / 'sfx.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def stream_items(changes, loop_frame, silence):
    """gg_music.items() of an effect: a one-shot ends by silencing its channels; a loop marks its
    loop frame with None (pack() records its position)."""
    out, wait = [], 0
    for k, changed in enumerate(changes):
        if k == loop_frame:
            if wait:
                out += split_wait(wait)
                wait = 0
            out.append(None)
        if changed:
            if wait:
                out += split_wait(wait)
            out += [gg_music.psg_bytes(r, v) for r, v in changed.items()]
            wait = 0
        wait += 1
    if loop_frame is None:
        out += split_wait(wait) + [gg_music.psg_bytes(r, v) for r, v in silence.items()]
    else:
        out += split_wait(wait)
    return out + [gg_music.LOOP]


def split_wait(wait):
    out = []
    while wait > gg_music.WAIT_MAX:
        out.append(gg_music.WAIT_MAX)
        wait -= gg_music.WAIT_MAX
    return out + [wait] if wait else out


def pack(streams):
    """All effects in one run of banks: (bank, offset) of each start and of its loop (or 0, 0)."""
    data, starts = bytearray(), []
    for items in streams:
        start, loop = divmod(len(data), gg_music.BANK), (0, 0)
        for item in items:
            if item is None:
                loop = divmod(len(data), gg_music.BANK)
                continue
            item = bytes((item,)) if isinstance(item, int) else item
            if len(data) % gg_music.BANK + len(item) + 1 > gg_music.BANK:
                data.append(gg_music.NEXT_BANK)
                data += bytes(-len(data) % gg_music.BANK)
            data += item
        starts.append((*start, *loop))
    return bytes(data), starts


def switch_turns(rule, shift):
    """When the source's driver switches a loop to its ending after the control: at the next of the loop's
    turns, the table's (the Mega Drive's) switch_points_16 + k x switch_period_16 in 1/16 frames from the loop's
    start command, and not before switch_first_frames when the control comes before the first point. Both are
    NTSC frames, the Game Gear's rate. Given from the loop's first frame (its stream starts at its start_frame)
    to the ending's first frame (shift: the ending's start_frame less the loop's), for sound.c's switch;
    switch_period 0 switches at once."""
    if 'switch_period_16' not in rule:
        return dict(switch_period=0, switch_point=0, switch_first=0)
    if len(rule['switch_points_16']) != 1 or rule.get('switch_delay_frames'):
        raise ValueError('The Game Gear times a switch from one point and a period')
    first = rule.get('switch_first_frames', 0)
    return dict(switch_period=rule['switch_period_16'], switch_point=max(0, rule['switch_points_16'][0] + 16 * shift),
                switch_first=max(1, first + shift) if first else 0)


def commands(tokens, report):
    """One entry per 'audio' token (route_text): ('sound', effect), ('sound_stop', effect),
    ('sound_wait', effect, frames), ('pause', frames) or None (songs and what the effects leave alone:
    the volume controls and the switches of 149 are not reproduced). A control that switches a loop to its
    ending (SWITCH) gives ('sound_switch', loop, ending, period, point, first): the ending replaces the loop at
    the loop's next turn (switch_turns), and a wait on the sound then lasts to the ending's end. Looping effects the source starts
    together are one effect (plays()); a stop of any of them stops it, as does a control ($1047) that
    the map says ends it. A looping effect plays until the next one replaces it, except one the map
    layers over the ambience (`layer_start_cursor`, the stabbing route's 36: the report's `layer`): it
    plays over the loops started after it until it stops, switches or a one-shot replaces it, as on
    sound.c's layer 2. A wait ($1046) on a one-shot
    lasts to its end, or to its next marker for the effects whose driver signals markers (the clock's
    chimes); a wait on a looping effect is left out. An omitted effect (data/audio/gg-sfx.json) is not
    played; a wait for it is a silent pause of its length."""
    index = {tuple(s.get('logicals', [s['logical']])): k for k, s in enumerate(report['sounds'])
             if s.get('switch') is None}
    ended = {}                  # logical: the ending its loop was switched to
    omitted = {int(k): v for k, v in report.get('omitted', {}).items() if '+' not in k}
    starts = plays(tokens)
    loops = {}                  # the looping effects playing, by sound.c layer: (index, its logical IDs)
    waits, out = {}, []
    for position, token in enumerate(tokens):
        if token[0] != 'audio':
            continue
        code, args = token[1], token[2]
        logical = args[-1] if args else None
        playing = next((layer for layer, (_, keys) in loops.items() if logical in keys), None)
        looping = loops[playing][0] if playing else None
        command = None
        if logical in omitted:
            if code == 0x1046:
                command = ('pause', omitted[logical]['frames'])
        elif position in starts:
            key = starts[position]
            if key is not None and key in index:
                k = index[key]
                command = ('sound', k)
                waits[logical] = 0
                if report['sounds'][k]['loop'] is not None:
                    loops[2 if report['sounds'][k].get('layer') else 1] = (k, set(key))
                else:
                    loops.pop(2, None)              # a one-shot takes layer 2
        elif (playing and code == 0x1047
              and str(args[0]) in report['sounds'][looping].get('switches', {})):
            ended[logical] = report['sounds'][looping]['switches'][str(args[0])]
            turns = report['sounds'][ended[logical]]
            command = ('sound_switch', looping, ended[logical], turns.get('switch_period', 0),
                       turns.get('switch_point', 0), turns.get('switch_first', 0))
            del loops[playing]
            loops.pop(2, None)                      # the ending is a one-shot
        elif code == 0x1046 and logical in ended:
            k = ended.pop(logical)
            sound = report['sounds'][k]
            command = ('sound_wait', k, min(65535, max(sound['frames'], sound['marker_min_frames'] or 0)))
        elif playing and (
                code in (0x1042, 0x1044)
                or code == 0x1047 and args[0] in report['sounds'][looping].get('stops', ())):
            command = ('sound_stop', looping)
            del loops[playing]
        elif code in (0x1042, 0x1044) and (logical,) in index:
            k = index[(logical,)]
            if report['sounds'][k]['loop'] is None:
                command = ('sound_stop', k)
        elif code == 0x1046 and (logical,) in index and report['sounds'][index[(logical,)]]['loop'] is None:
            k = index[(logical,)]
            sound = report['sounds'][k]
            n = waits.get(logical, 0)
            waits[logical] = n + 1
            if sound['markers'] and n < len(sound['markers']):
                frames = sound['markers'][n] - sound['start_frame']
            else:
                frames = max(sound['frames'], (sound['marker_min_frames'] or 0) - sound['start_frame'])
            command = ('sound_wait', k, max(0, min(65535, frames)))
        out.append(command)
    return out


def defines(report):
    """layout.h values for sound.c: every effect's bank (from SFX_BANK), address, loop bank + 1 (0: none),
    loop address and channel mask (with LAYERED for a loop played over the ambience). For PCM, the last
    two fields are the sample count and PCM tag.
    The menu sounds' effects as MENU_DEFINES names them."""
    rows = ','.join(f'{{{s["bank"]},{0x8000 + s["offset"]},{s["loop_bank"] + 1 if s["loop"] is not None else 0},'
                    f'{s.get("pcm_samples", 0x8000 + s["loop_offset"])},'
                    f'{PCM_MASK if "pcm_samples" in s else s["channels"] | LAYERED * s.get("layer", False)}}}'
                    for s in report['sounds'])
    menus = {MENU_DEFINES[s['menu']]: k for k, s in enumerate(report['sounds']) if s.get('menu')}
    return dict(SFX_SOUNDS='{' + rows + '}', SFX_COUNT=len(report['sounds']), **menus)


if __name__ == '__main__':
    import argparse
    import route_text
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='OUTPUT/source of convert.py')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, route_text.load(args.source, ROOT)), indent=2))
