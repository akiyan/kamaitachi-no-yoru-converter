#!/usr/bin/env python3
"""A song of the ROM's driver as MML for mml2vgm on the MSX2's MSX-MUSIC (YM2413) and PSG (AY-3-8910).

The MSX's own writer (2026-11-28, the user: move the MSX's songs from the fan-made MIDI to the ROM's
sequences with mml2vgm, as the Mega Drive and the Game Gear already do). Each port decides for itself how
its chips play the source, so the Mega Drive's writer (converter/common/rom_mml.py) and the Game Gear's
(converter/gg/gg_mml.py) are left alone; what is shared is how the source is read and measured
(converter/common/rom_song.py for the trace and the notes, and rom_mml's measurements of the ROM's own
sound: a note's level curve, the ear's weighting, a sample's band and whether it has a pitch).

Why no driver on the MSX side: the runtime already plays a stream of register writes (converter/msx/
msx_music.py packs the VGM's YM2413 and AY8910 writes by frame), so an MML compiled to VGM drops straight
in, and nothing third-party ends up in the ROM or in this repository (2026-11-28, after comparing MGSDRV:
free to embed but closed-source, and its MML is another dialect).

The table entry's MSX keys:

- `msx_parts`: the channel of each of the driver's voices. "F1" to "F9" are the YM2413's melodic channels,
  "P1" to "P3" the PSG's squares, and "N1" to "N3" the same PSG channels in noise mode (the AY's noise is
  per channel, not a channel of its own as on the Game Gear). A channel takes either a tone or the noise.
  "R1" is the chip's rhythm block (its five drums, RHYTHM): a drum voice named there plays on them instead
  of the noise, and the chip then has six melodic channels, F1 to F6.
- `msx_voices`: the YM2413 instrument of each ROM sample, by number (1 to 15 of the chip's own) or by name
  from data/audio/msx-opll-voices.json (the chip's one user instrument).
- `msx_gains`: dB by sample, or by "sample@part", where a channel carries it differently from the source.
- `msx_drums_on`: by drum sample, the parts it plays on ("N1", or "N1+F6" for both), as the Mega Drive's
  `drums_on` does.
- `msx_noise_samples`: samples with no pitch of their own that play on the noise as a line (the rule for
  every port, 2026-11-27).
- `msx_rhythm`: {drum sample: "BD"} where one of the chip's five drums is chosen by hand, or "TOM+SD"
  where one of them cannot carry the sample's own sound and two sound together; the rest of a rhythm
  block's samples are measured against the chip's own (rhythm_plan).
- `msx_left_out`: {voice: why} for a voice the chips have no channel for; any other voice without a part
  stops the build.

Not here yet, and refused rather than left out quietly: a second user instrument sounding at the same time
as the first (the chip has one), and the arpeggio and octave folding the Game Gear needs (the YM2413 and
the AY reach low enough without them).

No notes are kept in the repository: the MML is made from the user's ROM at build time.
"""
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common')]
import rom_song  # noqa: E402
import rom_mml   # noqa: E402  (the source's own measurements: note_curve, ear_weighting, square_weight, tonality)

TOOLS = ROOT / 'decoder/tools'
VOICES = ROOT / 'data/audio/msx-opll-voices.json'
CLOCKS = 200                  # clocks a second: ClockCount 192 at tempo 250 (192 x 250 / 240)
LONGEST = 768                 # clocks of one note or rest command; longer ones are tied
NAMES = ('c', 'c+', 'd', 'd+', 'e', 'f', 'f+', 'g', 'g+', 'a', 'a+', 'b')
# How far each volume step sounds below the chip's loudest, measured through mml2vgm and libvgm
# (2026-11-28, on the organ and the flute: the two agree within 0.3 dB).
# The YM2413's volume is 4 bits of an even 3 dB, and its quietest step still sounds (45 dB down).
FM_STEPS = tuple(round(-3.0 * (15 - v), 1) for v in range(16))
# The AY-3-8910's sixteen amplitudes are a table of its own: about 2 dB a step at the top and 3 at the
# bottom, 38.6 dB in all, and v0 is silence. mml2vgm writes `v` straight to the register.
PSG_STEPS = (-200.0, -38.6, -36.1, -32.6, -29.0, -25.9, -23.0, -18.9, -17.5, -13.3, -10.4, -8.3, -5.9,
             -3.7, -1.8, 0.0)
