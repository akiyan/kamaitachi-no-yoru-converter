#!/usr/bin/env python3
"""Game Gear music: the mapped fan-made MIDI songs as PSG register streams (docs/gg.md).

The songs are the Mega Drive's (data/audio/early-solution-music.json): the
archives are fetched and checked by converter/md/prepare_music.py. midi2vgm's
genpsg.py turns each MIDI file into a VGM for the SN76489 alone (three squares
and the noise), with the parts chosen per song in data/audio/gg-psg.json. The
drums play on the noise channel; the Game Gear cannot play the ROM's percussion
samples like the Mega Drive.

The VGM's writes are grouped by Game Gear frame (59.92 Hz) and only the changed
registers are kept. Stream bytes (music.s plays them, one group a frame):

- 0x80-0xFF: a PSG byte. A tone period (%1cc0pppp, channels 0-2) is followed by
  its data byte (the period's upper 6 bits).
- 0x01-0x7E: end of the group; the next group plays this many frames later.
- 0x00: end of the song; play again from its start.
- 0x7F: continue at the start of the next bank.

All songs are packed into one run of banks; songs() gives each start. The table's
"selections" (a song the source starts inside it, with $1048 [control, logical]) come
after them as songs of their own, made from the MIDI cut at its tick
(prepare_music.py) with the parts of the whole song. So do the parts of the songs the
source plays in parts ("sections": 27's music box intro and its theme), as the Mega
Drive plays them (docs/music.md).
"""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/md'), str(ROOT / 'converter/common')]
import build_route_sfx  # noqa: E402
import midi2vgm  # noqa: E402
import prepare_music  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'
VOICES = ROOT / 'data/audio/gg-psg.json'
FPS = 3579545 / 59736           # Game Gear frames a second (228 cycles x 262 lines)
VGM_RATE = 44100
BANK = 0x4000
WAIT_MAX, LOOP, NEXT_BANK = 0x7E, 0x00, 0x7F
NO_LOOP = 0xFF                  # a song table's loop bank: the song ends (sound.c)
NOISE = 6                       # register numbers: 0/2/4 tone periods, 1/3/5/7 attenuations, 6 noise
# The title's song (docs/sfc-title-sequence.md): the source's first note 6 frames after
# the first lit frame; without input its volume falls to 0 in 49 frames from the frame
# after the black.
TITLE_SONG, TITLE_MUSIC_AT, TITLE_MUSIC_FADE = '48', 6, 49


def vgm_writes(vgm, loop=None):
    """[(sample, byte)] of the PSG writes (VGM 0x50) at 44.1 kHz and the sample at the end; loop: a list
    that receives the sample the VGM loops from (its header's loop offset), if it has one."""
    if vgm[:4] != b'Vgm ':
        raise ValueError('Not a VGM file')
    offset = 0x34 + int.from_bytes(vgm[0x34:0x38], 'little')
    loop_offset = int.from_bytes(vgm[0x1C:0x20], 'little')
    loop_offset = 0x1C + loop_offset if loop_offset else None
    time, out = 0, []
    while True:
        if offset == loop_offset and loop is not None:
            loop.append(time)
        command = vgm[offset]
        if command == 0x50:
            out.append((time, vgm[offset + 1]))
            offset += 2
        elif command == 0x61:
            time += int.from_bytes(vgm[offset + 1:offset + 3], 'little')
            offset += 3
        elif command in (0x62, 0x63):
            time += 735 if command == 0x62 else 882
            offset += 1
        elif 0x70 <= command <= 0x7F:
            time += (command & 15) + 1
            offset += 1
        elif command == 0x66:
            return out, time
        else:
            raise ValueError(f'Unexpected VGM command {command:#x}')


def registers(data):
    """The register values a run of PSG bytes leaves, {register: value}; a period is 10 bits."""
    latch, out = None, {}
    for byte in data:
        if byte & 0x80:
            latch = byte >> 4 & 7
            out[latch] = (out.get(latch, 0) & 0x3F0 | byte & 15) if latch in (0, 2, 4) else byte & 15
        elif latch in (0, 2, 4):
            out[latch] = out.get(latch, 0) & 15 | (byte & 0x3F) << 4
    return out


