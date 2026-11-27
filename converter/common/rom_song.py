#!/usr/bin/env python3
"""A song the source starts as a sound effect, converted from the ROM's own sequence to MIDI.

For the songs no fan-made MIDI matches (2026-11-24 the user's choice for sound 12), the build plays
the ROM's sequence itself. The decoder's SPC700/S-DSP model runs the ROM's sound driver as for the
sound effects (render_route_sfx), and trace() records what the driver does to the DSP: each voice's
key-on with its sample and pitch, its key-off and its volume, at the DSP sample they happen.

midi() turns the trace into a MIDI file that the BGM's converter (midi2vgm) plays like a fan-made
one. The table (data/audio/early-solution-music.json "rom_songs") says, for each ROM sample the song
uses (the sample table's ID, $10:8000), how it plays:

- a melodic part: a GM program (midi2vgm picks the FM voice from it) and a reference, the MIDI note
  that the sample sounds at a pitch register value. The pitch register is the playback rate, so a
  note is the reference's plus 12 log2 of the pitches' ratio. `chord` lists the notes a sample
  holding a chord sounds (semitones from the reference). `voices`: "apart" gives each of the driver's
  voices playing the part its own MIDI channel, for a part whose voices bend apart (a vibrato on a
  melody played by two voices in turn; "auto": apart where more than one voice plays the sample and
  the driver moves the pitch of a quarter of its notes or more). `vibrato`: false leaves out the driver's
  small pitch moves (under a semitone over a note) and keeps slides. `hold`: the sample is held at its level until the key-off, so the Mega
  Drive's FM voice must not decay (midi2vgm --fm-hold). `fm`: the Mega Drive's FM voice by name (midi2vgm's own or one
  of the table's "fm_voices"), instead of midi2vgm's choice by GM program.
- drums: GM drum notes by pitch; the table's `drums` renders each from the same ROM sample at
  that pitch (prepare_music), so the hits keep the source's own sound.

Velocities follow each note's output (the sample under its envelope, times the voice's loudest
volume) against the song's loudest note, on GM's 40 log10 curve, plus a part's `gain` in dB. A part
with `level`: "attack" takes the output of each note's first 60 ms instead of the whole note's, for
a sample that dies away while it is held. Voices that sound the same
note together (a detuned pair) play it once. Notes are cut at `seconds`, the song's turn, where
midi2vgm loops back to the start.
"""
import math
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
DSP_RATE = 32040
STEP = 32                    # DSP samples between the trace's stamps (1 ms)
HEAD = DSP_RATE * 60 // 1000 # DSP samples of a note's start that its attack level is measured over (60 ms)
PPQ, TEMPO = 480, 500000     # 120 beats a minute: 960 ticks a second
DRUM_CHANNEL = 9


def s8(value):
    return value - 256 if value & 0x80 else value


