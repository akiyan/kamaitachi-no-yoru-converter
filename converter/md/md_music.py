#!/usr/bin/env python3
"""The Mega Drive's songs, from the SFC ROM's own sequences (akiyan/kamaitachi-ops#88).

Each song the route plays is traced on the ROM's sound driver, written as MML for mml2vgm with the
table's `md_parts` (converter/common/rom_mml.py: the YM2612's five channels, the DAC's PCM lines and
the PSG) and compiled to an XGM2 file. rescomp's XGM2 resource takes that .xgm and compiles it to the
driver's .xgc, so the engine plays it as it played the VGM the fan-made MIDI used to give it.

  md_music.py OUT --rom /path/to/original.smc [--mml2vgm .../mvcx64] [--jobs 8]

Writes OUT/<song>.xgm for each song and OUT/manifest.json (the songs, and where each of the game's
sounds points), which converter/md/link_route_music.py copies into the route's assets.

The Game Gear has its own writer (converter/gg/gg_mml.py) and its own plan: the two ports keep their
code apart (2026-11-27, the user). What is shared is the table's facts about the source — the logical
ID, the song's length and loop, the trace's controls, and the samples each voice plays.
"""
import argparse
import hashlib
import json
import math
import os
import pickle
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'decoder/tools')]
import mml2vgm as mml2vgm_pin  # noqa: E402  (the pinned compiler; `mml2vgm` is this build's own argument)
import rom_mml  # noqa: E402
import rom_song  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'
PCM_LEVELS = ROOT / 'data/audio/pcm-levels.json'


def plan(table):
    """The songs the Mega Drive plays, and where each of the game's sounds points.

    Returns ([(key, entry)] in play order, {'bgm': {logical: song}, 'screens': {name: song},
    'selections': {'logical:control': song}, 'sections': {logical: {...}},
    'jingles': {logical: song}}), where a song is the table's `rom_songs` key (300 + the logical ID,
    or 212 and 229 for the two sounds that came first, before the numbering settled).

    A story sound plays the entry without a `trace` tag; the name screens' song, a song the story
    starts inside (`selection`), a song's next part (`section`) and a jingle the story starts as a
    sound effect (`jingles`) are the entries that say so. Every one of them must be in the table with
    its Mega Drive parts (`md_parts`), or the build stops: since 2026-11-28 there is no fan-made MIDI
    on this console to fall back to, so a song without them would be silence.
    """
    rom = table.get('rom_songs', {})
    plain = {}
    for key, entry in rom.items():
        if 'trace' not in entry and 'selection' not in entry and 'section' not in entry:
            plain.setdefault(entry['logical'], key)
    order, index = [], {}

    def take(key, why):
        """The song's number. Every song the game plays must be in the table with its Mega Drive parts:
        the fan-made MIDI it used to fall back to left the Mega Drive on 2026-11-28 (the user), so a
        sound without them has nothing to play and the build stops here instead."""
        if key is None or key not in rom:
            raise ValueError(f'No ROM song for {why}: add it to rom_songs (rom_song.py trace, loop, voices)')
        if 'md_parts' not in rom[key]:
            raise ValueError(f'ROM song {key} ({why}) has no md_parts: give it its Mega Drive parts '
                             '(rom_song.py voices, build), since there is no fan-made MIDI to fall back to')
        if key not in index:
            index[key] = len(order)
            order.append((key, rom[key]))
        return int(key)
    where = dict(bgm={}, screens={}, selections={}, sections={}, jingles={})
    # The route's BGM: every control number the story plays (`bgm`), and the sounds that play as songs
    # although no fan-made MIDI matched them (`rom_bgm` holds those: sound 12, the user's choice of
    # 2026-11-24). Both come from the ROM's sequences now, so both go through this plan.
    sounds = {int(logical) for logical in table.get('bgm', {})} | {
        int(logical) for logical in table.get('rom_bgm', {})}
    for logical in sorted(sounds):
        where['bgm'][str(logical)] = take(plain.get(logical), f'sound {logical}')
    # A jingle is a short song the story starts as a sound effect, which the engine plays in place of
    # that one-shot's PCM (`jingles`): 58 疑問音, the user's choice of 2026-11-28 over the fan-made
    # MIDI they had picked for it.
    for logical in sorted(int(key) for key in table.get('jingles', {})):
        where['jingles'][str(logical)] = take(plain.get(logical), f'the jingle of sound {logical}')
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
        intro = take(plain.get(section['logical']), f"sound {section['logical']}'s first part")
        next_part = take(key, f"sound {section['logical']}'s next part")
        where['sections'][str(section['logical'])] = dict(
            intro=intro, theme=next_part, control=section['control'],
            first_seconds=theme.get('first_seconds'), period_seconds=theme.get('period_seconds'))
    return order, where


