#!/usr/bin/env python3
"""MSX music: the songs of the SFC ROM's own sequences on MSX-MUSIC (YM2413, OPLL) and the PSG
(AY-3-8910) (docs/msx.md).

Every song is converted from the ROM's sequence data (2026-11-28, the user: the fan-made MIDI is retired;
the MSX2 was the last console to use it and moved on 2026-11-29). Each is traced on the ROM's own driver,
written as MML for these two chips by converter/msx/msx_mml.py (the table's `msx_parts`, `msx_voices`,
`msx_gains`, `msx_rhythm`) and compiled by mml2vgm's console compiler, whose revision is pinned since the
songs' levels are set against one build of it. The VGM's writes are grouped by MSX frame (59.92 Hz) and a
write that leaves its register as it was is left out. Stream (music.c plays one group a frame):

  0x00-0x3F v    write v to OPLL register r
  0x40-0x4F v    write v to PSG register r - 0x40
  0x80 | n       end of the group; the next group plays n frames later (1-125)
  0xFE           continue at the start of the next bank
  0xFF           end of the song: play it again from its start

A sound the source starts as an effect plays as a song too (the table's rom_bgm; 2026-11-25, sound 12 was
a PSG effect before). A $1046 on a song with measured markers (the table's bgm_markers) waits until the
song has played to the next one (('wait', frames), as the Mega Drive's PORT_BGM_WAIT).

Which songs the game plays, and where each of its sounds points, is `rom_plan`: a song the game plays
without `msx_parts` stops the build, since there is nothing to fall back to.

The song commands of the route (start, fade, volume, stop) are the Game Gear's (gg_music.commands, the
same table and the ROM's volume controls). The runtime lowers every volume register by MUSIC_ATTEN[level]
plus the song's own steps of 3 dB (the OPLL's and the PSG's step; MUSIC_SONGS): data/audio/msx-opll.json's
headroom_steps, so the songs stay below the chips' loudest for effects and PCM to sound over them. The
songs no longer carry a level each: msx_mml writes every one against one scale, which is what `levels`
used to do by hand.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/md'), str(ROOT / 'converter/gg'), str(ROOT / 'converter/msx'),
                str(ROOT / 'converter/common')]
import build_route_sfx  # noqa: E402
import gg_music  # noqa: E402
import mml2vgm as mml2vgm_pin  # noqa: E402
import rom_song  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'
OPTIONS = ROOT / 'data/audio/msx-opll.json'
FPS = 3579545 / (228 * 262)         # MSX (NTSC) frames a second
VGM_RATE = 44100
BANK = 0x4000
PSG = 0x40
WAIT, WAIT_MAX, REPEAT, NEXT_BANK, LOOP = 0x80, 124, 0xFD, 0xFE, 0xFF


def vgm_writes(vgm):
    """[(sample, chip, register, value)] of a VGM's YM2413 ('opll') and AY8910 ('psg') writes, and the
    sample at its end."""
    if vgm[:4] != b'Vgm ':
        raise ValueError('Not a VGM file')
    offset = 0x34 + int.from_bytes(vgm[0x34:0x38], 'little')
    time, out = 0, []
    while True:
        command = vgm[offset]
        if command == 0x51:
            out.append((time, 'opll', vgm[offset + 1], vgm[offset + 2]))
            offset += 3
        elif command == 0xA0:
            if vgm[offset + 1] & 0x80:
                raise ValueError('A second AY8910 is not supported')
            out.append((time, 'psg', vgm[offset + 1], vgm[offset + 2]))
            offset += 3
        elif command == 0x61:
            time += int.from_bytes(vgm[offset + 1:offset + 3], 'little')
            offset += 3
        elif command == 0x62:
            time, offset = time + 735, offset + 1
        elif command == 0x63:
            time, offset = time + 882, offset + 1
        elif 0x70 <= command <= 0x7F:
            time, offset = time + (command & 15) + 1, offset + 1
        elif command == 0x66:
            return out, time
        else:
            raise ValueError(f'Unsupported VGM command {command:#04x}')


def frame_of(sample, fps=FPS):
    return int(sample * fps / VGM_RATE + 0.5)


def groups(writes, end_sample, fps=FPS):
    """The song's stream items: per frame with writes, its writes and the wait to the next group (the
    last group waits for the song's end). A write that leaves its register's value is left out."""
    by_frame, state = {}, {}
    for sample, chip, register, value in writes:
        key = (chip, register)
        if state.get(key) == value:
            continue
        state[key] = value
        by_frame.setdefault(frame_of(sample, fps), []).append((chip, register, value))
    frames = sorted(by_frame) or [0]
    end = max(frame_of(end_sample, fps), frames[-1] + 1)
    items = []
    for k, frame in enumerate(frames):
        group = bytearray()
        for chip, register, value in by_frame.get(frame, []):
            if chip == 'opll':
                if register >= PSG:
                    raise ValueError(f'OPLL register {register:#x} out of range')
                group += bytes([register, value])
            else:
                group += bytes([PSG | register, value])
        wait = (frames[k + 1] if k + 1 < len(frames) else end) - frame
        while wait > WAIT_MAX:
            group.append(WAIT | WAIT_MAX)
            items.append(bytes(group))
            group, wait = bytearray(), wait - WAIT_MAX
        group.append(WAIT | wait)
        items.append(bytes(group))
    return items


def pack(songs):
    """All songs in one run of banks; no group crosses a bank. Returns the bytes and each start.

    A group whose bytes are already in this bank is written as a reference to them (REPEAT and the
    offset in the bank, three bytes), since a song repeats its figures: of 305 悪夢's 2,801 groups only
    875 are different, and the references take it from 20.1 KB to 15.8, inside one 16 KB bank, which the
    user asked for (2026-11-29). The runtime plays the group it points at and comes back (music.c).
    Groups of three bytes or fewer are written out, since a reference would not be shorter.
    """
    data, starts = bytearray(), []
    seen = {}
    for song in songs:
        starts.append(divmod(len(data), BANK))
        for item in song + [bytes([LOOP])]:
            if len(item) + 1 > BANK:
                raise ValueError('A frame group does not fit a bank')
            bank, at = seen.get(item, (None, None))
            piece = bytes([REPEAT, at & 0xFF, at >> 8]) if bank == len(data) // BANK else item
            if len(data) % BANK + len(piece) + 1 > BANK:
                data.append(NEXT_BANK)
                data += bytes(-len(data) % BANK)
                piece = item                        # the bank it was in is behind us now
            if piece is item and len(item) > 3:
                seen[item] = divmod(len(data), BANK)
            data += piece
    return bytes(data), starts


def song_bytes(items):
    """The bytes one song's data takes in the ROM: its groups packed, with the references to the groups it
    repeats. The groups' own bytes are a fifth to a half more (320 レクイエム: 16,001 B packed, 19,444
    unpacked), so this is the size the one-bank rule and the report are about (the user, 2026-11-29). Both
    the curve's retry and music.json measure a song with this, so the two cannot drift apart."""
    return len(pack([items])[0])


