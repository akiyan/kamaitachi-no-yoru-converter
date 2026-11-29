#!/usr/bin/env python3
"""Attach the songs converted from the ROM's own sequences to a route asset bundle, retaining hashes only."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def link(assets,songs):
    """Copy each song of `songs` (converter/md/md_music.py: XGM2 files that rescomp compiles for the
    driver) into the bundle's bgm/ and name it in audio.json's `bgm_files`.

    Every song the Mega Drive plays comes from the ROM's sequences since 2026-11-28, when the user
    retired the fan-made MIDI: a track with no song of its own stops the link. Nothing falls back to a
    MIDI any more; that path left the converter on 2026-11-29, when the MSX2 moved over too."""
    config=json.loads((assets/'audio.json').read_text())
    songs=Path(songs)
    rom={int(e['id']):e for e in json.loads((songs/'manifest.json').read_text())['tracks']}
    destination=assets/'bgm';destination.mkdir(exist_ok=True);entries={}
    # Route music by logical ID, the songs of screens outside the route (name screens), the jingles,
    # the songs that start at a selector and the parts of the songs played in parts.
    others = {entry['song'] for entry in [*config.get('jingles', {}).values(), *config.get('selections', []),
              *(section[part] for section in config.get('sections', []) for part in ('intro', 'theme'))]}
    for track in sorted(set(config['bgm'].values()) | set(config.get('screens', {}).values()) | others):
        row=rom.get(track)
        if row is None:
            raise ValueError(f'No song from the ROM\'s sequences for track {track}: give that sound its '
                             '`md_parts` in data/audio/early-solution-music.json')
        name=f'{track:02d}.xgm';source=songs/f"{row['id']}.xgm"
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        if digest!=row['xgm_sha256']:raise ValueError(f'Prepared XGM2 changed: track {track}')
        shutil.copy2(source,destination/name)
        entries[str(track)]=dict(file=name,sha256=digest,source='rom',rom_logical=row['rom_logical'])
    config['bgm_files']=entries
    (assets/'audio.json').write_text(json.dumps(config,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('assets',type=Path)
    p.add_argument('songs',type=Path,help="md_music.py's output: the songs from the ROM's own sequences")
    a=p.parse_args()
    link(a.assets.resolve(),a.songs.resolve())
