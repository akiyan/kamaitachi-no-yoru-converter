#!/usr/bin/env python3
"""A song of the ROM's driver as MML for mml2vgm, one part for each line the driver plays.

The driver plays every line on a voice of its own: a voice sounds one note at a time, and keeps its
role (the bass, the melody, the pad) while the sample it plays changes from section to section. Some
lines take two voices in turn so that a note rings on under the next. rom_song.trace() records what
each voice does; gwi() writes it as mml2vgm's MML (https://github.com/kuma4649/mml2vgm), where a
part is a channel of the sound chip and plays one note at a time as well:

- the song's `gains` (`gg_gains` for the Game Gear) lift or lower a sample's notes in dB, by sample or by "sample@part", where a
  chip's voice carries it differently from the source's (a tambourine may sound on the PSG's noise and
  on the DAC at once, each at its own level);
- the song's `pcm_samples` are the samples it plays on the DAC at their own pitch, beside the drums;
  a drum part named "S4" plays on the PSG's noise instead, where the chip's PCM cannot carry the sound
  (a tambourine's 6-12 kHz lies above what 13-14 kHz PCM holds); the song's `drums_on` says, by sample,
  which of the two (or both) each drum goes to;
- the table entry's `md_parts` gives the YM2612 channel ("F1" to "F5") or PSG channel ("S1" to "S3")
  of each driver voice, or of the two voices of a line that goes on one channel. The YM2612's sixth
  channel is the DAC and stays free for PCM: the game's sound effects (2026-11-26, the user's rule)
  and the song's drums ("F6" for a voice that plays the drum samples);
- a note's voice is its sample's (`fm` in the part, or the song's `fm_voices` by sample), from
  data/audio/md-fm-voices.json;
- a note has the envelope the driver gives it: held at its level while the key is down where the
  S-DSP's sustain rate is 0 at the key-on, ended where the driver sets a faster sustain rate (the
  note's gate time: the key-off only comes just before the voice's next note), and released at the
  YM2612 rate that falls about as fast;
- a note's volume is its output under the song's loudest note, 0.75 dB a step as the YM2612's
  total level (2 dB on the PSG), plus the part's `gain`; a Mega Drive jingle's is under the effects'
  scale instead (`top_db`, MD_JINGLE_UNITY_DB);
- the pitch moves the driver makes within a note (vibrato, slides) are tied notes with a pitch
  shift, which mml2vgm writes as frequency changes without a key-off;
- time is 5 ms clocks (ClockCount 192, tempo 250); the conductor part holds the song's length and
  the point it loops from. A note that sounds across the end of the turn is left keyed on there, and
  a note across the loop point is split at it, so that the sound goes on through the jump and ends
  where the same note ended a turn before.

No notes are kept in the repository: the MML is made from the user's ROM at build time.
"""
import json
import math
import re
from pathlib import Path
import subprocess

import mml2vgm as mml2vgm_pin  # noqa: E402  (FORCE_XGM2_PCM)
import rom_song

ROOT = Path(__file__).resolve().parents[2]
VOICES = ROOT / 'data/audio/md-fm-voices.json'
CLOCKS = 200                  # clocks a second: ClockCount 192 at tempo 250 (192 x 250 / 240)
LONGEST = 768                 # clocks of one note or rest command; longer ones are tied
NAMES = ('c', 'c+', 'd', 'd+', 'e', 'f', 'f+', 'g', 'g+', 'a', 'a+', 'b')
# mml2vgm's F-numbers of the YM2612 (fnum/FNUM_YM2612.txt, the table in use), c to b.
FNUM = (0x283, 0x2A8, 0x2D2, 0x2FD, 0x32A, 0x35B, 0x38E, 0x3C4, 0x3FE, 0x43B, 0x47B, 0x4BF)
FM_STEP_DB, PSG_STEP_DB = 0.75, 2.0
# The SN76489's lowest tone: a 10-bit period at 3.58 MHz / 32 goes down to 109 Hz, so A2 (110 Hz, period
# 1017). A line that goes lower plays whole octaves up (the bass of a Game Gear song, say).
PSG_LOWEST = 45
# A gg_parts line named "S3N" is a bass on the noise: periodic noise clocked by square 3, which sounds 16 times
# lower than square 3's tone (the Game Gear's 16-bit noise register; measured in libvgm 2026-11-26: square 3 at
# 1748 Hz, the noise at 109.2 Hz). Square 3 plays the line four octaves up without a sound, so the bass goes
# below A2 without being lifted; the line takes square 3 and the noise. Its tone is a pulse of 1/16.
NOISE_BASS = 'S3N'
# A parts line named "S3W" is a line on the WHITE noise clocked by square 3 (the SN76489's noise mode 3),
# for a sample whose pitch moves: the three fixed rates cannot follow it, and the user asked for this
# (2026-11-28). Square 3 makes no sound and only sets the rate, and it needs no line of its own: mml2vgm's
# `wf` writes square 3's period straight from the noise's own part (2026-11-29).
NOISE_PITCHED = 'S3W'
# The converter chooses the clock itself wherever it pays (the user's rule, 2026-11-29: use this from now
# on, on everything it fits). An "S4" line moves to the clock when the three fixed rates miss the source's
# band by more than NOISE_CLOCK_MISS semitones at some note: the rates stand 7.8 semitones apart and hold
# 911 to 2493 Hz alone, where the clock reaches 130 Hz to 10.3 kHz a semitone at a time, which is as fine
# as the sample's own band is known. Under that the two are the same and the fixed rates keep the line,
# which leaves square 3's period free. Naming "S3W" asks for the clock whatever the measure says.
NOISE_CLOCK_MISS = 1.0
PSG_CLOCK = 3579545           # the SN76489's clock on both the Mega Drive and the Game Gear
# The noise's mean frequency against square 3's period, measured in libvgm the same way a sample's is
# (2026-11-28). It is the fixed rates' band at 32 times the period - period 16 is w4's 2498 Hz, 32 w5's
# 1500 and 64 w6's 902 - and it reaches from 130 Hz (period 1023) to 10.3 kHz (period 1), where the three
# fixed rates hold 911 to 2493 Hz alone. The band does not simply double with the clock (the noise's own
# shape bends it), so the periods are kept as measured and read between.
NOISE_PERIODS = ((1, 10325.0), (2, 9456.0), (4, 6838.0), (8, 4168.0), (16, 2498.0), (24, 1858.0),
                 (32, 1500.0), (48, 1112.0), (64, 902.0), (80, 778.0), (100, 665.0), (128, 548.0),
                 (150, 487.0), (200, 391.0), (256, 320.0), (300, 300.0), (400, 246.0), (512, 203.0),
                 (600, 185.0), (800, 150.0), (1023, 130.0))
# The Game Gear's songs share one scale, so that they keep the source's balance with each other (each scaled
# to its own loudest moment, song 342 came out 4 dB over the title against the source): this level of a
# note, on the trace's scale, plays at the PSG's full volume. The title's loudest moment is at -18.6 dB; a
# song that goes over it is reported (levels['over']), not left to clip unseen.
GG_TOP_DB = -18.0
PSG_LEVEL_DB = -6.0           # a square wave stands out against an FM voice at the same level: the PSG plays this much lower
# A Mega Drive jingle (a short song the story starts as a sound effect, played in place of that effect's PCM
# where no BGM plays: md_music, the table's `jingles`) is not scaled to its own loudest note but put on the
# effects' scale: where a BGM plays the same sound is its PCM, and the two are one sound of the source, so they
# should be as loud as each other. This level of a note, on the trace's scale, plays at the YM2612's top volume
# when the effects' PCM has no gain; the PCM's gain (data/audio/pcm-levels.json `gain_db`) comes off it, so the
# jingle moves with the effects (md_music.jingle_top_db: a gain of 9 dB puts the top at -16 dB).
# Measured 2026-12-15 on 58 疑問音 with ops scripts/md_jingle_levels.py, which plays a build's jingle song and
# its PCM through XGM2 in BlastEM (akiyan/kamaitachi-ops#83): scaled to its own loudest note (-24.6 dB) the song
# was 8.8 LU louder than its PCM (the loudest 400 ms: -16.7 against -25.5 LUFS; the peak -5.8 against
# -17.8 dBFS), and in the two scenes where it plays with no BGM it stood 4-5 dB over everything else the Mega
# Drive plays, where the source's stays under its other loud sounds. On this scale the song is 0.8 LU over its
# PCM (-24.8 LUFS, the peak -14.4 dBFS): as near as the total level's 0.75 dB steps come.
MD_JINGLE_UNITY_DB = -7.0


def clock(at):
    return round(at / rom_song.DSP_RATE * CLOCKS)


# DSP samples between the S-DSP envelope's steps at each rate; a falling envelope loses 1/256 of itself a step.
SDSP_PERIOD = (0, 2048, 1536, 1280, 1024, 768, 640, 512, 384, 320, 256, 192, 160, 128, 96, 80, 64, 48, 40, 32, 24,
               20, 16, 12, 10, 8, 6, 5, 4, 3, 2, 1)


def sdsp_slope(sustain_rate):
    """dB a second that the S-DSP's envelope falls at a sustain rate (1-31)."""
    seconds = 256 * SDSP_PERIOD[sustain_rate] / 32000           # the time the level takes to fall by 1/e (8.7 dB)
    return 8.686 / seconds


def release_for(slope):
    """The YM2612 release rate (1-15) that falls about `slope` dB a second."""
    # Measured on the YM2612 (libvgm, 2026-11-26): a release falls 11.4 dB a second at RR 4 and twice as
    # fast for each step up (23 at 5, 46 at 6, 91 at 7, 181 at 8, 364 at 9).
    return max(1, min(15, round(4 + math.log2(slope / 11.4))))


def release_rate(sustain_rate):
    """The YM2612 release rate (0-15) that falls about as fast as the S-DSP's sustain rate (1-31)."""
    return release_for(sdsp_slope(sustain_rate))