def attenuation_table():
    """3 dB steps taken off at each of the source's volume levels 0-128 (0: silent)."""
    return [15] + [min(15, round(-20 * math.log10(level / 128) / 3)) for level in range(1, 129)]


def song_attenuation(song, options):
    """(steps of 3 dB the runtime lowers the song by, steps that do not fit): the headroom the effects
    and the PCM need over the songs.

    The songs no longer carry a level of their own: since they come from the ROM's own sequences every one
    is written against one scale (msx_mml.MSX_TOP_DB), which is what used to be done by hand here with
    `levels` measured in openMSX (2026-11-29, when the fan-made MIDI left)."""
    steps = options.get('headroom_steps', 0)
    return min(15, max(0, steps)), max(0, -steps)


def rom_plan(table, played=None):
    """The songs the MSX2 plays, from the SFC ROM's own sequences: [(key, entry)] in play order, and where
    each of the game's songs is: {'bgm': {logical: index}, 'screens': {name: index},
    'selections': {'logical:control': index}, 'sections': {logical: {...}}}.

    `played` (route_text.songs_played of the ways the build carries) narrows the table's story songs to
    those: a song of a later play or of a way this port leaves out (route_text.ways) is no song the MSX2
    can reach, and takes no room in its ROM. Without it, every song of the table.

    The Game Gear's rom_plan, read for this chip (the MSX2 moved to the ROM's sequences on 2026-11-29, the
    last console to): a story logical plays its table entry without a `trace` tag, and the screens' songs,
    the songs the story starts inside (`selection`) and a song's next part (`section`) are the entries that
    say so. Every one must have its MSX parts (`msx_parts`), or the build stops: there is no fan-made MIDI
    to fall back to any more, so a song without them would be silence.
    """
    rom = table.get('rom_songs', {})
    plain = {}
    for key, entry in rom.items():
        if 'trace' not in entry and 'selection' not in entry and 'section' not in entry:
            plain.setdefault(entry['logical'], key)
    order, index = [], {}

    def take(key, why):
        if key is None or key not in rom:
            raise ValueError(f'No ROM song for {why}: add it to rom_songs (ops rom_song.py trace, voices)')
        if 'msx_parts' not in rom[key]:
            raise ValueError(f'ROM song {key} ({why}) has no msx_parts: give it its MSX2 parts '
                             '(ops rom_song.py --port msx propose, build)')
        if key not in index:
            index[key] = len(order)
            order.append((key, rom[key]))
        return index[key]
    where = dict(bgm={}, screens={}, selections={}, sections={})
    sounds = {int(logical) for logical in table.get('bgm', {})} | {
        int(logical) for logical in table.get('rom_bgm', {})}
    if played is not None:
        sounds &= set(played)
    for logical in sorted(sounds):
        where['bgm'][str(logical)] = take(plain.get(logical), f'sound {logical}')
    for name in table.get('screens', {}):
        where['screens'][name] = take(next((k for k, e in rom.items() if e.get('screen') == name), None),
                                      f'the {name} screen')
    for selection in table.get('selections', []):
        if played is not None and selection['logical'] not in played:
            continue
        key = next((k for k, e in rom.items() if e.get('selection') == dict(logical=selection['logical'],
                                                                            control=selection['control'])), None)
        where['selections'][f"{selection['logical']}:{selection['control']}"] = take(
            key, f"sound {selection['logical']} started with control {selection['control']}")
    for section in table.get('sections', []):
        logical = section['logical']
        if logical not in sounds:
            continue
        # Use the trace's timing, not the table's old MIDI timings. As on GG, a sixteenth of a frame
        # keeps successive turns of the music box aligned with the driver's change-over point.
        key = next((k for k, e in rom.items() if e.get('section', {}).get('logical') == logical
                    and e['section']['control'] == section['control']), None)
        theme = take(key, f"sound {logical}'s next part")
        timing = rom[key]['section']
        first, period = (round(timing.get(k, 0) * FPS * 16) for k in ('first_seconds', 'period_seconds'))
        if not (0 < first < 65536 and 0 < period < 65536):
            raise ValueError(f'Invalid section timing for sound {logical}')
        where['sections'][str(logical)] = dict(intro=where['bgm'][str(logical)], theme=theme,
                                               control=section['control'], first=first, period=period)
    return order, where