def trace(rom, logical, seconds, tools=ROOT / 'decoder/tools', clock='render', control=None, controls=()):
    """[(DSP sample, kind, voice, *values)]: ('on', sample ID, pitch, volume), ('off',), ('vol', volume),
    ('pitch', pitch) when the driver moves a voice's pitch (logged at its high byte, which it writes after
    the low one), and ('level', mean square) before each key-on and key-off: the voice's output (the
    sample under its envelope, before the volume) since the voice's last key-on, and ('head', mean square),
    the same over the note's first HEAD samples; ('loud', mean square, mean square of the head) is the
    voice's output under its volume as well, so it follows the volume the driver moves within a note.
    ('env', ADSR1, ADSR2, GAIN, mean square so far) is each write of a voice's envelope registers.

    clock: 'dsp' stamps the events with the DSP samples since the play command, so the notes the driver
    plays while the CPU still sends the song's samples keep their times; 'render' (the first songs
    converted) starts the clock after the play command returns, and those notes all fall on 0.

    controls: [(seconds, program)] sent to the sound after the play command, as the story's $1047 does (27,
    すてきな宝物, goes on from its music box to its theme where the pass ends after control 1)."""
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from spc_host import Host, sample_lists
    import render_route_sfx
    sequence, first = render_route_sfx.sound_descriptor(rom, logical)
    # control: the value the CPU sends with the play command where it is not the sound's own (the screens
    # before the story start their songs with 32).
    control = first if control is None else control
    before, after = sample_lists(rom, sequence)
    ids = before + after                       # the driver's sample numbers (SRCN) in load order
    host = Host(rom)
    host.boot()
    dsp = host.dsp
    events, now = [], [0]
    write = dsp.write
    power, count = [0.0] * 8, [0] * 8
    head, heads = [0.0] * 8, [0] * 8
    loud, loud_head = [0.0] * 8, [0.0] * 8
    regs = dsp.regs
    by_dsp = clock == 'dsp'
    original = dsp.sample

    def sample():
        original()
        for i, v in enumerate(dsp.voices):
            if v.output:
                power[i] += v.output * v.output
                count[i] += 1
                base = i << 4
                gain = (abs(s8(regs[base])) + abs(s8(regs[base | 1]))) / 256
                heard = v.output * gain
                loud[i] += heard * heard
                if heads[i] < HEAD:
                    head[i] += v.output * v.output
                    loud_head[i] += heard * heard
                    heads[i] += 1
        if by_dsp:
            now[0] += 1
    dsp.sample = sample

    def level(voice):
        events.append((now[0], 'level', voice, power[voice] / count[voice] if count[voice] else 0.0))
        events.append((now[0], 'head', voice, head[voice] / heads[voice] if heads[voice] else 0.0))
        events.append((now[0], 'loud', voice, loud[voice] / count[voice] if count[voice] else 0.0,
                       loud_head[voice] / heads[voice] if heads[voice] else 0.0))
        power[voice], count[voice] = 0.0, 0
        head[voice], heads[voice] = 0.0, 0
        loud[voice], loud_head[voice] = 0.0, 0.0

    def volume(voice):
        return (abs(s8(dsp.regs[voice << 4])) + abs(s8(dsp.regs[voice << 4 | 1]))) // 2

    def watched(address, value):
        write(address, value)
        if address in (0x4C, 0x5C):
            for voice in range(8):
                if value >> voice & 1:
                    base = voice << 4
                    level(voice)
                    if address == 0x4C:
                        srcn = dsp.regs[base + 4]
                        if srcn >= len(ids):
                            raise ValueError(f'Sound {logical}: voice {voice} plays sample number {srcn} not loaded')
                        pitch = dsp.regs[base + 2] | (dsp.regs[base + 3] & 0x3F) << 8
                        events.append((now[0], 'on', voice, ids[srcn], pitch, volume(voice)))
                    else:
                        events.append((now[0], 'off', voice))
        elif address < 0x80 and address & 0x0F in (0, 1):
            events.append((now[0], 'vol', address >> 4, volume(address >> 4)))
        elif address < 0x80 and address & 0x0F in (5, 6, 7):
            # The envelope the driver sets as a note sounds: it ends a note by a faster sustain rate (ADSR2)
            # at the note's gate time, not by the key-off, which only comes just before the voice's next note.
            voice, base = address >> 4, address & 0x70
            events.append((now[0], 'env', voice, dsp.regs[base + 5], dsp.regs[base + 6], dsp.regs[base + 7],
                           loud[voice] / count[voice] if count[voice] else 0.0))
        elif address < 0x80 and address & 0x0F == 3:
            base = address & 0x70
            events.append((now[0], 'pitch', address >> 4, dsp.regs[base + 2] | (dsp.regs[base + 3] & 0x3F) << 8))
    dsp.write = watched
    host.play(sequence, control)

    def last_levels():
        """A level for every voice still sounding at the end: a note the driver never keys off inside the
        window would otherwise have none, and notes() would read it as silence. 308 うろつく殺人犯 holds
        its pad for the whole turn, and that note - the loudest thing between the drum hits - was being
        rendered silent on every port (2026-11-27)."""
        for voice in range(8):
            if count[voice]:
                level(voice)
    pending = sorted(controls)

    def send():
        while pending and now[0] >= pending[0][0] * DSP_RATE:
            host.control(sequence, pending.pop(0)[1])
    if by_dsp:
        while now[0] < seconds * DSP_RATE:
            send()
            host.render(STEP)
        last_levels()
        return events
    for _ in range(math.ceil(seconds * DSP_RATE / STEP)):
        send()
        host.render(STEP)
        now[0] += STEP
    last_levels()
    return events