def _traced(job):
    """One song's events from the ROM's driver, kept in the cache directory."""
    rom, logical, seconds, control, controls, path = job
    events = rom_song.trace(rom, logical, seconds, clock='dsp', control=control, controls=controls)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_bytes(pickle.dumps(events))
        temporary.replace(path)
    return events


def jingle_top_db(levels=PCM_LEVELS):
    """The level, on the trace's scale, that a jingle plays at the YM2612's top volume: the effects' scale.

    A jingle plays in place of an effect's PCM where no BGM plays, and that PCM where one does, so the song
    is put where the PCM puts the same sound: rom_mml.MD_JINGLE_UNITY_DB less the effects' gain
    (data/audio/pcm-levels.json), not its own loudest note at the top. Before 2026-12-15 it was, and 58
    疑問音 played 8.8 LU louder than its own PCM (akiyan/kamaitachi-ops#83)."""
    return rom_mml.MD_JINGLE_UNITY_DB - float(json.loads(Path(levels).read_text())['gain_db'])


def _song(job):
    """One song's MML and XGM2 file; in its own process, since the volume curves render the samples."""
    rom, events, entry, output, compiler, top_db = job
    drums, left_out = [], []
    echo = None
    if entry.get('echo_drums'):
        echo = rom_song.echo_of(rom, entry['logical'], control=entry.get('control'))
    text = rom_mml.gwi(events, entry, output='XGM2', drums=drums, rom=rom, left_out=left_out, top_db=top_db)
    rom_mml.compile_vgm(text, output, compiler, rom, drums,
                        rate=rom_mml.FORMATS['XGM2']['rate'], echo=echo)
    check_pcm(Path(output).with_suffix('.xgm').read_bytes(), drums, rom_mml.FORMATS['XGM2']['rate'], Path(output).stem)
    return left_out


# The XGM2 FM stream's commands by their high nibble, and their sizes (SGDK bin/xgm2.txt); $E, $F and $0F vary.
FM_COMMAND_BYTES = {0x0: 1, 0x1: 2, 0x2: 31, 0x3: 3, 0x4: 1, 0x5: 1, 0x6: 1, 0x7: 1, 0x8: 3, 0x9: 2, 0xA: 2, 0xB: 2,
                    0xC: 2, 0xD: 2}


def pcm_plays(data):
    """The PCM commands of an XGM2 file's FM stream (unpacked, one track) as (channel, half speed, sample id); id 0
    stops the channel."""
    if data[:4] != b'XGM2' or data[5] & 0x0A:
        raise ValueError('Not a one-track unpacked XGM2 file')
    samples = int.from_bytes(data[6:8], 'little') * 256
    fm_bytes = int.from_bytes(data[8:10], 'little') * 256
    fm = data[12 + 248 + samples:12 + 248 + samples + fm_bytes]
    plays, at = [], 0
    while at < len(fm):
        command = fm[at]
        kind = command >> 4
        if command == 0x0F or command in (0xF8, 0xF9):
            at += 2
        elif command == 0xFF:
            break
        elif kind == 0xF:
            at += 1
        elif kind == 0xE:
            at += 1 + 2 * ((command & 7) + 1)          # b3 is the port
        else:
            if kind == 0x1:
                plays.append((command & 3, bool(command & 4), fm[at + 1]))
            at += FM_COMMAND_BYTES[kind]
    return plays


def check_pcm(data, drums, rate, name):
    """Stop where a song's drums do not play as written: no PCM command although it has PCM instruments (the
    XGM2 export dropped them: akiyan/kamaitachi-ops#90, a compiler without mml2vgm.PATCH), a sample id that is no
    instrument of the song, or a play whose speed is not its sample's (stored at the half rate, played at half)."""
    halves = {number: own != rate for number, _, _, _, _, _, own, _ in drums}
    plays = [play for play in pcm_plays(data) if play[2]]
    if halves and not plays:
        raise ValueError(f'Song {name}: {len(halves)} PCM instruments and no PCM play command in its XGM2 file '
                         '(mml2vgm dropped them; build it with ./setup-mml2vgm-linux.sh)')
    for channel, half, sample in plays:
        if sample not in halves:
            raise ValueError(f'Song {name}: a PCM play of sample {sample}, which is none of its instruments')
        if half != halves[sample]:
            raise ValueError(f'Song {name}: sample {sample} stored at {"half" if halves[sample] else "full"} rate '
                             f'and played at {"half" if half else "full"} speed')
    return plays