def loop_frame(vgm):
    """The frame (of frames()) the VGM loops from, or None. mml2vgm's songs from the ROM's sequences
    (rom_mml.py, 2026-11-26) have an intro and loop from where the source's turn repeats."""
    loop = []
    vgm_writes(vgm, loop)
    return round(loop[0] * FPS / VGM_RATE) if loop and loop[0] else None


def frames(vgm):
    """The song as a list of frames, each {register: value} of what changes then (the noise
    register whenever written: writing it restarts the noise)."""
    writes, end = vgm_writes(vgm)
    count = round(end * FPS / VGM_RATE) + 1
    grouped = [[] for _ in range(count)]
    for time, byte in writes:
        grouped[round(time * FPS / VGM_RATE)].append(byte)
    state, out = {}, []
    for data in grouped:
        changed = {}
        for register, value in sorted(registers(data).items()):
            if register == NOISE or state.get(register) != value:
                changed[register] = state[register] = value
        out.append(changed)
    return out


def channels(song):
    """The parts a song (frames()) uses: bit n for channel n whose attenuation is ever below 15, and square 3
    where the noise runs at its rate (rom_mml's noise bass: square 3 silent, its period the noise's), so that
    an effect does not take square 3 and retune the noise."""
    used = sum(1 << c for c in range(4) if any(changed.get(2 * c + 1, 15) < 15 for changed in song))
    if used & 8 and any(changed.get(NOISE, 0) & 3 == 3 for changed in song):
        used |= 4
    return used


def psg_bytes(register, value):
    if register in (0, 2, 4):
        return bytes((0x80 | register << 4 | value & 15, value >> 4))
    return bytes((0x80 | register << 4 | value,))


def items(song, loop=None):
    """The stream of one song (frames()) as items: PSG writes (bytes) and waits (int). loop: the frame
    it plays again from at its end (None: its start), marked with None (pack() records its place); that
    frame writes every register, so the turn sounds the same after the jump as the first time."""
    out, wait, state = [], 0, {}
    for k, changed in enumerate(song):
        if k == loop and k:
            while wait > WAIT_MAX:
                out.append(WAIT_MAX)
                wait -= WAIT_MAX
            if wait:
                out.append(wait)
            wait = 0
            out.append(None)
            changed = {**{r: v for r, v in state.items() if r != NOISE}, **changed}
        state.update(changed)
        if changed:
            while wait > WAIT_MAX:
                out.append(WAIT_MAX)
                wait -= WAIT_MAX
            if wait:
                out.append(wait)
            out += [psg_bytes(r, v) for r, v in changed.items()]
            wait = 0
        wait += 1
    while wait > WAIT_MAX:
        out.append(WAIT_MAX)
        wait -= WAIT_MAX
    return out + [wait, LOOP]


def pack(songs, loops=None):
    """All songs' items in one run of banks. Returns the bytes and each song's (bank, offset); loops: a
    list that receives each song's loop point (bank, offset), its start where it has no None item."""
    data, starts = bytearray(), []
    for song in songs:
        starts.append(divmod(len(data), BANK))
        loop = starts[-1]
        for item in song:
            if item is None:
                loop = divmod(len(data), BANK)
                continue
            item = bytes((item,)) if isinstance(item, int) else item
            if len(data) % BANK + len(item) + 1 > BANK:
                data.append(NEXT_BANK)
                data += bytes(-len(data) % BANK)
            data += item
        if loops is not None:
            loops.append(loop)
    return bytes(data), starts


def fade_frames(rate, tempo):
    """Frames of a source fade at `rate` of a song at `tempo` (docs/music.md; the Mega Drive's
    port_route.music_fade_frames): 4096 / rate steps (8 at rate 127) at 0.8 x tempo steps a second."""
    if not 1 <= rate <= 127 or tempo <= 0:
        raise ValueError('Invalid source fade rate or tempo')
    steps = 8 if rate == 127 else 4096 / rate
    return max(2, min(65535, round(steps * 60 / (0.8 * tempo))))