def echo_of(rom, logical, tools=ROOT / 'decoder/tools', control=None, seconds=2.5):
    """{evol, efb, edl, fir, voices}: the echo the driver sets for a sound, read from the S-DSP after
    `seconds` of play. Every song of this ROM runs through it (80 ms and near unity for most), and no
    port's chip has an echo of its own, so a port can only bake it into what it renders itself.
    """
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from spc_host import Host
    import render_route_sfx
    sequence, first = render_route_sfx.sound_descriptor(rom, logical)
    host = Host(rom)
    host.boot()
    host.play(sequence, first if control is None else control)
    for _ in range(round(seconds * DSP_RATE / STEP / 64)):
        host.render(STEP * 64)
    regs = host.dsp.regs
    return dict(evol=s8(regs[0x2C]), efb=s8(regs[0x0D]), edl=regs[0x7D] & 0x0F,
                fir=[s8(regs[0x0F | voice << 4]) for voice in range(8)],
                voices=[voice for voice in range(8) if regs[0x4D] >> voice & 1])


def notes(events, seconds, output=False):
    """[(start, end, voice, sample ID, pitch, level, moves, attack: the level of the note's first HEAD
    samples)] in DSP samples, cut at `seconds`; level: the
    note's output in dB of full scale, its envelope's mean square times its loudest volume; moves: the
    [(DSP sample, pitch)] the driver sets while the note sounds (a slide). output: both levels are the
    voice's output under the volume the driver sets as the note sounds (the trace's 'loud'), instead of
    the envelope's times the loudest volume, and a ninth value gives the note's envelope: `adsr` (ADSR1, ADSR2)
    at its key-on and `release` (DSP sample, sustain rate) where the driver sets a faster sustain rate as the
    note sounds: the note's audible end, from which it falls at that rate."""
    end_of_song = round(seconds * DSP_RATE)
    closed, shaped = [], {}
    playing, out, measured, moves, heads, louds = {}, [], {}, {}, {}, {}
    envelope, release = {}, {}       # voice -> (ADSR1, ADSR2) at the key-on; (at, sustain rate, level) of its release

    def close(voice, at):
        start, sample, pitch, loudest = playing.pop(voice)
        closed.append((envelope.get(voice), release.pop(voice, None)))
        if start < end_of_song:
            out.append([start, min(at, end_of_song), voice, sample, pitch, loudest, moves.pop(voice, [])])
            shaped[id(out[-1])] = closed[-1]
    for at, kind, voice, *values in events:
        if kind == 'level':
            measured[voice] = values[0]
            heads.pop(voice, None)
        elif kind == 'head':
            heads[voice] = values[0]
        elif kind == 'loud':
            louds[voice] = values
        elif kind == 'env':
            adsr1, adsr2, _gain, so_far = values
            if voice in playing and at > playing[voice][0] + 64 and voice not in release:
                # A sustain rate set after the key-on, faster than the note began with: the note's release.
                before = envelope.get(voice, (adsr1, adsr2))
                if adsr1 & 0x80 and adsr2 & 0x1F > before[1] & 0x1F:
                    release[voice] = (at, adsr2 & 0x1F, so_far)
            else:
                envelope[voice] = (adsr1, adsr2)
        elif kind == 'on':
            if voice in playing:
                close(voice, at)
            sample, pitch, volume = values
            playing[voice] = [at, sample, pitch, volume]
            moves[voice] = []
        elif kind == 'off' and voice in playing:
            close(voice, at)
        elif kind == 'pitch' and voice in playing and at < end_of_song:
            if values[0] != (moves[voice][-1][1] if moves[voice] else playing[voice][2]):
                moves[voice].append((at, values[0]))
        elif kind == 'vol' and voice in playing:
            playing[voice][3] = max(playing[voice][3], values[0])
        if kind in ('on', 'off') and out and out[-1][2] == voice and len(out[-1]) == 7:
            # The level logged at this key event belongs to the note that just closed.
            volume = out[-1][5]
            power = measured.get(voice, 0.0)
            out[-1].append(10 * math.log10(max(power * (volume / 128) ** 2 / 32768 ** 2, 1e-12)))
            start = heads.get(voice, power)
            out[-1].append(10 * math.log10(max(start * (volume / 128) ** 2 / 32768 ** 2, 1e-12)))
            if output and voice in louds:
                out[-1][7:9] = [10 * math.log10(max(value / 32768 ** 2, 1e-12)) for value in louds.pop(voice)]
                _envelope, released = shaped.get(id(out[-1]), (None, None))
                if released and released[2] > 0:
                    # The note's level is its output up to its release, not over the fall that follows.
                    out[-1][7] = 10 * math.log10(max(released[2] / 32768 ** 2, 1e-12))
    for voice in list(playing):
        close(voice, end_of_song)
        # The trace's last levels (rom_song.trace: last_levels) belong to these notes, which no key event
        # closed: without this a note held to the end of the window reads as silence.
        if out and out[-1][2] == voice and len(out[-1]) == 7:
            volume = out[-1][5]
            power = measured.get(voice, 0.0)
            out[-1].append(10 * math.log10(max(power * (volume / 128) ** 2 / 32768 ** 2, 1e-12)))
            start = heads.get(voice, power)
            out[-1].append(10 * math.log10(max(start * (volume / 128) ** 2 / 32768 ** 2, 1e-12)))
            if output and voice in louds:
                out[-1][7:9] = [10 * math.log10(max(value / 32768 ** 2, 1e-12)) for value in louds.pop(voice)]
    done = []
    for n in out:
        first, released = shaped.get(id(n), (None, None))
        if released and released[0] >= end_of_song:
            released = None
        shape = dict(adsr=first, release=released[:2] if released else None) if output else None
        done.append(tuple(n[:5]) + (n[7] if len(n) > 7 else -120.0, n[6], n[8] if len(n) > 8 else -120.0)
                    + ((shape,) if output else ()))
    return sorted(done, key=lambda n: n[:5])


