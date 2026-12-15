"""Build the stand-alone music cartridges in scenario order, using the CLI's own encoders."""
import importlib
import json
import math
from pathlib import Path

import gg_music
import mml2vgm
import msx_music
import rom_mml
import rom_song

CATALOG = Path(__file__).resolve().parent / 'player/album.json'


def tracks(catalog, songs, target):
    rows = [track for group in catalog['groups'] for track in group['tracks']]
    ids = {row['song'] for row in rows}
    aliases = {int(k): v['song'] for k, v in catalog['aliases'].items()}
    available = {int(k) for k, song in songs.items() if target + '_parts' in song}
    if (len(ids) != len(rows) or ids.intersection(aliases) or set(songs) != set(map(str, ids.union(aliases)))
            or any(k in available and v not in ids.intersection(available) for k, v in aliases.items())):
        raise ValueError('Update album catalog for this music table')
    return [row for row in rows if row['song'] in available]


def include_intro(song, intro):
    lead = song['skip'] - intro['skip']
    if (song['section']['logical'] != intro['logical'] or song['logical'] != intro['logical'] or lead <= 0
            or abs(lead - song['section']['first_seconds']) > 0.1):
        raise ValueError('Inconsistent song section')
    return dict(song, skip=intro['skip'], seconds=song['seconds'] + lead, loop_from=song['loop_from'] + lead)


def compile_song(rom, target, song, title, output, compiler):
    seconds = math.ceil(song.get('skip', 0) + song['seconds'] + 2)
    controls = tuple(tuple(c) for c in song.get('controls', ()))
    events = rom_song.trace(rom, song['logical'], seconds, clock='dsp', control=song.get('control'), controls=controls)
    job = rom, events, song, output, compiler
    if target == 'gg':
        gg_music._rom_song_vgm(job)
    elif target == 'msx':
        msx_music._song(job)
    elif target == 'md':
        drums = []
        text = rom_mml.gwi(events, song, output='XGM', drums=drums, rom=rom, title=title)
        echo = rom_song.echo_of(rom, song['logical'], control=song.get('control')) if song.get('echo_drums') else None
        rom_mml.compile_vgm(text, output, compiler, rom, drums, rate=rom_mml.FORMATS['XGM']['rate'], echo=echo)
    else:
        raise ValueError(target)
    return output.with_suffix('.xgm' if target == 'md' else '.vgm').read_bytes()


def build(rom, target, directory, compiler, notify):
    player = importlib.import_module(f'player.{target}.{target}_player')
    table = json.loads(mml2vgm.MAPPING.read_text())
    rows = tracks(json.loads(CATALOG.read_text()), table['rom_songs'], target)

    def entry(key):
        return rom_song.with_samples(table, table['rom_songs'][str(key)])

    playlist = []
    for i, row in enumerate(rows):
        notify('楽曲を変換中', i, len(rows))
        song = entry(row['song'])
        track = dict(row, ends=bool(song.get('ends')))
        if 'intro' in row:
            intro = entry(row['intro'])
            if target == 'gg':
                track.update(intro_seconds=song['section']['first_seconds'],
                             intro_data=compile_song(rom, target, intro, row['display'], directory / 'intro', compiler))
            else:
                song = include_intro(song, intro)
        output = directory / str(row['song'])
        track.update(seconds=song['seconds'], data=compile_song(rom, target, song, row['display'], output, compiler))
        playlist.append(track)
    notify('ROMを作成中', 0, 1)
    return player.build(playlist)