# The quietest step that still sounds: the AY's v0 is silence, where the YM2413's is its own -45 dB.
FLOOR_STEP = {'F': 0, 'P': 1, 'N': 1}
# The YM2413's f-numbers, from mml2vgm's bin/fnum/FNUM_YM2413.txt (block 0): a shift is added to the
# f-number, so up is higher (the Game Gear's SN76489 takes a period, where up is lower).
FNUM = (0x0ac, 0x0b5, 0x0c0, 0x0cc, 0x0d8, 0x0e5, 0x0f2, 0x101, 0x110, 0x120, 0x131, 0x143)
# The PSG's tone period, as the SN76489's: up is lower.
PSG_CLOCK = 1789772           # the MSX's AY-3-8910 (the Z80's 3.579545 MHz halved)
# The mean frequency of the AY's noise at each of its 32 rates, measured the same way (2026-11-28): the
# chip divides its 1.79 MHz clock, so its noise is far brighter than the Game Gear's SN76489 (whose three
# rates sit at 2493, 1507 and 911 Hz) and reaches no lower than 1.4 kHz. A hit or a line takes the rate
# whose band sits closest to the sample's own (rom_mml.noise_centroid).
NOISE_BANDS = (10177, 10389, 9439, 7986, 6686, 5843, 5136, 4570, 4171, 3790, 3429, 3381, 2869, 2970, 2783,
               2645, 2515, 2426, 2248, 2048, 2195, 2039, 1996, 1958, 1715, 1616, 1699, 1594, 1616, 1615,
               1503, 1441)
# The YM2413's own five drums (mml2vgm's parts L10 to L14, its "m1" turning rhythm mode on), measured
# through mml2vgm and libvgm at hits of o1c to o6c (2026-11-29): the name, the part, how the sound's band
# follows the note it is given, the lowest and highest band it reaches, and how long a hit takes to fall
# 20 dB.
#   - The BD sounds the note itself (20 Hz at o1c to 523 at o6c, doubling with it) and the TOM five times
#     it (82 to 2610 Hz): both are tuned to the source's drum, which the AY's noise cannot be (it reaches
#     no lower than 1441 Hz, where this song's kick sits at 55 and its toms at 71-169).
#   - The SD, the HH and the CYM are noise and keep their own band whatever note they are given (3.4-4.5,
#     9.1-10.0 and 9.7-10.9 kHz over those six octaves); the figure here is the one at o4c.
#   - A hit takes one volume, not a curve: the chip's envelope shapes it and the volume register only
#     scales that (3.0 dB a step down to v5, flattening below it: v0 is 41 dB under v15 on the BD).
# Rhythm mode takes the chip's channels 7 to 9, so a song that uses it has F1 to F6 for its melody.
RHYTHM = (('BD', 'L10', 1.0, 20.0, 523.0, 0.05),
          ('SD', 'L11', None, 3962.0, 3962.0, 0.06),
          ('TOM', 'L12', 5.0, 82.0, 2610.0, 0.05),
          ('CYM', 'L13', None, 10946.0, 10946.0, 0.12),
          ('HH', 'L14', None, 9993.0, 9993.0, 0.06))
# The key the noise-like drums take: their band is their own, and the SD shares channel 8's f-number with
# the HH and the CYM channel 9's with the TOM, so one fixed key keeps them from writing over each other.
RHYTHM_KEY = 60
CURVE_CLOCKS = 3              # a volume step at most every 15 ms (the MSX's frame is 16.7 ms). `gwi`
                              # takes a slower rate for a song whose data would not fit one 16 KB bank
                              # (the user, 2026-11-29): 305 悪夢 needs one step every 60 ms.
SMOOTH_CLOCKS = 12            # a melodic note's level is averaged over 60 ms: its envelope, not its texture
STEP_HOLD = 0.75              # of a volume step the level must move before the volume follows
SILENT_DB = 20.0              # a drum hit this far under the loudest hit of its sample is left out: not heard
# Every song on one scale, so that the songs keep the source's balance with each other (as on the Game
# Gear): this level of a note, on the trace's scale, plays at the chip's loudest. A song that goes over it
# is reported.
MSX_TOP_DB = -14.5            # raised from -18.0 (318) on 2026-11-28 and from -16.5 to -15.0 and then to
                              # here on 2026-11-29, where 305 悪夢 went 1.4 dB over it and 306 せまりくる恐怖
                              # 0.4 dB (its bass); every MSX song is rebuilt when this moves
FLOOR_REACH_DB = 6.0          # a note within this much under the quietest step is lifted to it, not dropped


def clock(at):
    return round(at / rom_song.DSP_RATE * CLOCKS)


def _length(text, clocks):
    """`text` (a note with its shift, or 'r') for `clocks`, tied where it is longer than a command takes."""
    out = []
    while clocks > 0:
        step = min(clocks, LONGEST)
        out.append(f'{text}#{step}')
        clocks -= step
    return ('' if text == 'r' else '&').join(out)


def _note(key, shift, psg):
    """mml2vgm's note for a MIDI key, with its f-number (or period) shift.

    The octave each chip takes for a key, measured through mml2vgm and libvgm (2026-11-28): the YM2413's
    o4a is 218 Hz, so its octave is the MIDI key's own (as the YM2612's), while the AY's o4a is 440 Hz,
    an octave higher for the same name (as the SN76489 is two)."""
    return f'o{key // 12 - (1 if psg else 0)}{NAMES[key % 12]}' + (f'\\{shift}' if shift else '')