def _trace(job):
    """One song's events from the ROM's driver, kept in the cache directory."""
    import pickle
    import rom_song as rom_song_
    rom, logical, seconds, control, controls, path = job
    events = rom_song_.trace(rom, logical, seconds, clock='dsp', control=control, controls=controls)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_bytes(pickle.dumps(events))
        temporary.replace(path)
    return events


def _song(job):
    """OUTPUT.vgm of one song for the OPLL and the AY, written again at a slower volume curve until its
    data fits one bank (the user, 2026-11-29: one song, one bank). Its own process: the volume curves
    render the ROM's samples. Returns (the clocks of its curve, what the chips had no room for)."""
    import msx_mml
    rom, traced, entry, output, compiler = job
    def written(clocks):
        left_out = []
        text = msx_mml.gwi(traced, entry, rom=rom, left_out=left_out, curve_clocks=clocks)
        msx_mml.compile_vgm(text, output, compiler)
        writes, end = vgm_writes(output.with_suffix('.vgm').read_bytes())
        return clocks, song_bytes(groups(writes, end)), left_out
    made, best, plateau = None, None, False
    for clocks in (msx_mml.CURVE_CLOCKS, 6, 9, 12, 15, 18, 24, 30):
        before, made = made, written(clocks)
        if best is None:
            best = made
        if made[1] <= BANK:
            break
        # A song can be too big for a reason the curve is not (ops docs/rom-music.md): 321 遠い日の幻影 is
        # 224 s with 1,816 different frames of writes, and no rate fits it. Where a step buys less than a
        # twentieth the curve may still be it — one rate can plateau and the next fall into a bank (320
        # レクイエム) — so it takes two such steps in a row to give up, and a song still near the bank
        # (229 was 8 % over) tries every rate. On giving up the song keeps the last rate that earned its
        # keep, and spans banks.
        if before is not None and made[1] > before[1] * 0.95 and made[1] > BANK * 1.25:
            if plateau:
                made = written(best[0])
                break
            plateau = True
        else:
            plateau, best = False, made
    return made[0], made[2]


