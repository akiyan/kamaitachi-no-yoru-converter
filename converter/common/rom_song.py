#!/usr/bin/env python3
"""A song of the source read from the ROM's own sequence: the trace every port's music is written from.

The decoder's SPC700/S-DSP model runs the ROM's sound driver as it does for the sound effects
(render_route_sfx), and trace() records what the driver does to the DSP: each voice's key-on with its
sample and pitch, its key-off, its volume and its envelope, at the DSP sample they happen. notes() turns
that into the notes of the song, with each note's level, its gate (where the driver speeds the decay) and
its pitch moves.

Each port writes its own MML from those notes (converter/common/rom_mml.py for the Mega Drive,
converter/gg/gg_mml.py, converter/msx/msx_mml.py) and mml2vgm compiles it. The table
(data/audio/early-solution-music.json "rom_songs" and "rom_samples") says, for each ROM sample a song
uses (the sample table's ID, $10:8000), what it is:

- a melodic part: `reference`, the note that the sample sounds at a pitch register value. The pitch
  register is the playback rate, so a note is the reference's plus 12 log2 of the pitches' ratio.
  `vibrato`: false leaves out the driver's small pitch moves (under a semitone over a note) and keeps
  slides. `hold`: the sample is held at its level until the key-off. `level`: "attack" measures a note
  by its first 60 ms, for a sample that dies away while it is held. `fm` names the Mega Drive's FM voice.
- drums: the drum notes by pitch, for the ports that play the source's percussion from a drum table.

Until 2026-11-29 this module also wrote MIDI files, which midi2vgm turned into each console's music; the
fan-made MIDI and that path are retired (the user, 2026-11-28), so the trace goes straight to MML now.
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


def marker_bytes(rom, logical, tools=ROOT / 'decoder/tools'):
    """How many $E1 bytes the sound's sequence record holds.

    $E1 is the sequence event that raises the sound slot's marker counter ($03EF + slot, no argument
    bytes); $1046 reads that counter and clears it, so the story can wait for a point inside a sequence.
    A $E1 can also be the argument byte of another event, so the count is an upper bound: 0 is the one
    certain answer, and it says the sound has no marker at all.
    """
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    import decode_seq
    import render_route_sfx
    sequence, _control = render_route_sfx.sound_descriptor(rom, logical)
    record, _offset = decode_seq.read_record(rom, sequence)
    return record.count(0xE1)


def tempo_of(rom, logical, tools=ROOT / 'decoder/tools'):
    """The driver's tempo of a sound: the first byte of its sequence record ($23:82EC).

    The source's fades run at 0.8 x tempo steps a second (docs/music.md), so every port reads this to
    turn a fade rate into frames. It is read from the ROM rather than kept in the table: the 35 tempi
    the table used to hold were all this byte (2026-12-04), and a song on a new way would otherwise
    need a hand-written entry before it could fade.
    """
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    import decode_seq
    import render_route_sfx
    sequence, _control = render_route_sfx.sound_descriptor(rom, logical)
    record, _offset = decode_seq.read_record(rom, sequence)
    tempo = record[0]
    if not 1 <= tempo <= 255:
        raise ValueError(f'Sound {logical}: its sequence has no tempo')
    return tempo


def check_markers(rom, markers, tools=ROOT / 'decoder/tools'):
    """Stop when the music table measures several markers for a sound whose sequence has none.

    $1046 on such a sound (22 and 49) waits for the sound itself to end, which happens once per start,
    so every read after a start waits the same frames and a second, later count is a mistake. Measured
    on the ROM's driver: 22 ends 12.3 frames after its sequence starts and 49 after 1,895.7, where the
    table has the 14 and 1,928 frames of the source's own play, which the sample upload of a start
    makes longer (docs/music.md, 2026-12-02).
    """
    for logical, frames in (markers or {}).items():
        if len(frames) > 1 and not marker_bytes(rom, int(logical), tools):
            raise ValueError(f'Sound {logical} has no $E1 marker in its sequence, so its $1046 waits for '
                             f'the sound to end: one frame count, not {len(frames)}')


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




def drum_of(part, pitch):
    """The GM drum note of the pitch nearest `pitch` in the part's table."""
    table = {int(p): n for p, n in part['drums'].items()}
    return table[min(table, key=lambda p: abs(math.log(p / pitch)))]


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