# The S-DSP's key-off is a linear fall to silence in about 8 ms (decoder/tools/sdsp.py: KOFF puts the
# voice in RELEASE), so a note the driver only keys off - with no faster sustain rate set while it sounds -
# ends there instead of ringing on at the FM voice's own release.
KEY_OFF_RELEASE = release_for(8.686 / 0.008)


def decay_rate(slope):
    """The YM2612 decay or sustain rate (0-31) that falls about `slope` dB a second.

    Measured in libvgm (2026-11-27, one note a rate, AR 31 and SL 15, the time to fall 30 dB): the fall
    doubles every TWO rate steps, not every step - 39 dB/s at rate 12, 75 at 14, 151 at 16, 319 at 18,
    625 at 20, 1,304 at 22. (A release rate doubles every step, since its own rate counts twice: 11.4 dB/s
    at RR 4. Taking the release's law for the decay made every note fall 4 to 30 times too slowly, so the
    mallets of 310 変な場面 rang on where the source plays single notes with silence between them.)
    """
    return max(0, min(31, round(12 + 2 * math.log2(max(slope, 1.0) / 39.0))))


def decay_of(adsr):
    """(DR, SR, SL) of the YM2612 that fall as the S-DSP's ADSR does: its decay to the sustain level and
    its sustain rate; its sustain level counts 3 dB steps."""
    adsr1, adsr2 = adsr
    rate = decay_rate
    decay = rate(sdsp_slope((adsr1 >> 4 & 7) * 2 + 16))
    level = max(0, min(14, round(-20 * math.log10(((adsr2 >> 5) + 1) / 8) / 3)))
    sustain = rate(sdsp_slope(adsr2 & 0x1F)) if adsr2 & 0x1F else 0
    return decay, sustain, level


_MEASURED = {}


FALL_DB = 30.0                # the fall both sides are measured by: the chip's rates and a sample's own


def measured_decay(rom, sample, pitch, adsr, tools=ROOT / 'decoder/tools'):
    """(DR, SR, SL) of the YM2612 for a note as it really falls: the ROM's sample (many fall by themselves,
    a plucked or struck sound recorded with its decay, and some simply end) under the driver's ADSR,
    rendered at the note's pitch.

    The measure is the one the chip's rates were measured by: the time from the note's loudest 10 ms to
    FALL_DB under it. An average slope over a fixed window instead read 515 dB/s for the mallet of 310
    変な場面, which holds its level for 120 ms and then stops with its sample.
    """
    import sys
    key = (sample, round(12 * math.log2(pitch) / 6), adsr)       # by half octaves
    if key not in _MEASURED:
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        wave_ = render_sample(rom, sample, pitch, adsr[0], adsr[1], None, seconds=2.0)
        step = round(0.01 * rom_song.DSP_RATE)
        levels = []
        for at in range(0, max(1, len(wave_) - step), step):
            part = wave_[at:at + step]
            levels.append(10 * math.log10(max(sum(v * v for v in part) / len(part), 1e-3)))
        if not levels:
            _MEASURED[key] = (0, 0, 0)
            return _MEASURED[key]
        top = max(levels)
        peak = levels.index(top)
        fell = next((index for index in range(peak, len(levels)) if levels[index] <= top - FALL_DB), None)
        if fell is None:
            # It does not fall that far while it sounds: the slope it does have, or no decay at all.
            slope = (top - levels[-1]) / max(0.01, (len(levels) - 1 - peak) * 0.01)
        else:
            slope = FALL_DB / max(0.01, (fell - peak) * 0.01)
        _MEASURED[key] = (decay_rate(slope), 0, 15) if slope > 3 else (0, 0, 0)
    return _MEASURED[key]


PSG_CLOCK = 3579545
CURVE_CLOCKS = 3              # a PSG volume step at most every 15 ms (the Game Gear plays a frame each 16.7 ms)
SMOOTH_CLOCKS = 12            # a melodic note's level is averaged over 60 ms: its envelope, not its texture
STEP_HOLD = 0.75              # of a volume step the level must move before the volume follows
_CURVES = {}
_WEIGHTS = {}


def note_curve(rom, sample, pitch, adsr, clocks, period, tools=ROOT / 'decoder/tools'):
    """The note's level in dB for each clock (5 ms) from its key-on, at least `clocks` of them: the ROM's
    sample rendered at the note's pitch under the driver's ADSR (held), the RMS over two of its periods
    (`period` in DSP samples). The source's notes are not flat: the title's low pad swells by 10 dB every
    4.4 s inside one 85 s note, a music box or a piano dies away."""
    import sys
    import numpy as np
    key = (sample, pitch, adsr)
    have = _CURVES.get(key)
    if have is None or len(have) < clocks:
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        seconds = min(120.0, max(0.3, clocks * 1.25 / CLOCKS + 0.1))
        wave_ = np.asarray(render_sample(rom, sample, pitch, *(adsr or (None, None)), None, seconds=seconds), float)
        if wave_.ndim > 1:
            wave_ = wave_.mean(1)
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