def _segments(part, pitch, moves, start, end, psg=False):
    """[(clock, key, shift)] of a note: its pitch at the key-on and after each move of it. The shift is the
    YM2413's f-number (up is higher) or, on the PSG, its tone period (up is lower)."""
    out = []
    # A slide can land on the release tick. Write that pitch on the last sounding
    # tick so the tail rings there, without extending the gate or retriggering.
    for at, value in [(start, pitch)] + [(clock(t), p) for t, p in moves]:
        if at > end:
            break
        at = max(start, min(at, end - 1))
        heard = rom_song.semitones(part, value)
        key = round(heard)
        if out and abs(heard - out[0][1]) < 1.0:
            key = out[0][1]                   # a vibrato stays on the note's key; a slide moves to the next
        if psg:
            base = PSG_CLOCK / (16 * 440 * 2 ** ((key - 69) / 12))
            shift = round(base * (2 ** (-(heard - key) / 12) - 1))
        else:
            base = FNUM[key % 12]
            shift = round(base * (2 ** ((heard - key) / 12) - 1))
        if out and out[-1][0] == at:
            out.pop()
        if not out or (key, shift) != out[-1][1:]:
            out.append((at, key, shift))
    return out


def _steps(levels, clocks=CURVE_CLOCKS):
    """[(clock, volume)] where a volume changes, from a level (in volume steps) a clock: at most every
    `clocks` clocks, and only where the level has moved STEP_HOLD of a step past the volume."""
    out = [(0, round(levels[0]))]
    for k, level in enumerate(levels):
        if abs(level - out[-1][1]) >= STEP_HOLD and round(level) != out[-1][1] and k - out[-1][0] >= clocks:
            out.append((k, round(level)))
    return out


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


def noise_rate(rom, sample, pitch, adsr):
    """The AY's noise rate whose band sits closest to the sample's own (rom_mml.noise_centroid)."""
    centroid = max(rom_mml.noise_centroid(rom, sample, pitch, adsr, tools=TOOLS), 1.0)
    return min(range(len(NOISE_BANDS)), key=lambda rate: abs(math.log2(NOISE_BANDS[rate] / centroid)))


def rhythm_tune(drum, band):
    """(key, f-number shift, the band it then sounds) for one of the chip's drums aimed at `band`.

    The BD and the TOM follow the note they are given (RHYTHM), so they are tuned to the source's drum
    and clamped to what they reach; the noise-like three keep their own band and take RHYTHM_KEY."""
    _name, _part, ratio, low, high, _decay = drum
    if ratio is None:
        return RHYTHM_KEY, 0, low
    got = min(max(band, low), high)
    heard = 69 + 12 * math.log2(got / ratio / 440.0)
    key = round(heard)
    base = FNUM[key % 12]
    return key, round(base * (2 ** ((heard - key) / 12) - 1)), got


