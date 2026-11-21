#!/usr/bin/env python3
"""Game Gear sound effects: the ROM's effects, played by the source's sound driver, as PSG streams.

The decoder's SPC700/S-DSP model runs the ROM's driver as for the Mega Drive
(render_route_sfx.py). Every Game Gear frame (59.92 Hz) trace() notes, for each
DSP voice, its mean output level, sample (SRCN), pitch, noise flag and volumes.
Each sample is decoded from the APU RAM and classified (sample_traits): tonal,
with the fundamental its waveform repeats at, or noise, with its brightness.

psg() turns the trace into PSG registers frame by frame: the loudest tonal
voice on square 2 at its pitch (squares 1 and 0 too for the effects that play
chords, data/audio/gg-sfx.json), the loudest noise voice on the noise channel
(white noise at the rate nearest its brightness; in an effect without tonal
voices, at square 2's period, which follows the voice's pitch sweeps, square 2
itself silent). The level sets the attenuation, 2 dB a step from the loudest
frame of all effects. Echo, pitch modulation and the envelopes' shapes within a
frame are not reproduced.

The streams use gg_music's format; a looping effect goes back to its loop
start (the Mega Drive's loop windows, data/audio/early-solution-sfx.json).
"""
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common')]
import render_route_sfx  # noqa: E402
import gg_music  # noqa: E402

SOUNDS = ROOT / 'data/audio/early-solution-sfx.json'
VOICES = ROOT / 'data/audio/gg-sfx.json'
DSP_RATE = render_route_sfx.DSP_RATE
FRAME = DSP_RATE / gg_music.FPS         # DSP samples a Game Gear frame (534.7)
OUTPUT_RATE = render_route_sfx.OUTPUT_RATE
PSG_CLOCK = 3579545
MAX_SECONDS = 12.0
TRACE_VERSION = 1                       # change when trace() records something else
FLOOR = 24.0                            # voice level (mean |output|) below which a voice is silent
MAX_LAG = 800                           # longest period of a tone at 32 kHz (40 Hz)
NOISE_RATES = [PSG_CLOCK / 512, PSG_CLOCK / 1024, PSG_CLOCK / 2048]    # noise shift rates 0-2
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
    return dict(noise=not periodic or flatness > 0.3, f0=32000 / lag if periodic else None, brightness=brightness,
                flatness=flatness)


def trace(tools, rom, logical, frames):
    """Per Game Gear frame from the start command: {'frames': [{'voices': [8 x dict or None], ...}],
    'samples': {key: decoded sample}}."""
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from spc_host import Host
    import sdsp
    sequence, control = render_route_sfx.sound_descriptor(rom, logical)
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
    host.play(sequence, control)
    out, samples, peak = [], {}, []
    for f in range(frames):
        count = round((f + 1) * FRAME) - round(f * FRAME)
        level[:] = [0] * 8
        keyed[0] = 0
        stereo = host.render(count)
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


def psg(frames, reference, tones=1):
    """PSG register changes a frame ({register: value}, as gg_music.frames()) for a trace."""
    tonal_voices = {i for f in frames for i, v in enumerate(f['voices'])
                    if amplitude(f, v) >= FLOOR and v['traits'] and not v['traits']['noise']}  # noqa: F841
    noise_follows = not tonal_voices        # the noise may take square 2's period
    channels = [2, 1, 0][:tones]
    owner = {}                              # square -> voice
    state, out = {}, []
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
        for c in channels:
            if c in owner:
                a, i, v = next(x for x in tonal if x[1] == owner[c])
                regs[2 * c] = period(v['traits']['f0'] * v['pitch'] / 4096)
                regs[2 * c + 1] = attenuation(a, reference)
            elif not (noise_follows and c == 2):
                regs[2 * c + 1] = 15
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
            regs[7] = attenuation(a, reference)
        else:
            regs[7] = 15
            if noise_follows:
                regs[5] = 15
        changed = {}
        for register, value in sorted(regs.items()):
            # The noise register restarts the noise: write it only when it changes or a voice is keyed.
            keyed = register == 6 and noisy and noisy[0][2]['keyed']
            if state.get(register) != value or keyed:
                changed[register] = state[register] = value
        out.append(changed)
    return out


def channels_of(stream):
    """The channel mask a stream writes (bit n: channel n)."""
    mask = 0
    for changed in stream:
        for register in changed:
            mask |= 1 << (register >> 1)
    return mask


def _trace_job(arguments):
    tools, rom_path, logical, frames = arguments
    return logical, trace(Path(tools), Path(rom_path).read_bytes(), logical, frames)


def route_sounds(tokens):
    """The logical IDs of the sound effects the route starts (route_text 'audio' tokens), in order."""
    config = {s['logical_id'] for s in json.loads(SOUNDS.read_text())['sounds']}
    found = []
    for token in tokens:
        if token[0] == 'audio' and token[1] in (0x1041, 0x1043) and token[2][-1] in config and token[2][-1] not in found:
            found.append(token[2][-1])
    return found


