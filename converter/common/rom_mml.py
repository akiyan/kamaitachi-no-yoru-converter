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
  total level (2 dB on the PSG), plus the part's `gain`;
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
from pathlib import Path
import subprocess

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
PSG_LEVEL_DB = -6.0           # a square wave stands out against an FM voice at the same level: the PSG plays this much lower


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


def decay_of(adsr):
    """(DR, SR, SL) of the YM2612 that fall as the S-DSP's ADSR does: its decay to the sustain level and
    its sustain rate. A decay or sustain rate R of the YM2612 falls 11.4 x 2 ** (R - 4.5) dB a second (the
    release's measure, whose rate is 2 RR + 1); its sustain level counts 3 dB steps."""
    adsr1, adsr2 = adsr
    def rate(slope):
        return max(0, min(31, round(4.5 + math.log2(slope / 11.4))))
    decay = rate(sdsp_slope((adsr1 >> 4 & 7) * 2 + 16))
    level = max(0, min(14, round(-20 * math.log10(((adsr2 >> 5) + 1) / 8) / 3)))
    sustain = rate(sdsp_slope(adsr2 & 0x1F)) if adsr2 & 0x1F else 0
    return decay, sustain, level


_MEASURED = {}


def measured_decay(rom, sample, pitch, adsr, tools=ROOT / 'decoder/tools'):
    """(DR, SR, SL) of the YM2612 for a note as it really falls: the ROM's sample (many fall by themselves,
    a plucked or struck sound recorded with its decay) under the driver's ADSR, rendered at the note's
    pitch; the slope from 50 ms to 450 ms, held to silence."""
    import sys
    key = (sample, round(12 * math.log2(pitch) / 6), adsr)       # by half octaves
    if key not in _MEASURED:
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        wave_ = render_sample(rom, sample, pitch, adsr[0], adsr[1], None, seconds=0.6)

        def level(at):
            part = wave_[int(at * rom_song.DSP_RATE):int((at + 0.05) * rom_song.DSP_RATE)]
            return 10 * math.log10(max(sum(v * v for v in part) / max(1, len(part)), 1e-3))
        slope = (level(0.05) - level(0.45)) / 0.4 if len(wave_) > 0.5 * rom_song.DSP_RATE else 400.0
        rate = max(0, min(31, round(4.5 + math.log2(max(slope, 1.0) / 11.4))))
        _MEASURED[key] = (rate, 0, 15) if slope > 3 else (0, 0, 0)
    return _MEASURED[key]


PSG_CLOCK = 3579545
CURVE_CLOCKS = 3              # a PSG volume step at most every 15 ms (the Game Gear plays a frame each 16.7 ms)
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


def a_weighting(wave_, rate):
    """dB the A-weighting takes off a sound (its weighted power against its power)."""
    import numpy as np
    x = np.asarray(wave_, float)
    x = x - x.mean()
    power = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    f2 = np.maximum(np.fft.rfftfreq(len(x), 1 / rate), 1e-3) ** 2
    gain = 12194 ** 2 * f2 * f2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194 ** 2))
    return 10 * math.log10(max((power * (gain * 10 ** 0.1) ** 2).sum(), 1e-12) / max(power.sum(), 1e-12))