def build(output, rom, cache=None, mml2vgm=None, jobs=1, mapping=MAPPING):
    """Trace, write and compile every song of the plan into OUT/<song>.xgm, and write OUT/manifest.json."""
    table = json.loads(Path(mapping).read_text())
    order, where = plan(table)
    # The songs' levels are set against one build of the compiler, so its revision is pinned and checked
    # (converter/common/mml2vgm.py); the manifest records which build made these songs.
    compiler = mml2vgm_pin.compiler(mml2vgm, mapping=mapping)
    revision, said = mml2vgm_pin.check(compiler, mapping=mapping)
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
        path = cache / f'md-song-{key}-{entry["logical"]}-{seconds}-{entry.get("control")}-{controls}.pickle'
        jobs_.append((rom, entry['logical'], seconds, entry.get('control'), controls, path))
    events = [None] * len(jobs_)
    todo = [k for k, job in enumerate(jobs_) if not job[-1].is_file()]
    for k, job in enumerate(jobs_):
        if k not in todo:
            events[k] = pickle.loads(job[-1].read_bytes())
    if len(todo) > 1 and jobs > 1:
        from multiprocessing import Pool
        with Pool(min(jobs, len(todo))) as pool:
            for k, traced in zip(todo, pool.map(_traced, [jobs_[k] for k in todo], chunksize=1)):
                events[k] = traced
    else:
        for k in todo:
            events[k] = _traced(jobs_[k])
    # A jingle is on the effects' scale (jingle_top_db); every other song under its own loudest note.
    jingles = {str(song) for song in where['jingles'].values()}
    others = set()
    for kind, songs in where.items():
        for song in songs.values():
            if kind == 'sections':
                others |= {str(song['intro']), str(song['theme'])}
            elif kind != 'jingles':
                others.add(str(song))
    if jingles & others:
        raise ValueError(f'Songs {sorted(jingles & others)} are jingles and also play as music: a jingle is on '
                         'the effects\' scale, so it cannot be the same song as a BGM')
    top = jingle_top_db() if jingles else None
    work = [(rom, traced, entry, output / name, compiler, top if name in jingles else None)
            for (name, _), entry, traced in zip(order, entries, events)]
    if len(work) > 1 and jobs > 1:
        from multiprocessing import Pool
        with Pool(min(jobs, len(work))) as pool:
            reports = pool.map(_song, work, chunksize=1)
    else:
        reports = [_song(job) for job in work]
    tracks = []
    for (name, _), entry, left_out in zip(order, entries, reports):
        data = (output / f'{name}.xgm').read_bytes()
        if not data.startswith(b'XGM2'):
            raise ValueError(f'mml2vgm did not produce an XGM2 file for song {name}')
        tracks.append(dict(id=name, title=entry['title'], rom_logical=entry['logical'],
                           xgm_sha256=hashlib.sha256(data).hexdigest(), bytes=len(data),
                           **({'top_db': round(top, 2)} if name in jingles else {}),
                           **({'left_out': left_out} if left_out else {})))
    manifest = dict(format='kamaitachi-md-music', version=1, source='rom', mml2vgm=revision,
                    tracks=tracks, **where)
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('output', type=Path)
    p.add_argument('--rom', type=Path, required=True)
    p.add_argument('--mapping', type=Path, default=MAPPING)
    p.add_argument('--cache', type=Path)
    p.add_argument('--mml2vgm', type=Path, help="mml2vgm's console compiler (mvcx64; default "
                   '$MML2VGM, else the pinned vendor/mml2vgm-bin)')
    p.add_argument('--jobs', type=int, default=os.cpu_count() or 1)
    a = p.parse_args()
    manifest = build(a.output.resolve(), a.rom.read_bytes(), cache=a.cache, mml2vgm=a.mml2vgm,
                     jobs=a.jobs, mapping=a.mapping)
    for track in manifest['tracks']:
        print(f"{track['id']:>4} {track['bytes']:>7} bytes  {track['title']}")
        for why in track.get('left_out', []):
            print(f'       left out: {why}')
    print(f"{len(manifest['tracks'])} songs, {sum(t['bytes'] for t in manifest['tracks'])} bytes")


if __name__ == '__main__':
    main()