def commands(tokens, report):
    """One entry per 'audio' token (route_text): ('play', song, fade-in frames), ('fade', level,
    frames, stop) or None for what the songs leave alone (sound effects; a stop or a volume control
    of a song that is not playing). Like the Mega Drive: starting the song that plays already
    changes nothing (also when another logical of the table starts the same song: the songs the source
    starts as sound effects, such as 9, the piece of BGM 62), and the volume controls are the ROM's
    (build_route_sfx.volume_controls).
    $1048 [control, logical] starts the song again, from where its control starts it when the
    table has that selection. A song in parts (the report's sections) starts with its intro, and its
    $1047 [control, logical] gives ('section', theme, first, period): the theme replaces the intro
    where a pass of it ends, first + k x period (1/16 frames from the intro's start), as the source's
    driver goes on to the theme where the pass that plays ends."""
    music = {int(k): v for k, v in report['bgm'].items()}
    selections = {tuple(map(int, k.split(':'))): v for k, v in report.get('selections', {}).items()}
    sections = {int(k): v for k, v in report.get('sections', {}).items()}
    tempo = {int(k): v for k, v in report['tempo'].items()}
    controls = report['controls']
    out, active = [], None
    for token in tokens:
        if token[0] != 'audio':
            continue
        code, args = token[1], token[2]
        logical = args[-1] if args else None
        command = None
        if code == 0x1047 and logical in sections and logical == active and args[0] == sections[logical]['control']:
            section = sections[logical]
            command = ('section', section['theme'], section['first'], section['period'])
        elif code == 0x1048 and logical in music:
            command = ('play', selections.get((logical, args[0]), music[logical]), 0)
            active = logical
        elif code in (0x1041, 0x1043) and logical in music:
            # The same song: one index, or one song of the fan-made table (report['groups']: the ROM's 9 and 62
            # are two sequences, one piece the story starts while the other plays).
            groups = report.get('groups') or music
            if active is None or groups.get(str(logical), music[logical]) != groups.get(str(active), music[active]):
                song = sections[logical]['intro'] if logical in sections else music[logical]
                command = ('play', song, fade_frames(args[0], tempo[logical]) if code == 0x1043 else 0)
            active = logical
        elif code in (0x1042, 0x1044) and logical in music and logical == active:
            command = ('fade', 0, 0 if code == 0x1042 else fade_frames(args[0], tempo[logical]), 1)
            active = None
        elif code == 0x1047 and logical in music and logical == active and str(args[0]) in controls:
            control = controls[str(args[0])]
            if control['kind'] == 'level':
                command = ('fade', control['target'], 0, 0)
            else:
                command = ('fade', control['target'], fade_frames(abs(control['rate']), tempo[logical]), 0)
        out.append(command)
    return out


def fade_table():
    """PSG attenuation (2 dB steps) added at each of the source's volume levels 0-128."""
    return [15] + [min(15, round(-20 * math.log10(level / 128) / 2)) for level in range(1, 129)]