def traces(source, logical_ids, jobs=None):
    """The traces of `logical_ids`, cached in source/out/audio/gg-sfx-traces.json."""
    tools = source / 'tools'
    digest = hashlib.sha256(f'{TRACE_VERSION}:{MAX_SECONDS}:{FLOOR}'.encode()
                            + render_route_sfx.renderer_digest(tools).encode()).hexdigest()
    cache_path = source / 'out/audio/gg-sfx-traces.json'
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    if cache.get('digest') != digest:
        cache = dict(digest=digest, traces={})
    frames = round(MAX_SECONDS * gg_music.FPS)
    pending = [(str(tools), str(source / 'original.smc'), logical, frames) for logical in logical_ids
               if str(logical) not in cache['traces']]
    if pending:
        print(f'Trace {len(pending)} source sound effects for the Game Gear', flush=True)
        with ProcessPoolExecutor(jobs or os.cpu_count()) as executor:
            for logical, result in executor.map(_trace_job, pending):
                cache['traces'][str(logical)] = result
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache) + '\n')
    return {logical: with_traits(cache['traces'][str(logical)]) for logical in logical_ids}


def build(source, output, tokens, jobs=None):
    """Trace the route's effects, write sfx.bin (gg_music's stream format) and sfx.json."""
    sounds = {s['logical_id']: s for s in json.loads(SOUNDS.read_text())['sounds']}
    voices = json.loads(VOICES.read_text())['sounds'] if VOICES.exists() else {}
    logical_ids = route_sounds(tokens)
    found = traces(source, logical_ids, jobs)
    played = [logical for logical in logical_ids if not voices.get(str(logical), {}).get('omit')]
    reference = float(np.percentile([amplitude(f, v) for logical in played for f in found[logical] for v in f['voices']
                                     if amplitude(f, v) >= FLOOR], 99.5))
    streams, report, omitted = [], [], {}
    for logical in logical_ids:
        frames, entry = found[logical], sounds[logical]
        settings = voices.get(str(logical), {})
        if settings.get('omit'):
            start = first_sound(frames)
            last = max((k for k, f in enumerate(frames) if any(amplitude(f, v) >= FLOOR for v in f['voices'])),
                       default=start)
            omitted[str(logical)] = dict(frames=last + 1 - start, note=settings.get('note'))
            continue
        start = first_sound(frames)
        trimmed = max(0, start - round(0.035 * gg_music.FPS))
        loop = None
        if entry['loop']:
            window = entry['loop_window']
            to_frame = lambda sample: trimmed + round(sample / OUTPUT_RATE * gg_music.FPS)  # noqa: E731
            loop = (to_frame(window['start_frame']), min(len(frames), to_frame(window['end_frame'])))
            body = frames[start:loop[1]]
        else:
            last = max((k for k, f in enumerate(frames) if any(amplitude(f, v) >= FLOOR for v in f['voices'])),
                       default=start)
            body = frames[start:last + 1]
        changes = psg(body, reference * 10 ** (settings.get('gain_db', 0) / 20), settings.get('tones', 1))
        loop_frame = None if loop is None else max(0, loop[0] - start)
        silence = {r: 15 for r in (1, 3, 5, 7) if channels_of(changes) >> (r >> 1) & 1}
        items = stream_items(changes, loop_frame, silence)
        streams.append(items)
        report.append(dict(logical=logical, frames=len(changes), loop=loop_frame, start_frame=start,
                           channels=channels_of(changes), tones=settings.get('tones', 1),
                           markers=entry.get('marker_frames'), marker_min_frames=entry.get('marker_min_frames')))
    data, starts = pack(streams)
    for row, (bank, offset, loop_bank, loop_offset) in zip(report, starts):
        row.update(bank=bank, offset=offset, loop_bank=loop_bank, loop_offset=loop_offset)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'sfx.bin').write_bytes(data)
    result = dict(format='kamaitachi-gg-sfx', version=1, reference=reference, bytes=len(data), sounds=report,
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


def commands(tokens, report):
    """One entry per 'audio' token (route_text): ('sound', effect), ('sound_stop', effect),
    ('sound_wait', effect, frames), ('pause', frames) or None (songs and what the effects leave alone:
    the volume controls and the switches of 149 are not reproduced). A wait ($1046) on a one-shot
    lasts to its end, or to its next marker for the effects whose driver signals markers (the clock's
    chimes); a wait on a looping effect is left out. An omitted effect (data/audio/gg-sfx.json) is not
    played; a wait for it is a silent pause of its length."""
    index = {s['logical']: k for k, s in enumerate(report['sounds'])}
    omitted = {int(k): v for k, v in report.get('omitted', {}).items()}
    waits, out = {}, []
    for token in tokens:
        if token[0] != 'audio':
            continue
        code, args = token[1], token[2]
        logical = args[-1] if args else None
        command = None
        if logical in omitted:
            if code == 0x1046:
                command = ('pause', omitted[logical]['frames'])
        elif logical in index:
            k = index[logical]
            sound = report['sounds'][k]
            if code in (0x1041, 0x1043):
                command = ('sound', k)
                waits[logical] = 0
            elif code in (0x1042, 0x1044):
                command = ('sound_stop', k)
            elif code == 0x1046 and sound['loop'] is None:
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
    loop address and channel mask."""
    rows = ','.join(f'{{{s["bank"]},{0x8000 + s["offset"]},{s["loop_bank"] + 1 if s["loop"] is not None else 0},'
                    f'{0x8000 + s["loop_offset"]},{s["channels"]}}}' for s in report['sounds'])
    return dict(SFX_SOUNDS='{' + rows + '}', SFX_COUNT=len(report['sounds']))


if __name__ == '__main__':
    import argparse
    import route_text
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='OUTPUT/source of convert.py')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, route_text.load(args.source, ROOT)), indent=2))