def build(output, rom, cache=None, mml2vgm=None, jobs=1, played=None):
    """Every song of the plan (rom_plan, with `played`) from the ROM's own sequences: write music.bin and
    music.json.

    Each song is traced on the ROM's driver (cached in `cache` by the ROM and the driver model), written
    as MML for the YM2413 and the AY (msx_mml.gwi, the entry's msx_parts) and compiled by mml2vgm's
    console compiler, then packed into the runtime's stream of register writes.
    """
    import pickle
    table = json.loads(MAPPING.read_text())
    options = json.loads(OPTIONS.read_text())
    order, where = rom_plan(table, played)
    # The songs' levels are set against one build of the compiler, so its revision is pinned and checked
    # (converter/common/mml2vgm.py); music.json records which build made these songs.
    compiler = mml2vgm_pin.compiler(mml2vgm)
    revision, said = mml2vgm_pin.check(compiler)
    print(said)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    cache = Path(cache or output / 'traces')
    entries = [rom_song.with_samples(table, entry) for _key, entry in order]
    key = rom_song._digest(rom, ROOT / 'decoder/tools')
    jobs_ = []
    for entry in entries:
        # The trace runs from the play command: the song's skip, its turn and a note's tail past the end.
        seconds = math.ceil(entry.get('skip', 0.0) + entry['seconds'] + 2)
        controls = tuple(tuple(c) for c in entry.get('controls', ()))
        path = cache / f'msx-song-{key}-{entry["logical"]}-{seconds}-{entry.get("control")}-{controls}.pickle'
        jobs_.append((rom, entry['logical'], seconds, entry.get('control'), controls, path))
    events, todo = [None] * len(jobs_), []
    for k, job in enumerate(jobs_):
        if job[-1].is_file():
            events[k] = pickle.loads(job[-1].read_bytes())
        else:
            todo.append(k)
    if len(todo) > 1 and jobs > 1:
        from multiprocessing import Pool
        with Pool(min(jobs, len(todo))) as pool:
            for k, traced in zip(todo, pool.map(_trace, [jobs_[k] for k in todo], chunksize=1)):
                events[k] = traced
    else:
        for k in todo:
            events[k] = _trace(jobs_[k])
    work = [(rom, traced, entry, output / name, compiler)
            for (name, _), entry, traced in zip(order, entries, events)]
    if len(work) > 1 and jobs > 1:
        from multiprocessing import Pool
        with Pool(min(jobs, len(work))) as pool:
            made = pool.map(_song, work, chunksize=1)
    else:
        made = [_song(job) for job in work]
    songs, report = [], []
    print(f'{len(order)} songs from the ROM\'s sequences', flush=True)
    for (name, _), entry, (clocks, left_out) in zip(order, entries, made):
        vgm = (output / f'{name}.vgm').read_bytes()
        writes, end = vgm_writes(vgm)
        items = groups(writes, end)
        songs.append(items)
        attenuation, short = song_attenuation(name, options)
        report.append(dict(song=int(name), title=entry['title'], frames=frame_of(end),
                           bytes=song_bytes(items), curve_ms=clocks * 5, attenuation=attenuation,
                           **(dict(level_short_steps=short) if short else {}),
                           **(dict(left_out=left_out) if left_out else {}),
                           **(dict(ends=True) if entry.get('ends') else {}),
                           vgm_sha256=hashlib.sha256(vgm).hexdigest()))
    data, starts = pack(songs)
    for row, (bank, offset) in zip(report, starts):
        row.update(bank=bank, offset=offset)
    (output / 'music.bin').write_bytes(data)
    over = [row for row in report if row['bytes'] > BANK]
    print(f'{len(report)} songs, {len(data):,} bytes in {-(-len(data) // BANK)} bank(s)'
          + (f'; over one bank each: ' + ', '.join(f'{row["song"]} ({row["bytes"]:,} B)' for row in over)
             if over else '; every song in one bank'), flush=True)
    result = dict(format='kamaitachi-msx-music', version=2, source='rom', mml2vgm=revision,
                  songs=report, bytes=len(data), bgm=where['bgm'], markers=table.get('bgm_markers', {}),
                  screens=where['screens'], selections=where['selections'], sections=where['sections'],
                  controls=build_route_sfx.volume_controls(rom),
                  tempo={str(logical): rom_song.tempo_of(rom, int(logical)) for logical in where['bgm']})
    (output / 'music.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


def commands(tokens, report):
    """One entry per 'audio' token: gg_music.commands' ('play', song, fade-in frames), ('fade', level,
    frames, stop), ('section', song, first, period) or None; and ('wait', frames) for a $1046 with a marker left
    (the report's markers: by logical sound, the frames from the song's start to each): wait until the song
    has played that long, the n-th $1046 since it started for the n-th marker."""
    out = gg_music.commands(tokens, report)
    markers = {int(k): v for k, v in report.get('markers', {}).items()}
    music = {int(k): v for k, v in report['bgm'].items()}
    active, reads = None, 0
    for n, token in enumerate(t for t in tokens if t[0] == 'audio'):
        logical = token[2][-1] if token[2] else None
        if out[n] and out[n][0] == 'play':
            active, reads = logical, 0
        elif out[n] and out[n][0] == 'fade' and out[n][3]:
            active = None
        elif token[1] in (0x1041, 0x1043, 0x1048) and logical in music:
            active = logical                    # the same song under another logical: it goes on
        elif token[1] == 0x1046 and logical == active and reads < len(markers.get(logical, [])):
            frames = markers[logical][reads]
            if not 0 < frames < 0x10000:
                raise ValueError('Invalid song marker frames')
            out[n], reads = ('wait', frames), reads + 1
    return out


def defines(report):
    """layout.h values: each song's bank (from MUSIC_BANK), address and steps of attenuation, and the
    volume table."""
    songs = ','.join(f'{{{s["bank"]},{0x8000 + s["offset"]},{s.get("attenuation", 0)}}}' for s in report['songs'])
    return dict(MUSIC_SONGS='{' + songs + '}', MUSIC_COUNT=len(report['songs']),
                MUSIC_ATTEN='{' + ','.join(str(a) for a in attenuation_table()) + '}')