def rom_plan(table):
    """The songs the Game Gear plays, from the SFC ROM's own sequences (2026-11-27, the user: every song the
    game uses, both scenarios): [(key, entry)] in play order, and where each of the game's songs is:
    {'bgm': {logical: index}, 'screens': {name: index}, 'selections': {'logical:control': index},
    'sections': {logical: {'intro', 'theme', 'control', 'first_seconds', 'period_seconds'}},
    'groups': {logical: the fan-made table's song}}.

    A story logical plays its table entry without a `trace` tag (rom_songs, `logical`); the screens' songs,
    the songs started inside (`selection`) and a song's next part (`section`) are entries that say so. Every
    one must have its Game Gear parts (`gg_parts`): a song the game plays without one stops the build."""
    rom = table.get('rom_songs', {})
    plain = {}
    for key, entry in rom.items():
        if 'trace' not in entry and 'selection' not in entry and 'section' not in entry:
            plain.setdefault(entry['logical'], key)
    order, index = [], {}

    def take(key, why):
        if key is None or key not in rom:
            raise ValueError(f'No ROM song for {why}: add it to rom_songs (rom_song.py trace, loop, voices)')
        if 'gg_parts' not in rom[key]:
            raise ValueError(f'ROM song {key} ({why}) has no gg_parts')
        if key not in index:
            index[key] = len(order)
            order.append((key, rom[key]))
        return index[key]
    where = dict(bgm={}, screens={}, selections={}, sections={}, groups={})
    for logical, song in sorted(table['bgm'].items(), key=lambda item: int(item[0])):
        where['bgm'][logical] = take(plain.get(int(logical)), f'sound {logical}')
        where['groups'][logical] = song
    for name in table.get('screens', {}):
        where['screens'][name] = take(next((k for k, e in rom.items() if e.get('screen') == name), None),
                                      f'the {name} screen')
    for selection in table.get('selections', []):
        key = next((k for k, e in rom.items() if e.get('selection') == dict(logical=selection['logical'],
                                                                           control=selection['control'])), None)
        where['selections'][f"{selection['logical']}:{selection['control']}"] = take(
            key, f"sound {selection['logical']} started with control {selection['control']}")
    for section in table.get('sections', []):
        key = next((k for k, e in rom.items() if e.get('section', {}).get('logical') == section['logical']), None)
        theme = rom.get(key, {}).get('section', {})
        where['sections'][str(section['logical'])] = dict(
            intro=take(plain.get(section['logical']), f"sound {section['logical']}'s first part"),
            theme=take(key, f"sound {section['logical']}'s next part"), control=section['control'],
            first_seconds=theme.get('first_seconds'), period_seconds=theme.get('period_seconds'))
    return order, where


def _rom_trace(job):
    import rom_song
    rom, logical, seconds, control, controls, path = job
    events = rom_song.trace(rom, logical, seconds, clock='dsp', control=control, controls=controls)
    if path:
        import pickle
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_bytes(pickle.dumps(events))
        temporary.replace(path)
    return events


def _rom_song_vgm(job):
    """OUTPUT.vgm of one ROM song for the SN76489 (rom_mml.gwi's 'GG' output, mml2vgm)."""
    import rom_mml
    rom, traced, entry, output, compiler = job
    rom_mml.compile_vgm(rom_mml.gwi(traced, entry, output='GG', rom=rom), output, compiler, rom)


