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
import rom_mml  # noqa: E402
import rom_song  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'


def plan(table):
    """The songs the Mega Drive plays, and where each of the game's sounds points.

    Returns ([(key, entry)] in play order, {'bgm': {logical: song}, 'screens': {name: song},
    'selections': {'logical:control': song}, 'sections': {logical: {...}},
    'jingles': {logical: song}}), where a song is the table's `rom_songs` key (300 + the logical ID,
    or 212 and 229 for the two sounds that came first, before the numbering settled).

    A story sound plays the entry without a `trace` tag; the name screens' song, a song the story
    starts inside (`selection`) and a song's next part (`section`) are the entries that say so. Every
    one of them must have its Mega Drive parts (`md_parts`): a song the game plays without them would
    fall back to silence, so the build stops instead.

    `jingles` are the short songs the story starts as sound effects: those keep the fan-made MIDI until
    the table holds the sound's own entry, so a jingle without one is reported, not refused.
    """
    rom = table.get('rom_songs', {})
    plain = {}
    for key, entry in rom.items():
        if 'trace' not in entry and 'selection' not in entry and 'section' not in entry:
            plain.setdefault(entry['logical'], key)
    order, index = [], {}

    def take(key, why):
        """The song's number, or None where the Mega Drive has no parts for it yet (`left`)."""
        if key is None or key not in rom:
            raise ValueError(f'No ROM song for {why}: add it to rom_songs (rom_song.py trace, loop, voices)')
        if 'md_parts' not in rom[key]:
            # The cipher story's songs came with a provisional mapping (docs/route.md) and have no
            # md_parts: those sounds keep the fan-made MIDI through midi2vgm, and the build says so,
            # rather than falling silent (2026-11-27).
            where['left'][why] = int(key)
            return None
        if key not in index:
            index[key] = len(order)
            order.append((key, rom[key]))
        return int(key)
    where = dict(bgm={}, screens={}, selections={}, sections={}, jingles={}, left={})
    # The route's BGM: every control number the story plays (`bgm`), and the sounds that play as songs
    # although no fan-made MIDI matched them (`rom_bgm` holds those: sound 12, the user's choice of
    # 2026-11-24). Both come from the ROM's sequences now, so both go through this plan.
    sounds = {int(logical) for logical in table.get('bgm', {})} | {
        int(logical) for logical in table.get('rom_bgm', {})}
    for logical in sorted(sounds):
        song = take(plain.get(logical), f'sound {logical}')
        if song is not None:
            where['bgm'][str(logical)] = song
    # A jingle is a short song the story starts as a sound effect, which the engine plays in place of
    # that one-shot's PCM (`jingles`). It comes from the ROM's sequence where the table has the sound's
    # own entry with `md_parts`, and keeps the fan-made MIDI where it does not — a jingle with no entry
    # at all is named in `left` too, since there the table says nothing either way (2026-11-28).
    for logical in sorted(int(key) for key in table.get('jingles', {})):
        why = f'the jingle of sound {logical}'
        song = take(plain[logical], why) if logical in plain else None
        if song is not None:
            where['jingles'][str(logical)] = song
        elif logical not in plain:
            where['left'][why] = None
    for name in table.get('screens', {}):
        song = take(next((k for k, e in rom.items() if e.get('screen') == name), None), f'the {name} screen')
        if song is not None:
            where['screens'][name] = song
    for selection in table.get('selections', []):
        key = next((k for k, e in rom.items() if e.get('selection') == dict(logical=selection['logical'],
                                                                           control=selection['control'])), None)
        song = take(key, f"sound {selection['logical']} started with control {selection['control']}")
        if song is not None:
            where['selections'][f"{selection['logical']}:{selection['control']}"] = song
    for section in table.get('sections', []):
        key = next((k for k, e in rom.items() if e.get('section', {}).get('logical') == section['logical']), None)
        theme = rom.get(key, {}).get('section', {})
        intro = take(plain.get(section['logical']), f"sound {section['logical']}'s first part")
        next_part = take(key, f"sound {section['logical']}'s next part")
        if intro is not None and next_part is not None:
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


def _song(job):
    """One song's MML and XGM2 file; in its own process, since the volume curves render the samples."""
    rom, events, entry, output, compiler = job
    drums, left_out = [], []
    echo = None
    if entry.get('echo_drums'):
        echo = rom_song.echo_of(rom, entry['logical'], control=entry.get('control'))
    text = rom_mml.gwi(events, entry, output='XGM2', drums=drums, rom=rom, left_out=left_out)
    rom_mml.compile_vgm(text, output, compiler, rom, drums,
                        rate=rom_mml.FORMATS['XGM2']['rate'], echo=echo)
    return left_out


def build(output, rom, cache=None, mml2vgm=None, jobs=1, mapping=MAPPING):
    """Trace, write and compile every song of the plan into OUT/<song>.xgm, and write OUT/manifest.json."""
    table = json.loads(Path(mapping).read_text())
    order, where = plan(table)
    compiler = Path(mml2vgm or os.environ.get('MML2VGM', ''))
    if not compiler.is_file():
        raise ValueError('mml2vgm\'s console compiler (mvcx64) is required for the Mega Drive\'s songs: '
                         'pass --mml2vgm or set MML2VGM (https://github.com/kuma4649/mml2vgm, mml2vgm/mvcx64)')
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
    work = [(rom, traced, entry, output / name, compiler)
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
                           **({'left_out': left_out} if left_out else {})))
    manifest = dict(format='kamaitachi-md-music', version=1, source='rom', tracks=tracks, **where)
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('output', type=Path)
    p.add_argument('--rom', type=Path, required=True)
    p.add_argument('--mapping', type=Path, default=MAPPING)
    p.add_argument('--cache', type=Path)
    p.add_argument('--mml2vgm', type=Path)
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