def square_weight(rom, sample, pitch, adsr, played, tools=ROOT / 'decoder/tools'):
    """dB a square wave at MIDI key `played` sounds louder to the ear (A-weighted) than the sample at its
    pitch, at the same power: the Game Gear's notes are that much lower. A low pad lifted an octave onto
    a square (the title's 62 Hz pad: +4.6 dB) is far brighter than the sample; a near-sine lead is even."""
    import sys
    import numpy as np
    key = (sample, round(12 * math.log2(max(pitch, 1))), played)
    if key not in _WEIGHTS:
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from render_sample import render_sample
        wave_ = np.asarray(render_sample(rom, sample, pitch, *(adsr or (None, None)), None, seconds=0.6), float)
        if wave_.ndim > 1:
            wave_ = wave_.mean(1)
        body = wave_[len(wave_) // 6:]
        t = np.arange(16384) / rom_song.DSP_RATE
        square = np.sign(np.sin(2 * math.pi * 440 * 2 ** ((played - 69) / 12) * t))
        _WEIGHTS[key] = a_weighting(square, rom_song.DSP_RATE) - a_weighting(body, rom_song.DSP_RATE) \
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
        if decay is not None and not held and index in carriers:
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
FORMATS = {'VGM': dict(fm='F%d', pcm='F6', pcm2=None, chip='OPN2', rate=8000, head=[]),
           'GG': dict(fm=None, pcm=None, pcm2=None, chip=None, rate=None, head=[], parts='gg_parts', psg_db=0.0,
                      gains='gg_gains', curves=True),
           'XGM': dict(fm='E%02d', pcm='E06', pcm2='E10', chip='OPN2X', rate=14000, head=['\tXGMBaseFrame =NTSC']),
           'XGM2': dict(fm='E%02d', pcm='E06', pcm2='E10', chip='OPN2X2', rate=13300, head=['\tXGMBaseFrame =NTSC'])}
PCM_PARTS = ('F6', 'F7')      # md_parts names for the PCM lines: the DAC, and the driver's second channel
PCM_STEP_DB = 2.0             # drum hits of one sample and pitch share a PCM instrument within this
SILENT_DB = 20.0              # a drum hit this far under the part's loudest hit is left out: it is not heard


def gwi(events, song, voices=None, output='VGM', drums=None, rom=None, lifted=None, left_out=None):
    """The MML text of a table entry (rom_songs, with its parts by sample) from its trace.

    output: 'VGM', 'XGM' or 'XGM2' (mml2vgm's Format). drums: a list that receives the PCM instruments
    the text names: (number, sample ID, pitch, dB under the song's loudest note, file name); compile_vgm()
    renders them from the ROM. lifted: a dict that receives the octaves a PSG part plays up (PSG_LOWEST).
    left_out: a list that receives the parts this format has no channel for (the second PCM line in a VGM)."""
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
    total = clock(song['seconds'] * rom_song.DSP_RATE)
    loop = clock(song.get('loop_from', 0.0) * rom_song.DSP_RATE)
    by_voice = {}
    for note in played:
        by_voice.setdefault(note[2], []).append(note)
    instruments, lengths = {}, {}
    # What an FM voice or a PCM hit has to match is the note's peak, since the chip's level sets the peak of
    # its envelope: the greater of the note's mean and of its first 60 ms (a struck note peaks at its start,
    # one that rises slowly later). The mean alone left struck notes quiet, the first 60 ms alone left the
    # rising ones quiet, and taking one measure for some parts and the other for the rest put the parts out
    # of balance with each other (sound 9's breathy line came out 26 dB under the music box, not 4 dB over).
    def peak_of(note):
        return max(note[5], note[7]) if note[7] > -100 else note[5]
    loudest = top_level = max(peak_of(note) for note in played)
    # "F6" takes the drum notes of its voices (the PCM); the other parts take their voices' other notes, so a
    # voice that plays drums and, now and then, a melodic sample is named in both.
    # A song's `pcm_samples` play on a PCM line as the drums do, at their own pitch: for a sample no FM
    # voice comes near (the breathy, pitchless texture of sounds 9 and 8, say).
    on_pcm = {str(sample) for sample in song.get('pcm_samples', [])}
    pcm_names = tuple(name for name in PCM_PARTS if form.get('pcm2') or name == PCM_PARTS[0]) + ('S4',)

    def is_drum(note):
        part = parts[str(note[3])]
        return bool('drums' in part or part.get('pcm') or str(note[3]) in on_pcm)
    for drum in (True, False):
        assigned = {voice for name, group in chip_parts.items() if (name in (*PCM_PARTS, 'S4')) == drum
                    for voice in group}
        missing = sorted({voice for voice, notes in by_voice.items() if any(is_drum(n) == drum for n in notes)} - assigned)
        if missing and drum:
            raise ValueError(f'Sound {song["logical"]}: voices {missing} play drums or PCM: name them in '
                             f'{form.get("parts", "md_parts")} "F6", "F7" or "S4"')
        if missing:
            raise ValueError(f'Sound {song["logical"]}: the driver\'s voices {missing} have no part in {form.get("parts", "md_parts")}')
    # `drums_on` can only send a sample where the song has a part: a sample sent to a part that is not
    # in md_parts would be left out without a word (305 悪夢: "F6+S4" played on the noise alone).
    for sample, where in song.get('drums_on', {}).items():
        nowhere = [part for part in str(where).split('+') if part not in chip_parts]
        if nowhere:
            raise ValueError(f'Sound {song["logical"]}: drums_on sends sample {sample} to {nowhere}, '
                             f'which {form.get("parts", "md_parts")} has no part for')
    numbers, lines, envelopes = {}, [], {}

    # `gains`: dB by sample, or by "sample@part" where a sample sounds on two channels at once.
    # The Game Gear's are `gg_gains`: its part names are the Mega Drive's PSG's, but not its balance.
    gains = {str(where): float(db) for where, db in song.get(form.get('gains', 'gains'), {}).items()}
    on_part = ['']

    def level_of(note, part):
        lift = gains.get(f'{note[3]}@{on_part[0]}', gains.get(str(note[3]), 0.0))
        return peak_of(note) + part.get('gain', 0.0) + lift - loudest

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

    def contour(note, length, played=None):
        """(dB of each clock against the note's level, dB to take off for the square) for `length` clocks."""
        part = parts[str(note[3])]
        adsr = tuple((note[8] or {}).get('adsr') or ()) or None
        # A drum sample has no tone: its level over 20 ms windows (two periods of 50 Hz).
        frequency = 440 * 2 ** ((rom_song.semitones(part, note[4]) - 69) / 12) if 'reference' in part else 50.0
        curve = note_curve(rom, note[3], note[4], adsr, max(1, length), rom_song.DSP_RATE / frequency)[:max(1, length)]
        power = [10 ** (c / 10) for c in curve]
        reference = 10 * math.log10(max(sum(power) / len(power), sum(power[:12]) / len(power[:12]), 1e-3))
        weight = square_weight(rom, note[3], note[4], adsr, played) if played is not None else 0.0
        return [c - reference for c in curve], weight
    if weigh:
        tops = []
        for name, group in chip_parts.items():
            drum_part = name == 'S4'
            line = sorted((n for v in group for n in by_voice.get(v, []) if is_drum(n) == drum_part), key=lambda n: n[:5])
            lift = 0 if drum_part else lift_of(line)
            for index, note in enumerate(line):
                length = clock(note[1] if drum_part else shape_of(note)[2]) - clock(note[0])
                played = None if drum_part else round(rom_song.semitones(parts[str(note[3])], note[4])) + lift
                relative, weight = contour(note, length, played)
                tops.append(peak_of(note) - weight + max(relative))
        loudest = max(tops)

    for name, group in chip_parts.items():
        psg = name.startswith('S')
        on_part[0] = name
        if name == PCM_PARTS[1] and not form.get('pcm2'):
            # A plain VGM is the chip alone, which has one DAC: the second PCM line only exists under the
            # XGM drivers, which mix it on the Z80. The VGM `check` then measures the song without it.
            if left_out is not None:
                left_out.append(name)
            continue
        drum_part = name in pcm_names
        line = sorted((note for voice in group for note in by_voice.get(voice, []) if is_drum(note) == drum_part),
                      key=lambda n: n[:5])
        if drum_part and song.get('drums_on'):
            # `drums_on` sends each drum sample to the DAC ("F6"), the PSG's noise ("S4") or both ("F6+S4"):
            # a hi-hat's 4-10 kHz wants the noise where the kick and the snare want the DAC.
            where = {str(sample): str(part) for sample, part in song['drums_on'].items()}
            line = [note for note in line if name in where.get(str(note[3]), name).split('+')]
        if drum_part:
            # The driver keys a drum voice again at no volume between the hits (the title's tambourine: two
            # silent re-keys after each hit). On the chip those would cut the hit short, where the source's
            # echo carries it on, so a hit that cannot be heard is left out and the one before it rings.
            loudest_hit = max((peak_of(note) for note in line), default=0.0)
            line = [note for note in line if peak_of(note) > loudest_hit - SILENT_DB]
        struck = line if drum_part else []
        if not psg:
            if struck:
                name = form['pcm2'] if on_part[0] == PCM_PARTS[1] else form['pcm']
            else:
                name = form['fm'] % int(name[1:])
        if struck and name == 'S4':
            # The PSG's noise: a hit is a note at one of the three fixed rates (w4, w5, w6 in mml2vgm:
            # the highest, half and a quarter of it), chosen by the pitch the driver plays the sample at.
            out, at, volume_now, mode_now = [], 0, None, None
            top = max(note[4] for note in struck)
            for index, note in enumerate(struck):
                start = clock(note[0])
                following = clock(struck[index + 1][0]) if index + 1 < len(struck) else total
                if following <= start:
                    continue
                if start > at:
                    out.append(_length('r', start - at))
                mode = 4 + min(2, max(0, round(-math.log2(note[4] / top))))
                if mode != mode_now:
                    out.append(f'w{mode}')
                    mode_now = mode
                length = min(following - start, max(2, clock(shape_of(note)[2]) - start))
                if curves:
                    # The hit dies away as the drum sample does (a noise held at one level hissed on).
                    relative, _ = contour(note, length)
                    base = 15 + (level_of(note, parts[str(note[3])]) + psg_db) / PSG_STEP_DB
                    steps = _steps([max(0, min(15, round(base + r / PSG_STEP_DB))) for r in relative])
                    silent = next((begin for begin, volume in steps if volume == 0), None)
                    if silent is not None:          # the hit has died away: a rest from there
                        steps = [step for step in steps if step[0] < silent]
                        length = min(length, silent)
                    if not steps:
                        continue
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
                volume = max(1, min(15, round(15 + (level_of(note, parts[str(note[3])]) + psg_db) / PSG_STEP_DB)))
                if volume != volume_now:
                    out.append(f'v{volume}')
                    volume_now = volume
                out.append(_length('o4c', length))
                at = start + length
            if total > at:
                out.append(_length('r', total - at))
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
            out, at, now = [], 0, None
            for index, note in enumerate(struck):
                start = clock(note[0])
                following = clock(struck[index + 1][0]) if index + 1 < len(struck) else total
                if following <= start:
                    continue
                under = min(0.0, round(level_of(note, parts[str(note[3])]) / PCM_STEP_DB) * PCM_STEP_DB)
                key = (note[3], note[4], under)
                number = instruments.setdefault(key, len(instruments) + 1)     # mml2vgm takes no PCM number 0
                lengths[key] = max(lengths.get(key, 0.0), (following - start) / CLOCKS)
                if start > at:
                    out.append(_length('r', start - at))
                if number != now:
                    out.append(f'@{number}')
                    now = number
                out.append(_length('c', following - start).replace('&', ''))
                at = following
            if total > at:
                out.append(_length('r', total - at))
            lines.append(f"'{name} T250 m1 o4")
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
        out, at, voice_now, volume_now, octave_now = [], 0, None, None, None
        lift = lift_of(line) if psg else 0
        if lift and lifted is not None:
            lifted[name] = lift // 12
        for index, note in enumerate(line):
            part = parts[str(note[3])]
            held, release, audible = shape_of(note)
            if held is None:
                held = bool(part.get('hold'))
            start, end = clock(note[0]), clock(audible)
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
                end = start + 1
            if start > at:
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
            if psg and curves:
                key_played = round(rom_song.semitones(part, note[4])) + lift
                relative, weight = contour(note, end - start, key_played if weigh else None)
                base = 15 + (level_of(note, part) - weight + psg_db) / PSG_STEP_DB
                steps = _steps([max(0, min(15, round(base + r / PSG_STEP_DB))) for r in relative])
                volume = steps[0][1]
                moves = {start + begin: v for begin, v in steps[1:]}
            if volume != volume_now:
                out.append(f'v{volume}')
                volume_now = volume
            segments = _segments(part, note[4], note[6], start, end, psg_lift=lift if psg and curves else None)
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
                key += lift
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
    head = ["'{", f'\tTitleName    =sound {song["logical"]}', f'\tFormat       ={"VGM" if output == "GG" else output}', *form['head'],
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
    longest = {}
    for (sample, pitch, under), length in lengths.items():
        longest[sample, pitch, under] = max(2.0, length)
    # mml2vgm takes '@n' on the YM2612's PCM channel only where an FM voice of that number is defined as
    # well (MMLAnalyze.cs checks instFM whatever the channel's mode): a stand-in voice for each PCM number.
    stand_in = next(iter(voices.values()))
    for number in sorted(set(instruments.values()) - set(numbers.values())):
        defined.append(voice_text(number, stand_in, False))
    for (sample, pitch, under), number in sorted(instruments.items(), key=lambda item: item[1]):
        file = f'drum-{sample}-{pitch}-{round(-under)}.wav'
        pcm.append(f"'@ P {number},\"{file}\",{form['rate']},100,{form['chip']}")
        if drums is not None:
            drums.append((number, sample, pitch, under, file, longest.get((sample, pitch, under), 2.0)))
    conductor = "'Cn1 T250 " + (_length('r', loop) if loop else '') + ' L ' + _length('r', total - loop)
    return '\n'.join(head + defined + shaped + pcm + ['', conductor] + lines) + '\n'


def _steps(volumes):
    """[(clock, volume)] where a PSG volume (one a clock) changes, at most every CURVE_CLOCKS clocks."""
    out = [(0, volumes[0])]
    for k, volume in enumerate(volumes):
        if volume != out[-1][1] and k - out[-1][0] >= CURVE_CLOCKS:
            out.append((k, volume))
    return out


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


def render_drums(rom, drums, directory, rate, tools=ROOT / 'decoder/tools'):
    """The PCM instruments of gwi() as WAV files (8 bit, `rate` Hz) from the ROM's samples: each at the
    driver's pitch under the sample's own envelope, as long as its longest note, its peak the note's level
    under the song's loudest note."""
    import sys
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from render_sample import render_sample
    for _number, sample, pitch, under, file, length in drums:
        wave_ = render_sample(rom, sample, pitch, seconds=min(length + 0.1, 8.0))
        peak = max(1, max(abs(v) for v in wave_))
        scale = 32000 / peak * 10 ** (under / 20)
        raw = b''.join(int(max(-32768, min(32767, v * scale))).to_bytes(2, 'little', signed=True) for v in wave_)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', str(rom_song.DSP_RATE), '-ac', '1', '-i', '-',
                        '-ar', str(rate), '-c:a', 'pcm_u8', str(Path(directory) / file)], input=raw, check=True)


def compile_vgm(text, output, compiler, rom=None, drums=(), rate=8000):
    """Write OUTPUT.gwi (and its drums' WAV files beside it) and run mml2vgm's console compiler (mvcx64)
    on it: OUTPUT.vgm, or .xgm for the XGM formats."""
    output = Path(output)
    source = output.with_suffix('.gwi')
    source.write_text(text, encoding='utf-8-sig')
    if drums:
        render_drums(rom, drums, source.parent, rate)
    result = subprocess.run([str(compiler), source.name], cwd=source.parent, capture_output=True, text=True,
                            env={'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'DOTNET_NOLOGO': '1', 'PATH': '/usr/bin:/bin',
                                 'HOME': str(Path.home())})
    report = result.stdout + result.stderr
    made = [output.with_suffix(suffix) for suffix in ('.vgm', '.xgm') if output.with_suffix(suffix).is_file()]
    if result.returncode or ' Errors : 0' not in report or not made:
        raise ValueError(f'mml2vgm failed on {source}:\n{report[-2000:]}')
    return report