def build_rom(output, rom, cache=None, mml2vgm=None, jobs=1):
    """The songs from the ROM's sequences (rom_plan) as the runtime's streams: each traced on the ROM's driver
    (cached in `cache` by the ROM and the driver model), written as MML for the SN76489 alone
    (rom_mml.gwi, the entry's gg_parts) and compiled by mml2vgm's console compiler (`mml2vgm`, default
    $MML2VGM), then packed with its loop point. Writes music.bin and music.json."""
    import pickle
    import rom_mml
    import rom_song
    table = json.loads(MAPPING.read_text())
    order, where = rom_plan(table)
    compiler = Path(mml2vgm or os.environ.get('MML2VGM', ''))
    if not compiler.is_file():
        raise ValueError('mml2vgm\'s console compiler (mvcx64) is required for the Game Gear\'s songs: pass --mml2vgm '
                         'or set MML2VGM (https://github.com/kuma4649/mml2vgm, mml2vgm/mvcx64)')
    output.mkdir(parents=True, exist_ok=True)
    cache = Path(cache or output / 'traces')
    key = rom_song._digest(rom, ROOT / 'decoder/tools')
    entries = [rom_song.with_samples(table, entry) for _, entry in order]
    jobs_ = []
    for entry in entries:
        # The trace runs from the play command: the song's skip, its turn and a note's tail past the turn's end.
        seconds = math.ceil(entry.get('skip', 0.0) + entry['seconds'] + 2)
        controls = tuple(tuple(c) for c in entry.get('controls', ()))
        path = cache / f'gg-song-{key}-{entry["logical"]}-{seconds}-{entry.get("control")}-{controls}.pickle'
        jobs_.append((rom, entry['logical'], seconds, entry.get('control'), controls, path))
    events = [None] * len(jobs_)
    todo = []
    for k, job in enumerate(jobs_):
        if job[-1].is_file():
            events[k] = pickle.loads(job[-1].read_bytes())
        else:
            todo.append(k)
    if len(todo) > 1 and jobs > 1:
        from multiprocessing import Pool
        with Pool(min(jobs, len(todo))) as pool:
            for k, traced in zip(todo, pool.map(_rom_trace, [jobs_[k] for k in todo], chunksize=1)):
                events[k] = traced
    else:
        for k in todo:
            events[k] = _rom_trace(jobs_[k])
    songs, loops, report = [], [], []
    # Each song's MML and VGM in its own process: the volume curves render the ROM's samples.
    work = [(rom, traced, entry, output / name, compiler) for (name, _), entry, traced in zip(order, entries, events)]
    if len(work) > 1 and jobs > 1:
        from multiprocessing import Pool
        with Pool(min(jobs, len(work))) as pool:
            pool.map(_rom_song_vgm, work, chunksize=1)
    else:
        for job in work:
            _rom_song_vgm(job)
    for (name, _), entry in zip(order, entries):
        vgm = (output / f'{name}.vgm').read_bytes()
        stream = frames(vgm)
        songs.append(items(stream, loop_frame(vgm)))
        report.append(dict(song=int(name), title=entry['title'], frames=len(stream), channels=channels(stream),
                           vgm_sha256=hashlib.sha256(vgm).hexdigest(), **({'ends': True} if entry.get('ends') else {})))
    data, starts = pack(songs, loops)
    for row, (bank, offset), (loop_bank, loop_offset) in zip(report, starts, loops):
        row.update(bank=bank, offset=offset, loop_bank=loop_bank, loop_offset=loop_offset)
    (output / 'music.bin').write_bytes(data)
    sections = {}
    for logical, section in where['sections'].items():
        if section['first_seconds'] is None or section['period_seconds'] is None:
            raise ValueError(f'Sound {logical}\'s next part needs first_seconds and period_seconds in its section')
        sections[logical] = dict(intro=section['intro'], theme=section['theme'], control=section['control'],
                                 first=round(section['first_seconds'] * FPS * 16),
                                 period=round(section['period_seconds'] * FPS * 16))
    result = dict(format='kamaitachi-gg-music', version=2, source='rom', songs=report, bytes=len(data),
                  bgm=where['bgm'], screens=where['screens'], selections=where['selections'], sections=sections,
                  groups=where['groups'], tempo=table['tempo'], controls=build_route_sfx.volume_controls(rom))
    (output / 'music.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


def build(output, rom, cache=None, genpsg=None):
    """Fetch the songs into output/midi, convert them and write music.bin and music.json (with the
    ROM's volume controls of the songs)."""
    table = json.loads(MAPPING.read_text())
    voices = json.loads(VOICES.read_text())['songs']
    genpsg = genpsg or midi2vgm.script('genpsg.py')
    midi = output / 'midi'
    prepare_music.prepare(midi, cache=cache, fetch_only=True)
    order = sorted(table['songs'], key=int)
    if set(order) != set(voices):
        raise ValueError('data/audio/gg-psg.json must give the parts of every song')
    # A selection is a song of its own after the table's, with the parts of the whole song it starts inside.
    selected = {}
    for selection in table.get('selections', []):
        whole = str(table['bgm'][str(selection['logical'])])
        selected[f"{selection['logical']}:{selection['control']}"] = len(order) + len(selected)
        order.append(str(selection['song']))
        voices[str(selection['song'])] = voices[whole]
    # A song in parts: its intro and its next part, songs of their own with the parts of the whole song.
    sections = {}
    for section in table.get('sections', []):
        whole = str(table['bgm'][str(section['logical'])])
        parts = {}
        for part in ('intro', 'theme'):
            parts[part] = len(order)
            order.append(str(section[part]['song']))
            voices[str(section[part]['song'])] = voices[whole]
        sections[str(section['logical'])] = dict(
            parts, control=section['control'], first=round(section['first_seconds'] * FPS * 16),
            period=round(section['period_seconds'] * FPS * 16))
    titles = {**{k: v['title'] for k, v in table['songs'].items()},
              **{str(s['song']): s['title'] for s in table.get('selections', [])},
              **{str(s[part]['song']): s[part]['title'] for s in table.get('sections', []) for part in ('intro', 'theme')}}
    songs, report = [], []
    for song in order:
        options = [f'--{k}={v}' for k, v in voices[song].items()]
        vgm = output / f'{int(song):02d}.vgm'
        subprocess.run([sys.executable, str(genpsg), str(midi / f'{int(song):02d}.mid'), str(vgm), *options],
                       check=True, stdout=subprocess.DEVNULL)
        stream = frames(vgm.read_bytes())
        songs.append(items(stream))
        report.append(dict(song=int(song), title=titles[song], options=options, frames=len(stream),
                           channels=channels(stream),
                           vgm_sha256=hashlib.sha256(vgm.read_bytes()).hexdigest()))
    data, starts = pack(songs)
    for row, (bank, offset) in zip(report, starts):
        row.update(bank=bank, offset=offset)
    (output / 'music.bin').write_bytes(data)
    result = dict(format='kamaitachi-gg-music', version=1, songs=report, bytes=len(data),
                  genpsg_revision=midi2vgm.revision_of(genpsg),
                  expected_revision=table['converter']['revision'],
                  bgm={k: order.index(str(v)) for k, v in table['bgm'].items()},
                  screens={k: order.index(str(v)) for k, v in table['screens'].items()}, selections=selected,
                  sections=sections,
                  tempo=table['tempo'], controls=build_route_sfx.volume_controls(rom))
    (output / 'music.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    if result['genpsg_revision'] != result['expected_revision']:
        print(f'warning: midi2vgm {result["genpsg_revision"]} differs from the tested {result["expected_revision"]}',
              file=sys.stderr)
    return result


def defines(report, title_frame, black_frame):
    """layout.h values: each song's bank (from MUSIC_BANK) and address, the parts it uses and the
    fade table for sound.c; the title's song from power-on frame title_frame + TITLE_MUSIC_AT, fading out from
    black_frame + 1 (the title's first lit and black frames); the name screens' song."""
    # A song that ends (rom_songs `ends`) has the loop bank NO_LOOP: the runtime stops it at its end.
    songs = ','.join(f'{{{s["bank"]},{0x8000 + s["offset"]},{NO_LOOP if s.get("ends") else s.get("loop_bank", s["bank"])},'
                     f'{0x8000 + s.get("loop_offset", s["offset"])}}}' for s in report['songs'])
    return dict(MUSIC_SONGS='{' + songs + '}', MUSIC_COUNT=len(report['songs']),
                MUSIC_CHANNELS='{' + ','.join(str(s['channels']) for s in report['songs']) + '}',
                MUSIC_FADE='{' + ','.join(map(str, fade_table())) + '}',
                MUSIC_TITLE=report['bgm'][TITLE_SONG], MUSIC_TITLE_START=title_frame + TITLE_MUSIC_AT,
                MUSIC_TITLE_FADE=black_frame + 1, MUSIC_TITLE_FADE_FRAMES=TITLE_MUSIC_FADE,
                MUSIC_PROFILE=report['screens']['profile'])


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rom', type=Path, help='the SFC ROM (for the volume controls)')
    parser.add_argument('output', type=Path)
    parser.add_argument('--cache', type=Path, help='directory for downloaded archives')
    args = parser.parse_args()
    rom = args.rom.read_bytes()
    print(json.dumps(build(args.output, rom[512:] if len(rom) % 0x8000 == 512 else rom, args.cache), ensure_ascii=False, indent=2))