def rhythm_plan(rom, line, parts, forced=None):
    """({drum sample: the drums of RHYTHM it plays on}, {sample: its band}) for a rhythm block's line.

    Each sample takes a drum of its own, and the set is the one whose total distance from the source is
    smallest: every drum is first tuned to the sample's band where it can be (rhythm_tune), so the
    comparison is between what each would really sound. The chip has five drums, so a voice with more
    drum samples than that stops the build instead of losing one quietly.

    `forced` (the table's `msx_rhythm`) pins a sample to a drum by name, and to **several** where one
    cannot carry the sample's own sound: "TOM+SD" sounds both at the hit, as the Mega Drive layers the
    PSG's noise over a PCM hit whose band it cannot reach (the user's rule, 2026-11-26). 301's snare is
    the case: its power runs from 100 Hz to 6 kHz, where the chip's TOM holds its body alone and its SD
    the noise alone. Each drum of such a pair takes its own level ("6@SD" in msx_gains).
    """
    import itertools
    samples = sorted({note[3] for note in line})
    if rom is None:
        raise ValueError('The rhythm block needs the ROM: its drums are chosen by the samples\' bands')
    by_name = {drum[0]: drum for drum in RHYTHM}
    forced = {int(sample): str(where).split('+') for sample, where in (forced or {}).items()}
    unknown = sorted({name for names in forced.values() for name in names} - set(by_name))
    if unknown:
        raise ValueError(f'msx_rhythm names {unknown}, not one of the YM2413\'s drums {sorted(by_name)}')
    taken = [name for names in forced.values() for name in names]
    if len(taken) != len(set(taken)):
        raise ValueError(f'msx_rhythm gives the same drum to two samples: {sorted(taken)}')
    free = [sample for sample in samples if sample not in forced]
    left = [drum for drum in RHYTHM if drum[0] not in taken]
    if len(free) > len(left):
        raise ValueError(f'{len(samples)} drum samples {samples} on the rhythm block: the YM2413 has '
                         f'{len(RHYTHM)} drums ({", ".join(drum[0] for drum in RHYTHM)}); send some of them '
                         'to the noise ("N1" in msx_parts, msx_drums_on)')
    bands = {}
    for sample in samples:
        hits = sorted(note[4] for note in line if note[3] == sample)
        adsr = next((tuple((note[8] or {}).get('adsr') or ()) or None for note in line if note[3] == sample), None)
        bands[sample] = max(rom_mml.noise_centroid(rom, sample, hits[len(hits) // 2], adsr, tools=TOOLS), 1.0)

    def apart(sample, drum):
        _key, _shift, got = rhythm_tune(drum, bands[sample])
        return abs(12 * math.log2(got / bands[sample]))
    best, chosen = None, ()
    for picks in itertools.permutations(left, len(free)):
        total = sum(apart(sample, drum) for sample, drum in zip(free, picks))
        if best is None or total < best:
            best, chosen = total, picks
    plan = {sample: tuple(by_name[name] for name in names) for sample, names in forced.items()}
    plan.update({sample: (drum,) for sample, drum in zip(free, chosen)})
    return plan, bands


def part_name(name):
    """mml2vgm's part for one of `msx_parts`: the YM2413's "L01" to "L09", the PSG's "A1" to "A3"."""
    if name[0] == 'F':
        return f'L{int(name[1:]):02d}'
    return f'A{int(name[1:])}'


def gwi(events, song, rom=None, left_out=None, levels=None, voices=None, rhythm=None,
        curve_clocks=CURVE_CLOCKS):
    """The MML text of a table entry (rom_songs, with its parts by sample) from its trace, for the MSX2.

    rom: the ROM, for the notes' level curves and the ear's weighting (without it every note is flat).
    left_out: a list that receives a line for what the chips have no channel for. levels: a dict that
    receives the song's loudest moment and how far it goes over MSX_TOP_DB. rhythm: a dict that receives
    a line for each drum the chip's rhythm block plays, with the band it was tuned to. curve_clocks: how
    often a volume may be written (CURVE_CLOCKS), which the caller slows for a song whose data has to fit
    one bank."""
    voices = voices if voices is not None else json.loads(VOICES.read_text())['voices']
    parts = song['parts']
    chip_parts = song['msx_parts']
    bad = [name for name in chip_parts if not (name[0] in 'FPNR' and name[1:].isdigit()
                                               and (1 <= int(name[1:]) <= 9 if name[0] == 'F'
                                                    else 1 <= int(name[1:]) <= (1 if name[0] == 'R' else 3)))]
    if bad:
        raise ValueError(f'Sound {song["logical"]}: msx_parts names {bad}, not "F1"-"F9", "P1"-"P3", '
                         '"N1"-"N3" or "R1"')
    both = sorted({name[1:] for name in chip_parts if name[0] == 'P'} & {name[1:] for name in chip_parts
                                                                        if name[0] == 'N'})
    if both:
        raise ValueError(f'Sound {song["logical"]}: PSG channel(s) {both} are named for a tone and for the '
                         'noise; the AY gives each channel one or the other')
    # Rhythm mode plays the chip's five drums on its channels 7 to 9, which then carry no melody.
    taken = sorted(name for name in chip_parts if name[0] == 'F' and int(name[1:]) > 6)
    if 'R1' in chip_parts and taken:
        raise ValueError(f'Sound {song["logical"]}: the rhythm block ("R1") takes the YM2413\'s channels 7 '
                         f'to 9, so {taken} cannot play a melody; move them to F1-F6 or drop "R1"')
    if song.get('skip'):
        skip = round(song['skip'] * rom_song.DSP_RATE)
        events = [(max(0, at - skip), *rest) for at, *rest in events]
    played = rom_song.notes(events, song['seconds'], output=True)
    total = clock(song['seconds'] * rom_song.DSP_RATE)
    loop = clock(song.get('loop_from', 0.0) * rom_song.DSP_RATE)
    by_voice = {}
    for note in played:
        by_voice.setdefault(note[2], []).append(note)

    def peak_of(note):
        """A note's level: the greater of its mean and of its first 60 ms (a struck note peaks at its start,
        one that rises slowly later)."""
        return max(note[5], note[7]) if note[7] > -100 else note[5]
    loudest = max(peak_of(note) for note in played)
    on_noise = {str(sample) for sample in song.get('msx_noise_samples', [])}

    def is_drum(note):
        return 'drums' in parts[str(note[3])] or str(note[3]) in on_noise
    left_voices = {int(voice): str(why) for voice, why in song.get('msx_left_out', {}).items()}
    if any(not why.strip() for why in left_voices.values()):
        raise ValueError(f'Sound {song["logical"]}: msx_left_out needs a reason for each voice it leaves out')
    if left_out is not None:
        left_out += [f'voice {voice} ({len(by_voice.get(voice, []))} notes): {why}'
                     for voice, why in sorted(left_voices.items())]
    for drum in (True, False):
        assigned = {voice for name, group in chip_parts.items() if (name[0] in 'NR') == drum for voice in group}
        missing = sorted({voice for voice, notes in by_voice.items() if any(is_drum(n) == drum for n in notes)}
                         - assigned - set(left_voices))
        if missing and drum:
            raise ValueError(f'Sound {song["logical"]}: voices {missing} play drums or msx_noise_samples: '
                             'name them in msx_parts "N1" to "N3" (the PSG channel the noise plays on) or '
                             '"R1" (the YM2413\'s own five drums)')
        if missing:
            raise ValueError(f'Sound {song["logical"]}: the driver\'s voices {missing} have no part in msx_parts')
    drums_on = song.get('msx_drums_on', {})
    for sample, where in drums_on.items():
        nowhere = [part for part in str(where).split('+') if part not in chip_parts]
        if nowhere:
            raise ValueError(f'Sound {song["logical"]}: msx_drums_on sends sample {sample} to {nowhere}, '
                             f'which msx_parts has no part for')
    gains = {str(where): float(db) for where, db in song.get('msx_gains', {}).items()}
    on_part = ['']

    def level_of(note, part):
        lift = gains.get(f'{note[3]}@{on_part[0]}', gains.get(str(note[3]), 0.0))
        return peak_of(note) + part.get('gain', 0.0) + lift - loudest

    def audible_of(note):
        """The note's audible end: where the driver sets a faster sustain rate (its gate time), or its key-off."""
        released = (note[8] or {}).get('release')
        return released[0] if released else note[1]
    curves = rom is not None

    def contour(note, length, played=None, toneless=False, smooth=0):
        """(dB of each clock against the note's level, dB to take off for a square) for `length` clocks.

        The source's notes are not flat, and each port follows their shape (the rule for every port,
        2026-11-26): the ROM's sample at the note's pitch under the driver's ADSR, measured over two
        periods of the note (or 20 ms windows where the note has no tone of its own and plays on the
        noise). `played` weighs a PSG square against the sample by ear; an FM voice is not weighed."""
        part = parts[str(note[3])]
        adsr = tuple((note[8] or {}).get('adsr') or ()) or None
        frequency = 440 * 2 ** ((rom_song.semitones(part, note[4]) - 69) / 12) \
            if 'reference' in part and not toneless else 50.0
        curve = rom_mml.note_curve(rom, note[3], note[4], adsr, max(1, length), rom_song.DSP_RATE / frequency,
                                   tools=TOOLS)[:max(1, length)]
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
        weight = rom_mml.square_weight(rom, note[3], note[4], adsr, played, tools=TOOLS) if played is not None else 0.0
        return [c - reference for c in curve], weight

    def part_steps(name):
        """How far each volume step of the part's chip sounds below its loudest, in dB."""
        return list(FM_STEPS) if name[0] in 'FR' else list(PSG_STEPS)
    if curves:
        # Every song on one scale: the loudest moment of each note's curve, weighed, against MSX_TOP_DB.
        tops = []
        for name, group in chip_parts.items():
            drum_part = name[0] in 'NR'
            line = sorted((n for v in group for n in by_voice.get(v, []) if is_drum(n) == drum_part),
                          key=lambda n: n[:5])
            for note in line:
                # A hit on the chip's own drums takes one volume: the chip's envelope shapes it (RHYTHM).
                if name[0] == 'R':
                    tops.append(peak_of(note))
                    continue
                length = clock(note[1] if drum_part else audible_of(note)) - clock(note[0])
                key = round(rom_song.semitones(parts[str(note[3])], note[4])) if name[0] == 'P' else None
                relative, weight = contour(note, length, key, toneless=drum_part,
                                           smooth=0 if drum_part else SMOOTH_CLOCKS)
                tops.append(peak_of(note) - weight + max(relative))
        loudest = MSX_TOP_DB
        if levels is not None:
            levels.update(loudest=max(tops), over=max(0.0, max(tops) - MSX_TOP_DB))
    lines, muted, used_voices = [], {}, {}
    for name, group in sorted(chip_parts.items()):
        on_part[0] = name
        drum_part = name[0] in 'NR'
        line = sorted((note for voice in group for note in by_voice.get(voice, []) if is_drum(note) == drum_part),
                      key=lambda n: n[:5])
        if drum_part and drums_on:
            where = {str(sample): str(part) for sample, part in drums_on.items()}
            line = [note for note in line if name in where.get(str(note[3]), name).split('+')]
        if drum_part:
            # The driver keys a drum voice again at no volume between the hits. On the chip those would cut
            # the hit short, where the source's echo carries it on, so a hit that cannot be heard is left out
            # and the one before it rings (the measure is the loudest hit of that sample).
            loudest_hit = {}
            for note in line:
                loudest_hit[note[3]] = max(loudest_hit.get(note[3], -200.0), peak_of(note))
            line = [note for note in line if peak_of(note) > loudest_hit[note[3]] - SILENT_DB]
        if name[0] == 'R':
            lines += _rhythm(song, line, parts, total, rom, peak_of, level_of, part_steps(name), rhythm,
                             on_part)
            continue
        lines += _part(song, name, line, parts, total, voices, used_voices, on_noise, rom, curves, peak_of,
                       level_of, audible_of, contour, part_steps(name), muted, left_out, curve_clocks)
    for name, (quiet, raised, count) in muted.items():
        if raised and left_out is not None:
            left_out.append(f'{name}: {raised} of {count} notes up to the quietest step of its chip '
                            f'(they lay within {FLOOR_REACH_DB:.0f} dB under it)')
        if quiet and left_out is not None:
            left_out.append(f'{name}: {quiet} of {count} notes further under that step (silent)')
        if count and quiet == count:
            raise ValueError(f'Sound {song["logical"]}: every note of {name} is under the quietest step of its chip')
    head = ["'{", f'\tTitleName    =sound {song["logical"]}', '\tFormat       =VGM', '\tClockCount   =192', '}', '']
    # The chip's one user instrument, where a sample asks for it: its OPLL definition ('@ LL in mml2vgm).
    shaped = []
    for number, (key, voice) in enumerate(sorted(used_voices.items()), 1):
        shaped += voice_text(number, voice)
    conductor = ("'Cn1 T250 " + _length('r', total)) if song.get('ends') else \
        ("'Cn1 T250 " + (_length('r', loop) if loop else '') + ' L ' + _length('r', total - loop))
    return '\n'.join(head + shaped + ['', conductor] + lines) + '\n'


def voice_text(number, voice):
    """An '@ LL definition for mml2vgm: the YM2413's two operators and then its level and feedback."""
    out = [f"'@ LL {number} \"{voice.get('name', 'user')}\"", "'  AR  DR  SL  RR  KL  MT  AM  VB  EG  KR  DT"]
    for op in voice['op']:
        out.append("'@ %03d,%03d,%03d,%03d,%03d,%03d,%03d,%03d,%03d,%03d,%03d" % tuple(
            op[key] for key in ('ar', 'dr', 'sl', 'rr', 'kl', 'mt', 'am', 'vb', 'eg', 'kr', 'dt')))
    out.append("'@ %03d,%03d" % (voice['tl'], voice['fb']))
    return out


def _reach_said(rom, sample, hits, drums):
    """What a drum of the chip cannot reach of a sample's own hits, or '' where it reaches them all.

    The drums that follow their note (the BD and the TOM) are tuned hit by hit, but they reach only so
    far (RHYTHM), so a sample the source plays over a wide range has hits the chip answers at the nearest
    band it has. 306 せまりくる恐怖 is the case: its tambourine runs from 802 to 5391 Hz, where the TOM
    stops at 2610. The hits that had to move are said with the build instead of passing quietly
    (the user's rule, 2026-11-26: nothing the source plays is dropped or bent in silence).
    """
    pitches = sorted({note[4] for note in hits})
    adsr = next((tuple((note[8] or {}).get('adsr') or ()) or None for note in hits), None)
    asked = {pitch: max(rom_mml.noise_centroid(rom, sample, pitch, adsr, tools=TOOLS), 1.0)
             for pitch in pitches}
    said = []
    for drum in drums:
        if drum[2] is None:                      # the noise-like drums keep their own band by design
            continue
        moved = [(abs(12 * math.log2(rhythm_tune(drum, asked[pitch])[2] / asked[pitch])), pitch)
                 for pitch in pitches]
        off, pitch = max(moved)
        if off < 1.0:
            continue
        count = sum(1 for note in hits if abs(12 * math.log2(
            rhythm_tune(drum, asked[note[4]])[2] / asked[note[4]])) >= 1.0)
        said.append(f'the {drum[0]} reaches {drum[3]:.0f}-{drum[4]:.0f} Hz, so {count} of the {len(hits)} '
                    f'hits sound off the source\'s own band, the furthest {asked[pitch]:.0f} Hz by '
                    f'{off:.1f} semitones')
    return ('; ' + '; '.join(said)) if said else ''


def _rhythm(song, line, parts, total, rom, peak_of, level_of, steps_db, report, on_part):
    """The rows of the YM2413's rhythm block: one per drum of the chip that the song plays.

    Each of the voice's drum samples takes one of the chip's five (rhythm_plan), and a drum that follows
    its note is tuned to the sample's band hit by hit (the toms are tuned by pitch in the source, and the
    kick sits at 55 Hz, where the AY's noise reaches no lower than 1441). A hit takes one volume and not
    a curve: the chip's own envelope gives it its shape and the volume register only scales that, so what
    answers the source's envelope here is the chip's drum itself. mml2vgm's "m1" on the first row turns
    rhythm mode on, for all five parts at once.
    """
    if not line:
        return []
    plan, bands = rhythm_plan(rom, line, parts, song.get('msx_rhythm'))
    rows, first = [], True
    for drum in RHYTHM:
        name, part, _ratio, _low, _high, decay = drum
        hits = [note for note in line if drum in plan.get(note[3], ())]
        if not hits:
            continue
        # A hit whose sample sounds on two of the chip's drums sets each one's level of its own
        # ("6@SD" in msx_gains), so the pair can be balanced as the source's hit is.
        on_part[0] = name
        out, at, volume_now = [], 0, None
        for index, note in enumerate(hits):
            # Where two hits of one drum fall within a clock of each other, the row has already reached
            # past the later one's start: it begins where the row stands, so the row cannot drift past
            # the song's own length (2026-11-29: 212's and 229's rhythm rows ran 69 and 1 clocks long,
            # which mml2vgm's own report caught as a part longer than the song).
            start = max(clock(note[0]), at)
            following = clock(hits[index + 1][0]) if index + 1 < len(hits) else total
            if following <= start:
                continue
            # The hit rings for the chip's own decay, or for the source's own length where that is longer;
            # the next hit of the same drum ends it (its key-on is the key-off of the one before).
            length = min(following - start,
                         max(round(decay * CLOCKS), clock(note[1]) - clock(note[0]), 2))
            adsr = tuple((note[8] or {}).get('adsr') or ()) or None
            band = max(rom_mml.noise_centroid(rom, note[3], note[4], adsr, tools=TOOLS), 1.0)
            key, shift, _got = rhythm_tune(drum, band)
            step = min(range(16), key=lambda v: abs(steps_db[v] - level_of(note, parts[str(note[3])])))
            if start > at:
                out.append(_length('r', start - at))
            if step != volume_now:
                out.append(f'v{step}')
                volume_now = step
            out.append(_length(_note(key, shift, False), length))
            at = start + length
        if total > at:
            out.append(_length('r', total - at))
        rows += _rows(part, 'T250 q0' + (' m1' if first else ''), ' '.join(out))
        first = False
    if report is not None:
        for sample, drums in sorted(plan.items()):
            hits = [note for note in line if note[3] == sample]
            said = ' and '.join(f'{drum[0]} at {rhythm_tune(drum, bands[sample])[2]:.0f} Hz '
                                f'({12 * math.log2(rhythm_tune(drum, bands[sample])[2] / bands[sample]):+.1f} '
                                'semitones)' for drum in drums)
            report[str(sample)] = (f'{len(hits)} hits, the source\'s band {bands[sample]:.0f} Hz: {said}'
                                   + _reach_said(rom, sample, hits, drums))
        if {'TOM', 'CYM'} <= {drum[0] for drums in plan.values() for drum in drums}:
            report['share'] = ('the TOM and the CYM share channel 9\'s f-number: the CYM sounds at the '
                               'TOM\'s tuning')
    return rows


def _part(song, name, line, parts, total, voices, used_voices, on_noise, rom, curves, peak_of, level_of,
          audible_of, contour, steps_db, muted, left_out, curve_clocks=CURVE_CLOCKS):
    """One channel's rows: a melodic line on the YM2413 or the PSG, or the noise of a PSG channel."""
    psg, drum_part = name[0] in 'PN', name[0] == 'N'
    floor = FLOOR_STEP[name[0]]
    out, at, instrument_now, volume_now, rate_now = [], 0, None, None, None
    top = max((note[4] for note in line), default=1)
    # Two of the driver's voices on one channel: where they take turns at one line this is what the channel
    # is for, but where they sound together one of them has to give way, and the chip keeps the later note.
    # How much of the earlier one is lost is said with the build rather than passing quietly (the user's
    # rule, 2026-11-26). 306 せまりくる恐怖 is the case: its two breath voices hold a semitone apart for
    # 20 s from 5 ms apart, and the noise has no pitch to tell them by, so one carries the pair.
    overlaid = []

    def volume(level):
        """The chip's volume step for a level in dB under the song's loudest, and what it really sounds."""
        best = min(range(floor, 16), key=lambda v: abs(steps_db[v] - level))
        return best, steps_db[best]
    for index, note in enumerate(line):
        start = clock(note[0])
        following = clock(line[index + 1][0]) if index + 1 < len(line) else total
        later = line[index + 1] if index + 1 < len(line) else None
        if later is not None and later[2] != note[2]:
            lost_clocks = max(2, clock(audible_of(note)) - start) - max(following - start, 0)
            if lost_clocks > CLOCKS // 4:        # a quarter of a second or more of it is not heard
                overlaid.append((note[2], later[2], lost_clocks / CLOCKS,
                                 (clock(audible_of(note)) - start) / CLOCKS))
        if following <= start:
            continue
        part = parts[str(note[3])]
        if not drum_part:
            # The sample's instrument: one of the chip's fifteen by number, or its one user instrument.
            chosen = song.get('msx_voices', {}).get(str(note[3]))
            if chosen is None:
                raise ValueError(f'Sound {song["logical"]}: sample {note[3]} has no instrument in msx_voices '
                                 '(1 to 15 of the YM2413\'s own, or a name from msx-opll-voices.json)')
            if isinstance(chosen, str):
                if chosen not in voices:
                    raise ValueError(f'Sound {song["logical"]}: sample {note[3]} names the instrument '
                                     f'{chosen!r}, which msx-opll-voices.json does not have')
                used_voices.setdefault(chosen, voices[chosen])
                if len(used_voices) > 1:
                    raise ValueError(f'Sound {song["logical"]}: {sorted(used_voices)} are user instruments '
                                     'of the YM2413, which has one; keep one and take the others from its '
                                     'own fifteen (msx_voices)')
                # The one user instrument is defined as voice 1 ('@ LL 1) and selected with "@1";
                # the chip's own fifteen are selected with mml2vgm's "@I" instead (its "@" is a definition).
                command = '@1'
            else:
                number = int(chosen)
                if not 1 <= number <= 15:
                    raise ValueError(f'Sound {song["logical"]}: sample {note[3]} asks for instrument {number}: '
                                     'the YM2413 has 1 to 15, or a name for its user instrument')
                command = f'@I{number}'
            if command != instrument_now:
                out.append(command)
                instrument_now = command
        length = min(following - start, max(2, clock(audible_of(note)) - start))
        if start > at:
            out.append(_length('r', start - at))
            at = start
        if drum_part:
            adsr = tuple((note[8] or {}).get('adsr') or ()) or None
            rate = noise_rate(rom, note[3], note[4], adsr) if rom else \
                min(31, max(0, 18 + 6 * round(-math.log2(note[4] / top))))
            if rate != rate_now:
                out.append(f'P2 w{rate}')         # the channel plays the noise alone, at that rate
                rate_now = rate
        # The noise has no pitch of its own: a hit is a note at its rate, so only a tone takes the segments
        # of the source's pitch (and its moves: the driver's vibrato and slides).
        # notes() keeps the pitch history separately from the ADSR and release in note[8].
        # Enable it as each arrangement is checked for playback and bank size.
        moves = ((t, p) for t, p in note[6] if t <= audible_of(note)) if song.get('msx_pitch_moves') else ()
        pitch = [] if drum_part else _segments(part, note[4], moves, start, start + length, psg=psg)
        if not curves:
            step, _ = volume(level_of(note, part))
            if step != volume_now:
                out.append(f'v{step}')
                volume_now = step
            out.append(_pieces(pitch, start, start + length, drum_part, psg))
            at = start + length
            continue
        key = round(rom_song.semitones(part, note[4])) if psg and not drum_part else None
        relative, weight = contour(note, length, key, toneless=drum_part,
                                   smooth=0 if drum_part else SMOOTH_CLOCKS)
        base = level_of(note, part) - weight
        want = [base + value for value in relative]
        raw, lost = _reach(want, steps_db, floor, name, muted)
        volumes = _steps([min(range(floor, 16), key=lambda v: abs(steps_db[v] - x)) for x in raw],
                         curve_clocks)
        peak = max(range(len(volumes)), key=lambda index: volumes[index][1])
        # Where the chip's quietest step is silence (the AY's v0), a note ends at the first silent step
        # after its loudest; the YM2413's own quietest step sounds, so there a note runs to its gate.
        silent = next((begin for begin, step in volumes[peak:] if step < floor), None)
        if silent is not None:
            volumes = [step for step in volumes if step[0] < silent]
            length = min(length, max(1, silent))
        while len(volumes) > 1 and volumes[0][1] < floor:
            volumes = volumes[1:]
        if lost or not volumes or volumes[0][1] < floor:
            at = start                            # its rest is written: the part has reached its start
            continue
        if volumes[0][0]:
            out.append(_length('r', volumes[0][0]))
        if volumes[0][1] != volume_now:
            out.append(f'v{volumes[0][1]}')
        pieces = []
        for (begin, step), until in zip(volumes, [v[0] for v in volumes[1:]] + [length]):
            if until > begin:
                pieces.append((f'v{step}' if pieces else '')
                              + _pieces(pitch, start + begin, start + until, drum_part, psg))
                volume_now = step
        out.append('&'.join(pieces))
        at = start + length
    if total > at:
        out.append(_length('r', total - at))
    if overlaid and left_out is not None:
        worst = max(overlaid, key=lambda item: item[2])
        left_out.append(f'{name}: {len(overlaid)} note(s) cut short by another voice of the source sounding '
                        f'at once on this channel, the longest voice {worst[0]}\'s {worst[3]:.2f} s note '
                        f'with {worst[2]:.2f} s of it lost to voice {worst[1]}')
    header = 'T250 q0' + ('' if drum_part else '')
    body = ''.join(out).replace('@', ' @').replace('v', ' v').replace('P2', ' P2').replace('r#', ' r#')
    return _rows(part_name(name), header, body)


def _pieces(pitch, start, end, drum_part, psg):
    """The note from `start` to `end` as mml2vgm commands: its key and shift at each move of its pitch."""
    out = []
    points = [(at, key, shift) for at, key, shift in pitch if at < end] or [(start, 60, 0)]
    for (at, key, shift), until in zip(points, [p[0] for p in points[1:]] + [end]):
        begin = max(at, start)
        if until > begin:
            out.append(_length('o4c' if drum_part else _note(key, shift, psg), until - begin))
    return '&'.join(out)


def _reach(levels, steps_db, floor, name, muted):
    """The note's levels in dB, lifted to the chip's quietest step where they lie just under it, and a flag
    for a note that stays under it (counted in `muted` and reported, never dropped in silence)."""
    floor = steps_db[floor]
    quiet, raised, count = muted.get(name, (0, 0, 0))
    top = max(levels)
    lost = False
    if top < floor:
        if top >= floor - FLOOR_REACH_DB:
            levels = [value + (floor - top) for value in levels]
            raised += 1
        else:
            quiet, lost = quiet + 1, True
    muted[name] = (quiet, raised, count + 1)
    return levels, lost


def compile_vgm(text, output, compiler):
    """Write OUTPUT.gwi and run mml2vgm's console compiler on it; returns its report."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    gwi = output.with_suffix('.gwi')
    gwi.write_text(text, encoding='shift_jis', errors='replace')
    done = subprocess.run([str(compiler), str(gwi)], capture_output=True, text=True, check=False)
    report = done.stdout + done.stderr
    if done.returncode or not output.with_suffix('.vgm').is_file():
        raise ValueError(f'mml2vgm failed for {gwi}:\n{report}')
    return report