def semitones(part, pitch):
    """The MIDI note (fractional) a melodic part's pitch register value sounds."""
    reference, at = part['reference']
    return at + 12 * math.log2(pitch / reference)


def note_of(part, pitch):
    return round(semitones(part, pitch))


BEND_RANGE = 2.0             # midi2vgm takes the GM default (semitones)
FM_VELOCITY_DB = 16.5        # midi2vgm's FM: velocity 1 is this far under velocity 127


def drum_of(part, pitch):
    """The GM drum note of the pitch nearest `pitch` in the part's table."""
    table = {int(p): n for p, n in part['drums'].items()}
    return table[min(table, key=lambda p: abs(math.log(p / pitch)))]


def _var(value):
    out = [value & 0x7F]
    while value > 0x7F:
        value >>= 7
        out.append(value & 0x7F | 0x80)
    return bytes(reversed(out))


def _track(events):
    """events: [(tick, bytes)] -> MTrk chunk."""
    data, last = bytearray(), 0
    for tick, message in sorted(events, key=lambda e: (e[0], e[1][0] & 0xF0 != 0x80)):
        data += _var(tick - last) + message
        last = tick
    data += b'\x00\xff\x2f\x00'
    return b'MTrk' + struct.pack('>I', len(data)) + bytes(data)


