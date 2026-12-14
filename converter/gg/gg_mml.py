#!/usr/bin/env python3
"""A song of the ROM's driver as MML for mml2vgm on the Game Gear's SN76489 alone (docs/gg.md).

The Game Gear's own writer (2026-11-27, the user: the Mega Drive's code and the Game Gear's apart rather
than shared by force). It reads the source the same way as every port (converter/common/rom_song.py: the
driver's trace, its notes, a sample's pitch) and decides on its own how the PSG plays it; the Mega Drive's
writer (converter/common/rom_mml.py) and its table keys (md_parts, drums_on, gains, noise_samples, ...) do
not change it. The table entry's Game Gear keys:

- `gg_parts`: the channel of each of the driver's voices: squares "S1" to "S3", the noise "S4", or "S3N",
  a bass on the noise clocked by square 3 (16 times lower than square 3's tone: below A2 without a lift);
- `gg_arrange` (by part): "fold" (each note under A2 into the octave above it), "arpeggio" (notes that sound
  together in turn, ARP_CLOCKS each), joined by '+';
- `gg_noise_clock`: true where square 3 clocks the noise instead of playing a line, so each drum hit sounds
  at its own sample's band rather than at one of the three fixed rates (a 76 Hz pulse at 911 Hz is a hiss);
- `gg_left_out`: {voice: why} for a voice the chip has no channel for (any other voice without a part stops
  the build); `gg_drums_left_out`: {sample: why} for a drum the chip cannot stand for at all, rather than
  one it has no channel for;
- `gg_gains`: dB by sample, or by "sample@part"; `gg_drums_on`: by drum sample, the parts it plays on;
- `gg_noise_samples`: samples with no pitch of their own that play on the noise as a line, the volume
  following the source's envelope (the rule for every port, 2026-11-27).

Every note follows the source note's level (the ROM's sample at its pitch under the driver's ADSR,
note_curve), weighed by ear against the square that plays it (square_weight: B-weighting), and every song
shares one scale (GG_TOP_DB). Time is 5 ms clocks (ClockCount 192, tempo 250); the conductor holds the
song's length and its loop point (none for a song that `ends`).

No notes are kept in the repository: the MML is made from the user's ROM at build time.
"""
import math
from pathlib import Path
from statistics import median
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common')]
import rom_song  # noqa: E402

TOOLS = ROOT / 'decoder/tools'
CLOCKS = 200                  # clocks a second: ClockCount 192 at tempo 250 (192 x 250 / 240)
LONGEST = 768                 # clocks of one note or rest command; longer ones are tied
NAMES = ('c', 'c+', 'd', 'd+', 'e', 'f', 'f+', 'g', 'g+', 'a', 'a+', 'b')
STEP_DB = 2.0                 # the SN76489's volume step
PSG_CLOCK = 3579545
# The SN76489's lowest tone: a 10-bit period at 3.58 MHz / 32 goes down to 109 Hz, so A2 (110 Hz, period
# 1017). A line that goes lower plays whole octaves up.
PSG_LOWEST = 45
# A drum's noise can take square 3's rate too ("gg_noise_clock"), which is the only way to a band under
# the lowest fixed rate: 323's pulse is a drum whose own band is 76 Hz, and at 911 Hz it was a hiss over
# the song (the user, 2026-12-11: the noise stands out badly, at the opening and through the song). White
# noise at square 3's tone has its band at this share of that tone - 1748 Hz is the lowest fixed rate's own
# shift clock (the measurement below), and NOISE_CENTRES has its white noise at 911 Hz. Each hit sets the
# tone itself, so every drum of a song keeps its own band; the cost is square 3, which then has no line.
NOISE_OVER_SQUARE3 = 911.0 / 1748.0
# The shift clock of each fixed rate (the clock divided by 512, 1024 and 2048, halved by the tone's own
# toggle): 1748 Hz is the measurement below, and the others are its doubles.
FIXED_SHIFTS = (6992.0, 3496.0, 1748.0)
# The periodic noise shifts one bit around the register, so it repeats every 16 steps and sounds this
# far under square 3's tone (the same measurement: square 3 at 1748 Hz, the noise at 109.2 Hz).
NOISE_BASS_OVER = 16.0
# A drum whose band lies this far under the lowest fixed rate takes square 3's clock instead, where the
# song has one to give (gg_noise_clock): nearer than that, the fixed rate is close enough to keep.
CLOCK_UNDER = 1.4
# "S3N": periodic noise clocked by square 3, which sounds 16 times lower than square 3's tone (the Game
# Gear's 16-bit noise register; measured in libvgm 2026-11-26: square 3 at 1748 Hz, the noise at 109.2 Hz).
# Square 3 plays the line four octaves up without a sound; the line takes square 3 and the noise. Its tone
# is a pulse of 1/16.
NOISE_BASS = 'S3N'
# The songs share one scale, so that they keep the source's balance with each other (each scaled to its own
# loudest moment, song 342 came out 4 dB over the title against the source): this level of a note, on the
# trace's scale, plays at the PSG's full volume. A song that goes over it is reported (levels['over']).
GG_TOP_DB = -18.0
# Broad fixed-rate noise masks the squares at full volume. Leave three steps (half amplitude)
# for the pitched parts. This is a ceiling on a drum's strongest attack, not a per-hit compressor.
DRUM_HEADROOM_DB = 3 * STEP_DB
ATTACK_CLOCKS = CLOCKS // 20   # the first 50 ms, before most of the drum's decay
CURVE_CLOCKS = 3              # a volume step at most every 15 ms (the Game Gear plays a frame each 16.7 ms)
SMOOTH_CLOCKS = 12            # a melodic note's level is averaged over 60 ms: its envelope, not its texture
STEP_HOLD = 0.75              # of a volume step the level must move before the volume follows
ARP_CLOCKS = 4                # an arpeggio's note lasts 20 ms (a frame or two of the Game Gear's)
SILENT_DB = 20.0              # a drum hit this far under the loudest hit of its sample is left out: not heard
# The PSG's volume reaches 28 dB under its full volume (15 steps of 2 dB, GG_TOP_DB at the top); the source's
# reaches far lower. A note whose loudest moment lies under the quietest step but no more than this under it
# plays at that step (its shape falling from there), so that it is heard rather than gone: 345's hi-hats sit
# 13-20 dB under its melody in the source, 2-6 dB under the step, and lost 378 of 551 hits (2026-11-27, the
# user: try it). A note further under (308's quiet double of the lead, 40 dB under the song's top) stays silent.
FLOOR_REACH_DB = 6.0
# The mean frequency of the PSG's white noise at mml2vgm's three rates (w4, w5, w6), measured on the
# SN76489 (libvgm, 2026-11-26): its energy sits between about 100 Hz and 4 kHz.
NOISE_CENTRES = (2493.0, 1507.0, 911.0)
# DSP samples between the S-DSP envelope's steps at each rate; a falling envelope loses 1/256 of itself a step.
SDSP_PERIOD = (0, 2048, 1536, 1280, 1024, 768, 640, 512, 384, 320, 256, 192, 160, 128, 96, 80, 64, 48, 40, 32, 24,
               20, 16, 12, 10, 8, 6, 5, 4, 3, 2, 1)