def square_weight(rom, sample, pitch, adsr, played, duty=0.5, tools=ROOT / 'decoder/tools'):
    """dB a square wave at MIDI key `played` sounds louder to the ear (ear_weighting) than the sample at its
    pitch, at the same power: the Game Gear's notes are that much lower. A low pad lifted an octave onto
    a square (the title's 62 Hz pad: +3.7 dB) is far brighter than the sample; a near-sine lead is even.
    duty: of a pulse instead of a square (the periodic noise is a pulse of 1/16)."""
    import sys
    import numpy as np
    key = (sample, round(12 * math.log2(max(pitch, 1))), played, duty)
    if key not in _WEIGHTS:
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        wave_ = np.asarray(render_sample(rom, sample, pitch, *(adsr or (None, None)), None, seconds=0.6), float)
        if wave_.ndim > 1:
            wave_ = wave_.mean(1)
        body = wave_[len(wave_) // 6:]
        t = np.arange(16384) / rom_song.DSP_RATE
        square = ((440 * 2 ** ((played - 69) / 12) * t) % 1 < duty).astype(float)
        _WEIGHTS[key] = ear_weighting(square, rom_song.DSP_RATE) - ear_weighting(body, rom_song.DSP_RATE) \
            if np.abs(body).max() > 1 else 0.0
    return _WEIGHTS[key]


def psg_period(key):
    return PSG_CLOCK / (32 * 440 * 2 ** ((key - 69) / 12))


def voice_text(number, voice, held, release=None, decay=None):
    """An '@ F' definition. held: no decay while the key is down; release: the release rate of the
    operators that sound (the others keep theirs), or the voice's own; decay: (DR, SR, SL) of the
    operators that sound, from the source's envelope."""
    out = [f"'@ F {number}", '   AR  DR  SR  RR  SL  TL  KS  ML  DT']
    carriers = {0: (4,), 1: (4,), 2: (4,), 3: (4,), 4: (2, 4), 5: (2, 3, 4), 6: (2, 3, 4), 7: (1, 2, 3, 4)}[voice['alg']]
    for index, op in enumerate(voice['op'], 1):
        dr, sr, sl = (0, 0, 0) if held else (op['dr'], op['sr'], op['sl'])
        # The source's decay goes to the carriers that hold their level on their own. A carrier that
        # already falls keeps its own fall, because that fall is the voice: in bass_punch the fundamental
        # holds while a stack on the 15th partial dies in 30 ms, which is that synth bass's bite, and
        # handing it the sample's own 14 dB/s left it ringing on — 29's bass then stood 3.5 dB over the
        # source at 1-2 kHz (2026-11-28). A carrier with no decay phase (no sustain rate, and nothing to
        # decay to) is the one that holds the note flat where the source's dies away.
        if decay is not None and not held and index in carriers and not (op['sr'] or (op['dr'] and op['sl'])):
            dr, sr, sl = decay
        rr = release if release is not None and index in carriers else op['rr']
        out.append("'@ %03d,%03d,%03d,%03d,%03d,%03d,%03d,%03d,%03d" % (
            op['ar'], dr, sr, rr, sl, op['tl'], op['ks'], op['ml'], op['dt']))
    out.append("'@ %03d,%03d" % (voice['alg'], voice['fb']))
    return '\n'.join(out)


def _length(text, clocks):
    """`text` (a note with its shift, or 'r') for `clocks`, tied where it is longer than a command takes."""
    out = []
    while clocks > 0:
        step = min(clocks, LONGEST)
        out.append(f'{text}#{step}')
        clocks -= step
    return ('' if text == 'r' else '&').join(out)


def _segments(part, pitch, moves, start, end, psg_lift=None):
    """[(clock, key, F-number shift)] of a note: its pitch at the key-on and after each move. psg_lift: the
    shift is the SN76489's tone period's instead (mml2vgm adds it to the period: up is lower), the line
    played that many semitones up."""
    out = []
    for at, value in [(start, pitch)] + [(clock(t), p) for t, p in moves]:
        at = max(start, min(at, end))
        heard = rom_song.semitones(part, value)
        key = round(heard)
        if out and abs(heard - out[0][1]) < 1.0:
            key = out[0][1]                   # a vibrato stays on the note's key; a slide moves to the next
        if psg_lift is not None:
            base = psg_period(key + psg_lift)
            shift = round(base * (2 ** (-(heard - key) / 12) - 1))
        else:
            base = FNUM[key % 12]
            shift = round(base * (2 ** ((heard - key) / 12) - 1))
        if out and out[-1][0] == at:
            out.pop()
        if not out or (key, shift) != out[-1][1:]:
            out.append((at, key, shift))
    return out


# The output formats: the YM2612's part names, the chip's name in a PCM definition, the PCM's sampling rate.
# 'GG': the Game Gear's SN76489 alone (gg_parts: squares "S1" to "S3", the noise "S4"); a VGM that
# converter/gg/gg_music.py turns into the runtime's PSG stream.
# `pcm` is the song's first PCM line (the YM2612's sixth channel, its DAC) and `pcm2` a second one, which
# the XGM drivers mix on the Z80 (mml2vgm's "fmpcm" channels: XGM has 4 PCM channels, XGM2 three, and the
# game's effects take the rest). A plain VGM is the chip alone, which has one DAC, so it has no second line
# and the parts named for it are left out of the VGM `check` measures.
# `half`: the driver plays a sample at half the rate where it is told to (XGM2 has 13.3 and 6.65 kHz, and a
# VGM is written sample by sample); XGM (v1) plays all its PCM at one rate, so there a sample that would be
# halved keeps the rate and is only band-limited, to sound as the game's does.
FORMATS = {'VGM': dict(fm='F%d', pcm='F6', pcm2=None, chip='OPN2', rate=8000, half=True, head=[]),
           'GG': dict(fm=None, pcm=None, pcm2=None, chip=None, rate=None, head=[], parts='gg_parts', psg_db=0.0,
                      gains='gg_gains'),
           'XGM': dict(fm='E%02d', pcm='E06', pcm2='E10', chip='OPN2X', rate=14000, half=False,
                       head=['\tXGMBaseFrame =NTSC']),
           'XGM2': dict(fm='E%02d', pcm='E06', pcm2='E10', chip='OPN2X2', rate=13300, half=True,
                        head=['\tXGMBaseFrame =NTSC'])}
PCM_PARTS = ('F6', 'F7')      # md_parts names for the PCM lines: the DAC, and the driver's second channel
# The mean frequency of the PSG's white noise at mml2vgm's three rates (w4, w5, w6), measured on the
# Mega Drive's SN76489 (libvgm, 2026-11-26): its energy sits between about 100 Hz and 4 kHz.
NOISE_CENTRES = (2493.0, 1507.0, 911.0)
_CENTROID = {}


def noise_centroid(rom, sample, pitch, adsr, tools=ROOT / 'decoder/tools'):
    """The power-weighted mean frequency of the ROM's sample played at `pitch` under `adsr`.

    Rendered by half octaves and scaled to the pitch asked for: playing a sample faster moves every
    frequency in it by the same ratio, so the mean moves with the pitch. Without the scaling the band
    stepped by half octaves, which is coarse for a line whose noise follows its pitch ("S3W").
    """
    import sys
    key = (sample, round(12 * math.log2(max(pitch, 1)) / 6), adsr)       # by half octaves
    if key not in _CENTROID:
        import numpy as np
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        wave_ = np.array(render_sample(rom, sample, pitch, *(adsr or (None, None)), None, seconds=0.5), dtype=float)
        if len(wave_) < 256:
            _CENTROID[key] = (NOISE_CENTRES[0], pitch)
        else:
            size = len(wave_) // 2 * 2
            power = np.abs(np.fft.rfft(wave_[:size] * np.hanning(size))) ** 2
            frequency = np.fft.rfftfreq(size, 1 / rom_song.DSP_RATE)
            keep = frequency > 30
            total_power = power[keep].sum()
            _CENTROID[key] = (float((power[keep] * frequency[keep]).sum() / total_power)
                              if total_power else NOISE_CENTRES[0], pitch)
    centroid, rendered = _CENTROID[key]
    return centroid * max(pitch, 1) / max(rendered, 1)


def noise_clock_period(centroid):
    """Square 3's period that puts the noise's mean frequency at `centroid`, with no sound of its own.

    The noise takes its rate from square 3's counter (NOISE_PERIODS), and mml2vgm's `wf` writes that
    period straight to the chip from the noise's own part ("DCSG Ch3周波数直接指定(0 - 1023)"). The period
    is read between the measured points in log-log. Playing a note on square 3 instead would have gone
    through mml2vgm's note-to-period table, which is eight octaves whose top is a stretched ramp (two
    semitones share a period there) and whose lowest rows pass the chip's ten bits, so a hit's 6.9 kHz
    band was out of reach that way (2026-11-29).
    """
    points = NOISE_PERIODS
    want = math.log(max(min(centroid, points[0][1]), points[-1][1]))
    period = float(points[-1][0])
    for (low, high_hz), (high, low_hz) in zip(points, points[1:]):
        if math.log(low_hz) <= want <= math.log(high_hz):
            share = (want - math.log(high_hz)) / (math.log(low_hz) - math.log(high_hz))
            period = math.exp(math.log(low) + share * (math.log(high) - math.log(low)))
            break
    return max(1, min(1023, round(period)))


def noise_fixed_miss(rom, line):
    """The semitones by which the closest fixed rate misses the source's band, at a line's worst note.

    What the clock mends: where this is more than NOISE_CLOCK_MISS, square 3 puts the noise where the
    sample has it (noise_clock_key) and the fixed rates cannot.
    """
    worst = 0.0
    for note in line:
        adsr = tuple((note[8] or {}).get('adsr') or ()) or None
        band = max(noise_centroid(rom, note[3], note[4], adsr), 1.0)
        worst = max(worst, min(abs(12 * math.log2(centre / band)) for centre in NOISE_CENTRES))
    return worst


def noise_mode(rom, sample, pitch, adsr):
    """mml2vgm's noise rate (4 to 6) whose band sits closest to the sample's own."""
    centroid = max(noise_centroid(rom, sample, pitch, adsr), 1.0)
    return 4 + min(range(3), key=lambda index: abs(math.log2(NOISE_CENTRES[index] / centroid)))
PCM_STEP_DB = 2.0             # drum hits of one sample and pitch share a PCM instrument within this
# The DAC has no volume of its own, so each level of a sample is a PCM instrument of its own. The user's
# rule (2026-11-26): hits of one sample and pitch take one instrument, and two only where their levels are
# far apart (PCM_LEVEL_SPREAD), never more. PCM_HIGHS_DB: a sample with less than this much of its power
# above the half rate's Nyquist plays at half the rate, which halves its bytes.
PCM_LEVEL_SPREAD = 6.0
PCM_HIGHS_DB = -20.0
_HIGHS = {}


def pcm_levels(levels):
    """The one or two levels (dB) that stand for the hits of one sample and pitch."""
    levels = sorted(levels)
    if len(levels) < 2 or levels[-1] - levels[0] <= PCM_LEVEL_SPREAD:
        return [sum(levels) / len(levels)] if levels else []

    def spread(group):
        middle = sum(group) / len(group)
        return sum((value - middle) ** 2 for value in group)
    cut = min(range(1, len(levels)), key=lambda index: spread(levels[:index]) + spread(levels[index:]))
    return [sum(group) / len(group) for group in (levels[:cut], levels[cut:])]


_TONE = {}


def tonality(rom, sample, pitch, tools=ROOT / 'decoder/tools'):
    """How well the ROM's sample at `pitch` fits one pitch: the share of its power that sits on the
    harmonics of the fundamental that fits best (1.0 a clean harmonic series, near 0 noise or partials
    at ratios no fundamental explains).

    A sample under TONELESS has no pitch to put on an FM voice, which makes a whistle of it: it belongs
    on the PSG's noise, its volume following the source's envelope (`noise_samples`). The sample's own
    autocorrelation is not the measure: one strong partial makes it high while the sound has no pitch
    (the breathy sample 18 reads 0.86 there and its partials are at 180, 203, 309 and 332 Hz).
    """
    import sys
    key = (sample, round(12 * math.log2(max(pitch, 1)) / 6))             # by half octaves
    if key not in _TONE:
        import numpy as np
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        wave_ = np.array(render_sample(rom, sample, pitch, seconds=0.5), dtype=float)
        if len(wave_) < 4096:
            _TONE[key] = 0.0
            return _TONE[key]
        size = len(wave_) // 2 * 2
        power = np.abs(np.fft.rfft(wave_[:size] * np.hanning(size))) ** 2
        frequency = np.fft.rfftfreq(size, 1 / rom_song.DSP_RATE)
        total = power[frequency > 30].sum()
        if not total:
            _TONE[key] = 0.0
            return _TONE[key]
        best = 0.0
        # 20 Hz to 2.6 kHz, a twelfth of an octave a step: a bass played an octave down has its fundamental
        # under 40 Hz, and a scan that starts there finds only its upper partials and reads as noise.
        for step in range(0, 121):
            base = 20 * 2 ** (step / 12)
            share = 0.0
            for harmonic in range(1, 11):
                middle = base * harmonic
                if middle > frequency[-1]:
                    break
                share += power[(frequency > middle * 0.97) & (frequency < middle * 1.03)].sum()
            best = max(best, share / total)
        _TONE[key] = float(best)
    return _TONE[key]


# Under this a sample has no pitch for an FM voice to play. Measured at the pitches the songs use: the
# breathy sample 18 is 0.39-0.45 and the low drone 22 is 0.23-0.52, where every instrument-like sample is
# 0.76 or more (a flute, a piano, bells and the reeds reach 1.00).
TONELESS = 0.6


def sample_highs(rom, sample, pitch, above, tools=ROOT / 'decoder/tools'):
    """dB of the sample's power that sits above `above` Hz, played at `pitch` under its own envelope."""
    import sys
    key = (sample, pitch, round(above))
    if key not in _HIGHS:
        import numpy as np
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        wave_ = np.array(render_sample(rom, sample, pitch, seconds=1.0), dtype=float)
        if len(wave_) < 256:
            _HIGHS[key] = 0.0
        else:
            size = len(wave_) // 2 * 2
            power = np.abs(np.fft.rfft(wave_[:size] * np.hanning(size))) ** 2
            frequency = np.fft.rfftfreq(size, 1 / rom_song.DSP_RATE)
            total = power[frequency > 30].sum()
            highs = power[frequency > above].sum()
            _HIGHS[key] = 10 * math.log10(highs / total) if total and highs else -99.0
    return _HIGHS[key]
SILENT_DB = 20.0              # a drum hit this far under the part's loudest hit is left out: it is not heard


def gwi(events, song, voices=None, output='VGM', drums=None, rom=None, lifted=None, left_out=None,
        levels=None, title=None, top_db=None):
    """The MML text of a table entry (rom_songs, with its parts by sample) from its trace.

    output: 'VGM', 'XGM' or 'XGM2' (mml2vgm's Format). drums: a list that receives the PCM instruments
    the text names: (number, sample ID, pitch, dB under the song's loudest note, file name); compile_vgm()
    renders them from the ROM. lifted: a dict that receives the octaves a PSG part plays up (PSG_LOWEST).
    left_out: a list that receives a line for whatever this format has no channel for (the second PCM line
    in a VGM) or merges into one note (a line the driver doubles on two voices, on the one noise).
    top_db: the level, on the trace's scale, that plays at the chips' top volume, in place of the song's own
    loudest note (a Mega Drive jingle on the effects' scale: MD_JINGLE_UNITY_DB); notes over it play at the
    top, and left_out says so. levels: a dict that receives the song's loudest moment and how far it goes
    over the scale's top, where the song has one (GG_TOP_DB, top_db)."""
    voices = voices or json.loads(VOICES.read_text())['voices']
    form = FORMATS[output]
    parts = song['parts']
    chip_parts = song[form.get('parts', 'md_parts')]
    # A square wave stands out against an FM voice at the same level; with nothing but the PSG it plays at full.
    psg_db = form.get('psg_db', PSG_LEVEL_DB)
    if form.get('parts') and any(name[0] != 'S' for name in chip_parts):
        raise ValueError(f'Sound {song["logical"]}: {form["parts"]} names only PSG parts ("S1" to "S4")')
    if song.get('skip'):
        skip = round(song['skip'] * rom_song.DSP_RATE)
        events = [(max(0, at - skip), *rest) for at, *rest in events]
    played = rom_song.notes(events, song['seconds'], output=True)
    if song.get('skip'):
        # Everything before the song's start was clamped to it above, so the notes of an earlier pass pile up
        # on the first clock (427's theme begins 36.4 s into sound 27: 176 of its 1289 notes). One of them is
        # what the voice still sounds there; the others have no length to play in, and left in they made the
        # driver's first frame overflow (xgm2tool: "max frame size reached at frame #0", 2026-11-27).
        piled = {}
        for note in played:
            if note[0] == 0:
                piled.setdefault(note[2], []).append(note)
        dropped = {id(note) for notes in piled.values() for note in notes[:-1]}
        played = [note for note in played if id(note) not in dropped]
    total = clock(song['seconds'] * rom_song.DSP_RATE)
    loop = clock(song.get('loop_from', 0.0) * rom_song.DSP_RATE)
    by_voice = {}
    for note in played:
        by_voice.setdefault(note[2], []).append(note)
    instruments, lengths = {}, {}
    pcm_lines = set()             # the parts that play the drums (their '@n' are PCM instruments)
    # What an FM voice or a PCM hit has to match is the note's peak, since the chip's level sets the peak of
    # its envelope: the greater of the note's mean and of its first 60 ms (a struck note peaks at its start,
    # one that rises slowly later). The mean alone left struck notes quiet, the first 60 ms alone left the
    # rising ones quiet, and taking one measure for some parts and the other for the rest put the parts out
    # of balance with each other (sound 9's breathy line came out 26 dB under the music box, not 4 dB over).
    def peak_of(note):
        return max(note[5], note[7]) if note[7] > -100 else note[5]
    loudest = top_level = max(peak_of(note) for note in played)
    if top_db is not None:
        if form.get('parts'):
            raise ValueError(f'Sound {song["logical"]}: the Game Gear\'s songs share GG_TOP_DB; top_db is the '
                             'Mega Drive\'s')
        over = max(0.0, loudest - top_db)
        if levels is not None:
            levels.update(loudest=loudest, over=over)
        if over > 0.01 and left_out is not None:
            left_out.append(f'the loudest note ({loudest:.1f} dB) is {over:.1f} dB over the top of the song\'s '
                            f'scale ({top_db:.1f} dB): those notes play at the top volume, that much short')
        loudest = top_db
    # "F6" takes the drum notes of its voices (the PCM); the other parts take their voices' other notes, so a
    # voice that plays drums and, now and then, a melodic sample is named in both.
    # A song's `pcm_samples` play on a PCM line as the drums do, at their own pitch: for a sample no FM
    # voice comes near (the breathy, pitchless texture of sounds 9 and 8, say).
    on_pcm = {str(sample) for sample in song.get('pcm_samples', [])}
    # A song's `noise_samples` play on the PSG's noise ("S4") as one line, the volume following the
    # source's envelope: for a sample with no pitch of its own, which an FM voice turns into a whistle
    # (2026-11-26, the user's idea for the breathy sample of 308 うろつく殺人犯).
    on_noise = {str(sample) for sample in song.get('noise_samples', [])}
    pcm_names = tuple(name for name in PCM_PARTS if form.get('pcm2') or name == PCM_PARTS[0]) + ('S4',)

    def is_drum(note):
        part = parts[str(note[3])]
        return bool('drums' in part or part.get('pcm') or str(note[3]) in on_pcm or str(note[3]) in on_noise)
    # A voice the chip has no channel for is left out only by name and with a reason (`gg_left_out`, say:
    # {"6": "doubles the counter-melody a fifth below"}): any other voice without a part stops the build.
    left_key = form.get('parts', 'md_parts').replace('_parts', '_left_out')
    left_voices = {int(voice): str(why) for voice, why in song.get(left_key, {}).items()}
    if any(not why.strip() for why in left_voices.values()):
        raise ValueError(f'Sound {song["logical"]}: {left_key} needs a reason for each voice it leaves out')
    if left_out is not None:
        left_out += [f'voice {voice} ({sum(1 for n in by_voice.get(voice, []))} notes): {why}'
                     for voice, why in sorted(left_voices.items())]
    for drum in (True, False):
        # "S3N" is the noise too (square 3 clocks it), so a sample sent to the noise may name it: 212's
        # breath has its own pitch, which the three fixed noise rates cannot carry (2026-11-27).
        assigned = {voice for name, group in chip_parts.items()
                    if (name in (*PCM_PARTS, 'S4', NOISE_BASS, NOISE_PITCHED)) == drum for voice in group}
        missing = sorted({voice for voice, notes in by_voice.items() if any(is_drum(n) == drum for n in notes)}
                         - assigned - set(left_voices))
        if missing and drum:
            raise ValueError(f'Sound {song["logical"]}: voices {missing} play drums or PCM: name them in '
                             f'{form.get("parts", "md_parts")} "F6", "F7", "S4", "S3N" or "S3W"')
        if missing:
            raise ValueError(f'Sound {song["logical"]}: the driver\'s voices {missing} have no part in {form.get("parts", "md_parts")}')
    # `drums_on` can only send a sample where the song has a part: a sample sent to a part that is not
    # in md_parts would be left out without a word (305 悪夢: "F6+S4" played on the noise alone).
    # The Mega Drive's `drums_on` names its channels; the Game Gear has its own (`gg_drums_on`), or none:
    # there every drum goes to the noise.
    drums_on = song.get(form.get('parts', 'md_parts').replace('_parts', '_drums_on').replace('md_drums_on', 'drums_on'), {})
    for sample, where in drums_on.items():
        nowhere = [part for part in str(where).split('+') if part not in chip_parts]
        if nowhere:
            raise ValueError(f'Sound {song["logical"]}: drums_on sends sample {sample} to {nowhere}, '
                             f'which {form.get("parts", "md_parts")} has no part for')
    # An "S4" line moves to square 3's clock where the fixed rates cannot hold its band (NOISE_CLOCK_MISS),
    # whether it is a `noise_samples` texture whose pitch moves or drum hits: a hi-hat's band sits at
    # 6.9 kHz, three octaves over the highest fixed rate, and the clock reaches it at period 4. The clock
    # costs nothing but square 3's period, which mml2vgm's `wf` writes from this part itself.
    if 'S4' in chip_parts and rom is not None:
        where_to = {str(sample): str(part) for sample, part in drums_on.items()}
        on_s4 = [note for voice in chip_parts['S4'] for note in by_voice.get(voice, [])
                 if is_drum(note) and 'S4' in where_to.get(str(note[3]), 'S4').split('+')]
        miss = noise_fixed_miss(rom, on_s4) if on_s4 else 0.0
        if miss > NOISE_CLOCK_MISS:
            busy = 'S3' in chip_parts or bool(set(chip_parts) & {NOISE_BASS, NOISE_PITCHED})
            if busy:
                # Not left silently on a rate that misses: square 3 plays a line, and one period register
                # cannot be both its pitch and the noise's rate, so the fixed rates keep this one and the
                # report says what it costs (the Game Gear's songs, where the three squares are the music).
                if left_out is not None:
                    left_out.append(f'S4: the noise keeps the fixed rates ({miss:.1f} semitones off the '
                                    f'sample\'s band at worst): square 3 has a line of its own to clock it')
            else:
                chip_parts = {NOISE_PITCHED if name == 'S4' else name: group
                              for name, group in chip_parts.items()}
                if left_out is not None:
                    left_out.append(f'S4: square 3 clocks the noise, with no sound of its own ("{NOISE_PITCHED}"): '
                                    f'the fixed rates miss the sample\'s band by {miss:.1f} semitones at worst')
    numbers, lines, envelopes = {}, [], {}

    # `gains`: dB by sample, or by "sample@part" where a sample sounds on two channels at once.
    # The Game Gear's are `gg_gains`: its part names are the Mega Drive's PSG's, but not its balance.
    gains = {str(where): float(db) for where, db in song.get(form.get('gains', 'gains'), {}).items()}
    on_part = ['']

    def level_of(note, part):
        lift = gains.get(f'{note[3]}@{on_part[0]}', gains.get(str(note[3]), 0.0))
        return peak_of(note) + part.get('gain', 0.0) + lift - loudest

    # Every volume is measured under the song's loudest note, and the chips top out there, so a gain cannot
    # lift a line above it: a positive gain on the loudest line does nothing at all, and said nothing until
    # 349 意外な結末, where +3 dB on its top sample left the XGM byte for byte the same (2026-11-28).
    # The cure is to lower the other samples instead.
    for where, db in gains.items():
        sample = where.split('@')[0]
        mine = [note for note in played if str(note[3]) == sample]
        over = [note for note in mine
                if peak_of(note) + parts.get(sample, {}).get('gain', 0.0) + db > loudest + 0.01]
        if db > 0 and over and left_out is not None:
            left_out.append(f'gains lifts sample {sample} by {db:.1f} dB, but that puts {len(over)} of its '
                            f'{len(mine)} notes over the song\'s loudest note, where the volumes stop: '
                            f'that much of the lift is lost. Lower the other samples instead')

    def shape_of(note):
        """(held, release rate, the note's audible end): the envelope the driver gives the note."""
        shape = note[8] or {}
        adsr, released = shape.get('adsr'), shape.get('release')
        held = bool(adsr and adsr[0] & 0x80 and adsr[1] & 0x1F == 0) if adsr else None
        if released:
            return held, release_rate(released[1]), released[0]
        # No faster sustain rate while it sounds: the note runs to the driver's key-off, which silences
        # the voice at once (305 悪夢: the bass's short notes rang on for seconds past the source's).
        return held, KEY_OFF_RELEASE, note[1]

    def lift_of(line):
        """Semitones a PSG line plays up: whole octaves, so that its lowest note is no lower than A2."""
        if not line:
            return 0
        lowest = min(round(rom_song.semitones(parts[str(n[3])], n[4])) for n in line)
        return 12 * max(0, -((lowest - PSG_LOWEST) // 12))

    # Two rules for every port (2026-11-26, the user's): a note keeps the source note's shape, and levels are
    # matched as the ear hears them. A PSG note's volume moves within it as the sample under its ADSR does
    # (note_curve), the level measured as for any note (peak_of: the greater of the mean and the first
    # 60 ms). Where a song is the PSG alone (the Game Gear) a square is also lowered by how much louder it
    # sounds than the sample (square_weight), and the song's loudest moment sets the top volume. The Mega
    # Drive mixes the PSG with FM voices that are not weighed yet: there the PSG keeps PSG_LEVEL_DB.
    curves = rom is not None
    weigh = curves and bool(form.get('parts'))        # the PSG alone: the Game Gear's gg_parts

    def contour(note, length, played=None, toneless=False, duty=0.5, smooth=0):
        """(dB of each clock against the note's level, dB to take off for the square) for `length` clocks.

        smooth: clocks to average the power over (centred), so that a melodic note follows its envelope and
        not its sample's texture (song 342's strings wobble 5 dB within a note: on the SFC an ensemble, on a
        PSG square a tremolo, which the user heard as too much shape, 2026-11-27).

        toneless: the sample has no tone of its own (it plays on the noise), so its level is measured over
        the same 20 ms windows as a drum's: at the note's own pitch the windows are a millisecond, and the
        volume then flickers with the noise instead of following the swell."""
        part = parts[str(note[3])]
        adsr = tuple((note[8] or {}).get('adsr') or ()) or None
        # A drum sample has no tone: its level over 20 ms windows (two periods of 50 Hz).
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
    if weigh:
        tops = []
        for name, group in chip_parts.items():
            drum_part = name in ('S4', NOISE_PITCHED)
            line = sorted((n for v in group for n in by_voice.get(v, []) if is_drum(n) == drum_part), key=lambda n: n[:5])
            lift = 0 if drum_part or name == NOISE_BASS else lift_of(line)
            for index, note in enumerate(line):
                length = clock(note[1] if drum_part else shape_of(note)[2]) - clock(note[0])
                played = None if drum_part else round(rom_song.semitones(parts[str(note[3])], note[4])) + lift
                relative, weight = contour(note, length, played, duty=1 / 16 if name == NOISE_BASS else 0.5,
                                           smooth=0 if drum_part else SMOOTH_CLOCKS)
                tops.append(peak_of(note) - weight + max(relative))
        loudest = GG_TOP_DB
        if levels is not None:
            levels.update(loudest=max(tops), over=max(0.0, max(tops) - GG_TOP_DB))

    for name in (NOISE_BASS, NOISE_PITCHED):
        if name in chip_parts and ('S3' in chip_parts or (set(chip_parts) & {NOISE_BASS, NOISE_PITCHED}) - {name}):
            raise ValueError(f'Sound {song["logical"]}: square 3 sets the rate for {name}, so its one period '
                             f'register cannot hold a line of its own as well')
        if name in chip_parts and 'S4' in chip_parts:
            raise ValueError(f'Sound {song["logical"]}: the noise plays {name}, so it cannot play "S4" too')
    # The noise bass is two parts: square 3 four octaves up without a sound, and the noise at its rate.
    # The driver reads a limited amount in each frame (xgm2tool packs 256 bytes a frame), and five FM
    # channels loading their voices at once went over it: 427's theme opens with a chord on all five and
    # xgm2tool stopped with "max frame size reached at frame #0" (2026-11-27). The song starts after a short
    # silence and each FM part writes its voice in a frame of its own there; the conductor waits as long.
    fm_names = [name for name in chip_parts if name.startswith('F') and name not in PCM_PARTS]
    lead = LEAD_CLOCKS * len(fm_names) if form.get('fm') else 0
    plan = []
    for name, group in chip_parts.items():
        if name == NOISE_BASS:
            plan += [('S3', group, 'clock'), ('S4', group, 'bass')]
        elif name == NOISE_PITCHED:
            # One part, not two: the rate goes with each note of the noise's own line, as `wf`
            # (noise_clock_period). Square 3 needs no line, so nothing else has to follow the noise note
            # for note - a line of square 3's own would have had to leave out every other note of the
            # part's voices (307 ひとつの推理: voice 2 plays the music box and a drum besides the breath).
            plan += [('S4', group, 'hiss')]
        else:
            plan += [(name, group, None)]
    for name, group, role in plan:
        psg = name.startswith('S')
        on_part[0] = name
        if name == PCM_PARTS[1] and not form.get('pcm2'):
            # A plain VGM is the chip alone, which has one DAC: the second PCM line only exists under the
            # XGM drivers, which mix it on the Z80. The VGM `check` then measures the song without it.
            if left_out is not None:
                left_out.append(f'{name}, the second PCM line (this format has one DAC)')
            continue
        drum_part = name in pcm_names and role in (None, 'hiss')
        # The noise bass ("S3N", square 3 clocking the noise) is the one part whose notes go to the noise
        # because the part says so, not because they are drums: with the drum test, a `noise_samples` line
        # fell out of both of its halves and the part played nothing but rests (212's breathy melody,
        # 2026-11-27, which the user heard as silence).
        line = sorted((note for voice in group for note in by_voice.get(voice, [])
                       if role in ('clock', 'bass') or is_drum(note) == drum_part),
                      key=lambda n: n[:5])
        if drum_part and drums_on:
            # `drums_on` sends each drum sample to the DAC ("F6"), the PSG's noise ("S4") or both ("F6+S4"):
            # a hi-hat's 4-10 kHz wants the noise where the kick and the snare want the DAC.
            where = {str(sample): str(part) for sample, part in drums_on.items()}
            line = [note for note in line if name in where.get(str(note[3]), name).split('+')]
        if drum_part:
            # The driver keys a drum voice again at no volume between the hits (the title's tambourine: two
            # silent re-keys after each hit). On the chip those would cut the hit short, where the source's
            # echo carries it on, so a hit that cannot be heard is left out and the one before it rings.
            # The measure is the loudest hit OF THAT SAMPLE: against the loudest of the whole part, a quiet
            # instrument sharing the line goes silently missing (308's hi-hats, 21 dB under its kick, all
            # disappeared when they moved from the noise to the DAC).
            loudest_hit = {}
            for note in line:
                loudest_hit[note[3]] = max(loudest_hit.get(note[3], -200.0), peak_of(note))
            line = [note for note in line if peak_of(note) > loudest_hit[note[3]] - SILENT_DB]
        struck = line if drum_part else []
        if not psg:
            if struck:
                name = form['pcm2'] if on_part[0] == PCM_PARTS[1] else form['pcm']
            else:
                name = form['fm'] % int(name[1:])
        if struck and name == 'S4' and on_noise:
            # The driver doubles a line on two voices a moment apart (309's breathy line: the same note
            # 0.12 s later). The chip has one noise, so the pair becomes one note: the later one is left
            # out where it says the same thing, and the first keeps its own length.
            thinned, dropped = [], 0
            for note in struck:
                same = (thinned and str(note[3]) in on_noise and thinned[-1][3] == note[3]
                        and note[0] < shape_of(thinned[-1])[2] and note[4] == thinned[-1][4]
                        and peak_of(note) <= peak_of(thinned[-1]) + 1.0)
                if same:
                    dropped += 1
                    continue
                thinned.append(note)
            if dropped and left_out is not None:
                left_out.append(f'{dropped} notes the driver doubled a moment apart on another voice '
                                f'(the chip has one noise, so the pair is one note)')
            struck = line = thinned
        if struck and name == 'S4':
            # The PSG's noise: a hit is a note at one of the three fixed rates (w4, w5, w6 in mml2vgm:
            # the highest, half and a quarter of it), chosen by the pitch the driver plays the sample at,
            # or - where those miss the source's band - at square 3's own rate ("S3W", `role == 'hiss'`).
            out, at, volume_now, mode_now, period_now = [], -lead, None, None, None
            unreachable, loudest_step = [], 0
            top = max(note[4] for note in struck)
            for index, note in enumerate(struck):
                start = clock(note[0])
                following = clock(struck[index + 1][0]) if index + 1 < len(struck) else total
                if following <= start:
                    continue
                if start > at:
                    out.append(_length('r', start - at))
                sustained = str(note[3]) in on_noise and rom is not None
                period = None
                if role == 'hiss':
                    # White noise at square 3's rate, note by note: the band the source's sample has at
                    # this pitch, which moves with the pitch, so the line's own moves come through. The
                    # three fixed rates hold 911 to 2493 Hz alone and could follow neither a line that
                    # moves (2026-11-28) nor a hit's band above them (2026-11-29).
                    mode = 7
                    shape_adsr = tuple((note[8] or {}).get('adsr') or ()) or None
                    period = noise_clock_period(noise_centroid(rom, note[3], note[4], shape_adsr)
                                                if rom is not None else NOISE_CENTRES[0])
                elif sustained:
                    # A line, not a hit: the rate is the one whose band sits closest to the sample's own.
                    mode = noise_mode(rom, note[3], note[4], tuple((note[8] or {}).get('adsr') or ()) or None)
                else:
                    mode = 4 + min(2, max(0, round(-math.log2(note[4] / top))))
                if mode != mode_now:
                    out.append(f'w{mode}')
                    mode_now = mode
                if period is not None and period != period_now:
                    out.append(f'wf{period}')      # square 3's period, written from this part (mml2vgm's `wf`)
                    period_now = period
                length = min(following - start, max(2, clock(shape_of(note)[2]) - start))
                if curves:
                    # The noise follows the sample's own envelope (held at one level it hissed on): a hit
                    # dies away, and a line can rise from silence first (the breathy sample's slow attack),
                    # so the note ends at the first silence after its loudest step and begins at the last
                    # silence before it.
                    relative, _ = contour(note, length, toneless=sustained)
                    # A hit on the noise lasts no longer than its sample sounds. note_curve gives a clock
                    # for every 5 ms the sample plays, so a curve shorter than the gate means the sample has
                    # ended; the volumes below hold the last step to `length`, which turned 29's side stick
                    # (40 ms of sound, a gate of 290) into 175 ms of noise. A quiet hit was trimmed at its
                    # first silent step, so this only showed on a hit lifted in `gains`, whose tail stayed
                    # over the PSG's floor: the stick's seconds of the song stood 4.6 dB over the source's
                    # where the hit itself could not be heard above the hiss (2026-11-28).
                    # A `noise_samples` line is not a hit: its sample loops under the driver and its end is
                    # the first silence after its loudest step (308's breathy sample rises over 0.4 s and
                    # trails off, and cutting it where the render stops left the line in pieces: the
                    # loudness followed the source 0.04 against 0.28).
                    if not sustained:
                        length = min(length, max(2, len(relative)))
                    base = 15 + (level_of(note, parts[str(note[3])]) + psg_db) / PSG_STEP_DB
                    steps = _steps([max(0, min(15, round(base + r / PSG_STEP_DB))) for r in relative])
                    peak = max(range(len(steps)), key=lambda index: steps[index][1])
                    silent = next((begin for begin, volume in steps[peak:] if volume == 0), None)
                    if silent is not None:
                        steps = [step for step in steps if step[0] < silent]
                        length = min(length, silent)
                    while len(steps) > 1 and steps[0][1] == 0:
                        steps = steps[1:]
                    if not steps or steps[0][1] == 0:
                        # The PSG's fifteen steps of 2 dB reach 30 dB under the song's loudest note, less the
                        # 6 dB a square stands out by: a line further down than that has no volume left and
                        # comes out as silence. It is counted and said out loud below, because 306 and 307
                        # played their breathy line at volume 1 or 2 and 212's at none at all, and nothing
                        # reported it (2026-11-27).
                        unreachable.append(level_of(note, parts[str(note[3])]) + psg_db)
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
                    loudest_step = max(loudest_step, max(volume for _, volume in steps))
                    out.append('&'.join(pieces))
                    at = start + length
                    continue
                volume = max(1, min(15, round(15 + (level_of(note, parts[str(note[3])]) + psg_db) / PSG_STEP_DB)))
                loudest_step = max(loudest_step, volume)
                if volume != volume_now:
                    out.append(f'v{volume}')
                    volume_now = volume
                out.append(_length('o4c', length))
                at = start + length
            if total > at:
                out.append(_length('r', total - at))
            # What the PSG could not hold: notes with no volume left (silence), and a line whose loudest step
            # is the bottom of its range (2 steps = 4 dB over silence), which is as good as silence in the mix.
            if unreachable or loudest_step <= 2:
                under = -min(level_of(note, parts[str(note[3])]) + psg_db for note in struck)
                why = (f'{name}: {len(unreachable)} of {len(struck)} notes have no volume left on the PSG, and '
                       f'{"the rest plays" if len(unreachable) < len(struck) else "the part plays"} at step '
                       f'{loudest_step} of 15: the line\'s quietest note sits {under:.0f} dB under the song\'s '
                       f'loudest, where the PSG reaches {PSG_STEP_DB * 15:.0f} dB. Lift the sample in `gains`, '
                       f'or give the line an FM channel')
                if len(unreachable) >= len(struck):
                    raise ValueError(f'Sound {song["logical"]}: {why}')
                if left_out is not None:
                    left_out.append(why)
            lines.append(f"'{name} T250 q0")
            chunk = ''
            for token in ''.join(out).replace('w', ' w').replace('v', ' v').split(' '):
                if len(chunk) + len(token) > 180 and chunk:
                    lines.append(f"'{name} {chunk}")
                    chunk = ''
                chunk += token
            if chunk:
                lines.append(f"'{name} {chunk}")
            continue
        if struck:
            # The drums: the YM2612's sixth channel as a DAC, a PCM instrument for each sample, pitch and level.
            out, at, now = [], -lead, None
            # The hits of one sample and pitch share an instrument: one level, or two where they are far
            # apart (pcm_levels). Each hit takes the nearer of them, since the DAC has no volume.
            spread = {}
            for note in struck:
                spread.setdefault((note[3], note[4]), []).append(level_of(note, parts[str(note[3])]))
            spread = {where: pcm_levels(values) for where, values in spread.items()}
            for index, note in enumerate(struck):
                start = clock(note[0])
                following = clock(struck[index + 1][0]) if index + 1 < len(struck) else total
                if following <= start:
                    continue
                level = level_of(note, parts[str(note[3])])
                nearest = min(spread[note[3], note[4]], key=lambda value: abs(value - level))
                under = min(0.0, round(nearest / PCM_STEP_DB) * PCM_STEP_DB)
                key = (note[3], note[4], under)
                number = instruments.setdefault(key, len(instruments) + 1)     # mml2vgm takes no PCM number 0
                # A drum hit rings until the next one: its tail is the sound, and the source's echo carries
                # it on. A `pcm_samples` line is a note the source stops, and its sample loops, so holding it
                # to the next note plays that loop on and on — 212's breath became a hiss that never stopped
                # (2026-11-27, the user: white noise all the way through). Such a note ends where it ends.
                held = following - start
                if str(note[3]) in on_pcm:
                    held = min(held, max(2, clock(shape_of(note)[2]) - start))
                lengths[key] = max(lengths.get(key, 0.0), held / CLOCKS)
                if start > at:
                    out.append(_length('r', start - at))
                if number != now:
                    out.append(f'@{number}')
                    now = number
                out.append(_length('c', held).replace('&', ''))
                at = start + held
            if total > at:
                out.append(_length('r', total - at))
            lines.append(f"'{name} T250 m1 o4")
            pcm_lines.add(name)
            body = ''.join(out)
            chunk = ''
            for token in body.replace('@', ' @').split(' '):
                if len(chunk) + len(token) > 180 and chunk:
                    lines.append(f"'{name} {chunk}")
                    chunk = ''
                chunk += token
            if chunk:
                lines.append(f"'{name} {chunk}")
            continue
        if not psg and on_part[0] in PCM_PARTS and not struck:
            # The YM2612's sixth channel is the DAC, and "F7" the driver's second PCM line: the game's PCM
            # effects and the song's drums play there, never a melodic line.
            raise ValueError(f'Sound {song["logical"]}: {on_part[0]} is a PCM line (FM channel 6 is the DAC); '
                             f'put the line on FM 1-5 or the PSG')
        out, at, voice_now, volume_now, octave_now = [], -lead, None, None, None
        lift = {'clock': 48, 'bass': 0, 'hiss': 0}.get(role, lift_of(line) if psg else 0)
        tail = None              # the note before in the line: (its end, its last level, its gate, its fall a clock)
        if role == 'bass':
            out.append('w3')                   # periodic noise at square 3's rate
        # `gg_arrange` (by part): "fold" puts each note of a line below the PSG's A2 into its lowest octave instead
        # of lifting the whole line (300's bass, F1-A#2, would have gone two octaves up into the guitar's
        # register); "arpeggio" plays notes that sound together in turn on the one channel (300's guitar strums
        # two strings 28 ms apart: on one square the second cut the first).
        arrange = song.get(form.get('parts', 'md_parts').replace('_parts', '_arrange'), {}).get(name) \
            if role is None else None
        # Several at once joined by '+' ("arpeggio+fold": 344's voices 2 and 3 sound together and reach E1).
        arranged = set(arrange.split('+')) if arrange else set()
        if arranged - {'fold', 'arpeggio'}:
            raise ValueError(f'Sound {song["logical"]}: unknown arrangement {arrange!r} for {name}')
        if arrange and not psg:
            raise ValueError(f'Sound {song["logical"]}: {arrange} is for a PSG part, not {name}')
        # A sample that holds a chord (the part's `chord`, the notes it sounds: 212's sample 16 is a D major
        # chord with its fifth two octaves up, where the sample's power lies) cannot come out of one channel.
        # `md_chord` gives each part the member it plays by its place in that list, so the chord sounds across
        # as many channels as it has notes; a part with no member would quietly play the root alone, so a
        # chord-holding sample without one stops the build.
        voicing = song.get(form.get('parts', 'md_parts').replace('_parts', '_chord'), {}).get(on_part[0]) \
            if role is None else None
        holds = sorted({str(note[3]) for note in line if 'chord' in parts[str(note[3])]})
        if holds and voicing is None:
            raise ValueError(f'Sound {song["logical"]}: sample {holds[0]} holds a chord '
                             f'({parts[holds[0]]["chord"]}), so {on_part[0]} needs its member in '
                             f'{form.get("parts", "md_parts").replace("_parts", "_chord")} (one part a note)')
        if voicing is not None:
            if not holds:
                raise ValueError(f'Sound {song["logical"]}: {on_part[0]} plays no chord-holding sample, '
                                 f'so it takes no chord member')
            if psg:
                raise ValueError(f'Sound {song["logical"]}: a chord member is for an FM part, not {on_part[0]}')
            for sample in holds:
                if not 0 <= voicing < len(parts[sample]['chord']):
                    raise ValueError(f'Sound {song["logical"]}: sample {sample}\'s chord has '
                                     f'{len(parts[sample]["chord"])} notes, so {on_part[0]} cannot play '
                                     f'member {voicing}')
        chords = {}
        if 'fold' in arranged:
            lift = 0
            folded = sum(1 for n in line if round(rom_song.semitones(parts[str(n[3])], n[4])) < PSG_LOWEST)
            if folded and left_out is not None:
                left_out.append(f'{name}: {folded} notes folded into the octave above A2, one by one')
        if lift and lifted is not None and role is None:
            lifted[name] = lift // 12
        if 'arpeggio' in arranged:
            line, chords = _chords(line, lambda n: clock(shape_of(n)[2]), clock)
            if left_out is not None:
                left_out.append(f'{name}: {sum(len(c) for c in chords.values())} notes of {len(chords)} chords '
                                f'played in turn, {ARP_CLOCKS * 5} ms each')
        for index, note in enumerate(line):
            part = parts[str(note[3])]
            held, release, audible = shape_of(note)
            if held is None:
                held = bool(part.get('hold'))
            start, end = clock(note[0]), clock(audible)
            chord = chords.get(id(note))
            if chord:
                end = max(member[1] for member in chord)
            note_lift = lift + (part['chord'][voicing] if voicing is not None and 'chord' in part else 0)
            if 'fold' in arranged:
                note_lift = 12 * max(0, -((round(rom_song.semitones(part, note[4])) - PSG_LOWEST) // 12))
            # A line plays one note at a time: the next note of the line ends this one.
            following = clock(line[index + 1][0]) if index + 1 < len(line) else total
            # A note that sounds past the end of the song's turn is not keyed off there: after the jump back it
            # sounds on, and the key-off of the same note a turn earlier, which lies after the loop point,
            # ends it (a note across the loop point is split there for that).
            # (rom_song.notes() ends at the song's end a note that still sounds there.)
            over = min(end, following) >= total and audible >= round(song['seconds'] * rom_song.DSP_RATE) - 64
            if over:
                # Only where the same key crosses the loop point in this part: its key-off after the loop
                # point is what ends the note after the jump. Without one the note would sound on and on.
                key_now = round(rom_song.semitones(part, note[4]))
                over = any(clock(other[0]) < loop < min(clock(shape_of(other)[2]),
                                                        clock(line[i + 1][0]) if i + 1 < len(line) else total)
                           and round(rom_song.semitones(parts[str(other[3])], other[4])) == key_now
                           for i, other in enumerate(line))
            end = min(end, following, total)
            if end <= start:
                # No length: the line's next note starts at the same clock (two voices keyed at once, merged on
                # one channel). Giving it a clock anyway put every later note a clock late: the title's square 2
                # ran 15 clocks past the song (2026-11-27).
                continue
            # The lead-in: this part's voice is written `stagger` clocks in, before the rest that carries
            # it to its first note, so that the five parts' voices fall in five different frames.
            opening = index == 0 and lead and not psg and not struck
            if opening:
                out.append(_length('r', LEAD_CLOCKS * fm_names.index(on_part[0])))
                at = -lead + LEAD_CLOCKS * fm_names.index(on_part[0])
            if not opening and start > at:
                out.append(_length('r', start - at))
            if not psg:
                chosen = song.get('fm_voices', {}).get(str(note[3]), part.get('fm'))
                if chosen not in voices:
                    raise ValueError(f'Sound {song["logical"]}: sample {note[3]} has no FM voice ({chosen})')
                if voices[chosen].get('own_envelope'):
                    held = False               # the voice's own decay, whatever the source's envelope
                # A voice with `envelope`: "source" falls while the key is down as the note does in the source:
                # measured on the ROM's sample under its ADSR, or from the ADSR alone without the ROM.
                shape = note[8] or {}
                decay = None
                if voices[chosen].get('envelope') == 'source' and shape.get('adsr') and shape['adsr'][0] & 0x80:
                    if rom is not None:
                        decay = measured_decay(rom, note[3], note[4], shape['adsr'])
                        held = False
                    elif not held:
                        decay = decay_of(shape['adsr'])
                key = (chosen, held, release, decay)
                number = numbers.setdefault(key, len(numbers) + 1)
                if number != voice_now:
                    out.append(f' @{number} ')
                    voice_now = number
            if opening and start > at:
                out.append(_length('r', start - at))
            if psg:
                # The PSG has no envelope of its own: a software envelope holds the note and lets it fall
                # after the key-off, a 2 dB step every so many clocks.
                slope = sdsp_slope(note[8]['release'][1]) if note[8] and note[8]['release'] else 400.0
                number = envelopes.setdefault(max(1, min(255, round(CLOCKS * PSG_STEP_DB / slope))), len(envelopes))
                if number != voice_now:
                    out.append(f' @{number} ')
                    voice_now = number
            step, top = (PSG_STEP_DB, 15) if psg else (FM_STEP_DB, 127)
            volume = max(1, min(top, round(top + (level_of(note, part) + (psg_db if psg else 0.0)) / step)))
            moves = {}
            if role == 'clock':
                volume = 0                     # square 3 only sets the noise's rate
            elif psg and curves:
                key_played = round(rom_song.semitones(part, note[4])) + note_lift
                relative, weight = contour(note, end - start, key_played if weigh else None,
                                           duty=1 / 16 if role == 'bass' else 0.5, smooth=SMOOTH_CLOCKS)
                base = 15 + (level_of(note, part) - weight + psg_db) / PSG_STEP_DB
                levels_ = [base + r / PSG_STEP_DB for r in relative]
                if chord:
                    # The chord's notes sound together in the source, each with its own attack and decay: the
                    # channel plays at the sum of those that sound at each moment.
                    power = [0.0] * (end - start)
                    for m_start, m_end, member in chord:
                        m_part = parts[str(member[3])]
                        m_key = round(rom_song.semitones(m_part, member[4])) + lift
                        if 'fold' in arranged:
                            m_key += 12 * max(0, -((m_key - lift - PSG_LOWEST) // 12))
                        m_relative, m_weight = contour(member, m_end - m_start, m_key if weigh else None,
                                                       smooth=SMOOTH_CLOCKS)
                        m_base = 15 + (level_of(member, m_part) - m_weight + psg_db) / PSG_STEP_DB
                        for k, r in enumerate(m_relative):
                            if 0 <= m_start - start + k < len(power):
                                power[m_start - start + k] += 10 ** ((m_base + r / PSG_STEP_DB) * PSG_STEP_DB / 10)
                    levels_ = [10 * math.log10(max(x, 1e-9)) / PSG_STEP_DB for x in power]
                if tail is not None and start - tail[0] <= CURVE_CLOCKS:
                    # The line is two voices in the source: the note before rings on under this one's attack (held
                    # to its gate, then falling at its release). One channel plays their sum, so a legato note
                    # does not restart from silence (every note of 342's melody did: a hiccup per note).
                    levels_ = [_power_sum(x, tail[1] - tail[3] * max(0, start + k - tail[2]))
                               for k, x in enumerate(levels_)]
                steps = _steps([max(0.0, min(15.0, x)) for x in levels_])
                volume = steps[0][1]
                moves = {start + begin: v for begin, v in steps[1:]}
                released = note[8]['release'][1] if note[8] and note[8].get('release') else None
                tail = (end, levels_[min(len(levels_), end - start) - 1], clock(audible),
                        sdsp_slope(released) / CLOCKS / PSG_STEP_DB if released else 1e9)
            if volume != volume_now:
                out.append(f'v{volume}')
                volume_now = volume
            segments = _segments(part, note[4], note[6], start, end,
                                 psg_lift=note_lift if psg and curves and role != 'bass' else None)
            if chord:
                segments = _arpeggio(chord, parts, start, end, lift, 'fold' in arranged)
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
                # mml2vgm's octaves against MIDI's: the YM2612's o4a is 220 Hz, the SN76489's o3a 440 Hz.
                key += note_lift
                if role == 'bass':
                    key, shift = 60, 0                 # the noise's own note does not matter: square 3 sets it
                octave = key // 12 - 2 if psg else key // 12
                name_text = (f'o{octave}' if octave != octave_now else '')
                if begin in moves and moves[begin] != volume_now:
                    name_text += f'v{moves[begin]}'      # after the octave: a row breaks only before one
                    volume_now = moves[begin]
                name_text += NAMES[key % 12]
                octave_now = octave
                if shift and (not psg or curves):
                    name_text += f'\\{shift}\\'
                text.append(_length(name_text, until - begin))
            out.append('&'.join(text) + ('&' if over else ''))
            at = end
        if total > at:
            out.append(_length('r', total - at))
        body, width = ''.join(out), 0
        lines.append(f"'{name} T250 q0" + (' EON' if psg else ' p3'))
        row = []
        for token in body.replace(' @', '\n@').replace(' v', '\nv').split('\n'):
            # Break the line between commands; a part's rows continue one another.
            for piece in _pieces(token):
                if width + len(piece) > 180 and row:
                    lines.append(f"'{name} " + ''.join(row))
                    row, width = [], 0
                row.append(piece)
                width += len(piece)
        if row:
            lines.append(f"'{name} " + ''.join(row))
    # The title in ASCII: players on the console show it with their own font.
    # The title goes into the file's GD3 tag, which SGDK's XGM player shows for the track it plays
    # (ASCII only, 31 characters: its font has no kana). `title` names it for a listening video.
    shown = title or f'sound {song["logical"]}'
    head = ["'{", f'\tTitleName    ={shown}',
            f'\tFormat       ={"VGM" if output == "GG" else output}', *form['head'],
            '\tClockCount   =192', '}', '']
    defined = [voice_text(number, voices[name], held, release, decay)
               for (name, held, release, decay), number in sorted(numbers.items(), key=lambda item: item[1])]
    # '@ E' in mml2vgm's long form: start volume, AR, its step, DR, its step, SL, SR, its step, RL, RR, its step.
    # The sustain's step is 0, so a held note stays at its level however long it is (the short form steps down
    # in the sustain too, 2 dB every SR clocks: the title's 85 s pad died away within 20 s; SR 0 would end
    # the envelope at once).
    shaped = [f"'@ E {number}, 15, 0, 15, 0, 1, 15, 255, 0, 0, {clocks}, 1"
              for clocks, number in sorted(envelopes.items(), key=lambda item: item[1])]
    pcm = []
    halves = {}
    longest = {}
    for (sample, pitch, under), length in lengths.items():
        longest[sample, pitch, under] = max(2.0, length)
    # mml2vgm takes '@n' on the YM2612's PCM channel only where an FM voice of that number is defined as
    # well (MMLAnalyze.cs checks instFM whatever the channel's mode): a stand-in voice for each PCM number.
    stand_in = next(iter(voices.values()))
    for number in sorted(set(instruments.values()) - set(numbers.values())):
        defined.append(voice_text(number, stand_in, False))
    for (sample, pitch, under), number in sorted(instruments.items(), key=lambda item: item[1]):
        # A sample with next to nothing above the half rate's Nyquist plays at half the rate (half the
        # bytes); where the driver plays all its PCM at one rate, it keeps the rate and is band-limited
        # there instead, so the player sounds as the game does.
        half = rom is not None and sample_highs(rom, sample, pitch, form['rate'] / 4) < PCM_HIGHS_DB
        rate = form['rate'] // 2 if half and form.get('half') else form['rate']
        band = form['rate'] / 4 if half and not form.get('half') else None
        halves[number] = rate != form['rate']
        file = f'drum-{sample}-{pitch}-{round(-under)}-{rate}.wav'
        pcm.append(f"'@ P {number},\"{file}\",{rate},100,{form['chip']}")
        if drums is not None:
            drums.append((number, sample, pitch, under, file, longest.get((sample, pitch, under), 2.0), rate, band))
    # A song that `ends` (21, 遠い日の幻影, plays once and stops) has no loop point.
    conductor = ("'Cn1 T250 " + _length('r', total + lead)) if song.get('ends') else \
        ("'Cn1 T250 " + _length('r', loop + lead) + ' L ' + _length('r', total - loop))
    if output == 'XGM2':
        # The XGM2 driver plays a sample at half the rate where its play command says so, and mml2vgm writes
        # that from the part's noise value (YM2612X2.cs: fullSpeed = page.noise == 0), not from the sample's
        # rate: a sample stored at 6.65 kHz played at full speed would sound an octave up and half as long
        # (akiyan/kamaitachi-ops#90). So each instrument change says the speed: w1 for a halved one, w0 else.
        speed = lambda m: f"w{1 if halves[int(m.group(1))] else 0}@{m.group(1)}"
        lines = [re.sub(r'@(\d+)', speed, line) if line.split(' ', 1)[0][1:] in pcm_lines else line
                 for line in lines]
    return '\n'.join(head + defined + shaped + pcm + ['', conductor] + lines) + '\n'


LEAD_CLOCKS = 4               # 20 ms: a frame of the Mega Drive's, so each part's voice lands in its own
ARP_CLOCKS = 4                # an arpeggio's note lasts 20 ms (a frame or two of the Game Gear's)


def lead_seconds(song, output='VGM'):
    """The lead-in gwi() writes before the song's own time 0, in seconds: one frame for each FM part, whose
    voice is written there so that the parts' voices fall in different frames. The music starts that far
    into the file, so whatever measures the song against the source starts there too (352 追跡, 2026-11-28:
    its four FM parts put the song 80 ms late, which read as the drums missing -- the kick measured 6 dB
    under the mix where the source's stands 6 dB over it -- and the loudness followed the source 0.68
    where, lined up, it follows it 0.89)."""
    form = FORMATS[output]
    if not form.get('fm'):
        return 0.0
    names = song.get(form.get('parts', 'md_parts'), {})
    return LEAD_CLOCKS * sum(1 for name in names if name.startswith('F') and name not in PCM_PARTS) / CLOCKS


def _chords(line, gate, clock):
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


def _arpeggio(chord, parts, start, end, lift, fold=False):
    """[(clock, key, period shift)]: the notes of a chord that sound at each moment, in turn. fold: each note
    below A2 is folded into the octave above it, by itself (its key comes back folded; `lift` is the part's)."""
    out, k = [], 0
    for at in range(start, end, ARP_CLOCKS):
        sounding = [m for m in chord if m[0] <= at < m[1]] or [min(chord, key=lambda m: abs(m[0] - at))]
        member = sounding[k % len(sounding)]
        heard = rom_song.semitones(parts[str(member[2][3])], member[2][4])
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


def _steps(levels):
    """[(clock, volume)] where a PSG volume changes, from a level (in volume steps) a clock: at most every
    CURVE_CLOCKS clocks, and only where the level has moved STEP_HOLD of a step past the volume (a level
    hovering between two steps would flicker between them)."""
    out = [(0, round(levels[0]))]
    for k, level in enumerate(levels):
        if abs(level - out[-1][1]) >= STEP_HOLD and round(level) != out[-1][1] and k - out[-1][0] >= CURVE_CLOCKS:
            out.append((k, round(level)))
    return out


def _power_sum(a, b):
    """Two levels in PSG volume steps (2 dB each) sounding together."""
    return 10 * math.log10(10 ** (a * PSG_STEP_DB / 10) + 10 ** (b * PSG_STEP_DB / 10)) / PSG_STEP_DB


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


def render_drums(rom, drums, directory, rate=None, tools=ROOT / 'decoder/tools', echo=None):
    """The PCM instruments of gwi() as WAV files (8 bit) from the ROM's samples: each at the driver's pitch
    under the sample's own envelope, as long as its longest note, its peak the note's level under the song's
    loudest note, at the rate gwi() chose for it (`rate` stands in for an instrument that names none).

    echo: the song's S-DSP echo (rom_song.echo_of), baked into each hit as far as its own note reaches.
    The chip has no echo, and in a sparse song the source's body between the hits is mostly this tail."""
    import sys
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from render_sample import render_sample
    for instrument in drums:
        _number, sample, pitch, under, file, length = instrument[:6]
        own_rate = instrument[6] if len(instrument) > 6 and instrument[6] else rate
        band = instrument[7] if len(instrument) > 7 else None
        wave_ = render_sample(rom, sample, pitch, seconds=min(length + 0.1, 8.0), echo=echo)
        peak = max(1, max(abs(v) for v in wave_))
        # A hit is rendered as long as the gap to the next one, so that its tail rings on, but the sample's
        # own envelope dies before that and the rest is silence: in the ROM those are wasted bytes, and the
        # DAC's eight bits could not hold anything under a 256th of the peak anyway. The tail is cut back in
        # 2 ms steps (a looping sample, like the breath, never goes quiet and keeps its length).
        quiet, last = peak / 512, len(wave_)
        while last > 256 and max(abs(value) for value in wave_[last - 64:last]) <= quiet:
            last -= 64
        wave_ = wave_[:last]
        scale = 32000 / peak * 10 ** (under / 20)
        raw = b''.join(int(max(-32768, min(32767, v * scale))).to_bytes(2, 'little', signed=True) for v in wave_)
        # Eight bits leave a noise floor about 48 dB under full scale, so a sample rendered small hisses:
        # 212's breath at a sixth of full scale sat 35 dB under its own sound, where the source's sample is
        # 69 dB under (2026-11-27). The cure is to render it as loud as the DAC allows (`gains`) and bring
        # the song's other parts down to meet it. Feeding the rounding error forward was tried and measured
        # worse: it moves the floor into 4-7 kHz, which is where the ear hears hiss.
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', str(rom_song.DSP_RATE), '-ac', '1', '-i', '-',
                        *(['-af', f'lowpass=f={band:.0f}'] if band else []),
                        '-ar', str(own_rate), '-c:a', 'pcm_u8', str(Path(directory) / file)], input=raw, check=True)


def compile_vgm(text, output, compiler, rom=None, drums=(), rate=8000, echo=None):
    """Write OUTPUT.gwi (and its drums' WAV files beside it) and run mml2vgm's console compiler (mvcx64)
    on it: OUTPUT.vgm, or .xgm for the XGM formats."""
    output = Path(output)
    source = output.with_suffix('.gwi')
    source.write_text(text, encoding='utf-8-sig')
    if drums:
        render_drums(rom, drums, source.parent, rate, echo=echo)
    # FORCE_XGM2_PCM keeps the XGM2 export's PCM play commands (mml2vgm.PATCH); other formats ignore it.
    result = subprocess.run([str(compiler), mml2vgm_pin.FORCE_XGM2_PCM, source.name], cwd=source.parent,
                            capture_output=True, text=True,
                            env={'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'DOTNET_NOLOGO': '1', 'PATH': '/usr/bin:/bin',
                                 'HOME': str(Path.home())})
    report = result.stdout + result.stderr
    made = [output.with_suffix(suffix) for suffix in ('.vgm', '.xgm') if output.with_suffix(suffix).is_file()]
    if result.returncode or ' Errors : 0' not in report or not made:
        raise ValueError(f'mml2vgm failed on {source}:\n{report[-2000:]}')
    return report