def midi(events, song, lines=None):
    """A format 1 MIDI file of the traced song per the table's entry `song`. `lines` (a dict) receives
    the MIDI channel (0-based) of each melodic part: by sample ID, or 'sample/voice' for voices apart."""
    parts = song['parts']
    tick = lambda at: round(at / DSP_RATE * PPQ * 1_000_000 / TEMPO)
    channels, tracks = {}, {}
    sounding = {}
    exact = song.get('timing') == 'exact'
    if song.get('skip'):
        # The wait before the first note (the CPU sends the song's samples) is left out: time starts at `skip`.
        skip = round(song['skip'] * DSP_RATE)
        events = [(max(0, at - skip), *rest) for at, *rest in events]
    played = notes(events, song['seconds'], output=exact)
    # A note the cut ends has no level of its own: its sample's median.
    measured = {}
    for n in played:
        if n[5] > -100:
            measured.setdefault(n[3], []).append(n[5])
    median = {sample: sorted(v)[len(v) // 2] for sample, v in measured.items()}
    played_moves = {(n[0], n[2]): n[6] for n in played}
    # A part without the driver's vibrato (`vibrato`: false, a plucked or struck sample whose voices share
    # a channel) keeps only its slides: moves over a semitone or more.
    for n in played:
        part = parts.get(str(n[3]))
        if part and part.get('vibrato') is False and n[6]:
            heard = [12 * math.log2(p / n[4]) for _, p in n[6]] + [0.0]
            if max(heard) - min(heard) < 1.0:
                played_moves[n[0], n[2]] = []
    attacks = {(n[0], n[2]): n[7] for n in played if n[7] > -100}
    played = [n[:5] + (n[5] if n[5] > -100 else median.get(n[3], -100.0),) for n in played]
    loudest = max(n[5] for n in played)
    # `voices`: "auto" takes the voices apart where more than one plays the sample and the driver moves the
    # pitch of a quarter of its notes or more (a vibrato; a few slides stay on the shared channel).
    voices, moved, count = {}, {}, {}
    for n in played:
        voices.setdefault(n[3], set()).add(n[2])
        count[n[3]] = count.get(n[3], 0) + 1
        if played_moves.get((n[0], n[2])):
            moved[n[3]] = moved.get(n[3], 0) + 1
    moving = {sample for sample, n in moved.items() if n * 4 >= count[sample]}

    # The song's own choices: `apart`, samples whose voices take a channel each; `lead_voices`, the driver's
    # voices that carry the melody: each is one line whatever sample it plays, with a program change where
    # the sample changes (midi2vgm --fm-voice gives it an FM channel of its own).
    apart_samples = {str(sample) for sample in song.get('apart', [])}
    lead_voices = set(song.get('lead_voices', [])) if exact else set()

    def is_apart(sample):
        part = parts.get(str(sample), {})
        return str(sample) in apart_samples or part.get('voices') == 'apart' or (
            part.get('voices') == 'auto' and sample in moving and len(voices[sample]) > 1)

    def line_key(sample, voice):
        if voice in lead_voices and 'drums' not in parts.get(str(sample), {}):
            return ('voice', voice)
        return (sample, voice if is_apart(sample) else None)
    # The loudest note of each line (a sample, one voice of it where its voices are apart, or a lead voice).
    tops = {}
    for start, end, voice, sample, pitch, level in played:
        part = parts.get(str(sample), {})
        if part.get('level') == 'attack':
            level = attacks.get((start, voice), level)
        key = line_key(sample, voice)
        tops[key] = max(tops.get(key, -200.0), level + part.get('gain', 0.0))
    playing_sample, held_key = {}, {}
    for start, end, voice, sample, pitch, level in played:
        part = parts.get(str(sample))
        moves = played_moves.get((start, voice), [])
        if part is None:
            raise ValueError(f'Sound {song["logical"]}: sample {sample} has no part in the table')
        # A part of a sample that dies away is as strong as its notes begin (`level`: "attack"): over a whole
        # note, a long one would come out softer than a short one of the same key-on.
        if part.get('level') == 'attack':
            level = attacks.get((start, voice), level)
        # MIDI velocity against the song's loudest note, 40 log10 (GM's curve), and the part's gain (dB).
        velocity = max(1, min(127, round(127 * 10 ** ((level - loudest + part.get('gain', 0.0)) / 40))))
        if exact and 'drums' not in part:
            # midi2vgm's FM takes (127 - velocity) x 22 / 127 steps of 0.75 dB off: 16.5 dB over the whole range.
            # The line's loudest note sets its channel volume (CC7, 20 log10); velocities are the notes under it.
            top = tops[line_key(sample, voice)]
            velocity = max(1, min(127, round(127 - (top - level - part.get('gain', 0.0)) * 127 / FM_VELOCITY_DB)))
        if 'drums' in part:
            channel, keys = DRUM_CHANNEL, [drum_of(part, pitch)]
            end = start + DSP_RATE // 20
        else:
            # A part's voices share a channel, or take one each (`voices`: "apart") where each bends its own way.
            key_of_line = line_key(sample, voice)
            line = (f'voice/{voice}' if key_of_line[0] == 'voice' else
                    f'{sample}/{voice}' if key_of_line[1] is not None else str(sample))
            if line not in channels:
                channels[line] = len(channels) + (len(channels) >= DRUM_CHANNEL)
            channel = channels[line]
            # A slide: the note in the middle of its range, the rest as pitch bends (within BEND_RANGE).
            heard = [semitones(part, pitch)] + [semitones(part, p) for _, p in moves]
            root = round((min(heard) + max(heard)) / 2)
            keys = [root + offset for offset in part.get('chord', [0])]
        track = tracks.setdefault(channel, [])
        if not track and channel != DRUM_CHANNEL:
            if line.startswith('voice/'):
                # Bank 1: the sample holds its level (midi2vgm takes the voice without its decay).
                track.append((0, bytes([0xB0 | channel, 0, 1 if part.get('hold') else 0])))
                playing_sample[channel] = sample
            track.append((0, bytes([0xC0 | channel, part['program']])))
            if exact:
                volume = 10 ** ((tops[line_key(sample, voice)] - loudest) / 20)
                track.append((0, bytes([0xB0 | channel, 7, max(1, min(127, round(127 * volume)))])))
        if line_key(sample, voice)[0] == 'voice' and 'drums' not in part and playing_sample.get(channel) != sample:
            # The lead voice takes up another sample: its program from here on.
            playing_sample[channel] = sample
            track.append((tick(start), bytes([0xB0 | channel, 0, 1 if part.get('hold') else 0])))
            track.append((tick(start), bytes([0xC0 | channel, part['program']])))
        if 'drums' not in part:
            for at, bent in [(start, heard[0])] + [(t, semitones(part, p)) for t, p in moves]:
                value = 8192 + round(max(-1.0, min(1.0, (bent - root) / BEND_RANGE)) * 8191)
                track.append((tick(at), bytes([0xE0 | channel, value & 0x7F, value >> 7])))
        for key in keys:
            if sounding.get((channel, key), -1) > start:
                if not exact:
                    continue              # the first songs: a key another voice holds (a detuned pair) plays once
                # A line that the driver plays on two voices in turn repeats a key while the other voice
                # still holds it: the held note ends here and the key sounds again.
                at = held_key[channel, key]
                track[at] = (tick(start), track[at][1])
            sounding[(channel, key)] = end
            track.append((tick(start), bytes([0x90 | channel, key, velocity])))
            held_key[channel, key] = len(track)
            track.append((tick(end), bytes([0x80 | channel, key, 0])))
    if lines is not None:
        lines.update(channels)
    head = struct.pack('>4sIHHH', b'MThd', 6, 1, len(tracks) + 1, PPQ)
    tempo = _track([(0, b'\xff\x51\x03' + TEMPO.to_bytes(3, 'big'))])
    return head + tempo + b''.join(_track(tracks[c]) for c in sorted(tracks))


def with_samples(table, song):
    """The table entry `song` with the table's parts by sample (rom_samples) under its own parts."""
    return dict(song, parts={**table.get('rom_samples', {}), **song.get('parts', {})})


def clock_of(song):
    """The trace's clock of a table entry: the songs with their exact turn count from the play command."""
    return 'dsp' if song.get('timing') == 'exact' else 'render'


def _digest(rom, tools):
    import hashlib
    digest = hashlib.sha256(rom)
    for path in [Path(__file__), *sorted(Path(tools).glob('*.py'))]:
        digest.update(path.read_bytes())
    return digest.hexdigest()[:24]


def _traced(job):
    rom, logical, seconds, clock, control, path = job
    events = trace(rom, logical, seconds, clock=clock, control=control)
    if path:
        import pickle
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_bytes(pickle.dumps(events))
        temporary.replace(path)
    return events


def traces(rom, songs, cache=None, jobs=1, tools=ROOT / 'decoder/tools'):
    """{(logical, seconds): events} of the table entries `songs`, traced in `jobs` processes. A trace runs
    at about the song's own speed, so `cache` (a directory) keeps each by the ROM, the driver model and
    this file."""
    import pickle
    wanted = sorted({(song['logical'], song['seconds'], clock_of(song), song.get('control')) for song in songs},
                    key=lambda item: (item[0], item[1], item[2], -1 if item[3] is None else item[3]))
    key = _digest(rom, tools) if cache else None
    out, todo = {}, []
    for logical, seconds, clock, control in wanted:
        path = Path(cache) / f'rom-song-{key}-{logical}-{seconds}-{clock}-{control}.pickle' if cache else None
        if path and path.is_file():
            out[logical, seconds] = pickle.loads(path.read_bytes())
        else:
            todo.append((rom, logical, seconds, clock, control, path))
    if len(todo) > 1 and jobs > 1:
        from multiprocessing import Pool
        with Pool(min(jobs, len(todo))) as pool:
            for job, events in zip(todo, pool.map(_traced, todo, chunksize=1)):
                out[job[1], job[2]] = events
    else:
        for job in todo:
            out[job[1], job[2]] = _traced(job)
    return out


def convert(rom, song, lines=None, events=None):
    """The MIDI file of a table entry (rom_songs) from the ROM, or from its trace `events`."""
    if events is None:
        events = trace(rom, song['logical'], song['seconds'], clock=clock_of(song), control=song.get('control'))
    return midi(events, song, lines)