_CURVES, _WEIGHTS, _CENTROID, _NOISE = {}, {}, {}, {}


def clock(at):
    return round(at / rom_song.DSP_RATE * CLOCKS)


def sdsp_slope(sustain_rate):
    """dB a second that the S-DSP's envelope falls at a sustain rate (1-31)."""
    seconds = 256 * SDSP_PERIOD[sustain_rate] / 32000           # the time the level takes to fall by 1/e (8.7 dB)
    return 8.686 / seconds


def _render(rom, sample, pitch, adsr=None, seconds=0.5, tools=TOOLS):
    import numpy as np
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from render_sample import render_sample
    wave_ = np.asarray(render_sample(rom, sample, pitch, *(adsr or (None, None)), None, seconds=seconds), float)
    return wave_.mean(1) if wave_.ndim > 1 else wave_


def note_curve(rom, sample, pitch, adsr, clocks, period, tools=TOOLS):
    """The note's level in dB for each clock (5 ms) from its key-on, at least `clocks` of them: the ROM's
    sample rendered at the note's pitch under the driver's ADSR (held), the RMS over two of its periods
    (`period` in DSP samples). The source's notes are not flat: the title's low pad swells by 10 dB every
    4.4 s inside one 85 s note, a music box or a piano dies away."""
    import numpy as np
    key = (sample, pitch, adsr)
    have = _CURVES.get(key)
    if have is None or len(have) < clocks:
        wave_ = _render(rom, sample, pitch, adsr, min(120.0, max(0.3, clocks * 1.25 / CLOCKS + 0.1)), tools)
        hop = rom_song.DSP_RATE // CLOCKS
        width = int(max(hop, min(4 * hop, 2 * period)))
        power = np.concatenate([[0.0], np.cumsum(wave_ * wave_)])
        out = []
        for k in range(len(wave_) // hop):
            lo = max(0, k * hop + hop // 2 - width // 2)
            hi = min(len(wave_), lo + width)
            out.append(10 * math.log10(max((power[hi] - power[lo]) / max(1, hi - lo), 1e-3)))
        have = _CURVES[key] = out
    return have


def ear_weighting(wave_, rate):
    """dB the ear takes off a sound at an ordinary listening level: its B-weighted power against its power.
    B is the curve for medium levels (about 70 phon). A (40 phon) takes far more off low sounds and left the
    noise bass of song 342 10 dB under its melody where the source has them even (2026-11-26: A, B and K
    for the bass took off 9.8, 5.0 and 2.2 dB more than for the sample); K (LUFS) is near flat down to 40 Hz."""
    import numpy as np
    x = np.asarray(wave_, float)
    x = x - x.mean()
    power = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    f = np.maximum(np.fft.rfftfreq(len(x), 1 / rate), 1e-3)
    gain = 12194 ** 2 * f ** 3 / ((f * f + 20.6 ** 2) * np.sqrt(f * f + 158.5 ** 2) * (f * f + 12194 ** 2))
    return 10 * math.log10(max((power * (gain * 10 ** (0.17 / 20)) ** 2).sum(), 1e-12) / max(power.sum(), 1e-12))


def square_weight(rom, sample, pitch, adsr, played, duty=0.5, tools=TOOLS):
    """dB a square wave at MIDI key `played` sounds louder to the ear (ear_weighting) than the sample at its
    pitch, at the same power: the note is that much lower. A low pad lifted an octave onto a square (the
    title's 62 Hz pad: +3.7 dB) is far brighter than the sample; a near-sine lead is even.
    duty: of a pulse instead of a square (the periodic noise is a pulse of 1/16)."""
    import numpy as np
    key = (sample, round(12 * math.log2(max(pitch, 1))), played, duty)
    if key not in _WEIGHTS:
        wave_ = _render(rom, sample, pitch, adsr, 0.6, tools)
        body = wave_[len(wave_) // 6:]
        t = np.arange(16384) / rom_song.DSP_RATE
        square = ((440 * 2 ** ((played - 69) / 12) * t) % 1 < duty).astype(float)
        _WEIGHTS[key] = ear_weighting(square, rom_song.DSP_RATE) - ear_weighting(body, rom_song.DSP_RATE) \
            if np.abs(body).max() > 1 else 0.0
    return _WEIGHTS[key]


def noise_centroid(rom, sample, pitch, adsr, tools=TOOLS):
    """The power-weighted mean frequency of the ROM's sample played at `pitch` under `adsr`."""
    key = (sample, round(12 * math.log2(max(pitch, 1)) / 6), adsr)       # by half octaves
    if key not in _CENTROID:
        import numpy as np
        wave_ = _render(rom, sample, pitch, adsr, 0.5, tools)
        if len(wave_) < 256:
            _CENTROID[key] = NOISE_CENTRES[0]
        else:
            size = len(wave_) // 2 * 2
            power = np.abs(np.fft.rfft(wave_[:size] * np.hanning(size))) ** 2
            frequency = np.fft.rfftfreq(size, 1 / rom_song.DSP_RATE)
            keep = frequency > 30
            total_power = power[keep].sum()
            _CENTROID[key] = float((power[keep] * frequency[keep]).sum() / total_power) if total_power else NOISE_CENTRES[0]
    return _CENTROID[key]


def noise_mode(rom, sample, pitch, adsr):
    """mml2vgm's noise rate (4 to 6) whose band sits closest to the sample's own."""
    centroid = max(noise_centroid(rom, sample, pitch, adsr), 1.0)
    return 4 + min(range(3), key=lambda index: abs(math.log2(NOISE_CENTRES[index] / centroid)))


def band_of(rom, note, adsr):
    """The band of the sample a note plays, or the lowest fixed rate where there is no ROM to measure
    (the tests' synthetic traces)."""
    return noise_centroid(rom, note[3], note[4], adsr) if rom is not None else NOISE_CENTRES[-1]


def tonal_of(rom, note):
    """Whether the sample a note plays has a pitch of its own (rom_mml.tonality, the measure every port
    shares, against TONELESS). Nothing of the Mega Drive's writer is read here but this measurement of
    the source, as rom_song's own are."""
    import rom_mml
    return rom is not None and rom_mml.tonality(rom, note[3], note[4]) >= rom_mml.TONELESS


def _lfsr(shift, seconds=0.35, white=True, rate=None):
    """The chip's own noise as a wave: a 16-bit shift register (taps 0 and 3) stepped `shift` times a
    second, held between steps. White noise takes the feedback from both taps; periodic noise shifts a
    single bit around the register, so it repeats every 16 steps and sounds as a pulse of 1/16 of the
    rate (NOISE_BASS_OVER, which the noise bass has stood on since 2026-11-26)."""
    import numpy as np
    rate = rate or rom_song.DSP_RATE
    key = (round(shift, 1), round(seconds, 3), white, rate)
    if key not in _NOISE:
        steps, register, out = max(2, int(seconds * shift)), 0x8000, []
        for _ in range(steps):
            bit = (register ^ (register >> 3)) & 1 if white else register & 1
            register = (register >> 1) | (bit << 15)
            out.append(1.0 if register & 1 else -1.0)
        wave_ = np.array(out)
        index = np.minimum((np.arange(int(seconds * rate)) * shift / rate).astype(int), len(wave_) - 1)
        _NOISE[key] = wave_[index]
    return _NOISE[key]


def noise_weight(rom, sample, pitch, adsr, shift, white, tools=TOOLS):
    """dB the chip's noise at this rate sounds louder to the ear (ear_weighting) than the sample it stands
    for, at the same power: the hit plays that much lower.

    The same rule as square_weight, which the noise went without until 2026-12-11, when the user heard
    song 23's pulse as a hiss standing over the music: a 68 Hz drum on the lowest fixed rate (911 Hz) is
    7.3 dB brighter to the ear than the sample, a 51 Hz kick 11.5 dB, and nothing took that off. Periodic
    noise pitched on the sample's own band is brighter too (3 to 10 dB: its harmonics), so both ways of
    standing for a drum are weighed the same."""
    import numpy as np
    key = (sample, round(12 * math.log2(max(pitch, 1))), adsr, round(shift, 1), white)
    if key not in _WEIGHTS:
        wave_ = _render(rom, sample, pitch, adsr, 0.6, tools)
        body = wave_[len(wave_) // 6:]
        _WEIGHTS[key] = ear_weighting(_lfsr(shift), rom_song.DSP_RATE) - ear_weighting(body, rom_song.DSP_RATE) \
            if np.abs(body).max() > 1 else 0.0
    return _WEIGHTS[key]


def noise_rate(band, clocked, fixed=None, tonal=False):
    """(mml2vgm's noise mode, its shift clock in Hz, white?) for a hit or a line of the noise whose sample's
    own band is `band` Hz (noise_centroid) and which has a pitch of its own or not (`tonal`, rom_mml.tonality
    against TONELESS).

    Without square 3's clock the chip has three rates, and a drum under the lowest of them (911 Hz) can
    only be had brighter than it is. With it (`gg_noise_clock`) such a drum keeps its own band, as white
    noise at that rate (w7) or, where the sample has a pitch, as PERIODIC noise whose pulse sits on the
    band (w3). Song 23's two low drums are each kind and the user heard the difference on 2026-12-11: its
    pulse (sample 28, tonality 0.67) ran through the opening and rattled as white noise, where the periodic
    pulse gives it the low pitch the source has; its kick (sample 3, tonality 0.00) has no pitch to give and
    was better as noise. A sample whose band a fixed rate reaches keeps that rate and its white hiss, clock
    or no clock: a snare is noise, not a pitch.
    `fixed`: the drums' choice by relative playback pitch. Keep a darker rate, but never go brighter
    than the closest band: song 3 plays its snare and hi-hat at the same pitch, yet their samples
    centre on 774 and 6872 Hz. Both used to get the fastest noise (2493 Hz)."""
    band = max(band, 1.0)
    if clocked and band < NOISE_CENTRES[-1] / CLOCK_UNDER:
        return (3, band * NOISE_BASS_OVER, False) if tonal else (7, band / NOISE_OVER_SQUARE3, True)
    nearest = 4 + min(range(3), key=lambda index: abs(math.log2(NOISE_CENTRES[index] / band)))
    mode = nearest if fixed is None else max(fixed, nearest)  # w4 fastest, w6 slowest
    return mode, FIXED_SHIFTS[mode - 4], True


def chord_voicing(song, name, line, parts, role=None):
    """Which note of a chord-holding sample a square plays: its place in the part's `chord` (`gg_chord`),
    or None.

    A sample can hold a whole chord (212's sample 16 is a D major chord with its fifth two octaves up,
    where the sample's power lies), which one square cannot sound. `gg_chord` gives each square the member
    it plays, as `md_chord` does for the FM channels (converter/common/rom_mml.py). A chord-holding sample
    with no member stops the build: without one the chord would come out as a single note, and nothing
    would say so."""
    voicing = song.get('gg_chord', {}).get(name)
    if role is not None:
        if voicing is not None:
            raise ValueError(f'Sound {song["logical"]}: a chord member is for a square, not {name}')
        return None                     # the noise and its bass are measured by band, not by key
    holds = sorted({str(note[3]) for note in line if 'chord' in parts[str(note[3])]})
    if holds and voicing is None:
        raise ValueError(f'Sound {song["logical"]}: sample {holds[0]} holds a chord '
                         f'({parts[holds[0]]["chord"]}), so {name} needs its member in gg_chord '
                         '(one part a note)')
    if voicing is None:
        return None
    if not holds:
        raise ValueError(f'Sound {song["logical"]}: {name} plays no chord-holding sample, so it takes no '
                         'chord member')
    for sample in holds:
        if not 0 <= voicing < len(parts[sample]['chord']):
            raise ValueError(f'Sound {song["logical"]}: sample {sample}\'s chord has '
                             f'{len(parts[sample]["chord"])} notes, so {name} cannot play member {voicing}')
    return voicing


def chord_lift(part, voicing):
    """The semitones the chord's member sits above the note the driver plays (0 where there is none)."""
    return part['chord'][voicing] if voicing is not None and 'chord' in part else 0


def psg_period(key):
    return PSG_CLOCK / (32 * 440 * 2 ** ((key - 69) / 12))


def _length(text, clocks):
    """`text` (a note with its shift, or 'r') for `clocks`, tied where it is longer than a command takes."""
    out = []
    while clocks > 0:
        step = min(clocks, LONGEST)
        out.append(f'{text}#{step}')
        clocks -= step
    return ('' if text == 'r' else '&').join(out)


def _segments(part, pitch, moves, start, end, lift=None):
    """[(clock, key, period shift)] of a note: its pitch at the key-on and after each move. The shift is the
    SN76489's tone period's (mml2vgm adds it to the period: up is lower), the line played `lift` semitones
    up; without `lift` there is no shift."""
    out = []
    for at, value in [(start, pitch)] + [(clock(t), p) for t, p in moves]:
        at = max(start, min(at, end))
        heard = rom_song.semitones(part, value)
        key = round(heard)
        if out and abs(heard - out[0][1]) < 1.0:
            key = out[0][1]                   # a vibrato stays on the note's key; a slide moves to the next
        shift = 0
        if lift is not None:
            base = psg_period(key + lift)
            shift = round(base * (2 ** (-(heard - key) / 12) - 1))
        if out and out[-1][0] == at:
            out.pop()
        if not out or (key, shift) != out[-1][1:]:
            out.append((at, key, shift))
    return out


def _drum_trim(hits, squares):
    """dB to take off a fixed-rate instrument, with the same trim for every accent and its decay.

    Keep the typical attack a step below the accompanying squares. A solo or a rest is not a
    reference level; use the peak guard alone if the instrument always plays on its own.
    """
    above = []
    for start, attack, _ in hits:
        backing = sum(squares[start:start + ATTACK_CLOCKS])
        if backing > 0:
            above.append(10 * math.log10(attack / backing))
    highest = max(peak for _, _, peak in hits)
    return max(0.0, highest - GG_TOP_DB + DRUM_HEADROOM_DB, median(above) + STEP_DB if above else 0.0)


def gwi(events, song, rom=None, lifted=None, left_out=None, levels=None):
    """The MML text of a table entry (rom_songs, with its parts by sample) from its trace, for the SN76489.

    rom: the ROM, for the notes' level curves and the ear's weighting (without it every note is flat).
    lifted: a dict that receives the octaves a part plays up (PSG_LOWEST). left_out: a list that receives a
    line for what the chip has no channel for. levels: a dict that receives the song's loudest moment and
    how far it goes over GG_TOP_DB."""
    parts = song['parts']
    chip_parts = song['gg_parts']
    if any(name[0] != 'S' for name in chip_parts):
        raise ValueError(f'Sound {song["logical"]}: gg_parts names only PSG parts ("S1" to "S4")')
    if song.get('skip'):
        skip = round(song['skip'] * rom_song.DSP_RATE)
        events = [(max(0, at - skip), *rest) for at, *rest in events]
    played = rom_song.notes(events, song['seconds'], output=True)
    total = clock(song['seconds'] * rom_song.DSP_RATE)
    loop = clock(song.get('loop_from', 0.0) * rom_song.DSP_RATE)
    by_voice = {}
    for note in played:
        by_voice.setdefault(note[2], []).append(note)

    # A note's level is the greater of its mean and of its first 60 ms (a struck note peaks at its start,
    # one that rises slowly later).
    def peak_of(note):
        return max(note[5], note[7]) if note[7] > -100 else note[5]
    loudest = max(peak_of(note) for note in played)
    on_noise = {str(sample) for sample in song.get('gg_noise_samples', [])}
    clocked = bool(song.get('gg_noise_clock'))

    def is_drum(note):
        return 'drums' in parts[str(note[3])] or str(note[3]) in on_noise
    left_voices = {int(voice): str(why) for voice, why in song.get('gg_left_out', {}).items()}
    if any(not why.strip() for why in left_voices.values()):
        raise ValueError(f'Sound {song["logical"]}: gg_left_out needs a reason for each voice it leaves out')
    if left_out is not None:
        left_out += [f'voice {voice} ({sum(1 for n in by_voice.get(voice, []))} notes): {why}'
                     for voice, why in sorted(left_voices.items())]
    for drum in (True, False):
        # "S3N" is a melodic bass (311's low strings): the noise plays its notes at square 3's rate, so a drum
        # or a line of gg_noise_samples on its voices would have nowhere to go (on the Mega Drive such a line
        # fell out of both of the bass's parts, 2026-11-27): those voices must be on "S4" too, which the
        # noise bass excludes.
        assigned = {voice for name, group in chip_parts.items() if (name == 'S4') == drum for voice in group}
        missing = sorted({voice for voice, notes in by_voice.items() if any(is_drum(n) == drum for n in notes)}
                         - assigned - set(left_voices))
        if missing and drum:
            raise ValueError(f'Sound {song["logical"]}: voices {missing} play drums or gg_noise_samples: name them '
                             f'in gg_parts "S4"')
        if missing:
            raise ValueError(f'Sound {song["logical"]}: the driver\'s voices {missing} have no part in gg_parts')
    # A drum the chip cannot stand for honestly is left out by name, with its reason, and said in the
    # report (2026-12-11: song 23's pulse, a 68 Hz drum struck every 0.33 s, which the SN76489 can only
    # make as a rattle or a buzz - the user, after three ways of rendering it: until the drums come in it
    # sounds like nothing but irritating noise; let us drop such things). A sample that no voice of the
    # song strikes stops the build, so a typo here is not taken for a decision.
    drums_out = {str(sample): str(why) for sample, why in song.get('gg_drums_left_out', {}).items()}
    if any(not why.strip() for why in drums_out.values()):
        raise ValueError(f'Sound {song["logical"]}: gg_drums_left_out needs a reason for each drum it leaves out')
    struck_samples = {str(note[3]) for notes in by_voice.values() for note in notes if is_drum(note)}
    unknown = sorted(set(drums_out) - struck_samples)
    if unknown:
        raise ValueError(f'Sound {song["logical"]}: gg_drums_left_out names {unknown}, which no voice '
                         'of this song strikes')
    drums_on = song.get('gg_drums_on', {})
    for sample, where in drums_on.items():
        nowhere = [part for part in str(where).split('+') if part not in chip_parts]
        if nowhere:
            raise ValueError(f'Sound {song["logical"]}: gg_drums_on sends sample {sample} to {nowhere}, '
                             f'which gg_parts has no part for')
    lines, envelopes, muted = [], {}, {}
    gains = {str(where): float(db) for where, db in song.get('gg_gains', {}).items()}
    trims = {}
    on_part = ['']

    def level_of(note, part):
        lift = gains.get(f'{note[3]}@{on_part[0]}', gains.get(str(note[3]), 0.0))
        return peak_of(note) + part.get('gain', 0.0) + lift - loudest

    def audible_of(note):
        """The note's audible end: where the driver sets a faster sustain rate (its gate time), or its key-off."""
        released = (note[8] or {}).get('release')
        return released[0] if released else note[1]

    def lift_of(line, voicing=None):
        """Semitones a line plays up: whole octaves, so that its lowest note is no lower than A2. A square
        playing a member of a held chord (`voicing`) is lifted from the note it really plays."""
        if not line:
            return 0
        lowest = min(round(rom_song.semitones(parts[str(n[3])], n[4])) + chord_lift(parts[str(n[3])], voicing)
                     for n in line)
        return 12 * max(0, -((lowest - PSG_LOWEST) // 12))

    curves = rom is not None

    def contour(note, length, played=None, toneless=False, duty=0.5, smooth=0):
        """(dB of each clock against the note's level, dB to take off for the square) for `length` clocks.

        smooth: clocks to average the power over (centred), so that a melodic note follows its envelope and
        not its sample's texture (song 342's strings wobble 5 dB within a note: on the SFC an ensemble, on a
        square a tremolo, which the user heard as too much shape, 2026-11-27).

        toneless: the sample has no tone of its own (it plays on the noise), so its level is measured over
        the same 20 ms windows as a drum's: at the note's own pitch the windows are a millisecond, and the
        volume then flickers with the noise instead of following the swell."""
        part = parts[str(note[3])]
        adsr = tuple((note[8] or {}).get('adsr') or ()) or None
        frequency = 440 * 2 ** ((rom_song.semitones(part, note[4]) - 69) / 12) \
            if 'reference' in part and not toneless else 50.0
        curve = note_curve(rom, note[3], note[4], adsr, max(1, length), rom_song.DSP_RATE / frequency)[:max(1, length)]
        power = [10 ** (c / 10) for c in curve]
        if smooth > 1:
            half = smooth // 2
            sums = [0.0]
            for value in power:
                sums.append(sums[-1] + value)
            power = [(sums[min(len(power), k + half + 1)] - sums[max(0, k - half)])
                     / (min(len(power), k + half + 1) - max(0, k - half)) for k in range(len(power))]
            curve = [10 * math.log10(max(value, 1e-3)) for value in power]
        reference = 10 * math.log10(max(sum(power) / len(power), sum(power[:12]) / len(power[:12]), 1e-3))
        weight = square_weight(rom, note[3], note[4], adsr, played, duty) if played is not None else 0.0
        return [c - reference for c in curve], weight
    if curves:
        # Every song on one scale: the loudest moment of each note's curve, weighed, against GG_TOP_DB.
        tops = []
        hits = {}
        # Estimate simultaneous backing from the source voices before arpeggiation and rounding.
        squares = [0.0] * total if 'S4' in chip_parts else []
        for name, group in chip_parts.items():
            drum_part = name == 'S4'
            line = sorted((n for v in group for n in by_voice.get(v, []) if is_drum(n) == drum_part), key=lambda n: n[:5])
            voicing = chord_voicing(song, name, line, parts,
                                    'bass' if name == NOISE_BASS else ('drum' if drum_part else None))
            lift = 0 if drum_part or name == NOISE_BASS else lift_of(line, voicing)
            top_pitch = max((note[4] for note in line), default=1)
            for note in line:
                if drum_part and str(note[3]) in drums_out:
                    continue
                length = clock(note[1] if drum_part else audible_of(note)) - clock(note[0])
                key = None if drum_part else (round(rom_song.semitones(parts[str(note[3])], note[4]))
                                              + chord_lift(parts[str(note[3])], voicing) + lift)
                relative, weight = contour(note, length, key, duty=1 / 16 if name == NOISE_BASS else 0.5,
                                           smooth=0 if drum_part else SMOOTH_CLOCKS)
                fixed_hit = False
                if drum_part:
                    # The noise is weighed by ear as a square is (noise_weight), so the scale reads the hit
                    # at the level it will play, not at the sample's own power.
                    adsr_ = tuple((note[8] or {}).get('adsr') or ()) or None
                    fixed = None if str(note[3]) in on_noise else \
                        4 + min(2, max(0, round(-math.log2(note[4] / top_pitch))))
                    mode, shift, white = noise_rate(band_of(rom, note, adsr_), clocked, fixed,
                                                    tonal_of(rom, note))
                    weight = noise_weight(rom, note[3], note[4], adsr_, shift, white)
                    fixed_hit = fixed is not None and 4 <= mode <= 6
                # With the note's own gain (level_of adds it too): a sample raised by gg_gains is what
                # clips, and a check blind to the gains would call a clipped song clean.
                gain = gains.get(f'{note[3]}@{name}', gains.get(str(note[3]), 0.0))
                level = peak_of(note) + parts[str(note[3])].get('gain', 0.0) + gain - weight
                start = clock(note[0])
                peak = level + max(relative)
                if fixed_hit:
                    attack = sum(10 ** ((level + r) / 10) for r in relative[:ATTACK_CLOCKS])
                    hits.setdefault(note[3], []).append((start, attack, peak))
                else:
                    tops.append(peak)
                    if not drum_part and start < len(squares):
                        for k, r in enumerate(relative[:total - start], start):
                            squares[k] += 10 ** ((level + r) / 10)
        for sample, attacks in hits.items():
            trims[sample] = _drum_trim(attacks, squares)
            tops.extend(peak - trims[sample] for _, _, peak in attacks)
        loudest = GG_TOP_DB
        if levels is not None:
            peak = max(tops, default=-200.0)
            levels.update(loudest=peak, over=max(0.0, peak - GG_TOP_DB))

    if NOISE_BASS in chip_parts and 'S4' in chip_parts:
        raise ValueError(f'Sound {song["logical"]}: the noise cannot play the drums ("S4") and the bass ("S3N") at once')
    if NOISE_BASS in chip_parts and 'S3' in chip_parts:
        raise ValueError(f'Sound {song["logical"]}: square 3 clocks the noise bass ("S3N"): it has no line of its own')
    if clocked and (NOISE_BASS in chip_parts or 'S3' in chip_parts):
        raise ValueError(f'Sound {song["logical"]}: square 3 clocks the noise ("gg_noise_clock"): '
                         'it has no line of its own')
    if clocked and 'S4' not in chip_parts:
        raise ValueError(f'Sound {song["logical"]}: gg_noise_clock without a noise part ("S4") to clock')
    # The noise bass is two parts: square 3 four octaves up without a sound, and the noise at its rate.
    plan = []
    for name, group in chip_parts.items():
        plan += [('S3', group, 'clock'), ('S4', group, 'bass')] if name == NOISE_BASS else [(name, group, None)]
    for name, group, role in plan:
        on_part[0] = name
        drum_part = name == 'S4' and role is None
        line = sorted((note for voice in group for note in by_voice.get(voice, []) if is_drum(note) == drum_part),
                      key=lambda n: n[:5])
        if drum_part:
            if drums_out:
                dropped = [note for note in line if str(note[3]) in drums_out]
                line = [note for note in line if str(note[3]) not in drums_out]
                if dropped and left_out is not None:
                    for sample in sorted(drums_out):
                        hits = sum(1 for note in dropped if str(note[3]) == sample)
                        if hits:
                            left_out.append(f'drum {sample} ({hits} hits): {drums_out[sample]}')
            if drums_on:
                where = {str(sample): str(part) for sample, part in drums_on.items()}
                line = [note for note in line if name in where.get(str(note[3]), name).split('+')]
            # The driver keys a drum voice again at no volume between the hits (the title's tambourine: two
            # silent re-keys after each hit). On the chip those would cut the hit short, where the source's
            # echo carries it on, so a hit that cannot be heard is left out and the one before it rings. The
            # measure is the loudest hit OF THAT SAMPLE (a quiet instrument sharing the line stays).
            loudest_hit = {}
            for note in line:
                loudest_hit[note[3]] = max(loudest_hit.get(note[3], -200.0), peak_of(note))
            line = [note for note in line if peak_of(note) > loudest_hit[note[3]] - SILENT_DB]
            if line:
                lines += _noise_part(song, line, parts, on_noise, total, rom, curves, peak_of, level_of,
                                     audible_of, contour, left_out, muted, clocked, trims)
                if clocked:
                    lines += _clock_part(line, total, rom)
                continue
            # No hit left: the part is a rest the song long, as any part without notes.
        lines += _tone_part(song, name, role, line, parts, total, loop, curves, level_of, audible_of, lift_of,
                            contour, envelopes, lifted, left_out, muted)
    # The PSG's quietest step is 28 dB under GG_TOP_DB (volume 1 of 15, 2 dB a step): a note whose level lies
    # under it throughout sounds nothing unless it is lifted to it (_reach). Say how many of each, and stop
    # where a part loses every note (on the Mega Drive the breath of 306 and 307 turned out nearly silent this
    # way, 2026-11-27).
    for name, (quiet, raised, count) in muted.items():
        if raised and left_out is not None:
            left_out.append(f'{name}: {raised} of {count} notes up to the PSG\'s quietest step '
                            f'(they lay within {FLOOR_REACH_DB:.0f} dB under it)')
        if quiet and left_out is not None:
            left_out.append(f'{name}: {quiet} of {count} notes further under the PSG\'s quietest step (silent)')
        if quiet == count:
            raise ValueError(f'Sound {song["logical"]}: every note of {name} is under the PSG\'s quietest step')
    # The title in ASCII: players on the console show it with their own font.
    head = ["'{", f'\tTitleName    =sound {song["logical"]}', '\tFormat       =VGM', '\tClockCount   =192', '}', '']
    # '@ E' in mml2vgm's long form: start volume, AR, its step, DR, its step, SL, SR, its step, RL, RR, its step.
    # The sustain's step is 0, so a held note stays at its level however long it is (the short form steps down
    # in the sustain too, 2 dB every SR clocks: the title's 85 s pad died away within 20 s; SR 0 would end
    # the envelope at once).
    shaped = [f"'@ E {number}, 15, 0, 15, 0, 1, 15, 255, 0, 0, {clocks}, 1"
              for clocks, number in sorted(envelopes.items(), key=lambda item: item[1])]
    # A song that `ends` (21, 遠い日の幻影, plays once and stops) has no loop point.
    conductor = ("'Cn1 T250 " + _length('r', total)) if song.get('ends') else \
        ("'Cn1 T250 " + (_length('r', loop) if loop else '') + ' L ' + _length('r', total - loop))
    return '\n'.join(head + shaped + ['', conductor] + lines) + '\n'


def _rows(name, header, body):
    """The part's MML rows: the header, then the body broken between commands, 180 characters at most."""
    out = [f"'{name} {header}"]
    chunk = ''
    for token in body.split(' '):
        if len(chunk) + len(token) > 180 and chunk:
            out.append(f"'{name} {chunk}")
            chunk = ''
        chunk += token
    if chunk:
        out.append(f"'{name} {chunk}")
    return out


def _noise_part(song, struck, parts, on_noise, total, rom, curves, peak_of, level_of, audible_of, contour,
                left_out, muted, clocked, trims):
    """The noise's rows: drum hits at one of the three fixed rates (w4, w5, w6 in mml2vgm: the highest, half
    and a quarter of it), chosen by pitch and limited by the sample's band, and the lines of the song's
    `gg_noise_samples` at the rate closest to the sample's own band.

    `clocked` (the song's `gg_noise_clock`): square 3 sets the rate instead, hit by hit (w7, white noise at
    square 3's tone), and _clock_part writes those tones."""
    if on_noise:
        # The driver doubles a line on two voices a moment apart (309's breathy line: the same note 0.12 s
        # later). The chip has one noise, so the pair becomes one note: the later one is left out where it
        # says the same thing, and the first keeps its own length.
        thinned, dropped = [], 0
        for note in struck:
            same = (thinned and str(note[3]) in on_noise and thinned[-1][3] == note[3]
                    and note[0] < audible_of(thinned[-1]) and note[4] == thinned[-1][4]
                    and peak_of(note) <= peak_of(thinned[-1]) + 1.0)
            if same:
                dropped += 1
                continue
            thinned.append(note)
        if dropped and left_out is not None:
            left_out.append(f'{dropped} notes the driver doubled a moment apart on another voice '
                            f'(the chip has one noise, so the pair is one note)')
        struck = thinned
    out, at, volume_now, mode_now = [], 0, None, None
    top = max(note[4] for note in struck)
    for index, note in enumerate(struck):
        start = clock(note[0])
        following = clock(struck[index + 1][0]) if index + 1 < len(struck) else total
        if following <= start:
            continue
        if start > at:
            out.append(_length('r', start - at))
        sustained = str(note[3]) in on_noise and rom is not None
        adsr_ = tuple((note[8] or {}).get('adsr') or ()) or None
        fixed = None if sustained else 4 + min(2, max(0, round(-math.log2(note[4] / top))))
        mode, shift, _white = noise_rate(band_of(rom, note, adsr_), clocked, fixed, tonal_of(rom, note))
        weight = noise_weight(rom, note[3], note[4], adsr_, shift, _white) if rom is not None else 0.0
        if mode != mode_now:
            out.append(f'w{mode}')
            mode_now = mode
        length = min(following - start, max(2, clock(audible_of(note)) - start))
        if curves:
            # The noise follows the sample's own envelope (held at one level it hissed on): a hit dies away,
            # and a line can rise from silence first (the breathy sample's slow attack), so the note ends at
            # the first silence after its loudest step and begins at the last silence before it.
            relative, _ = contour(note, length, toneless=sustained)
            trim = trims.get(note[3], 0.0) if not sustained and 4 <= mode <= 6 else 0.0
            base = 15 + (level_of(note, parts[str(note[3])]) - weight - trim) / STEP_DB
            raw = _reach([base + r / STEP_DB for r in relative], 1, 'S4', muted, rounded=True)
            steps = _steps([max(0, min(15, round(x))) for x in raw])
            peak = max(range(len(steps)), key=lambda index: steps[index][1])
            silent = next((begin for begin, volume in steps[peak:] if volume == 0), None)
            if silent is not None:
                steps = [step for step in steps if step[0] < silent]
                length = min(length, silent)
            while len(steps) > 1 and steps[0][1] == 0:
                steps = steps[1:]
            if not steps or steps[0][1] == 0:
                at = start                  # its rest is written: the part has reached its start
                continue
            if steps[0][0]:                 # the quiet start is a rest
                out.append(_length('r', steps[0][0]))
            if steps[0][1] != volume_now:
                out.append(f'v{steps[0][1]}')
            pieces = []
            for (begin, volume), until in zip(steps, [s[0] for s in steps[1:]] + [length]):
                if until > begin:
                    pieces.append((f'v{volume}' if pieces else '') + _length('o4c', until - begin))
                    volume_now = volume
            out.append('&'.join(pieces))
            at = start + length
            continue
        volume = max(1, min(15, round(15 + (level_of(note, parts[str(note[3])]) - weight) / STEP_DB)))
        if volume != volume_now:
            out.append(f'v{volume}')
            volume_now = volume
        out.append(_length('o4c', length))
        at = start + length
    if total > at:
        out.append(_length('r', total - at))
    return _rows('S4', 'T250 q0', ''.join(out).replace('w', ' w').replace('v', ' v'))


def _clock_part(line, total, rom):
    """Square 3's rows where it clocks the noise (`gg_noise_clock`): silent, at the tone each hit that takes
    the clock needs (noise_rate: a drum under the fixed rates, as periodic noise on the sample's own band).
    A hit that keeps a fixed rate leaves the tone where it was, so only the clocked hits write one."""
    out, at, octave_now, held = [], 0, None, None
    for index, note in enumerate(line):
        start = clock(note[0])
        following = clock(line[index + 1][0]) if index + 1 < len(line) else total
        if following <= start:
            continue
        adsr_ = tuple((note[8] or {}).get('adsr') or ()) or None
        mode, shift, _white = noise_rate(band_of(rom, note, adsr_), True, None, tonal_of(rom, note))
        if mode not in (3, 7):             # a fixed rate: square 3 has nothing to say for this hit
            continue
        key = max(PSG_LOWEST, min(119, round(69 + 12 * math.log2(max(shift, 1.0) / 440))))
        if key == held:                    # the tone stands until another hit needs another one
            continue
        if start > at:
            out.append(_length('r', start - at))
        octave = key // 12 - 2
        out.append(_length((f'o{octave}' if octave != octave_now else '') + NAMES[key % 12], following - start))
        octave_now, held, at = octave, key, following
    if total > at:
        out.append(_length('r', total - at))
    return _rows('S3', 'T250 q0 v0', ''.join(out).replace('o', ' o'))


def _tone_part(song, name, role, line, parts, total, loop, curves, level_of, audible_of, lift_of, contour,
               envelopes, lifted, left_out, muted):
    """A square's rows, or the noise bass's two (role 'clock': square 3 silent four octaves up; 'bass': the
    noise at its rate)."""
    out, at, voice_now, volume_now, octave_now = [], 0, None, None, None
    # A square may play one note of a sample that holds a chord (`gg_chord`): it sits that many semitones
    # above the note the driver plays, and the line is lifted over A2 from there.
    voicing = chord_voicing(song, name, line, parts, role)
    lift = {'clock': 48, 'bass': 0}.get(role, lift_of(line, voicing))
    tail = None              # the note before in the line: (its end, its last level, its gate, its fall a clock)
    if role == 'bass':
        out.append('w3')                   # periodic noise at square 3's rate
    # `gg_arrange` (by part): "fold" puts each note of a line below A2 into its lowest octave instead of lifting
    # the whole line (300's bass, F1-A#2, would have gone two octaves up into the guitar's register); "arpeggio"
    # plays notes that sound together in turn on the one channel (300's guitar strums two strings 28 ms apart:
    # on one square the second cut the first). Several at once joined by '+' ("arpeggio+fold": 344's voices 2
    # and 3 sound together and reach E1).
    arrange = song.get('gg_arrange', {}).get(name) if role is None else None
    arranged = set(arrange.split('+')) if arrange else set()
    if arranged - {'fold', 'arpeggio'}:
        raise ValueError(f'Sound {song["logical"]}: unknown arrangement {arrange!r} for {name}')
    chords = {}
    if 'fold' in arranged:
        lift = 0
        folded = sum(1 for n in line if round(rom_song.semitones(parts[str(n[3])], n[4])) < PSG_LOWEST)
        if folded and left_out is not None:
            left_out.append(f'{name}: {folded} notes folded into the octave above A2, one by one')
    if lift and lifted is not None and role is None:
        lifted[name] = lift // 12
    if 'arpeggio' in arranged:
        line, chords = _chords(line, lambda n: clock(audible_of(n)))
        if left_out is not None:
            left_out.append(f'{name}: {sum(len(c) for c in chords.values())} notes of {len(chords)} chords '
                            f'played in turn, {ARP_CLOCKS * 5} ms each')
    for index, note in enumerate(line):
        part = parts[str(note[3])]
        audible = audible_of(note)
        start, end = clock(note[0]), clock(audible)
        chord = chords.get(id(note))
        if chord:
            end = max(member[1] for member in chord)
        voiced = chord_lift(part, voicing)
        note_lift = lift + voiced
        if 'fold' in arranged:
            note_lift = voiced + 12 * max(0, -((round(rom_song.semitones(part, note[4])) + voiced
                                                - PSG_LOWEST) // 12))
        # A line plays one note at a time: the next note of the line ends this one.
        following = clock(line[index + 1][0]) if index + 1 < len(line) else total
        # A note that sounds past the end of the song's turn is not keyed off there: after the jump back it
        # sounds on, and the key-off of the same note a turn earlier, which lies after the loop point, ends it
        # (a note across the loop point is split there for that). Only where the same key crosses the loop
        # point in this part: without one the note would sound on and on.
        over = min(end, following) >= total and audible >= round(song['seconds'] * rom_song.DSP_RATE) - 64
        if over:
            key_now = round(rom_song.semitones(part, note[4]))
            over = any(clock(other[0]) < loop < min(clock(audible_of(other)),
                                                    clock(line[i + 1][0]) if i + 1 < len(line) else total)
                       and round(rom_song.semitones(parts[str(other[3])], other[4])) == key_now
                       for i, other in enumerate(line))
        end = min(end, following, total)
        if end <= start:
            # No length: the line's next note starts at the same clock (two voices keyed at once, merged on one
            # channel). Giving it a clock anyway put every later note a clock late: the title's square 2 ran 15
            # clocks past the song (2026-11-27).
            continue
        if start > at:
            out.append(_length('r', start - at))
        # The PSG has no envelope of its own: a software envelope holds the note and lets it fall after the
        # key-off, a 2 dB step every so many clocks.
        slope = sdsp_slope(note[8]['release'][1]) if note[8] and note[8]['release'] else 400.0
        number = envelopes.setdefault(max(1, min(255, round(CLOCKS * STEP_DB / slope))), len(envelopes))
        if number != voice_now:
            out.append(f' @{number} ')
            voice_now = number
        volume = max(1, min(15, round(15 + level_of(note, part) / STEP_DB)))
        moves = {}
        if role == 'clock':
            volume = 0                     # square 3 only sets the noise's rate
        elif curves:
            key_played = round(rom_song.semitones(part, note[4])) + note_lift
            relative, weight = contour(note, end - start, key_played, duty=1 / 16 if role == 'bass' else 0.5,
                                       smooth=SMOOTH_CLOCKS)
            base = 15 + (level_of(note, part) - weight) / STEP_DB
            levels_ = [base + r / STEP_DB for r in relative]
            if chord:
                # The chord's notes sound together in the source, each with its own attack and decay: the
                # channel plays at the sum of those that sound at each moment.
                power = [0.0] * (end - start)
                for m_start, m_end, member in chord:
                    m_part = parts[str(member[3])]
                    m_key = round(rom_song.semitones(m_part, member[4])) + chord_lift(m_part, voicing) + lift
                    if 'fold' in arranged:
                        m_key += 12 * max(0, -((m_key - lift - PSG_LOWEST) // 12))
                    m_relative, m_weight = contour(member, m_end - m_start, m_key, smooth=SMOOTH_CLOCKS)
                    m_base = 15 + (level_of(member, m_part) - m_weight) / STEP_DB
                    for k, r in enumerate(m_relative):
                        if 0 <= m_start - start + k < len(power):
                            power[m_start - start + k] += 10 ** ((m_base + r / STEP_DB) * STEP_DB / 10)
                levels_ = [10 * math.log10(max(x, 1e-9)) / STEP_DB for x in power]
            if tail is not None and start - tail[0] <= CURVE_CLOCKS:
                # The line is two voices in the source: the note before rings on under this one's attack (held
                # to its gate, then falling at its release). One channel plays their sum, so a legato note does
                # not restart from silence (every note of 342's melody did: a hiccup per note).
                levels_ = [_power_sum(x, tail[1] - tail[3] * max(0, start + k - tail[2]))
                           for k, x in enumerate(levels_)]
            levels_ = _reach(levels_, 1, name if role is None else NOISE_BASS, muted)
            steps = _steps([max(0.0, min(15.0, x)) for x in levels_])
            volume = steps[0][1]
            moves = {start + begin: v for begin, v in steps[1:]}
            released = note[8]['release'][1] if note[8] and note[8].get('release') else None
            tail = (end, levels_[min(len(levels_), end - start) - 1], clock(audible),
                    sdsp_slope(released) / CLOCKS / STEP_DB if released else 1e9)
        if volume != volume_now:
            out.append(f'v{volume}')
            volume_now = volume
        segments = _segments(part, note[4], note[6], start, end, lift=note_lift if curves and role != 'bass' else None)
        if chord:
            segments = _arpeggio(chord, parts, start, end, lift, 'fold' in arranged, voicing)
            note_lift = lift                 # the chord's keys come back folded note by note
        for begin in moves:
            if start < begin < end and all(at != begin for at, _, _ in segments):
                before = [segment for segment in segments if segment[0] < begin][-1]
                segments = sorted(segments + [(begin, before[1], before[2])])
        if start < loop < end and all(at != loop for at, _, _ in segments):
            before = [segment for segment in segments if segment[0] < loop][-1]
            segments = sorted(segments + [(loop, before[1], before[2])])
        text = []
        for (begin, key, shift), until in zip(segments, [s[0] for s in segments[1:]] + [end]):
            if until <= begin:
                continue
            # mml2vgm's octaves against MIDI's: the SN76489's o3a is 440 Hz.
            key += note_lift
            if role == 'bass':
                key, shift = 60, 0                 # the noise's own note does not matter: square 3 sets it
            octave = key // 12 - 2
            name_text = (f'o{octave}' if octave != octave_now else '')
            if begin in moves and moves[begin] != volume_now:
                name_text += f'v{moves[begin]}'      # after the octave: a row breaks only before one
                volume_now = moves[begin]
            name_text += NAMES[key % 12]
            octave_now = octave
            if shift and curves:
                name_text += f'\\{shift}\\'
            text.append(_length(name_text, until - begin))
        out.append('&'.join(text) + ('&' if over else ''))
        at = end
    if total > at:
        out.append(_length('r', total - at))
    body, width = ''.join(out), 0
    rows = [f"'{name} T250 q0 EON"]
    row = []
    for token in body.replace(' @', '\n@').replace(' v', '\nv').split('\n'):
        # Break the line between commands; a part's rows continue one another.
        for piece in _pieces(token):
            if width + len(piece) > 180 and row:
                rows.append(f"'{name} " + ''.join(row))
                row, width = [], 0
            row.append(piece)
            width += len(piece)
    if row:
        rows.append(f"'{name} " + ''.join(row))
    return rows


def _chords(line, gate):
    """The line with the notes that sound together merged: (line, {id(first note): [(start, end, note)]}),
    in clocks. A note joins the chord before it where it starts before that chord's last gate."""
    out, chords, members, until = [], {}, [], -1
    for note in line:
        start, end = clock(note[0]), gate(note)
        if members and start < until:
            members.append((start, end, note))
            until = max(until, end)
            continue
        if len(members) > 1:
            chords[id(members[0][2])] = members
        members, until = [(start, end, note)], end
        out.append(note)
    if len(members) > 1:
        chords[id(members[0][2])] = members
    return out, chords


def _arpeggio(chord, parts, start, end, lift, fold=False, voicing=None):
    """[(clock, key, period shift)]: the notes of a chord that sound at each moment, in turn. fold: each note
    below A2 is folded into the octave above it, by itself (its key comes back folded; `lift` is the part's).
    voicing: the part plays this member of a chord-holding sample, which every note carries."""
    out, k = [], 0
    for at in range(start, end, ARP_CLOCKS):
        sounding = [m for m in chord if m[0] <= at < m[1]] or [min(chord, key=lambda m: abs(m[0] - at))]
        member = sounding[k % len(sounding)]
        m_part = parts[str(member[2][3])]
        heard = rom_song.semitones(m_part, member[2][4]) + chord_lift(m_part, voicing)
        key = round(heard)
        if fold:
            folded = 12 * max(0, -((key - PSG_LOWEST) // 12))
            key, heard = key + folded, heard + folded
        base = psg_period(key + lift)
        shift = round(base * (2 ** (-(heard - key) / 12) - 1))
        if not out or out[-1][1:] != (key, shift):
            out.append((at, key, shift))
        k += 1
    return out or [(start, round(rom_song.semitones(parts[str(chord[0][2][3])], chord[0][2][4])), 0)]


def _reach(levels, count, name, muted, rounded=False):
    """The note's levels (in volume steps), with a note under the quietest step lifted to it where it lies within
    FLOOR_REACH_DB, and counted in muted[name]: [silent, lifted, notes]. rounded: the part rounds each level
    before it steps them (the noise), so a note is silent as it would play there."""
    tally = muted.setdefault(name, [0, 0, 0])
    tally[2] += count
    top = max(levels) if levels else 0.0
    played = [max(0, min(15, round(x))) for x in levels] if rounded else [max(0.0, min(15.0, x)) for x in levels]
    if not levels or any(v for _, v in _steps(played)):
        return levels
    if top >= 1 - FLOOR_REACH_DB / STEP_DB:
        tally[1] += count
        return [x + 1 - top for x in levels]
    tally[0] += count
    return levels


def _steps(levels):
    """[(clock, volume)] where a volume changes, from a level (in volume steps) a clock: at most every
    CURVE_CLOCKS clocks, and only where the level has moved STEP_HOLD of a step past the volume (a level
    hovering between two steps would flicker between them)."""
    out = [(0, round(levels[0]))]
    for k, level in enumerate(levels):
        if abs(level - out[-1][1]) >= STEP_HOLD and round(level) != out[-1][1] and k - out[-1][0] >= CURVE_CLOCKS:
            out.append((k, round(level)))
    return out


def _power_sum(a, b):
    """Two levels in volume steps (2 dB each) sounding together."""
    return 10 * math.log10(10 ** (a * STEP_DB / 10) + 10 ** (b * STEP_DB / 10)) / STEP_DB


def _pieces(text):
    """A row's commands, cut where a row may break: before a rest or a note that follows a rest or note end."""
    out, current = [], ''
    for index, char in enumerate(text):
        if char in 'ro' and current and current[-1].isdigit() and (index == 0 or text[index - 1] != '&'):
            out.append(current)
            current = ''
        current += char
    if current:
        out.append(current)
    return out


def compile_vgm(text, output, compiler):
    """Write OUTPUT.gwi and run mml2vgm's console compiler (mvcx64) on it: OUTPUT.vgm. Returns its report."""
    output = Path(output)
    source = output.with_suffix('.gwi')
    source.write_text(text, encoding='utf-8-sig')
    result = subprocess.run([str(compiler), source.name], cwd=source.parent, capture_output=True, text=True,
                            env={'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'DOTNET_NOLOGO': '1', 'PATH': '/usr/bin:/bin',
                                 'HOME': str(Path.home())})
    report = result.stdout + result.stderr
    if result.returncode or ' Errors : 0' not in report or not output.with_suffix('.vgm').is_file():
        raise ValueError(f'mml2vgm failed on {source}:\n{report[-2000:]}')
    return report
